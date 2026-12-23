from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class User(Base):
    """The invite-only allowlist. Google only proves who someone is; this table
    decides whether they get in and what role they have."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    google_sub: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str] = mapped_column(String, nullable=False)  # "owner" | "director"
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Season(Base):
    __tablename__ = "seasons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String, nullable=False)  # "Spring" or "Fall"


class Division(Base):
    __tablename__ = "divisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)  # e.g. "U15 Boys"


class DivisionMapping(Base):
    __tablename__ = "division_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_label: Mapped[str] = mapped_column(String, unique=True, nullable=False)  # raw "Participant Group"
    division_id: Mapped[int] = mapped_column(ForeignKey("divisions.id"), nullable=False)

    division: Mapped["Division"] = relationship()


class Participant(Base):
    """Anonymous participant. No personal data lives here. See ParticipantIdentity."""

    __tablename__ = "participants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)


class ParticipantIdentity(Base):
    """Restricted table: the only place a participant's name is stored."""

    __tablename__ = "participant_identities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), unique=True, nullable=False)
    full_name_raw: Mapped[str] = mapped_column(String, nullable=False)
    full_name_clean: Mapped[str] = mapped_column(String, nullable=False)
    birthdate: Mapped[date | None] = mapped_column(Date, nullable=True)
    review_state: Mapped[str] = mapped_column(String, nullable=False, default="auto")


class Registration(Base):
    __tablename__ = "registrations"
    __table_args__ = (
        UniqueConstraint("season_id", "source_registration_id", name="uq_registration_season_source_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), nullable=False)
    division_id: Mapped[int | None] = mapped_column(ForeignKey("divisions.id"), nullable=True)
    participant_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    source_registration_id: Mapped[str] = mapped_column(String, nullable=False)
    registration_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)

    # Imported for the record only. Never used to compute enrollment, revenue, or anything displayed.
    order_number: Mapped[str | None] = mapped_column(String, nullable=True)
    order_balance: Mapped[str | None] = mapped_column(String, nullable=True)
    payment_status: Mapped[str | None] = mapped_column(String, nullable=True)
    roster_status: Mapped[str | None] = mapped_column(String, nullable=True)


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="running")
    rows_received: Mapped[int] = mapped_column(Integer, default=0)
    rows_added: Mapped[int] = mapped_column(Integer, default=0)
    rows_updated: Mapped[int] = mapped_column(Integer, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, default=0)


class ImportIssue(Base):
    """One warning or error from an import run. Maps to the `import_errors` table in the spec."""

    __tablename__ = "import_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    import_job_id: Mapped[int] = mapped_column(ForeignKey("import_jobs.id"), nullable=False)
    level: Mapped[str] = mapped_column(String, nullable=False)  # "warning" | "error"
    reason: Mapped[str] = mapped_column(Text, nullable=False)


class ParticipantMatch(Base):
    """One cross-season match decision between two Participant rows believed to be the
    same person. Once a pair has a row, that row is never recreated or overwritten by
    re-running the matcher. A prior decision (even an undecided "pending") always wins.
    """

    __tablename__ = "participant_matches"
    __table_args__ = (
        UniqueConstraint(
            "earlier_participant_id", "later_participant_id", name="uq_participant_match_pair"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    earlier_participant_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    later_participant_id: Mapped[int] = mapped_column(ForeignKey("participants.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)  # "auto" | "pending" | "confirmed" | "rejected"
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC), nullable=False
    )


class AssistantRequest(Base):
    """One question asked of the assistant: who, which model, how many tokens, what it cost,
    and how it ended. Deliberately no question or answer text (the owner chose not to save
    chat history)."""

    __tablename__ = "assistant_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(String, nullable=False)
    # "answered" | "could_not_answer" | "failed_verification" | "too_many_steps" | "refused"
    # | "model_error" | "blocked_name"
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    rounds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tools_called: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # None when prices aren't configured: unknown, never a guess.
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
