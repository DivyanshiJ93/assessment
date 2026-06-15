"""Main FastAPI application."""

import logging
import os
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse
from fastapi.responses import JSONResponse
from fastapi.openapi.utils import get_openapi

try:
    from .config import get_settings
    from .db import MongoDBService
    from .models import HealthResponse, ErrorResponse
    from . import routes
except ImportError:
    # Supports direct script execution: python api/main.py
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from api.config import get_settings
    from api.db import MongoDBService
    from api.models import HealthResponse, ErrorResponse
    from api import routes

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Add request ID and logging context to each request."""

    async def dispatch(self, request: Request, call_next) -> StarletteResponse:
        # Generate request ID
        request_id = str(uuid.uuid4())[:12]
        request.state.request_id = request_id

        # Log request
        logger.info(f"[{request_id}] {request.method} {request.url.path}")

        try:
            response = await call_next(request)
            return response
        except Exception as e:
            logger.error(f"[{request_id}] Error: {str(e)}", exc_info=True)
            raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle startup and shutdown events."""
    # Startup
    logger.info("🚀 Starting Jagruk Bharat Schemes API...")
    try:
        await MongoDBService.connect()
        logger.info("✅ MongoDB connected successfully")
    except Exception as e:
        logger.exception(f"❌ MongoDB connection failed at startup: {e}")
        raise

    yield

    # Shutdown
    logger.info("🛑 Shutting down...")
    await MongoDBService.disconnect()
    logger.info("✅ Shutdown complete")


def create_app() -> FastAPI:
    """Create and configure FastAPI application."""
    app = FastAPI(
        title=settings.API_TITLE,
        description=settings.API_DESCRIPTION,
        version=settings.API_VERSION,
        docs_url=f"{settings.API_PREFIX}/docs",
        openapi_url=f"{settings.API_PREFIX}/openapi.json",
        lifespan=lifespan,
    )

    # Add middleware
    app.add_middleware(RequestContextMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS
        + ["*"],  # Allow all in dev, restrict in prod
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        max_age=3600,
    )

    # Exception handlers
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.detail,
                "request_id": request_id,
            },
        )

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", None)
        logger.error(f"Unhandled exception: {str(exc)}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "error": "Internal server error",
                "detail": str(exc) if settings.DEBUG else "An error occurred",
                "request_id": request_id,
            },
        )

    # Health check endpoint
    @app.get("/health", response_model=HealthResponse, tags=["Health"])
    async def health_check():
        """Check API health status."""
        is_connected = await MongoDBService.is_connected()
        return HealthResponse(
            status="healthy" if is_connected else "degraded",
            version=settings.API_VERSION,
            database=settings.MONGODB_DB,
            mongodb_connected=is_connected,
        )

    @app.get("/ready", response_model=HealthResponse, tags=["Health"])
    async def readiness_check(response: Response):
        """Readiness probe: returns 503 when MongoDB is unavailable."""
        is_connected = await MongoDBService.is_connected()
        if not is_connected:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="ready" if is_connected else "not_ready",
            version=settings.API_VERSION,
            database=settings.MONGODB_DB,
            mongodb_connected=is_connected,
        )

    # Include routers
    app.include_router(
        routes.router,
        prefix=settings.API_PREFIX,
        tags=["Schemes"],
    )

    # Root endpoint
    @app.get("/")
    async def root():
        """API root endpoint."""
        return {
            "name": settings.API_TITLE,
            "version": settings.API_VERSION,
            "docs": f"{settings.API_PREFIX}/docs",
            "health": "/health",
        }

    # Custom OpenAPI schema
    def custom_openapi():
        """Customize OpenAPI schema."""
        if app.openapi_schema:
            return app.openapi_schema

        openapi_schema = get_openapi(
            title=settings.API_TITLE,
            version=settings.API_VERSION,
            description=settings.API_DESCRIPTION,
            routes=app.routes,
        )

        app.openapi_schema = openapi_schema
        return app.openapi_schema

    app.openapi = custom_openapi

    return app


# Create application instance
app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=settings.HOST,
        port=settings.PORT,
        reload=False,
    )
