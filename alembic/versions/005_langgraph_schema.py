"""Create dedicated langgraph schema for LangGraph checkpoint storage.

Revision ID: 005
Revises: 004
Create Date: 2026-11-06

This migration creates an isolated schema for LangGraph internal tables
(checkpoints, checkpoint writes, etc.). The tables themselves are created
by AsyncPostgresSaver.setup(), not by Alembic. This schema separation
preserves the business audit trail (workflow_* tables) and avoids conflicts
with SQLAlchemy ORM models.

See alembic/env.py for configuration to exclude langgraph schema from
autogenerate, preventing accidental DROP TABLE commands on checkpoint tables.
"""

import sqlalchemy as sa

from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create langgraph schema."""
    op.execute("CREATE SCHEMA IF NOT EXISTS langgraph")


def downgrade() -> None:
    """Drop langgraph schema and all its tables."""
    op.execute("DROP SCHEMA IF NOT EXISTS langgraph CASCADE")
