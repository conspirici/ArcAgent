"""Add meetings table (Module 5)

Revision ID: a1c4e6f8b2d9
Revises: 5b8c7d3e1f4a
Create Date: 2026-09-18 00:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a1c4e6f8b2d9'
down_revision: Union[str, Sequence[str], None] = '5b8c7d3e1f4a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Module 5 / NFR 6.4: config-driven notes-matching rule, added to the existing
# `thresholds` table rather than hard-coded in meeting_brief.py.
SEED_THRESHOLDS = [
    {"key": "module5_notes_subject_pattern", "value": 0, "unit": "pattern",
     "text_value": "notes|recap|summary",
     "description": "FR-5.5 NotesScanner: subject/sender regex identifying a notes email"},
    {"key": "module5_notes_scan_window_hours", "value": 24, "unit": "hours",
     "text_value": None,
     "description": "FR-5.5 NotesScanner: window after meeting end to look for notes"},
]


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'meetings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('calendar_event_id', sa.String(), nullable=False),
        sa.Column('entity_type', sa.String(), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('organizer_email', sa.String(), nullable=True),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ends_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('brief_generated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notes_processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('calendar_event_id'),
    )
    op.create_index('idx_meetings_entity', 'meetings', ['entity_type', 'entity_id'])

    op.add_column('thresholds', sa.Column('text_value', sa.String(), nullable=True))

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
    op.execute("DELETE FROM thresholds WHERE key IN ('module5_notes_subject_pattern', 'module5_notes_scan_window_hours')")
    op.drop_column('thresholds', 'text_value')
    op.drop_index('idx_meetings_entity', table_name='meetings')
    op.drop_table('meetings')
