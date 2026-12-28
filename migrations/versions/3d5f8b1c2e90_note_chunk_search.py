"""note chunk heading and search

Revision ID: 3d5f8b1c2e90
Revises: 7c1e2a9d4b6f

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "3d5f8b1c2e90"
down_revision: str | Sequence[str] | None = "7c1e2a9d4b6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("note_chunk", sa.Column("heading", sa.String(), nullable=True))
    op.alter_column("note_chunk", "embedding", nullable=True)
    op.add_column(
        "note_chunk",
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('french', coalesce(heading, '') || ' ' || text)", persisted=True
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_note_chunk_search", "note_chunk", ["search"], unique=False, postgresql_using="gin"
    )
    op.create_index(
        "ix_note_chunk_embedding",
        "note_chunk",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_note_chunk_embedding", table_name="note_chunk")
    op.drop_index("ix_note_chunk_search", table_name="note_chunk")
    op.drop_column("note_chunk", "search")
    op.alter_column("note_chunk", "embedding", nullable=False)
    op.drop_column("note_chunk", "heading")
