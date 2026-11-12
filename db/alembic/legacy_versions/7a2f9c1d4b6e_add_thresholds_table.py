"""Add thresholds table

Revision ID: 7a2f9c1d4b6e
Revises: 0635a6de3775
Create Date: 2026-09-18 00:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '7a2f9c1d4b6e'
down_revision: Union[str, Sequence[str], None] = '0635a6de3775'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# SDD §4 / §9: config-driven replacement for the hard-coded day/hour counts
# that previously lived as Python constants in backend/clickup_service.py.
SEED_THRESHOLDS = [
    {"key": "lead_stall_days", "value": 14, "unit": "days",
     "description": "FR-3.3: general lead stall — days in stage with no email activity"},
    {"key": "new_referral_hours", "value": 48, "unit": "hours",
     "description": "FR-3.4: New Referral — no action window"},
    {"key": "proposal_sent_days", "value": 5, "unit": "days",
     "description": "FR-3.5: Proposal Sent — no reply window"},
    {"key": "negotiation_days", "value": 14, "unit": "days",
     "description": "FR-3.6: Negotiation — stalled window"},
    {"key": "step:Client Presentation", "value": 7, "unit": "days",
     "description": "FR-3.11: client step overdue threshold"},
    {"key": "step:Pre-Client Onboarding", "value": 14, "unit": "days",
     "description": "FR-3.11: client step overdue threshold"},
    {"key": "step:Reimbursement Strategy & Payment", "value": 30, "unit": "days",
     "description": "FR-3.11: client step overdue threshold"},
    {"key": "step:Infrastructure Setup", "value": 45, "unit": "days",
     "description": "FR-3.11: client step overdue threshold"},
    {"key": "step:Placement", "value": 30, "unit": "days",
     "description": "FR-3.11: client step overdue threshold"},
    {"key": "step:Marketing & Social Media Outreach", "value": 60, "unit": "days",
     "description": "FR-3.11: ongoing step, safety-net threshold"},
    {"key": "step:Expansion", "value": 60, "unit": "days",
     "description": "FR-3.11: client step overdue threshold"},
    {"key": "step:Finished/Paused", "value": 0, "unit": "days",
     "description": "FR-3.14: suppressed from overdue checks"},
]


def upgrade() -> None:
    """Upgrade schema."""
    thresholds_table = op.create_table(
        'thresholds',
        sa.Column('key', sa.String(), nullable=False),
        sa.Column('value', sa.Integer(), nullable=False),
        sa.Column('unit', sa.String(), nullable=False, server_default='days'),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )
    seeded_at = datetime.now(timezone.utc)
    op.bulk_insert(
        thresholds_table,
        [{**row, "updated_at": seeded_at} for row in SEED_THRESHOLDS],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('thresholds')
