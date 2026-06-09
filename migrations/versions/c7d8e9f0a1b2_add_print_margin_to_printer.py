"""add print_margin to printer model

Revision ID: c7d8e9f0a1b2
Revises: f1e2d3c4b5a6
Create Date: 2026-06-09 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7d8e9f0a1b2'
down_revision: Union[str, Sequence[str], None] = 'f1e2d3c4b5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('printer', sa.Column('print_margin', sa.Integer(), nullable=False, server_default='50'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('printer', 'print_margin')
