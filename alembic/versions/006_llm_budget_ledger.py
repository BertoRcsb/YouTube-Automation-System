"""Add LLM budget ledger table.

Revision ID: 006
Revises: 005
Create Date: 2026-11-06
"""

import sqlalchemy as sa

from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_budget_ledgers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("task", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("usd", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_llm_budget_ledgers_run_id", "llm_budget_ledgers", ["run_id"])
    op.create_index("ix_llm_budget_ledgers_task", "llm_budget_ledgers", ["task"])
    op.create_index("ix_llm_budget_ledgers_provider", "llm_budget_ledgers", ["provider"])
    op.create_index("ix_llm_budget_ledgers_status", "llm_budget_ledgers", ["status"])


def downgrade() -> None:
    op.drop_index("ix_llm_budget_ledgers_status")
    op.drop_index("ix_llm_budget_ledgers_provider")
    op.drop_index("ix_llm_budget_ledgers_task")
    op.drop_index("ix_llm_budget_ledgers_run_id")
    op.drop_table("llm_budget_ledgers")
