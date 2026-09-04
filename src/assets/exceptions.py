class AssetError(Exception):
    """Base class for all asset-related exceptions."""
    pass

class AssetNotFoundError(AssetError):
    """Raised when an asset is not found in the database."""
    def __init__(self, asset_id: int) -> None:
        self.asset_id = asset_id
        super().__init__(f"Asset with ID {asset_id} not found.")

class DuplicateAssetError(AssetError):
    """Raised when attempting to create an asset that already exists."""
    def __init__(self, title: str) -> None:
        self.title = title
        super().__init__(f"Asset with title '{title}' already exists.")