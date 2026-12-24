"""recap is now IRIS (IRIS 7.0.0)

Revision ID: 0010
Revises: 0009
Created: 2026-12-24 11:40:00

The program was called recap up to 6.x. What the database named after it follows: the column
runs.recap_version becomes runs.iris_version, and the version that last wrote the database is
kept under the key iris_version (it was recap_version). No value changes.
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _rename_key(old: str, new: str) -> None:
    copy = "INSERT OR REPLACE INTO meta (key, value) SELECT :new, value FROM meta WHERE key = :old"
    op.execute(sa.text(copy).bindparams(new=new, old=old))
    op.execute(sa.text("DELETE FROM meta WHERE key = :old").bindparams(old=old))


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.alter_column("recap_version", new_column_name="iris_version")
    _rename_key("recap_version", "iris_version")


def downgrade() -> None:
    _rename_key("iris_version", "recap_version")
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.alter_column("iris_version", new_column_name="recap_version")
