from fastapi import FastAPI

from .config import get_settings
from .health import health_router

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/docs" if settings.debug else None, #an docs tren prod
)

app.include_router(health_router, prefix=settings.api_prefix)