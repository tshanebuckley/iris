"""the pinned modules of each run (recap 5.7.4)

Revision ID: 0006
Revises: 0005
Created: 2026-12-14 17:30:00

runs.pins: what made a run's results, pinned: recap's version, the counting module's name, and the
exact version, content hash and commit of every module of the workspace (recap.modules.pins).
NULL for runs from before 5.7.4.
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("pins", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.drop_column("pins")
