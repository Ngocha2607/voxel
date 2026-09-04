from .schemas import AssetRead, AssetCreate, AssetUpdate
from itertools import count
from .exceptions import AssetNotFoundError, DuplicateAssetError
from datetime import datetime

# Kho tam - thay bang postgres
__assets: dict[int, AssetRead] = {}
_id_seg = count(1)

def list_assets(skip: int = 0, limit: int = 20) -> list[AssetRead]:
    """ Return all assets in the database """
    return list(__assets.values())[skip: skip + limit]

def get_asset(asset_id: int) -> AssetRead:
    asset = __assets.get(asset_id)
    if not asset:
        raise AssetNotFoundError(asset_id)
    return asset

def create_asset(payload: AssetCreate) -> AssetRead:
    if any(asset.title == payload.title for asset in __assets.values()):
        raise DuplicateAssetError(payload.title)
    """ Create a new asset in the database """
    asset_id = next(_id_seg)
    asset = AssetRead(
        id=asset_id, 
        created_at=datetime.utcnow(), 
        updated_at=None, 
        **payload.model_dump()
    )
    __assets[asset_id] = asset
    return asset

def update_asset(asset_id: int, payload: AssetUpdate) -> AssetRead:
    """ Update an existing asset in the database """
    current_asset = get_asset(asset_id)
    updated_data = payload.model_dump(exclude_unset=True)
    updated_asset = current_asset.model_copy(update=updated_data)
    __assets[asset_id] = updated_asset
    return updated_asset

def delete_asset(asset_id: int) -> None:
    get_asset(asset_id)  # Ensure the asset exists
    del __assets[asset_id]
