"""No naive-UTC datetime calls, in our code or in the JWT library we depend on.

This file exists because of a wrong premise that was worth correcting in public.
The task said "replace `datetime.utcnow()` with timezone-aware UTC across the
backend; goal: warnings in the test run drop sharply". There were **no**
`utcnow()` calls in the backend to replace — every one of the 474 warnings came
from `python-jose` 3.3.0, which calls `datetime.utcnow()` inside `jwt.decode`
on every single token verification. The fix was a dependency floor, not a
refactor.

Two guards, because the two failure modes are different and only one of them is
visible in a normal run:

* The **AST scan** catches a future `utcnow()` in our own code. Nothing else
  would: the call is not an error, and its warning is buried among whatever the
  dependencies also emit.
* The **warning assertion** catches a downgrade of `python-jose` below 3.4, or a
  new dependency that reintroduces the call. Without it, `pip install -r
  requirements.txt` resolving an older jose would bring the 474 warnings back
  and nothing would fail.

The scan parses each file rather than matching text. An earlier draft matched
`"utcnow()" in line`, and it reported `backend/app/auth.py:64` — a *docstring
continuation* line that explains the rule in prose. A text scan cannot tell a
call from a sentence about a call, so it needs a prose filter, and every prose
filter has a hole. The AST knows which nodes are calls.
"""

import ast
import warnings
from datetime import timedelta
from pathlib import Path

import pytest
from jose import jwt

from backend.app.auth import ALGORITHM, _token
from backend.app.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parent.parent

# Directories that are not our source. `site-packages` cannot appear under the
# repo root in this layout, but a vendored copy or a virtualenv dropped inside
# the project would otherwise make this scan fail for someone else's code.
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".next",
    "site-packages",
    ".claude-context",
}

# `attr` -> why it is forbidden. Matched on the method name alone, with no check
# on the receiver: `utcnow()` with no arguments returns a naive UTC datetime
# whatever it is called on, and nothing else in the standard library has that
# name. A receiver check was written and then removed — it made the rule weaker
# for no benefit, and mutation testing showed it was dead code, because no file
# in this repository contains an offender for it to protect against.
FORBIDDEN_CALLS = {
    "utcnow": "deprecated; use datetime.now(timezone.utc)",
    "utcfromtimestamp": "deprecated; use datetime.fromtimestamp(ts, timezone.utc)",
}

# Names a `datetime` is imported under. This is needed only for `now`, where the
# receiver *is* the distinction: `datetime.now()` is the Python clock and local
# time, while `func.now()` and `sa.func.now()` are SQLAlchemy's SQL
# `CURRENT_TIMESTAMP` default and nothing to do with Python at all. A
# receiver-blind `now` rule reported seven of those — in `db/base.py` and
# migrations `0005`/`0006` — and they are not offenders.
_DATETIME_NAMES = {"datetime", "dt", "DateTime"}


def _receiver(node: ast.Attribute) -> str | None:
    """The name a method is called on, or None when it is not a simple name."""
    if isinstance(node.value, ast.Name):
        return node.value.id
    return None


def _python_sources() -> list[Path]:
    return [
        path
        for path in REPO_ROOT.rglob("*.py")
        if not SKIP_DIRS.intersection(path.parts)
    ]


def _is_naive_now(node: ast.Call) -> bool:
    """`datetime.now()` with no argument — local time, not UTC.

    The empty `args` is half the test; the receiver is the other half.
    `datetime.now(timezone.utc)` is correct and has one argument;
    `func.now()` has none but is a SQL default, not a Python call.
    """
    if not isinstance(node.func, ast.Attribute) or node.func.attr != "now":
        return False
    if node.args or node.keywords:
        return False
    return _receiver(node.func) in _DATETIME_NAMES


def _offenders(sources: list[Path] | None = None) -> list[str]:
    """Every forbidden datetime call in `sources`, defaulting to the repository.

    `sources` exists so the scanner itself can be tested against a file that
    really does contain an offender — see `test_the_scan_finds_a_real_offender`.
    """
    found = []
    for path in sources if sources is not None else _python_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            attr = node.func.attr
            if attr in FORBIDDEN_CALLS:
                found.append(f"{path.name}:{node.lineno}: {attr}() — {FORBIDDEN_CALLS[attr]}")
            elif _is_naive_now(node):
                found.append(f"{path.name}:{node.lineno}: now() with no timezone — local time")
    return found


def test_no_utcnow_anywhere_in_the_repository() -> None:
    """`datetime.utcnow()` is deprecated and returns a naive datetime.

    The replacement in this codebase is `datetime.now(timezone.utc)`, or
    `.replace(tzinfo=None)` when the value has to be compared against a SQLite
    `DateTime` column, which drops the offset. `backend/app/auth.py::_naive_utc_now`
    documents why that second form exists.
    """
    assert _offenders() == []


def test_no_naive_local_time_anywhere_in_the_repository() -> None:
    """`datetime.now()` with no argument returns **local** time, not UTC.

    On a server whose timezone is not UTC this silently writes the wrong value
    into a column that everything else reads as UTC. It is the same class of bug
    as `utcnow()` and easier to write by accident.
    """
    assert _offenders() == []


def test_the_scan_actually_reads_the_repository() -> None:
    """Without this, a wrong `REPO_ROOT` would make both scans pass on nothing.

    The two tests above assert an empty list, and an empty list is also what you
    get from scanning a directory that does not exist.
    """
    sources = _python_sources()
    assert len(sources) > 30, f"expected the whole repository, found {len(sources)} files"
    names = {path.name for path in sources}
    assert {"auth.py", "routes.py", "sessions.py"} <= names


