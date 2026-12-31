"""No validated status: a document validated before this step was removed is under review

Revision ID: a4c6e8f01b23
Revises: 3d5f8b1c2e90
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a4c6e8f01b23"
down_revision: str | Sequence[str] | None = "3d5f8b1c2e90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE document SET status = 'awaiting_review' WHERE status = 'validated'")


def downgrade() -> None:
    """Nothing to undo: which documents were validated is not kept."""
