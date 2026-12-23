"""add assistant requests table

Revision ID: 0aee4ed108f0
Revises: 7b0017cce759
Create Date: 2026-12-20 16:20:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0aee4ed108f0'
down_revision: str | Sequence[str] | None = '7b0017cce759'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "assistant_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("model", sa.String, nullable=False),
        sa.Column("outcome", sa.String, nullable=False),
        sa.Column("rounds", sa.Integer, nullable=False),
        sa.Column("tools_called", sa.JSON, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("cached_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("reasoning_tokens", sa.Integer, nullable=False),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("latency_ms", sa.Integer, nullable=False),
    )
    op.create_index("ix_assistant_requests_user_id", "assistant_requests", ["user_id"])
    op.create_index("ix_assistant_requests_created_at", "assistant_requests", ["created_at"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_assistant_requests_created_at", table_name="assistant_requests")
    op.drop_index("ix_assistant_requests_user_id", table_name="assistant_requests")
    op.drop_table("assistant_requests")
