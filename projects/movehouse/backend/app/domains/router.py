"""기본 API 도메인 라우터를 기존 /api 경로에 연결한다."""

from fastapi import APIRouter, Depends

from app.core.http import no_store

from .auth.router import router as auth_router
from .users.router import router as users_router
from .housing.router import router as housing_router
from .content.router import router as content_router

router = APIRouter(
    prefix="/api",
    dependencies=[Depends(no_store)],
)
router.include_router(auth_router)
router.include_router(users_router)
router.include_router(housing_router)
router.include_router(content_router)
from .content.activity import router as activity_router

router.include_router(activity_router)
from .content.registration_router import router as registration_router

router.include_router(registration_router)
from .content.recommendations import router as recommendations_router

router.include_router(recommendations_router)
