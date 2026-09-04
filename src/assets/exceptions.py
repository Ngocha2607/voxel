from src.exceptions import NotFoundError, ConflictError

class AssetNotFoundError(NotFoundError):
    """Raised when an asset is not found in the database."""

    code = 'asset_not_found'
    def __init__(self, asset_id: int) -> None:
        super().__init__(f"Asset with ID {asset_id} not found.")

class DuplicateAssetError(ConflictError):
    """Raised when attempting to create an asset that already exists."""
    code = 'duplicate_asset_title'
    def __init__(self, title: str) -> None:
        super().__init__(f"Asset with title '{title}' already exists.", title=title)