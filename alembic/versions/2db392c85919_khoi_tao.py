"""khoi tao

Revision ID: 2db392c85919
Revises: 
Create Date: 2026-08-31 15:04:20.496235

"""
from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = '2db392c85919'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
