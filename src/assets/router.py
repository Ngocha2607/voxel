from fastapi import APIRouter, Query, HTTPException, status
from .schemas import AssetRead, AssetCreate, AssetUpdate
from . import services
from .exceptions import AssetNotFoundError, DuplicateAssetError
from typing import Annotated

router = APIRouter(prefix="/assets", tags=["assets"])

@router.get("", response_model=list[AssetRead], status_code=status.HTTP_200_OK)
def list_assets(
    skip: Annotated[int, Query(ge=0)] = 0, 
    limit: Annotated[int, Query(ge=1, le=100)] = 20
):
    return services.list_assets(skip=skip, limit=limit)

@router.get("/{asset_id}", response_model=AssetRead, status_code=status.HTTP_200_OK)
def get_asset(asset_id: int):
    return services.get_asset(asset_id)

@router.post("", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
def create_asset(payload: AssetCreate):
    return services.create_asset(payload)

@router.patch("/{asset_id}", response_model=AssetRead, status_code=status.HTTP_200_OK)
def update_asset(asset_id: int, payload: AssetUpdate):
    return services.update_asset(asset_id, payload)
    
@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asser(asset_id: int):
    services.delete_asset(asset_id)