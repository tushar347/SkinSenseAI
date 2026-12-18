from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.core.config import get_settings
from backend.app.schemas import HealthResponse
from backend.app.api.routes import router
from backend.app.api.research import router as research_router
from backend.app.api.admin import router as admin_router
from backend.app.api.model_registry import router as model_router
from backend.app.scanner.routes import router as scanner_router
from backend.app.marketplace.routes import router as marketplace_router
from backend.app.community.routes import router as community_router
from backend.app.notifications.routes import router as notifications_router
from backend.app.seller.routes import router as seller_router
from backend.app.api.password_reset import router as password_reset_router
from backend.app.weather.routes import router as weather_router


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", description="Research-oriented skin awareness API")
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_url], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
app.include_router(research_router)
app.include_router(admin_router)
app.include_router(model_router)
app.include_router(scanner_router)
app.include_router(marketplace_router)
app.include_router(community_router)
app.include_router(notifications_router)
app.include_router(seller_router)
app.include_router(password_reset_router)
app.include_router(weather_router)


def _ai_status() -> str:
    if settings.ai_model_path and Path(settings.ai_model_path).is_file():
        return "model_loaded"
    if settings.app_env == "development" and settings.dev_mock_ai:
        return "development_mock"
    return "unavailable"


@app.get("/health", response_model=HealthResponse)
@app.get("/api/v1/health", response_model=HealthResponse)
def health() -> HealthResponse:
    storage_ok = settings.local_storage_path.parent.exists() or settings.local_storage_path.exists()
    return HealthResponse(
        status="ok" if storage_ok else "degraded",
        database="sqlite_fallback" if settings.database_url.startswith("sqlite") else "configured",
        ai=_ai_status(),
        ollama="enabled" if settings.ollama_enabled else "disabled",
        storage="available" if storage_ok else "unavailable",
    )

