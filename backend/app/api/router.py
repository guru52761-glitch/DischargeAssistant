"""Register all API routers under /api/v1."""

from fastapi import APIRouter

from app.api.routers import (
    admin,
    auth,
    chat,
    dashboard,
    documents,
    hospital_data,
    hospitals,
    meta,
    notifications,
    review,
    voice,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(documents.router)
api_router.include_router(dashboard.router)
api_router.include_router(chat.router)
api_router.include_router(review.router)
api_router.include_router(hospitals.router)
api_router.include_router(hospital_data.router)
api_router.include_router(admin.router)
api_router.include_router(notifications.router)
api_router.include_router(voice.router)
api_router.include_router(meta.router)
