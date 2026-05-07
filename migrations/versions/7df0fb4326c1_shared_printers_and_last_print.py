"""shared printers and last print timestamp

Revision ID: 7df0fb4326c1
Revises: 2fe1d0eb7af7
Create Date: 2026-05-05 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7df0fb4326c1"
down_revision: Union[str, Sequence[str], None] = "2fe1d0eb7af7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("printer", sa.Column("last_print_at", sa.DateTime(), nullable=True))

    op.create_table(
        "printer_user",
        sa.Column("printer_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["printer_id"], ["printer.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("printer_id", "user_id"),
    )

    connection = op.get_bind()
    connection.execute(sa.text(
        """
        INSERT INTO printer_user (printer_id, user_id, created)
        SELECT id, owner_id, CURRENT_TIMESTAMP
        FROM printer
        WHERE owner_id IS NOT NULL
        """
    ))

    with op.batch_alter_table("printer") as batch_op:
        batch_op.drop_column("owner_id")


def downgrade() -> None:
    with op.batch_alter_table("printer") as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("printer_owner_id_fkey", "user", ["owner_id"], ["id"])

    connection = op.get_bind()
    connection.execute(sa.text(
        """
        UPDATE printer
        SET owner_id = (
            SELECT printer_user.user_id
            FROM printer_user
            WHERE printer_user.printer_id = printer.id
            ORDER BY printer_user.created ASC
            LIMIT 1
        )
        """
    ))

    op.drop_table("printer_user")
    with op.batch_alter_table("printer") as batch_op:
        batch_op.drop_column("last_print_at")