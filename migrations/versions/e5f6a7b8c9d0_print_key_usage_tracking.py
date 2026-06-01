"""add times_used and last_used to print_key

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-06-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "print_key",
        sa.Column("times_used", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "print_key",
        sa.Column("last_used", sa.DateTime(), nullable=True),
    )
    op.execute("ALTER TABLE user_print_key DROP COLUMN IF EXISTS times_used")
    op.execute("ALTER TABLE user_print_key DROP COLUMN IF EXISTS last_used")


def downgrade() -> None:
    op.drop_column("print_key", "last_used")
    op.drop_column("print_key", "times_used")
