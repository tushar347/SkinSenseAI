from typing import Any

import httpx

from ai.llm.base import BaseExplanationProvider


class OllamaExplanationProvider(BaseExplanationProvider):
    def __init__(self, base_url: str, model: str, timeout_seconds: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def explain(self, structured_result: dict[str, Any]) -> str:
        prompt = "Rewrite this structured screening result in calm, non-diagnostic language. Do not diagnose, prescribe, override the status, or invent evidence.\n" + str(structured_result)
        response = httpx.post(f"{self.base_url}/api/generate", json={"model": self.model, "prompt": prompt, "stream": False}, timeout=self.timeout_seconds)
        response.raise_for_status()
        return str(response.json().get("response", ""))