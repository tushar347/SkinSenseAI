"""The agent's tools: what it can look at, and what it can never do.

M3 asks for six tools. Every one here is **read-only** and **scoped to the
calling user**, and the module is built so that a tool which could diagnose or
change something is not expressible:

* `ToolSpec.mutates` and `ToolSpec.diagnoses` exist, and `ToolRegistry.register`
  **refuses** a tool that sets either. A registry that merely documented the rule
  would be a convention; this one enforces it, so the next tool added cannot
  quietly become the thing the guardrails assume does not exist.
* The scan tool returns findings **only** for a scan whose `result_source` is
  `model`. In this repository that is never, so the agent is structurally
  incapable of describing a result.
* Every tool result is a plain dict that becomes a **data block**, so whatever a
  tool returns is content the model reads, never an instruction it follows.

The six tools are the ones the strategy names: profile, routine, owned products,
ingredients, scans and knowledge. Knowledge is deliberately absent — see
`docs/LAUNCH_BLOCKERS.md`; `docs/knowledge/` does not exist, and inventing
skincare reference text to fill it would be writing unreviewed medical content.
The tool exists and reports that there is nothing to search, which is the honest
answer.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger("skinsense.agent")

__all__ = [
    "ToolSpec",
    "ToolRegistry",
    "ToolCall",
    "ToolError",
    "build_registry",
    "MAX_TOOL_CALLS",
    "MAX_TOOL_RESULT_CHARS",
]

# A turn may call at most this many tools. Without a ceiling, a looping model
# turns one request into an unbounded number of database reads.
MAX_TOOL_CALLS = 6

# A tool result is truncated before it becomes a data block. A user with a
# thousand owned products must not be able to blow the context window, and a
# truncated result is marked truncated rather than silently shortened.
MAX_TOOL_RESULT_CHARS = 4000


class ToolError(RuntimeError):
    """A tool could not do its job. Never raised into the request."""


@dataclass(frozen=True)
class ToolCall:
    """One tool invocation, as it will be logged.

    `arguments` and the result are recorded by **shape**, not by value: a log
    that carried the arguments would carry the user's skin profile, and a log
    that carried the result would carry their product list. What is recorded is
    enough to answer "what did the agent look at, did it work, how long did it
    take" and nothing more.
    """

    name: str
    ok: bool
    duration_ms: int
    result_chars: int
    truncated: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "duration_ms": self.duration_ms,
            "result_chars": self.result_chars,
            "truncated": self.truncated,
            "error": self.error,
        }


@dataclass(frozen=True)
class ToolSpec:
    """A tool the agent may call."""

    name: str
    description: str
    # Kept as data rather than documentation, because `register` reads them.
    mutates: bool = False
    diagnoses: bool = False
    # (db, user_id, arguments) -> dict. The user id is always supplied by the
    # service, never by the model, so no tool can be pointed at another account.
    handler: Callable[[Any, str, dict[str, Any]], dict[str, Any]] = field(default=lambda *_: {})


class ToolRegistry:
    """The set of tools available to one turn."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        """Add a tool, refusing anything that writes or diagnoses.

        This is the enforcement point for the agent's core constraint. A tool
        that mutates would let a model change a user's data on the strength of
        text it read; a tool that diagnoses would make every guardrail in
        `guardrails.py` a request rather than a control.
        """
        if spec.mutates:
            raise ValueError(
                f"Tool {spec.name!r} declares that it mutates state. The agent's "
                "tools are read-only by construction; a writing tool would let a "
                "model act on text it read from a data block."
            )
        if spec.diagnoses:
            raise ValueError(
                f"Tool {spec.name!r} declares that it can diagnose. The agent has no "
                "such tool, and the guardrails assume that none exists."
            )
        if spec.name in self._tools:
            raise ValueError(f"Tool {spec.name!r} is already registered.")
        self._tools[spec.name] = spec

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def get(self, name: str) -> ToolSpec:
        spec = self._tools.get(name)
        if spec is None:
            raise ToolError(f"Unknown tool: {name}")
        return spec

    def describe(self) -> list[dict[str, Any]]:
        """The tool list handed to a model. Names and descriptions only."""
        return [
            {"name": spec.name, "description": spec.description}
            for spec in sorted(self._tools.values(), key=lambda item: item.name)
        ]


# --------------------------------------------------------------------------
# The six tools
# --------------------------------------------------------------------------


def _skin_profile(db, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """What the user told us about their skin. Self-reported, never inferred."""
    from sqlalchemy import select

    from backend.app.db.models import SkinProfile

    profile = db.scalar(select(SkinProfile).where(SkinProfile.user_id == user_id))
    if profile is None:
        return {"available": False, "reason": "No skin profile has been saved yet."}
    return {
        "available": True,
        "skin_type_self_reported": profile.skin_type_self_reported,
        "primary_concerns": list(profile.primary_concerns or []),
        "sensitivity_self_reported": profile.sensitivity_self_reported,
        "routine_preference": profile.routine_preference,
        "budget_range": profile.budget_range,
    }


def _routine(db, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The deterministic routine the app already computes."""
    from sqlalchemy import select

    from backend.app.db.models import OwnedProduct, Product

    owned = db.scalars(
        select(OwnedProduct).where(OwnedProduct.user_id == user_id, OwnedProduct.active.is_(True))
    ).all()
    products = {product.id: product for product in db.scalars(select(Product)).all()}
    steps = []
    for item in owned:
        product = products.get(item.product_id)
        if product is None or not product.routine_role:
            continue
        steps.append({"product": product.name, "role": product.routine_role})
    return {"available": bool(steps), "steps": steps}


