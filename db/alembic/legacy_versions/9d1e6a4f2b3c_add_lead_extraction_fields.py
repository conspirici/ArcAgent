"""Add lead extraction fields (Module 4)

Revision ID: 9d1e6a4f2b3c
Revises: 3c8e5a0f2d91
Create Date: 2026-09-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '9d1e6a4f2b3c'
down_revision: Union[str, Sequence[str], None] = '3c8e5a0f2d91'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('leads', sa.Column('product_type', sa.String(), nullable=True))
    op.add_column('leads', sa.Column('market', sa.String(), nullable=True))
    op.add_column('leads', sa.Column('message_intent', sa.String(), nullable=True))
    op.add_column('leads', sa.Column('lead_classification', sa.String(), nullable=True))
    op.add_column('leads', sa.Column('briefing_card', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('leads', 'briefing_card')
    op.drop_column('leads', 'lead_classification')
    op.drop_column('leads', 'message_intent')
    op.drop_column('leads', 'market')
    op.drop_column('leads', 'product_type')
