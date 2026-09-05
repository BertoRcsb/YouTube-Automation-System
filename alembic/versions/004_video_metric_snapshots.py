"""Add video metric snapshots table.

Revision ID: 004
Revises: 003
Create Date: 2026-09-04
"""

import sqlalchemy as sa

from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "video_metric_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("video_id", sa.String(length=64), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("views", sa.Integer(), nullable=False),
        sa.Column("impressions", sa.Integer(), nullable=False),
        sa.Column("ctr", sa.Float(), nullable=False),
        sa.Column("avg_view_duration_s", sa.Float(), nullable=False),
        sa.Column("avg_view_pct", sa.Float(), nullable=False),
        sa.Column("watch_time_min", sa.Float(), nullable=False),
        sa.Column("subs_gained", sa.Integer(), nullable=False),
        sa.Column("traffic_sources", sa.dialects.postgresql.JSONB(), nullable=True),
        sa.Column("retention_curve", sa.dialects.postgresql.JSONB(), nullable=True),
        sa.Column("extra", sa.dialects.postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_video_metric_snapshots_video_id", "video_metric_snapshots", ["video_id"])
    op.create_index("ix_video_metric_snapshots_collected_at", "video_metric_snapshots", ["collected_at"])


def downgrade() -> None:
    op.drop_index("ix_video_metric_snapshots_collected_at")
    op.drop_index("ix_video_metric_snapshots_video_id")
    op.drop_table("video_metric_snapshots")
