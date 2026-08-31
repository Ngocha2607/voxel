from fastapi import APIRouter

router = APIRouter(prefix="/health", tags=["health"])

@router.post("/", status_code=200)
def test():
    return "API done"