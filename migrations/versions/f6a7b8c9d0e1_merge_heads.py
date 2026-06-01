"""merge heads

Revision ID: f6a7b8c9d0e1
Revises: 0adc0349a0d7, e5f6a7b8c9d0
Create Date: 2026-06-01 00:00:01.000000

"""
from typing import Sequence, Union


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = ("0adc0349a0d7", "e5f6a7b8c9d0")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
