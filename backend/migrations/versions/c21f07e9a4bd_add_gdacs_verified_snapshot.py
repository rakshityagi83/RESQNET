"""Add a single bounded, verified GDACS reference snapshot.

Revision ID: c21f07e9a4bd
Revises: b7a1c9e2064d
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c21f07e9a4bd"
down_revision = "b7a1c9e2064d"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gdacs_verified_snapshots",
        sa.Column("snapshot_key", sa.String(length=16), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("incidents", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("snapshot_key"),
        sa.CheckConstraint(
            "snapshot_key = 'india'", name="ck_gdacs_snapshot_key_india"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(incidents) = 'array'",
            name="ck_gdacs_snapshot_incidents_array",
        ),
    )


def downgrade():
    op.drop_table("gdacs_verified_snapshots")
