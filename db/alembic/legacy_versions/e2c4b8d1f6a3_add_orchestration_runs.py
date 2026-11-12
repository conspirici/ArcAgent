"""Add orchestration_runs table + dormant/draft-audit thresholds

Revision ID: e2c4b8d1f6a3
Revises: a1c4e6f8b2d9
Create Date: 2026-09-18 00:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e2c4b8d1f6a3'
down_revision: Union[str, Sequence[str], None] = 'a1c4e6f8b2d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# docs/orchestration_completion_plan.md Design decisions #4, #5.
SEED_THRESHOLDS = [
    {"key": "dormant_client_days", "value": 30, "unit": "days", "text_value": None,
     "description": "SDD §5 task #7: client with no inbound email / status change in N days is flagged dormant"},
    {"key": "draft_audit_stale_hours", "value": 48, "unit": "hours", "text_value": None,
     "description": "SDD §5 task #8: EmailDraft left PENDING longer than N hours is flagged for review"},
]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'orchestration_runs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('run_type', sa.String(), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='running'),
        sa.Column('results_json', sa.JSON(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )

    thresholds_table = sa.table(
        'thresholds',
        sa.column('key', sa.String()),
        sa.column('value', sa.Integer()),
        sa.column('unit', sa.String()),
        sa.column('text_value', sa.String()),
        sa.column('description', sa.String()),
        sa.column('updated_at', sa.DateTime(timezone=True)),
    )
    seeded_at = datetime.now(timezone.utc)
    op.bulk_insert(
        thresholds_table,
        [{**row, "updated_at": seeded_at} for row in SEED_THRESHOLDS],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM thresholds WHERE key IN ('dormant_client_days', 'draft_audit_stale_hours')")
    op.drop_table('orchestration_runs')
