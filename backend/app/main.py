"""FastAPI entry point for the backend service.

Configures application lifecycle, CORS, API v1 router, and health checks.
During startup, the backend creates DB tables for dev and prewarms RAG
resources in the background so the first request does not bear full
model/vector DB initialization latency.
"""

import warnings
warnings.filterwarnings("ignore")

from contextlib import asynccontextmanager
import logging
import os
from threading import Event

import anyio
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import start_http_server
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.config import settings
from backend.app.api.v1.router import router as api_v1_router
from backend.app.db.redis import get_redis
from backend.app.db.session import engine
from backend.app.models.user import Base
from src.rag_core import resource_manager
from src.shared.observability import initialize_langfuse, shutdown_langfuse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def _start_metrics_exporter():
    """Start the internal metrics exporter when enabled via environment variable."""
    if os.getenv("PUQ_METRICS_ENABLED", "").strip().lower() != "true":
        return None, None

    port = int(os.getenv("PUQ_METRICS_PORT", "9102"))
    bind_host = os.getenv("PUQ_METRICS_BIND_HOST", "127.0.0.1")
    logger.info("📊 Metrics exporter listening on %s:%s", bind_host, port)
    server, thread = start_http_server(port=port, addr=bind_host)
    return server, thread


def _stop_metrics_exporter(server, thread):
    """Stop the exporter and wait for its serving thread to exit."""
    try:
        if server is not None:
            server.shutdown()
    finally:
        try:
            if server is not None:
                server.server_close()
        finally:
            if thread is not None:
                thread.join()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage backend lifecycle: startup prewarm and shutdown logging.

    Heavy work runs in the background/threadpool so it does not block the main
    FastAPI event loop. If RAG prewarm fails, the backend keeps running and logs
    the error for operators to investigate later.
    """
    settings.validate_jwt_signing_key()

    metrics_server = metrics_thread = None
    close_jev_http_client = None
    stop_prewarm = Event()

    try:
        metrics_server, metrics_thread = _start_metrics_exporter()
        initialize_langfuse()

        # Create tables in dev; production should manage schema with Alembic migrations.
        logger.info(" ============== Backend starting up...")
        Base.metadata.create_all(bind=engine)
        logger.info("✅ Database tables ready.")

        async def _prewarm():
            try:
                logger.info("🧠 Prewarming RAG resources in background...")
                # Run sync work in a threadpool so it does not block the event loop
                await anyio.to_thread.run_sync(
                    resource_manager.prewarm_all_resources, stop_prewarm.is_set, cancellable=True
                )
                logger.info("✅ RAG resources ready.")
            except Exception:
                logger.exception("❌ Failed to prewarm RAG resources")

        from src.generation.jev_router import (
            close_jev_http_client as close_jev_client,
            open_jev_http_client,
        )

        close_jev_http_client = close_jev_client
        open_jev_http_client()
        async with anyio.create_task_group() as prewarm_tasks:
            resource_manager.start_request_loads(stop_prewarm)
            try:
                prewarm_tasks.start_soon(_prewarm)
                yield
            finally:
                resource_manager.stop_request_loads()
            prewarm_tasks.cancel_scope.cancel()
    finally:
        try:
            _stop_metrics_exporter(metrics_server, metrics_thread)
        finally:
            try:
                shutdown_langfuse()
            finally:
                try:
                    if close_jev_http_client is not None:
                        await close_jev_http_client()
                finally:
                    logger.info("🔴 Backend shutting down.")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

# CORS — allow all origins in dev (cannot combine "*" with credentials)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=False,  # Must be False when using "*" (dev mode)
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router)


@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {"status": "ok", "version": settings.APP_VERSION}


@app.get("/health/ready", responses={503: {"description": "API not ready"}})
def readiness_check() -> JSONResponse:
    """Check PostgreSQL, Redis, and RAG prewarm status."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        database_ready = False
    else:
        database_ready = True

    try:
        redis_ready = bool(get_redis().ping())
    except (RedisError, ValueError):
        redis_ready = False

    (prewarm_metric,) = resource_manager.RAG_PREWARM_READY.collect()
    checks = {
        "database": database_ready,
        "redis": redis_ready,
        "rag_prewarm": prewarm_metric.samples[0].value == 1,
    }
    ready = all(checks.values())
    return JSONResponse(
        content={"status": "ready" if ready else "not_ready", "checks": checks},
        status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        headers={"Cache-Control": "no-store"},
    )
