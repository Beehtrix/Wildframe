"""
FastAPI application factory and configuration.
Sets up middleware, exception handlers, health checks, and lifespan events.
"""

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from wildframe_observability.wire import wire_observability

from app.api.routes import router
from app.core.database import db_manager
from app.core.logging import set_correlation_id, set_request_id, setup_logging
from app.core.settings import settings
from app.schemas import ErrorResponse, HealthCheckResponse

logger = logging.getLogger(__name__)


async def _drain_outbox_worker() -> None:
    """Publish PENDING transactional-outbox rows to the event bus."""
    import asyncio

    from app.services import ContentService

    while True:
        try:
            async with db_manager.get_session_factory()() as session:
                await ContentService(session).drain_outbox()
        except Exception:  # noqa: BLE001 - worker must survive transient errors
            logger.exception("outbox drain iteration failed")
        await asyncio.sleep(settings.OUTBOX_POLL_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan management."""
    # Startup
    logger.info(f"Starting {settings.SERVICE_NAME} v{settings.SERVICE_VERSION}")
    setup_logging()
    setup_logging()

    # Bounded retention on DLQ topics (#553) — best-effort, never blocks.
    if settings.EVENT_PUBLISHER == "kafka":
        import asyncio

        from wildframe_events.dlq_retention import apply_dlq_retention

        # Retention tuning is best-effort and must never block startup, so an
        # unset broker list skips the task instead of raising here.
        bootstrap_servers = settings.KAFKA_BOOTSTRAP_SERVERS
        if bootstrap_servers:
            asyncio.create_task(apply_dlq_retention(bootstrap_servers, settings.SERVICE_NAME))

    # Database health check
    db_healthy = await db_manager.health_check()
    if not db_healthy:
        logger.warning("Database health check failed at startup")
    else:
        logger.info("Database connection established")

    import asyncio

    drain_task = asyncio.create_task(_drain_outbox_worker())

    yield

    # Shutdown
    drain_task.cancel()
    logger.info(f"Shutting down {settings.SERVICE_NAME}")
    await db_manager.close()


def create_app() -> FastAPI:
    """Create and configure FastAPI application."""

    app = FastAPI(
        title=settings.SERVICE_NAME,
        version=settings.SERVICE_VERSION,
        description="Content management service for streaming platform",
        lifespan=lifespan,
        docs_url=None if settings.ENVIRONMENT == "production" else "/docs",
        redoc_url=None if settings.ENVIRONMENT == "production" else "/redoc",
        openapi_url=None if settings.ENVIRONMENT == "production" else "/openapi.json",
    )

    # Middleware

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Trusted host middleware
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*"])

    # Request tracing middleware
    @app.middleware("http")
    async def request_tracing_middleware(request: Request, call_next):
        """Add correlation ID and request ID to all requests."""
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))

        set_correlation_id(correlation_id)
        set_request_id(request_id)

        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Request-ID"] = request_id

        return response

    # Exception handlers

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        """Handle request validation errors."""
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=ErrorResponse(
                status_code=422, message="Request validation failed", detail=str(exc)
            ).model_dump(),
        )

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception):
        """Handle general exceptions — never leak internals in production."""
        logger.exception(f"Unhandled exception: {exc}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=ErrorResponse(
                status_code=500,
                message="Internal server error",
                detail=str(exc) if settings.ENVIRONMENT != "production" else None,
            ).model_dump(),
        )

    # Routes

    @app.get("/", tags=["root"])
    async def root():
        """Root endpoint."""
        return {
            "service": settings.SERVICE_NAME,
            "version": settings.SERVICE_VERSION,
            "status": "running",
        }

    @app.get("/health", tags=["health"], response_model=HealthCheckResponse)
    async def health_check():
        """Health check endpoint."""
        db_healthy = await db_manager.health_check()
        return HealthCheckResponse(
            status="healthy" if db_healthy else "degraded",
            version=settings.SERVICE_VERSION,
            database="connected" if db_healthy else "disconnected",
        )

    @app.get("/ready", tags=["health"])
    async def readiness_check():
        """Kubernetes readiness probe."""
        db_healthy = await db_manager.health_check()
        if not db_healthy:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"ready": False, "reason": "database_unavailable"},
            )
        return {"ready": True}

    # Include API routes
    app.include_router(router)

    # Wire observability (structured JSON logs, correlation IDs, Prometheus metrics + /metrics).

    # Request body size cap (#517): reject oversized payloads before parsing.
    MAX_BODY_SIZE = 1048576  # bytes

    @app.middleware("http")
    async def limit_body_size(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_BODY_SIZE:
                    return JSONResponse(
                        content={"detail": "Request body too large"},
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    )
            except ValueError:
                pass
        return await call_next(request)

    # register_metrics=False: this service registers its own token-gated
    # /metrics below, and the SDK's public route would shadow it.
    wire_observability(
        app,
        service_name=settings.SERVICE_NAME,
        log_level=settings.LOG_LEVEL,
        register_metrics=False,
    )

    # Gate /metrics behind admin token (#469)
    from fastapi import Depends, Header, HTTPException

    async def require_metrics_token(
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> None:
        if settings.ENVIRONMENT == "production":
            expected = (
                f"Bearer {settings.METRICS_TOKEN}"
                if hasattr(settings, "METRICS_TOKEN") and settings.METRICS_TOKEN
                else None
            )
            if expected is None or authorization != expected:
                raise HTTPException(status_code=401, detail="Unauthorized")

    @app.get("/metrics", dependencies=[Depends(require_metrics_token)])
    async def gated_metrics():
        from prometheus_client import generate_latest
        from fastapi import Response

        return Response(content=generate_latest(), media_type="text/plain")

    return app


# Create app instance
app = create_app()
