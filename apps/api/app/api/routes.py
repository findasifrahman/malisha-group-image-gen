from fastapi import APIRouter

from app.api.routers.admin import router as admin_router
from app.api.routers.artifacts import router as artifacts_router
from app.api.routers.chat import router as chat_router
from app.api.routers.generation import router as generation_router
from app.api.routers.memory import router as memory_router
from app.api.routers.research import router as research_router

router = APIRouter()
router.include_router(chat_router)
router.include_router(memory_router)
router.include_router(artifacts_router)
router.include_router(generation_router)
router.include_router(research_router)
router.include_router(admin_router, prefix="/admin", tags=["admin"])
