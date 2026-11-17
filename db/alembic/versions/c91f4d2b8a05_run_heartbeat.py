"""run heartbeat

Revision ID: c91f4d2b8a05
Revises: a4c8e2f61d37
Create Date: 2026-11-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c91f4d2b8a05'
down_revision: Union[str, Sequence[str], None] = 'a4c8e2f61d37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('runs', sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_runs_asset_status', 'runs', ['asset_id', 'status'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_runs_asset_status', table_name='runs')
    op.drop_column('runs', 'heartbeat_at')