def test_the_scan_finds_a_real_offender(tmp_path: Path) -> None:
    """The counterpart to the empty-list assertions above.

    Without this, a scanner that silently matched nothing — a broken `rglob`, a
    wrong root, a parser that never walked a body — would pass every scan test
    here and report nothing forever. The empty assertions would be vacuous.

    The fixture is a real file on disk, parsed by the same function the
    repository scans use, so what is verified is the scanner and not a string
    comparison standing in for it.
    """
    offending = tmp_path / "offender.py"
    offending.write_text(
        "from datetime import datetime\n"
        "def helper():\n"
        '    """Replaces datetime.utcnow(), which is deprecated."""\n'
        "    # datetime.utcnow() would be wrong here\n"
        "    now = datetime.utcnow()\n"
        "    local = datetime.now()\n"
        "    return now, local\n",
        encoding="utf-8",
    )

    found = _offenders([offending])

    # Two calls: `utcnow()` and the argument-less `now()`. The docstring and the
    # comment mention the same names and must not be reported — which is the
    # false positive that made this an AST scan instead of a text match.
    assert len(found) == 2, found
    assert any("utcnow()" in entry for entry in found)
    assert any("now() with no timezone" in entry for entry in found)


def test_the_scan_ignores_prose_about_the_rule(tmp_path: Path) -> None:
    """`auth.py` explains the rule in its docstring; that must not be an offender.

    This is the exact shape that broke the first draft: the mention is on a
    docstring *continuation* line, which does not start with a quote character,
    so a line-prefix prose filter reported it.
    """
    prose_only = tmp_path / "prose.py"
    prose_only.write_text(
        "def helper():\n"
        '    """UTC as a naive datetime.\n'
        "\n"
        "    An aware datetime raises; comparing against datetime.utcnow() would\n"
        "    be correct but is deprecated.\n"
        '    """\n'
        "    # datetime.now() here would be local time\n"
        "    return None\n",
        encoding="utf-8",
    )

    assert _offenders([prose_only]) == []


def test_the_scan_accepts_the_correct_forms(tmp_path: Path) -> None:
    """The forms the codebase actually uses must not be flagged.

    A guard that rejects the fix as well as the bug is worse than no guard,
    because the next person to hit it will disable the test.
    """
    correct = tmp_path / "correct.py"
    correct.write_text(
        "from datetime import datetime, timezone\n"
        "from sqlalchemy import func\n"
        "aware = datetime.now(timezone.utc)\n"
        "naive = datetime.now(timezone.utc).replace(tzinfo=None)\n"
        "from_ts = datetime.fromtimestamp(0, timezone.utc)\n"
        "server_default = func.now()\n",
        encoding="utf-8",
    )

    assert _offenders([correct]) == []


def test_a_sql_current_timestamp_default_is_not_a_python_call(tmp_path: Path) -> None:
    """`sa.func.now()` is SQL `CURRENT_TIMESTAMP`, not the Python clock.

    This is the false positive that a receiver-blind rule produced: seven hits
    across `db/base.py` and migrations `0005`/`0006`. They are server defaults
    evaluated by the database, and rewriting them as Python values would change
    what `Base.metadata` emits — which is exactly what A7 compares migrations
    against.
    """
    sql_default = tmp_path / "sql_default.py"
    sql_default.write_text(
        "import sqlalchemy as sa\n"
        "from sqlalchemy import func\n"
        "created_at = sa.Column(sa.DateTime(timezone=True), server_default=sa.func.now())\n"
        "updated_at = sa.Column(sa.DateTime(timezone=True), server_default=func.now())\n",
        encoding="utf-8",
    )

    assert _offenders([sql_default]) == []


def test_verifying_a_token_emits_no_deprecation_warning() -> None:
    """The dependency floor, asserted rather than assumed.

    `python-jose` 3.3.0 calls `datetime.utcnow()` inside `_validate_exp`, so
    every `jwt.decode` warns. 3.4.0 replaced it with `datetime.now(UTC)`. This
    test fails on a downgrade, which is the only way the 474 warnings come back
    without a code change.
    """
    token = _token("a-user", "access", timedelta(minutes=30), "a-session")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        decoded = jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM])
    assert decoded["sub"] == "a-user"
    deprecations = [
        f"{item.category.__name__}: {item.message}"
        for item in caught
        if issubclass(item.category, DeprecationWarning)
    ]
    assert deprecations == [], (
        "jwt.decode() emits a DeprecationWarning — python-jose is below 3.4:\n"
        + "\n".join(deprecations)
    )


def test_an_expired_token_is_still_refused() -> None:
    """The reason `python-jose` reads the clock at all.

    The upgrade changed how the current time is obtained inside the library. If
    that ever returned a naive local time on a non-UTC host, expiry would be
    judged against the wrong clock — and the failure would be silent, because
    tokens would simply live longer or shorter than 30 minutes.
    """
    from jose.exceptions import ExpiredSignatureError

    token = _token("a-user", "access", timedelta(minutes=-1), "a-session")
    with pytest.raises(ExpiredSignatureError):
        jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM])


def test_a_token_from_the_future_is_still_refused() -> None:
    """`nbf` uses the same clock as `exp`, and is checked by the same upgrade."""
    from jose.exceptions import JWTClaimsError

    token = jwt.encode(
        {
            "sub": "a-user",
            "type": "access",
            "sid": "a-session",
            "nbf": 4102444800,
            "exp": 4102444800,
        },
        get_settings().secret_key,
        algorithm=ALGORITHM,
    )
    with pytest.raises(JWTClaimsError):
        jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM])
