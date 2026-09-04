from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.requests import Request
from fastapi.exceptions import RequestValidationError
from .exceptions import VoxelError
from .config import get_settings
from .health import health_router
from .assets import assets_router


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/docs" if settings.debug else None, #an docs tren prod
)

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "Data validation error",
                "fields": [{
                    "field": ".".join(str(p) for p in err["loc"][1:]),  # Skip the first element which is 'body' or 'query'
                    "message": err["msg"],
                    "type": err["type"]
                } for err in exc.errors()]
            }
        },
    )
@app.exception_handler(VoxelError)
async def voxel_error_handler(request: Request, exc: VoxelError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "context": exc.context,
            }
        },
    )
app.include_router(assets_router, prefix=settings.api_prefix)