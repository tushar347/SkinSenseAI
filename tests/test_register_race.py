"""Concurrent registration must never produce a 500.

Two independent races live inside `POST /api/v1/auth/register`, and both used to
turn an `IntegrityError` into a 500 for a request that had done nothing wrong:

1. **`users.email`** — the endpoint read "no such email", then inserted. Two
   concurrent requests both read nothing and both insert, so the loser hit the
   unique constraint. The correct answer is 409.
2. **`roles.name`** — every registration calls `find_or_create_role("USER")`.
   On a fresh database the `USER` role does not exist yet, so two concurrent
   first registrations both create it and the loser hit *that* unique
   constraint instead. This is the race the original audit did not predict; it
   was found by reproducing the failure rather than by reading the code.

Both are now caught and handled. These tests drive real threads through the
HTTP layer, because the bug is a timing window and a sequential test cannot
open it.
"""

import threading

from sqlalchemy import select

from backend.app.db.models import Role, User

PASSWORD = "Str0ng!passw0rd"


def _register_concurrently(test_client, emails: list[str]):
    """Fire one registration per address at once and collect (status, body) pairs."""
    results: list[tuple[int | str, str]] = []
    lock = threading.Lock()
    # A barrier makes all workers reach the endpoint together. Without it the
    # first thread usually finishes before the second starts, and the race
    # window never opens — which would make this test pass for the wrong reason.
    barrier = threading.Barrier(len(emails))

    def attempt(email: str) -> None:
        barrier.wait()
        try:
            response = test_client.post(
                "/api/v1/auth/register",
                json={"email": email, "password": PASSWORD},
            )
            with lock:
                results.append((response.status_code, response.text[:200]))
        except Exception as exc:  # a crashed worker is a failure, not a skip
            with lock:
                results.append(("EXC", f"{type(exc).__name__}: {exc}"[:200]))

    threads = [threading.Thread(target=attempt, args=(email,)) for email in emails]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_concurrent_duplicate_email_gives_one_201_and_one_409(client) -> None:
    """The email race: exactly one account may exist afterwards."""
    test_client, session_factory = client
    # Pre-create the USER role so this test isolates the *email* race and cannot
    # accidentally pass because of the role fix.
    db = session_factory()
    if db.scalar(select(Role).where(Role.name == "USER")) is None:
        db.add(Role(name="USER"))
        db.commit()
    db.close()

    results = _register_concurrently(
        test_client,
        ["race-email@example.com", "race-email@example.com"],
    )
    statuses = sorted(status for status, _ in results)

    assert statuses == [201, 409], f"expected one 201 and one 409, got {results}"
    assert all(status != 500 and status != "EXC" for status, _ in results), results

    db = session_factory()
    try:
        rows = db.query(User).filter(User.email == "race-email@example.com").count()
    finally:
        db.close()
    assert rows == 1, "the unique constraint must leave exactly one account"


def test_concurrent_first_registrations_do_not_race_on_the_role(client) -> None:
    """The role race: two first registrations must not collide on `roles.name`.

    Nothing pre-creates the USER role here, so both workers reach
    `find_or_create_role` with the row absent.
    """
    test_client, session_factory = client
    db = session_factory()
    assert db.scalar(select(Role).where(Role.name == "USER")) is None, (
        "this test is only meaningful on a database with no USER role yet"
    )
    db.close()

    # Distinct addresses, so any 409 here would be a real failure rather than
    # the expected duplicate-email answer.
    results = _register_concurrently(
        test_client,
        ["race-role-a@example.com", "race-role-b@example.com"],
    )

    assert not any(status in (500, "EXC") for status, _ in results), results
    assert sorted(status for status, _ in results) == [201, 201]

    db = session_factory()
    try:
        roles = db.query(Role).filter(Role.name == "USER").count()
    finally:
        db.close()
    assert roles == 1, "the role must be created once, not once per request"


def test_a_duplicate_email_still_answers_409_without_concurrency(client) -> None:
    """The fast path must keep working; the constraint must not change the answer."""
    test_client, _ = client
    body = {"email": "sequential@example.com", "password": PASSWORD}
    assert test_client.post("/api/v1/auth/register", json=body).status_code == 201

    second = test_client.post("/api/v1/auth/register", json=body)
    assert second.status_code == 409
    assert "already exists" in second.json()["error"]["message"]


def test_the_email_is_matched_case_insensitively(client) -> None:
    """`email` is lower-cased before both the check and the insert."""
    test_client, _ = client
    assert test_client.post(
        "/api/v1/auth/register",
        json={"email": "MixedCase@example.com", "password": PASSWORD},
    ).status_code == 201
    assert test_client.post(
        "/api/v1/auth/register",
        json={"email": "mixedcase@example.com", "password": PASSWORD},
    ).status_code == 409


def test_a_lost_race_leaves_no_partial_account(client) -> None:
    """The loser must not leave a half-written user, profile or role row.

    `db.rollback()` in the handler is what guarantees this. Without it the
    session would still hold the pending INSERT and the next request would
    inherit a poisoned transaction.
    """
    test_client, session_factory = client
    results = _register_concurrently(
        test_client,
        ["no-partial@example.com", "no-partial@example.com"],
    )
    assert sorted(status for status, _ in results) == [201, 409]

    db = session_factory()
    try:
        users = db.query(User).filter(User.email == "no-partial@example.com").all()
        assert len(users) == 1
        # The winner got a profile; the loser must not have created a second one.
        from backend.app.db.models import Profile

        profiles = db.query(Profile).filter(Profile.user_id == users[0].id).count()
        assert profiles == 1
    finally:
        db.close()

    # The session the loser used was rolled back, so a follow-up request on the
    # same client still works. This is the regression that a missing rollback
    # would cause.
    follow_up = test_client.post(
        "/api/v1/auth/register",
        json={"email": "after-race@example.com", "password": PASSWORD},
    )
    assert follow_up.status_code == 201
