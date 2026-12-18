from typing import Any

from ai.llm.base import BaseExplanationProvider


def deterministic_explanation(structured_result: dict[str, Any]) -> str:
    status = structured_result.get("status", "UNCERTAIN")
    confidence = structured_result.get("confidence_category", "LOW")
    if status == "SUCCESS":
        return f"The automated screening produced a {confidence.lower()} confidence result based on visible image characteristics. This is not a medical diagnosis."
    if status == "QUALITY_REJECTED":
        return "The image did not meet the quality checks. Please try a clearer, well-lit image."
    return "The system could not provide a reliable screening result. Consider retaking the image or seeking professional evaluation for severe or persistent symptoms."


def explain(structured_result: dict[str, Any], provider: BaseExplanationProvider | None = None) -> str:
    if provider is None:
        return deterministic_explanation(structured_result)
    try:
        return provider.explain(structured_result)
    except Exception:
        return deterministic_explanation(structured_result)