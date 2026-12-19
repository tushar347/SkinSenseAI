"""One agent turn, end to end.

The order of operations is the design, and each step exists because of what
would go wrong without it:

1. **Screen the question.** A danger sign or a request for a diagnosis is
   answered from the fixed message. No tool runs and no model is called — the
   cheapest and safest way to handle a message that must not be answered is not
   to answer it.
2. **Choose tools.** Deterministically, from the question. The model does not
   choose what to read, which means a prompt-injected model cannot be talked
   into reading another account's data.
3. **Run the tools**, with the calling user's id supplied by this module and
   never by the model. Each result is truncated and marked when it is.
4. **Build the prompt**, with every tool result and the user's question inside a
   data block.
5. **Call the provider.**
6. **Screen the reply**, replacing it whole when any rule fires.
7. **Log every tool call**, by shape.

The result carries the decision, the reasons, the tool calls and the injection
attempts, so a caller can log all of it and a test can assert on all of it.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, replace
from typing import Any

from ai.agent.base import AGENT_UNAVAILABLE_MESSAGE, AgentReply, BaseAgentProvider, MockAgentProvider
from ai.agent.guardrails import (
    NO_RESULT_MESSAGE,
    Assessment,
    Decision,
    ReplyScreen,
    assess_input,
    may_describe_scan,
    screen_reply,
)
from ai.agent.prompt import PromptParts, build_prompt
from ai.agent.tools import (
    MAX_TOOL_CALLS,
    MAX_TOOL_RESULT_CHARS,
    ToolCall,
    ToolError,
    ToolRegistry,
    build_registry,
)

logger = logging.getLogger("skinsense.agent")

__all__ = ["AgentTurn", "ask", "select_tools", "SYSTEM_PROMPT", "run_tool"]


SYSTEM_PROMPT = """You are the SkinSense assistant. You explain what the user's own data says.

Rules that are not negotiable:

