"""FastAPI app factory: middleware, error format, routers, dev seeding."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.session import init_db

logger = get_logger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging("DEBUG" if settings.is_dev_like else "INFO")
    init_db()
    if settings.app_env == "development" and settings.seed_demo_data:
        try:
            from app.seed import seed_demo_data

            seed_demo_data()
        except Exception as exc:  # seeding must never block boot
            logger.warning("seed.failed %s", type(exc).__name__)
    logger.info("app.started env=%s", settings.app_env)
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "Turns a hospital discharge document into a traceable, plain-language "
            "recovery plan. This assistant explains your discharge document. It does "
            "not replace your doctor."
        ),
        lifespan=lifespan,
    )

    origins = [o.strip() for o in settings.frontend_origin.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=r"https://([a-z0-9-]+\.)?e2b\.app",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        """Uniform error format: {"error": {"code", "message"}} (API_INTEGRATION.md Part C)."""
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            body = {"error": detail}
        else:
            body = {"error": {"code": "http_error", "message": str(detail)}}
        return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": f"Invalid value for '{field}'.",
                    "field": field,
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled(_request: Request, exc: Exception):  # pragma: no cover - safety net
        logger.error("app.unhandled_error %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Something went wrong. Please try again."}},
        )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    app.include_router(api_router)

    @app.get("/api/v1/healthz", tags=["health"])
    def healthz():
        return {"status": "ok", "version": "0.1.0", "env": settings.app_env}

    return app


app = create_app()
