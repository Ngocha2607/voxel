from enum import StrEnum
from pydantic import BaseModel, Field, ConfigDict
from decimal import Decimal
from datetime import datetime

class AssetFormat(StrEnum):
    OBJ = "obj"
    FBX = "fbx"
    GLB = "glb"
    BLEND = "blend"

class AssetBase(BaseModel):
    title: str = Field(min_length=3, max_lenght=120)
    description: str | None = Field(default=None, max_length=2000)
    price: Decimal = Field(ge=0, decimal_places=2)
    format: AssetFormat
    polygon_count: int = Field(gt=0, description="The number of polygons in the asset")

class AssetCreate(AssetBase):
    """ Create a new asset: POST /assets """
    pass

class AssetUpdate(BaseModel):
    """ Update an existing asset: PATCH /assets/{asset_id} """
    title: str| None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    price: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    format: AssetFormat | None = None
    polygon_count: int | None = Field(default=None, gt=0)

class AssetRead(AssetBase):
    """ Return the asset data to the user """
    id: int
    created_at: datetime
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)