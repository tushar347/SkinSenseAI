from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai.inference.service import resolve_model_source
from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging, install as install_logging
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
from backend.app.api.privacy import router as privacy_router
from backend.app.api.sessions import router as sessions_router
from backend.app.api.two_factor import router as two_factor_router
from backend.app.api.verification import router as verification_router
from backend.app.api.agent import router as agent_router
from backend.app.api.skin_type import router as skin_type_router
from backend.app.api.concerns import router as concerns_router
from backend.app.api.lighting import router as lighting_router
from backend.app.api.suitability import router as suitability_router
from backend.app.api.recommendation import router as recommendation_router
from backend.app.api.routine import router as routine_router
from backend.app.weather.routes import router as weather_router


settings = get_settings()
# Fail fast on insecure configuration outside development, before the app can
# serve a single request.
settings.validate_runtime()
configure_logging()

app = FastAPI(title=settings.app_name, version="0.1.0", description="Research-oriented skin awareness API")
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_url], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
install_logging(app)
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
app.include_router(privacy_router)
app.include_router(sessions_router)
app.include_router(two_factor_router)
app.include_router(verification_router)
app.include_router(weather_router)
app.include_router(agent_router)
app.include_router(skin_type_router)
app.include_router(concerns_router)
app.include_router(lighting_router)
app.include_router(suitability_router)
app.include_router(recommendation_router)
app.include_router(routine_router)


def _ai_status() -> str:
    """Report the resolved model source without loading a checkpoint."""
    source = resolve_model_source()["source"]
    if source in ("registry", "env"):
        return "model_loaded"
    if source == "mock":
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


@app.get("/api/v1/health/ready")
def readiness() -> dict:
    """Readiness probe: verifies the database answers, not just that the app imported."""
    from sqlalchemy import text

    from backend.app.db.session import engine

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database = "ok"
    except Exception as exc:  # pragma: no cover - depends on deployment
        database = f"error: {type(exc).__name__}"
    return {"status": "ok" if database == "ok" else "degraded", "database": database}


_ = Path  # kept for the storage check above
