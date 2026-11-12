"""Add offers_json to products

Revision ID: b7d3f1a9c2e4
Revises: f4a1c9e7d2b5
Create Date: 2026-09-24 00:00:00.000000

Module 1 extraction previously collapsed every page into a single
price/original_price/discounted_price triple, discarding every variant,
subscription option, or bundle size beyond the first one found. This
column carries the full list of {raw_label, price, compare_at_price,
currency, availability_raw, is_default} offers extracted from a page so
none of that is thrown away; the scalar price columns remain as a
derived "headline price" computed from this list, for backward
compatibility with existing alerts/UI/CSV.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b7d3f1a9c2e4'
down_revision: Union[str, Sequence[str], None] = 'f4a1c9e7d2b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('products', sa.Column('offers_json', sa.JSON(), nullable=False, server_default='[]'))


def downgrade() -> None:
    op.drop_column('products', 'offers_json')
