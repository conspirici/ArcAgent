"""Add tier/tier_score to leads (Module 4)

Revision ID: 5b8c7d3e1f4a
Revises: 9d1e6a4f2b3c
Create Date: 2026-09-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '5b8c7d3e1f4a'
down_revision: Union[str, Sequence[str], None] = '9d1e6a4f2b3c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('leads', sa.Column('tier', sa.Integer(), nullable=True))
    op.add_column('leads', sa.Column('tier_score', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('leads', 'tier_score')
    op.drop_column('leads', 'tier')
