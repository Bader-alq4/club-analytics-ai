"""add participant matches table

Revision ID: b2a582e60406
Revises: 3bdf23962fa1
Create Date: 2026-11-13 18:43:33.071015

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b2a582e60406'
down_revision: str | Sequence[str] | None = '3bdf23962fa1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "participant_matches",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("earlier_participant_id", sa.Integer, sa.ForeignKey("participants.id"), nullable=False),
        sa.Column("later_participant_id", sa.Integer, sa.ForeignKey("participants.id"), nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint(
            "earlier_participant_id", "later_participant_id", name="uq_participant_match_pair"
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("participant_matches")
