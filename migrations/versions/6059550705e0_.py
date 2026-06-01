"""empty message

Revision ID: 6059550705e0
Revises: d9e22d4c637a
Create Date: 2026-06-01 23:19:41.919392

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6059550705e0'
down_revision: Union[str, Sequence[str], None] = 'd9e22d4c637a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
