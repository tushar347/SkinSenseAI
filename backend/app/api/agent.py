"""The agent's HTTP surface: one authenticated question, one screened reply.

Everything that makes the agent safe lives in `ai/agent/` — the guardrails, the
prompt-injection defence, the read-only tools, the turn itself. This module is
deliberately thin: it authenticates the caller, bounds the input, resolves which
provider is allowed to answer, and hands the result back. A rule enforced here
rather than in `ai/agent/` would be a rule that only holds when the agent is
reached over HTTP.

Three decisions are worth stating, because the alternative looks reasonable and
is worse:

* **No audit row per question.** The turn already writes one structured log line
  carrying the decision, the reasons, the tool calls and any injection attempt,
  and that line deliberately carries **no user id**. Writing the same thing into
  `audit_logs` with `actor_user_id` set would create a durable, queryable record
  that a named user asked something whose reason code is `bleeding` or
  `changing_mole` — health-adjacent inference about an identified person, kept
  for no requirement. An audit row is written **only** when an injection attempt
  was detected, which is a security signal rather than a health one.
* **No consent gate.** The agent reads data the caller can already read through
  existing endpoints (`/skin/scans`, `/my-products`, `/routine`, `/skin/profile`)
  and reads no image. It creates no new processing of personal data, so gating it
  on `SCAN_PROCESSING` would be a gate on the wrong thing.
* **`scan_id` scopes the reply screen, not the reads.** Which tools run is decided
  from the question's words alone. `scan_id` only tells the reply screen which
  scan the answer is about, so a reply describing findings can be allowed exactly
  when a model really produced them.

`resolve_provider` is the only place a real model is chosen, and it is off unless
an operator sets `OLLAMA_ENABLED`. The default is the mock, which answers from
the data and says plainly that no language model was called.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from ai.agent.base import BaseAgentProvider, MockAgentProvider, OllamaAgentProvider
from ai.agent.guardrails import normalise
from ai.agent.service import ask
from backend.app.api.audit import record as record_audit
from backend.app.api.deps import CurrentUser, DbSession
from backend.app.api.ratelimit import check as rate_limit_check
from backend.app.api.ratelimit import client_key
from backend.app.api.routes import result_source as scan_result_source
from backend.app.core.config import get_settings
from backend.app.db.models import SkinScan

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])

# Long enough for a real question and short enough that a question cannot be used
# to smuggle a document into the prompt. The tool results are separately capped by
# `MAX_TOOL_RESULT_CHARS`, so the prompt's size is bounded at both ends.
MAX_QUESTION_CHARS = 500


class AgentAskRequest(BaseModel):
    """One question, and optionally the scan it is about.

    `extra="forbid"` so an unexpected field is a 422 rather than a silently
    ignored key. A request body that carries a field nobody reads is a request
    body whose meaning depends on which version of the server is answering.
    """

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    scan_id: str | None = Field(default=None, max_length=36)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        """Reject a question with no words in it.

        `min_length=1` counts characters, so `"   "` passes it and would reach the
        guardrails as an empty message. `str.strip()` is not enough on its own: a
        zero-width space is not whitespace to Python, so `"\\u200b"` survives it
        and reaches the turn, which would then run tools and call a provider to
        answer nothing.

        The check uses `normalise` from the guardrails so that "blank" means
        exactly one thing across the agent: no word characters survive
        normalisation. That also rejects a question made only of punctuation,
        which is a deliberate consequence — such a question has nothing to answer
        and costs a tool run and a model call to say so. Bangla is unaffected:
        its letters are word characters, so a Bangla question is never blank.
        """
        stripped = value.strip()
        if not normalise(stripped).strip():
            raise ValueError("Ask a question.")
        return stripped


class AgentToolCallResponse(BaseModel):
    """One tool call, by shape.

    The same six fields `ToolCall.to_dict()` produces, and for the same reason:
    an argument would carry the skin profile and a result would carry the product
    list. What is returned is enough to show a user what was read, and nothing
    more.
    """

    name: str
    ok: bool
    duration_ms: int
    result_chars: int
    truncated: bool
    error: str | None = None


class AgentAskResponse(BaseModel):
    decision: str
    reply: str
    provider: str
    model: str
    reasons: list[str]
    tool_calls: list[AgentToolCallResponse]
    injection_attempts: list[str]
    error: str | None = None


def resolve_provider() -> BaseAgentProvider:
    """The provider a turn is allowed to use.

    A real model only when `OLLAMA_ENABLED` is set. Everything else — including
    this repository's test suite — answers from `MockAgentProvider`, so nothing
    here reaches a network unless an operator turns it on.
    """
    settings = get_settings()
    if settings.ollama_enabled:
        return OllamaAgentProvider(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
        )
    return MockAgentProvider()


@router.post("/ask", response_model=AgentAskResponse)
def ask_agent(payload: AgentAskRequest, user: CurrentUser, db: DbSession):
    """Answer one question from the caller's own data.

    Authenticated, not role-gated: the agent reads only the caller's own rows, so
    there is no privileged capability here for a role to protect. Every read is
    scoped by the `user_id` this module passes — never by anything in the body.
    """
    rate_limit_check("agent_ask", client_key(user_id=user.id))

    source: str | None = None
    if payload.scan_id is not None:
        scan = db.scalar(
            select(SkinScan).where(
                SkinScan.id == payload.scan_id,
                SkinScan.user_id == user.id,
            )
        )
        if scan is None:
            # 404, not 403: a scan belonging to somebody else must be
            # indistinguishable from one that does not exist, or this endpoint
            # would confirm the existence of other users' scans.
            raise HTTPException(status_code=404, detail="Scan not found")
        source = scan_result_source(scan)

    turn = ask(
        payload.question,
        db=db,
        user_id=user.id,
        provider=resolve_provider(),
        result_source=source,
    )

    if turn.injection_attempts:
        record_audit(
            db,
            action="AGENT_INJECTION_ATTEMPT",
            actor_user_id=user.id,
            entity_type="agent_turn",
            entity_id=None,
            details={
                "attempts": list(turn.injection_attempts),
                "decision": turn.decision.value,
                "tools": [call.name for call in turn.tool_calls],
            },
        )
        db.commit()

    return AgentAskResponse(
        decision=turn.decision.value,
        reply=turn.reply,
        provider=turn.provider,
        model=turn.model,
        reasons=list(turn.reasons),
        tool_calls=[AgentToolCallResponse(**call.to_dict()) for call in turn.tool_calls],
        injection_attempts=list(turn.injection_attempts),
        error=turn.error,
    )


__all__ = [
    "MAX_QUESTION_CHARS",
    "AgentAskRequest",
    "AgentAskResponse",
    "AgentToolCallResponse",
    "ask_agent",
    "resolve_provider",
    "router",
]
