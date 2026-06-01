"""empty message

Revision ID: 62ec64d26701
Revises: 6059550705e0
Create Date: 2026-06-01 23:20:34.245030

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '62ec64d26701'
down_revision: Union[str, Sequence[str], None] = '6059550705e0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
