"""Add persistent per-user AI analysis request quotas.

Revision ID: b7a1c9e2064d
Revises: 8f27c4b19d62
"""

from alembic import op
import sqlalchemy as sa

revision = "b7a1c9e2064d"
down_revision = "8f27c4b19d62"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_analysis_quotas",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column(
            "window_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade():
    op.drop_table("ai_analysis_quotas")