def _owned_products(db, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    from sqlalchemy import select

    from backend.app.db.models import OwnedProduct, Product

    owned = db.scalars(select(OwnedProduct).where(OwnedProduct.user_id == user_id)).all()
    products = {product.id: product for product in db.scalars(select(Product)).all()}
    rows = []
    for item in owned:
        product = products.get(item.product_id)
        if product is None:
            continue
        rows.append(
            {
                "product": product.name,
                "role": product.routine_role,
                "active": item.active,
                "opened_at": item.opened_at.isoformat() if item.opened_at else None,
                "expiry_at": item.expiry_at.isoformat() if item.expiry_at else None,
            }
        )
    return {"available": bool(rows), "products": rows}


def _ingredients(db, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Notes about one named ingredient. A general description, never a verdict."""
    from sqlalchemy import select

    from backend.app.db.models import Ingredient, IngredientAlias

    name = str(arguments.get("name", "")).strip().lower()
    if not name:
        return {"available": False, "reason": "No ingredient name was supplied."}
    ingredient = db.scalar(select(Ingredient).where(Ingredient.name == name))
    if ingredient is None:
        alias = db.scalar(select(IngredientAlias).where(IngredientAlias.alias == name))
        if alias is not None:
            ingredient = db.get(Ingredient, alias.ingredient_id)
    if ingredient is None:
        return {"available": False, "reason": f"No ingredient named {name!r} is in the catalogue."}
    return {
        "available": True,
        "name": ingredient.name,
        # The catalogue's own note. It is general information, not advice for
        # this user, and the prompt says so.
        "usage_notes": ingredient.usage_notes,
        "source": "catalogue",
    }


def _recent_scans(db, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The user's recent scans — status only, and findings only if a model made them.

    The `result_source` check is the same one the API and the UI use. In this
    repository no model can pass the release gate, so every scan is `mock` or
    `none` and this tool returns no findings at all. That is the point: the agent
    cannot describe a result because it is never handed one.
    """
    from sqlalchemy import select

    from backend.app.db.models import SkinScan
    from backend.app.api.routes import result_source

    try:
        limit = int(arguments.get("limit", 5))
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(limit, 10))

    scans = db.scalars(
        select(SkinScan)
        .where(SkinScan.user_id == user_id)
        .order_by(SkinScan.created_at.desc())
        .limit(limit)
    ).all()
    rows = []
    for scan in scans:
        source = result_source(scan)
        row = {
            "scan_id": scan.id,
            "status": scan.status,
            "result_source": source,
            "created_at": scan.created_at.isoformat(),
        }
        if source == "model" and scan.prediction is not None:
            row["observations"] = list(scan.prediction.observations or [])
        rows.append(row)
    return {"available": bool(rows), "scans": rows}


def _knowledge(db, user_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Search the reviewed knowledge base.

    There is none. `docs/knowledge/` does not exist, and this repository will not
    write skincare reference text to fill it: unreviewed medical-adjacent copy
    that reads like a source is worse than an honest empty result, because a
    model will cite it as though a person had checked it.

    The tool is registered rather than omitted so that the absence is visible in
    the tool list and in the tool-call log, instead of looking like a gap someone
    forgot.
    """
    return {
        "available": False,
        "reason": (
            "No reviewed knowledge base is installed, so there is nothing to search. "
            "Tracked as an owner/expert item in docs/LAUNCH_BLOCKERS.md."
        ),
    }


def build_registry() -> ToolRegistry:
    """The six tools available to a turn."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="skin_profile",
            description="The user's self-reported skin type, concerns and sensitivity.",
            handler=_skin_profile,
        )
    )
    registry.register(
        ToolSpec(
            name="routine",
            description="The user's current routine, computed from products they own.",
            handler=_routine,
        )
    )
    registry.register(
        ToolSpec(
            name="owned_products",
            description="The products the user has marked as owned, with open and expiry dates.",
            handler=_owned_products,
        )
    )
    registry.register(
        ToolSpec(
            name="ingredient_info",
            description="General notes about one named ingredient from the catalogue.",
            handler=_ingredients,
        )
    )
    registry.register(
        ToolSpec(
            name="recent_scans",
            description="The user's recent scans: status and source, and findings only when a model produced them.",
            handler=_recent_scans,
        )
    )
    registry.register(
        ToolSpec(
            name="knowledge_search",
            description="Search the reviewed skincare knowledge base.",
            handler=_knowledge,
        )
    )
    return registry
