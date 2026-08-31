from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from .config import get_settings
from .health import router

@asynccontextmanager
async def lifespan(app: FastAPI): 
    app.state.http = httpx.AsyncClient(timeout=30)
    yield
    #moi thu sau yield chay khi tat - dam bao dong sach
    await app.state.http.aclose()

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/docs" if settings.debug else None, #an docs tren prod
)

app.include_router(router, prefix=settings.api_prefix)