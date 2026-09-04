from fastapi import status

class VoxelError(Exception):
    """Base class for all exceptions in the Voxel application."""
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = 'internal_error'

    def __init__(self, message: str, **context) -> None:
        self.message = message
        self.context = context
        super().__init__(message)

class NotFoundError(VoxelError):
    """Exception raised when a requested resource is not found."""
    status_code: int = status.HTTP_404_NOT_FOUND
    code: str = 'not_found'

class ConflictError(VoxelError):
    status_code: int = status.HTTP_409_CONFLICT
    code: str = 'conflict'

class PermissionDeniedError(VoxelError):
    status_code: int = status.HTTP_403_FORBIDDEN
    code: str = 'permission_denied'