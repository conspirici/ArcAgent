"""Add matched_entity_kind to email_messages

Revision ID: f4a1c9e7d2b5
Revises: e2c4b8d1f6a3
Create Date: 2026-09-20 00:00:00.000000

matched_entity_id is a plain Integer with no way to tell which table it
points into (leads.id vs clients.id vs crm_entities.id can collide on the
same number). module2_store.match_crm_entity already computes a kind
("LEAD"/"CLIENT"/"VENDOR"/"INTERNAL") alongside the id for exactly this
reason — this column persists it instead of discarding it.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f4a1c9e7d2b5'
down_revision: Union[str, Sequence[str], None] = 'e2c4b8d1f6a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('email_messages', sa.Column('matched_entity_kind', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('email_messages', 'matched_entity_kind')
