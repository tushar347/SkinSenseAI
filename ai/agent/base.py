"""Agent provider boundary.

The agent is an LLM, and an LLM is a third-party call. Every provider in this
repository sits behind an interface with a **mock default**, so the agent works
without a network and nothing here can reach a real service unless the operator
turns it on.

The mock is not a stub that returns a fixed string. It answers from the data it
was given, so the whole pipeline — tool calls, prompt assembly, reply screening —
is exercised in development and in tests. What it will not do is invent advice,
which is the property that matters: a mock that produced plausible-sounding
skincare guidance would be a mock that trains everyone to trust it.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

from ai.agent.prompt import PromptParts

logger = logging.getLogger("skinsense.agent")

__all__ = [
    "AgentReply",
    "BaseAgentProvider",
    "MockAgentProvider",
    "OllamaAgentProvider",
    "AGENT_UNAVAILABLE_MESSAGE",
]


AGENT_UNAVAILABLE_MESSAGE = (
    "The assistant is not configured on this server, so it cannot answer. "
    "Your scans, routine and products are all still available in the app."
)


@dataclass(frozen=True)
class AgentReply:
    """One reply from a provider, before the guardrails screen it."""

    text: str
    provider: str
    model: str


class BaseAgentProvider(ABC):
    """The interface every agent backend implements."""

    name: str = "unknown"

    @abstractmethod
    def answer(self, prompt: PromptParts) -> AgentReply:
        raise NotImplementedError


class MockAgentProvider(BaseAgentProvider):
    """A deterministic provider that answers from the data blocks it was given.

    It reports which data was available and says plainly that no language model
    was called. It does not produce skincare advice: the moment a mock starts
    generating plausible guidance, its output becomes indistinguishable from a
    reviewed answer to everyone reading it, and this repository has no reviewed
    answers to imitate.
    """

    name = "mock"

    def answer(self, prompt: PromptParts) -> AgentReply:
        labels = [block.label for block in prompt.data_blocks]
        if not labels:
            body = (
                "Development mock reply: no data was supplied for this question, "
                "and no language model was called."
            )
        else:
            body = (
                "Development mock reply: the data available for this question was "
                f"{', '.join(labels)}. No language model was called, so this reply "
                "contains no advice — it exists to exercise the pipeline."
            )
        return AgentReply(text=body, provider=self.name, model="mock")


class OllamaAgentProvider(BaseAgentProvider):
    """A local Ollama model, reached over HTTP.

    Only constructed when `OLLAMA_ENABLED` is true. It sends the rendered prompt
    — system rules, the untrusted-data rule, the delimited blocks and the
    question — and returns the raw completion. Screening happens after, in
    `ai/agent/guardrails.py`; this class trusts nothing about what comes back.

    A provider failure is raised, not swallowed: the caller decides whether to
    fall back, and a silent fallback to a mock would hide a broken deployment
    behind a reply that looks like a model answered.
    """

    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout_seconds: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def answer(self, prompt: PromptParts) -> AgentReply:
        import httpx

        response = httpx.post(
            f"{self.base_url}/api/generate",
            json={
                "model": self.model,
                "prompt": prompt.render(),
                "stream": False,
                # Low temperature: this is an explanation layer over data the user
                # already owns, not a creative task.
                "options": {"temperature": 0.2},
            },
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        text = str(response.json().get("response", "")).strip()
        if not text:
            raise RuntimeError("The agent provider returned an empty reply.")
        return AgentReply(text=text, provider=self.name, model=self.model)
