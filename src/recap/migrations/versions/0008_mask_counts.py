"""counts of an approved corrected mask (recap 5.11.0)

Revision ID: 0008
Revises: 0007
Created: 2026-12-17 02:00:00

masks.counts: what an approved corrected mask says ({"nuclei", "icp8_pos", "vrc"}), kept when its
results are first worked out, so a list of images can show an approved image's numbers without
measuring its mask again. Empty for masks from before: filled the next time their results are shown.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("masks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("counts", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("masks", schema=None) as batch_op:
        batch_op.drop_column("counts")
