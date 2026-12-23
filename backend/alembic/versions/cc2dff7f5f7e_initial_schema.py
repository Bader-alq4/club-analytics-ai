"""initial schema

Revision ID: cc2dff7f5f7e
Revises: 
Create Date: 2026-11-09 11:10:16.998989

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'cc2dff7f5f7e'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "seasons",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String, nullable=False, unique=True),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("type", sa.String, nullable=False),
    )

    op.create_table(
        "divisions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String, nullable=False, unique=True),
    )

    op.create_table(
        "division_mappings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source_label", sa.String, nullable=False, unique=True),
        sa.Column("division_id", sa.Integer, sa.ForeignKey("divisions.id"), nullable=False),
    )

    op.create_table(
        "participants",
        sa.Column("id", sa.Integer, primary_key=True),
    )

    op.create_table(
        "participant_identities",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("participant_id", sa.Integer, sa.ForeignKey("participants.id"), nullable=False, unique=True),
        sa.Column("full_name_raw", sa.String, nullable=False),
        sa.Column("full_name_clean", sa.String, nullable=False),
        sa.Column("review_state", sa.String, nullable=False, server_default="auto"),
    )

    op.create_table(
        "registrations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("season_id", sa.Integer, sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("division_id", sa.Integer, sa.ForeignKey("divisions.id"), nullable=True),
        sa.Column("participant_id", sa.Integer, sa.ForeignKey("participants.id"), nullable=False),
        sa.Column("source_registration_id", sa.String, nullable=False),
        sa.Column("registration_date", sa.Date, nullable=True),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("order_number", sa.String, nullable=True),
        sa.Column("order_balance", sa.String, nullable=True),
        sa.Column("payment_status", sa.String, nullable=True),
        sa.Column("roster_status", sa.String, nullable=True),
        sa.UniqueConstraint("season_id", "source_registration_id", name="uq_registration_season_source_id"),
    )

    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("season_id", sa.Integer, sa.ForeignKey("seasons.id"), nullable=False),
        sa.Column("export_date", sa.Date, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=True),
        sa.Column("status", sa.String, nullable=False, server_default="running"),
        sa.Column("rows_received", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rows_added", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rows_updated", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rows_skipped", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rows_rejected", sa.Integer, nullable=False, server_default="0"),
    )

    op.create_table(
        "import_errors",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("import_job_id", sa.Integer, sa.ForeignKey("import_jobs.id"), nullable=False),
        sa.Column("level", sa.String, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("import_errors")
    op.drop_table("import_jobs")
    op.drop_table("registrations")
    op.drop_table("participant_identities")
    op.drop_table("participants")
    op.drop_table("division_mappings")
    op.drop_table("divisions")
    op.drop_table("seasons")