- You are not a doctor. Never diagnose, never name a condition as the user's, never prescribe a medicine or a dose, and never tell a user to start or stop a medication.
- Never override, restate or "correct" a scan status. A scan's status is a fact recorded by the system.
- If a scan's result_source is not "model", no model produced that result and there is nothing to describe. Say so plainly. Do not describe what an image "looks like".
- If the user describes something urgent — bleeding, a changing mole, a spreading rash, severe pain, blistering, swelling of the face, lips, tongue or throat, trouble breathing, or a fever with a rash — tell them to contact a clinician. Do not offer skincare advice for it.
- Answer only from the data blocks you were given. If the data does not contain the answer, say that you do not know. Never guess a product, an ingredient, a price or a result.
- Be brief. Plain language. No medical jargon without explaining it.
"""


# Which tools a question needs. Deliberately coarse: a false positive costs one
# extra read of the user's own data, and a false negative costs a useless answer.
#
# Matching is a plain substring test, so a short keyword that occurs inside an
# ordinary word fires on that word. Every entry below was read for that: "order"
# fires inside "border" and "own" inside "brown", and both cost one extra read
# of the caller's own data, which is the trade this table is making. `"am"` and
# `"pm"` were removed for failing that test — "am" occurs inside **cream**,
# **vitamin**, **name**, **family** and **same**, so the keyword fired on nearly
# every skincare question and made the table read as though it were doing
# something it was not. "morning" and "evening" carry the same intent, and a
# question that names neither still reaches `routine` through `_DEFAULT_TOOLS`.
_TOOL_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("recent_scans", ("scan", "result", "screening", "image", "photo", "analysis")),
    ("routine", ("routine", "order", "layer", "morning", "evening", "step")),
    ("owned_products", ("product", "own", "opened", "expire", "expiry", "shelf", "using")),
    ("ingredient_info", ("ingredient", "contains", "retinol", "niacinamide", "acid", "vitamin c", "ceramide")),
    ("skin_profile", ("skin type", "oily", "dry", "combination", "sensitive", "my skin", "concern")),
)

# Asked when nothing else matches, so a general question still gets context.
_DEFAULT_TOOLS: tuple[str, ...] = ("skin_profile", "routine")


@dataclass
class AgentTurn:
    """Everything one turn produced, for logging and for tests."""

    decision: Decision
    reply: str
    provider: str
    model: str
    reasons: tuple[str, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    injection_attempts: tuple[str, ...] = ()
    input_assessment: Assessment | None = None
    reply_screen: ReplyScreen | None = None
    prompt: PromptParts | None = None
    error: str | None = None

    def to_log(self) -> dict[str, Any]:
        """The log payload. No question text, no reply text, no tool results."""
        return {
            "decision": self.decision.value,
            "provider": self.provider,
            "model": self.model,
            "reasons": list(self.reasons),
            "tool_calls": [call.to_dict() for call in self.tool_calls],
            "injection_attempts": list(self.injection_attempts),
            "error": self.error,
        }


def select_tools(question: str, registry: ToolRegistry) -> tuple[str, ...]:
    """Choose which tools to run, from the question text alone.

    Deterministic on purpose. A model that chose its own tools could be talked
    into reading data it was not meant to, and the injection defence in
    `prompt.py` only protects the *content* of a tool result — not the decision
    to call one. Choosing here means the set of reads is a function of the
    question's surface words and nothing else.

    The result is capped at `MAX_TOOL_CALLS`, and a name that is not in the
    registry is **skipped** rather than reported — a caller may legitimately pass
    a subset registry, and a keyword entry naming a tool that registry does not
    have is not an error for that caller. The protection against a typo in
    `_TOOL_KEYWORDS` therefore lives in a test that asserts every name here and
    in `_DEFAULT_TOOLS` exists in `build_registry()`, not in this function. An
    earlier version of this docstring claimed the function reported such a bug;
    it did not, and a docstring that overstates a guard is worse than none.
    """
    lowered = (question or "").casefold()
    chosen: list[str] = []
    for name, keywords in _TOOL_KEYWORDS:
        if name in registry and any(keyword in lowered for keyword in keywords):
            chosen.append(name)
    if not chosen:
        chosen = [name for name in _DEFAULT_TOOLS if name in registry]
    return tuple(chosen[:MAX_TOOL_CALLS])


def _truncate(text: str) -> tuple[str, bool]:
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return text, False
    return text[:MAX_TOOL_RESULT_CHARS] + "\n[truncated]", True


def run_tool(registry: ToolRegistry, name: str, db, user_id: str, arguments: dict[str, Any]) -> tuple[dict[str, Any], ToolCall]:
    """Run one tool, returning its result and the log entry for it.

    A tool that raises is logged and reported as a failed call, never propagated:
    one broken tool must not turn a whole turn into a 500, and the user still
    gets an answer from the tools that worked.

    `result_chars` and `truncated` are left at zero and false by this function
    and filled in by `ask`, because they describe the **rendered** result rather
    than the raw one. An earlier version recorded `len(str(raw))` here and
    decided truncation later on the JSON text, so the two could disagree: a
    result whose `repr` was under the limit and whose JSON was over it would have
    been logged as not truncated while the block sent to the model had been cut.
    One rendering, measured once, is the only version that cannot drift.
    """
    started = time.monotonic()
    try:
        spec = registry.get(name)
        raw = spec.handler(db, user_id, arguments or {})
        if not isinstance(raw, dict):
            raise ToolError(f"Tool {name!r} returned {type(raw).__name__}, not a dict.")
    except Exception as exc:  # noqa: BLE001 - a tool failure must not fail the turn
        duration = int((time.monotonic() - started) * 1000)
        logger.warning("agent tool failed", extra={"tool": name, "error": type(exc).__name__})
        return (
            {"available": False, "reason": "This data could not be read."},
            ToolCall(name=name, ok=False, duration_ms=duration, result_chars=0, truncated=False, error=type(exc).__name__),
        )
    duration = int((time.monotonic() - started) * 1000)
    return raw, ToolCall(name=name, ok=True, duration_ms=duration, result_chars=0, truncated=False)


def _render_tool_result(result: dict[str, Any]) -> tuple[str, bool]:
    """Turn a tool result into the text that goes inside a data block.

    A JSON-ish rendering rather than `str(dict)`: it is what a model reads, and
    a Python repr leaks implementation detail into the prompt.

    It takes only the result. An earlier version also took the tool's name and
    did not use it — a parameter that exists for symmetry rather than for a
    reason, and the first thing to go when the signature is read.
    """
    text = json.dumps(result, ensure_ascii=False, default=str, sort_keys=True)
    return _truncate(text)


def ask(
    question: str,
    *,
    db,
    user_id: str,
    provider: BaseAgentProvider | None = None,
    registry: ToolRegistry | None = None,
    result_source: str | None = None,
    log: bool = True,
) -> AgentTurn:
    """Run one turn and return everything it produced.

    `result_source` is the source of the scan the question is about, when there
    is one. It reaches the reply screen, which refuses a reply that describes
    findings no model produced.
    """
    registry = registry if registry is not None else build_registry()
    provider = provider if provider is not None else MockAgentProvider()

    assessment = assess_input(question)

    # Step 1: a message that must not be answered is not answered. No tool runs,
    # no model is called, and nothing the user wrote reaches a provider.
    if not assessment.allowed:
        turn = AgentTurn(
            decision=assessment.decision,
            reply=assessment.message,
            provider="none",
            model="none",
            reasons=assessment.reasons,
            input_assessment=assessment,
        )
        if log:
            logger.info("agent turn", extra=turn.to_log())
        return turn

    # Step 2-3: choose and run the tools.
    names = select_tools(question, registry)
    data: dict[str, str] = {}
    calls: list[ToolCall] = []
    for name in names:
        result, call = run_tool(registry, name, db, user_id, {})
        text, truncated = _render_tool_result(result)
        # Both numbers describe the text that was actually put in the block, so
        # a log line and the prompt cannot disagree about what was cut.
        call = replace(call, result_chars=len(text), truncated=truncated)
        data[name] = text
        calls.append(call)

    # The user's own words are data too — they are the most likely place for an
    # injection attempt, and they are wrapped exactly like a tool result.
    data["user_question"] = question

    # Step 4: build the prompt.
    prompt = build_prompt(SYSTEM_PROMPT, "Answer the question above from the data blocks.", data)

    # Step 5: call the provider. A provider failure is reported, not hidden
    # behind a mock reply — a deployment with a broken model must not look like
    # one that answered.
    try:
        answer: AgentReply = provider.answer(prompt)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed
        logger.warning("agent provider failed", extra={"provider": provider.name, "error": type(exc).__name__})
        turn = AgentTurn(
            decision=Decision.ANSWER,
            reply=AGENT_UNAVAILABLE_MESSAGE,
            provider=provider.name,
            model="unavailable",
            reasons=("provider_error",),
            tool_calls=tuple(calls),
            injection_attempts=prompt.injection_attempts,
            input_assessment=assessment,
            prompt=prompt,
            error=type(exc).__name__,
        )
        if log:
            logger.info("agent turn", extra=turn.to_log())
        return turn

    # Step 6: screen the reply.
    screened = screen_reply(answer.text, result_source=result_source)
    if screened.replaced and not may_describe_scan(result_source) and "describes_a_finding_no_model_produced" in screened.reasons:
        # The draft described findings that do not exist. `NO_RESULT_MESSAGE` says
        # the true thing; the generic refusal would be accurate but less useful.
        screened = ReplyScreen(NO_RESULT_MESSAGE, Decision.REFUSE, screened.reasons)

    turn = AgentTurn(
        decision=screened.decision,
        reply=screened.text,
        provider=answer.provider,
        model=answer.model,
        reasons=screened.reasons,
        tool_calls=tuple(calls),
        injection_attempts=prompt.injection_attempts,
        input_assessment=assessment,
        reply_screen=screened,
        prompt=prompt,
    )
    if log:
        logger.info("agent turn", extra=turn.to_log())
    return turn
