from fastapi import APIRouter

from backend.app.api.deps import CurrentUser
from backend.app.weather.provider import ManualWeatherProvider


router = APIRouter(prefix="/api/v1/weather", tags=["weather"])


@router.get("")
def weather(region: str, user: CurrentUser):
    snapshot = ManualWeatherProvider().current(region)
    return snapshot.__dict__ if snapshot else {"available": False, "message": "Weather is unavailable; no current observation is shown."}