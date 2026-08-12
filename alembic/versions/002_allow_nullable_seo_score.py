"""Allow nullable seo_score for metadata recovery mode.

Revision ID: 002
Revises: 001
Create Date: 2026-08-11

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Allow seo_score to be NULL for metadata recovery mode (when VIDEO_WATCH not available)
    op.alter_column(
        "seo_analyses",
        "seo_score",
        existing_type=sa.Float(),
        nullable=True,
    )


def downgrade() -> None:
    # Revert seo_score to NOT NULL
    op.alter_column(
        "seo_analyses",
        "seo_score",
        existing_type=sa.Float(),
        nullable=False,
    )
