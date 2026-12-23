"""add birthdate to participant identities

Revision ID: 3bdf23962fa1
Revises: 0449ec4ad720
Create Date: 2026-11-12 20:05:22.972054

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '3bdf23962fa1'
down_revision: str | Sequence[str] | None = '0449ec4ad720'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("participant_identities", sa.Column("birthdate", sa.Date, nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("participant_identities", "birthdate")
