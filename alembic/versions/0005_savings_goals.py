"""Savings goals: a target and a date, measured against what was really saved.

Additive only. Goals never move money, so the ledger is untouched.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "savings_goals",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("target_cents", sa.Integer, nullable=False),
        sa.Column("target_date", sa.Date, nullable=False),
        sa.Column("created_at", sa.TIMESTAMP, nullable=False),
        sa.CheckConstraint("target_cents > 0", name="ck_savings_goals_target"),
    )
    op.create_index("ix_savings_goals_user", "savings_goals", ["user_id"])


def downgrade() -> None:
    op.drop_table("savings_goals")
