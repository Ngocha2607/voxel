from typing import Annotated

from fastapi import APIRouter, Depends

from src.config import Settings, get_settings

router = APIRouter(prefix="/health", tags=["health"])

@router.get("", status_code=200)
def health_check(settings: Annotated[Settings, Depends(get_settings)] ):
    return {
        "status": "ok",
        "message": "Service is healthy",
        "version": settings.version,
        "app_name": settings.app_name,
    }