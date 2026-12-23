"""drop export date from import jobs

Revision ID: 7b0017cce759
Revises: b2a582e60406
Create Date: 2026-11-18 18:57:22.144805

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '7b0017cce759'
down_revision: str | Sequence[str] | None = 'b2a582e60406'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column("import_jobs", "export_date")


def downgrade() -> None:
    """Downgrade schema. Previously stored export dates aren't recoverable."""
    op.add_column("import_jobs", sa.Column("export_date", sa.Date, nullable=True))
