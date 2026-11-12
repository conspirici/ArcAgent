"""asset last google sheet export

Revision ID: a4c8e2f61d37
Revises: e059e903750c
Create Date: 2026-09-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4c8e2f61d37'
down_revision: Union[str, Sequence[str], None] = 'e059e903750c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('assets', sa.Column('last_sheet_url', sa.String(), nullable=True))
    op.add_column('assets', sa.Column('last_sheet_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('assets', 'last_sheet_at')
    op.drop_column('assets', 'last_sheet_url')
