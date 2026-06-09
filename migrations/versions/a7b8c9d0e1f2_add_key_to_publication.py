"""add key to publication

Revision ID: a7b8c9d0e1f2
Revises: c7d8e9f0a1b2
Create Date: 2026-06-09 00:00:00.000000

"""
import secrets
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, Sequence[str], None] = 'c7d8e9f0a1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('publication', sa.Column('key', sa.String(), nullable=True))

    # Backfill a unique key for every existing publication.
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id FROM publication")).fetchall()
    for (pub_id,) in rows:
        bind.execute(
            sa.text("UPDATE publication SET key = :key WHERE id = :id"),
            {"key": secrets.token_hex(16), "id": pub_id},
        )

    op.create_index('uq_publication_key', 'publication', ['key'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_publication_key', table_name='publication')
    op.drop_column('publication', 'key')
