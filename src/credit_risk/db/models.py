"""Database tables, described as Python classes (SQLAlchemy ORM)."""

from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Index, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMENSIONS = 1024  # of snowflake-arctic-embed2, the embedding model of the notes


class Base(DeclarativeBase):
    """Parent class of every table. Alembic reads the list of tables from it."""


class Company(Base):
    __tablename__ = "company"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    sector: Mapped[str | None]
    statement_type: Mapped[str] = mapped_column(String(50), default="non_financial")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Document(Base):
    __tablename__ = "document"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("company.id"), index=True)
    file_path: Mapped[str]
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)
    fiscal_year: Mapped[int | None]
    period_end: Mapped[date | None]
    unit: Mapped[str | None] = mapped_column(String(20))
    warnings: Mapped[list[str]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    uploaded_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Page(Base):
    __tablename__ = "page"
    __table_args__ = (UniqueConstraint("document_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int]
    is_scanned: Mapped[bool]
    text: Mapped[str | None]
    statement_type: Mapped[str | None] = mapped_column(String(50))
    raw_tables: Mapped[list | None] = mapped_column(JSONB)
    # On statement pages: the columns of numbers, as [{"type": "real", "period_end": "..."}].
    columns: Mapped[list | None] = mapped_column(JSONB)
    # On statement pages: rows that gave no value, with the reason, for the analyst and the
    # LLM step: [{"label": "...", "amounts": [...], "reason": "unknown label"}].
    unmatched_rows: Mapped[list | None] = mapped_column(JSONB)


class ExtractedValue(Base):
    __tablename__ = "extracted_value"
    __table_args__ = (UniqueConstraint("document_id", "field", "period_end", "column_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    field: Mapped[str] = mapped_column(String(100))
    period_end: Mapped[date]
    column_type: Mapped[str] = mapped_column(String(20), default="real")
    value: Mapped[Decimal] = mapped_column(Numeric(20, 3))
    raw_text: Mapped[str]
    page_number: Mapped[int]
    position: Mapped[dict | None] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(String(10))
    # pending until the checks step: then passed, failed or unchecked (no check could
    # be calculated on it); the reasons are in check_result.
    check_status: Mapped[str] = mapped_column(String(20), default="pending")
    # The analyst accepted this line as the figure, or chose it: ratios say which of their
    # figures are not accepted yet.
    accepted: Mapped[bool] = mapped_column(default=False, server_default="false")


class CheckResult(Base):
    """One automatic check on one column of a document's values: shown to the analyst
    next to the values it tested, and counted by monitoring."""

    __tablename__ = "check_result"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    check: Mapped[str] = mapped_column(String(100))
    period_end: Mapped[date | None]
    column_type: Mapped[str | None] = mapped_column(String(20))
    fields: Mapped[list[str]] = mapped_column(JSONB)
    passed: Mapped[bool]
    # What the analyst sees: both sides of an accounting check, the printed number, or the
    # total in dinars and its plausible range.
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)


class Correction(Base):
    __tablename__ = "correction"

    id: Mapped[int] = mapped_column(primary_key=True)
    extracted_value_id: Mapped[int] = mapped_column(
        ForeignKey("extracted_value.id", ondelete="CASCADE"), index=True
    )
    old_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 3))
    new_value: Mapped[Decimal] = mapped_column(Numeric(20, 3))
    reason: Mapped[str]
    corrected_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Report(Base):
    """A PDF report the analyst created: kept with its file, because it is human work that
    may have been sent to the credit committee."""

    __tablename__ = "report"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    language: Mapped[str] = mapped_column(String(2))
    summary: Mapped[str | None]
    # Who wrote the summary: "llm" (kept as the LLM wrote it) or "analyst".
    summary_by: Mapped[str] = mapped_column(String(10))
    model: Mapped[str | None] = mapped_column(String(100))
    file_path: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class NoteChunk(Base):
    """A passage of the notes, on one page, under the heading of its note: what the agent
    searches, by meaning (embedding) and by words (French full-text search)."""

    __tablename__ = "note_chunk"
    __table_args__ = (
        Index("ix_note_chunk_search", "search", postgresql_using="gin"),
        Index(
            "ix_note_chunk_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    page_number: Mapped[int]
    heading: Mapped[str | None]
    text: Mapped[str]
    # None when the embedding model could not be reached: the passage is still found by
    # its words.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    search: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('french', coalesce(heading, '') || ' ' || text)", persisted=True),
    )


class Job(Base):
    __tablename__ = "job"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("document.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class StepRun(Base):
    __tablename__ = "step_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), index=True)
    step: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    duration_seconds: Mapped[float | None]
    error: Mapped[str | None]
