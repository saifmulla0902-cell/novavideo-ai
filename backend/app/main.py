from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.db.session import _get_session_factory
from app.services.generation_service import get_session_factory, recover_interrupted_jobs

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Fail and refund any orphaned in-flight jobs once per server process startup."""
    if not getattr(application.state, "_startup_recovery_done", False):
        application.state._startup_recovery_done = True
        try:
            settings_fn = application.dependency_overrides.get(get_settings, get_settings)
            settings = settings_fn()
            sf_override = application.dependency_overrides.get(get_session_factory)
            if sf_override is not None:
                session_factory = sf_override()
                with session_factory() as db:
                    recovered = recover_interrupted_jobs(db)
                    if recovered:
                        logger.info("Recovered %s interrupted generation job(s) on startup.", recovered)
            elif settings.has_database:
                session_factory = _get_session_factory(settings.DATABASE_URL)
                with session_factory() as db:
                    recovered = recover_interrupted_jobs(db)
                    if recovered:
                        logger.info("Recovered %s interrupted generation job(s) on startup.", recovered)
        except Exception as exc:
            logger.warning("Skipping startup interrupted-job recovery: %s", exc)
    yield


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    @application.get("/", tags=["root"])
    def root() -> dict[str, str]:
        return {
            "service": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "api_prefix": settings.API_V1_PREFIX,
        }

    return application


app = create_app()
