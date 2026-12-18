from ai.llm.explanation_service import explain
from backend.app.weather.provider import ManualWeatherProvider


def test_explanation_falls_back_without_ollama() -> None:
    text = explain({"status": "UNCERTAIN", "confidence_category": "LOW"})
    assert "reliable screening result" in text
    assert "diagnosis" not in text.lower() or "not a medical diagnosis" in text.lower()


def test_manual_weather_does_not_invent_current_observation() -> None:
    assert ManualWeatherProvider().current("Dhaka") is None