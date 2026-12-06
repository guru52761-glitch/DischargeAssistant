from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import (
    admin,
    auth,
    chat,
    dashboard,
    doctors,
    documents,
    hospitals,
    meta,
    notifications,
    review,
    voice,
)
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger, request_id_ctx
from app.db.base import Base
from app.db.session import engine

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    # Ensure tables exist in local dev/SQLite mode; production uses Alembic migrations
    Base.metadata.create_all(bind=engine)
    settings = get_settings()
    if settings.is_development and settings.seed_demo_data:
        try:
            from app.seed import seed

            seed()
        except Exception as exc:  # seeding must never stop the API from starting
            logger.error("Demo seed failed", extra={"extra_data": {"err": type(exc).__name__}})
    yield


def _humanize_validation_errors(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = [str(p) for p in err.get("loc", []) if p not in ("body", "query", "path", "form")]
        field = loc[-1].replace("_", " ") if loc else "request"
        msg = str(err.get("msg", "is invalid"))
        msg = msg.removeprefix("Value error, ")
        parts.append(f"{field.capitalize()}: {msg}")
    return "; ".join(parts) or "Invalid request"


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Discharge Assistant AI",
        version="0.2.0",
        lifespan=lifespan,
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "detail": _humanize_validation_errors(exc),
                "error": {"code": "validation_error", "message": _humanize_validation_errors(exc)},
            },
        )

    # Catch-all for unexpected errors. Registered as a middleware *inside* CORS so even
    # 500 responses carry CORS headers (otherwise browsers report "Failed to fetch").
    @app.middleware("http")
    async def catch_unexpected_errors(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception as exc:
            logger.error(
                "Unhandled error",
                extra={"extra_data": {"path": request.url.path, "err": type(exc).__name__}},
            )
            return JSONResponse(
                status_code=500,
                content={
                    "detail": "An unexpected server error occurred. Please try again.",
                    "error": {"code": "internal_error", "message": "An unexpected error occurred"},
                    "request_id": request_id_ctx.get(),
                },
            )

    @app.middleware("http")
    async def attach_request_id(request: Request, call_next):
        token = request_id_ctx.set(str(uuid.uuid4()))
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id_ctx.get()
            return response
        finally:
            request_id_ctx.reset(token)

    # Added last => outermost, so CORS headers are applied to every response.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-MFA-Required"],
    )

    @app.get("/api/v1/healthz", tags=["health"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    prefix = "/api/v1"
    app.include_router(auth.router, prefix=prefix)
    app.include_router(meta.router, prefix=prefix)
    app.include_router(hospitals.router, prefix=prefix)
    app.include_router(doctors.router, prefix=prefix)
    app.include_router(admin.router, prefix=prefix)
    app.include_router(documents.router, prefix=prefix)
    app.include_router(review.router, prefix=prefix)
    app.include_router(dashboard.router, prefix=prefix)
    app.include_router(chat.router, prefix=prefix)
    app.include_router(notifications.router, prefix=prefix)
    app.include_router(voice.router, prefix=prefix)

    return app


app = create_app()
