"""rename feeds to publications

Revision ID: f1e2d3c4b5a6
Revises: 53dd5c8ee121
Create Date: 2026-06-09 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1e2d3c4b5a6'
down_revision: Union[str, Sequence[str], None] = '53dd5c8ee121'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    op.rename_table('feed', 'publication')
    op.rename_table('feed_subscription', 'publication_subscription')
    # SQLite batch recreate preserves the reflected UNIQUE(feed_id, printer_id)
    # on the renamed column; only Postgres keeps the explicit constraint name,
    # so rename it there to match the model.
    with op.batch_alter_table('publication_subscription', schema=None) as batch_op:
        batch_op.alter_column('feed_id', new_column_name='publication_id')
    if bind.dialect.name == 'postgresql':
        op.execute(
            'ALTER TABLE publication_subscription '
            'RENAME CONSTRAINT uq_feed_subscription TO uq_publication_subscription'
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.execute(
            'ALTER TABLE publication_subscription '
            'RENAME CONSTRAINT uq_publication_subscription TO uq_feed_subscription'
        )
    with op.batch_alter_table('publication_subscription', schema=None) as batch_op:
        batch_op.alter_column('publication_id', new_column_name='feed_id')
    op.rename_table('publication_subscription', 'feed_subscription')
    op.rename_table('publication', 'feed')
