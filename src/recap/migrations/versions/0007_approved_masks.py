"""approved masks (recap 5.10.0)

Revision ID: 0007
Revises: 0006
Created: 2026-12-16 15:00:00

masks.approved_by / approved_at: a corrected mask is a draft until a person approves it; analyses,
statistics and training use approved masks only. Masks saved before 5.10.0 were used as soon as
they were saved, so they are marked approved (by whoever edited them, when they were edited).
reviews: a person's approval of a counting method's automatic masks for an image, as they came out
of one run (a later run needs looking at again); also a person's confirmation of an image's channels.
results.n_infected* -> n_icp8_pos*, counts.infected -> icp8_pos: the per-nucleus call is named for what
it is, ICP8+ (VRC+ now means the nucleus holds a replication compartment).
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("masks", schema=None) as batch_op:
        batch_op.add_column(sa.Column("approved_by", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("approved_at", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("vrc_path", sa.String(), nullable=True))
    op.execute("UPDATE masks SET approved_by = edited_by, approved_at = edited_at")
    with op.batch_alter_table("results", schema=None) as batch_op:
        batch_op.alter_column("n_infected", new_column_name="n_icp8_pos")
        batch_op.alter_column("n_infected_low", new_column_name="n_icp8_pos_low")
        batch_op.alter_column("n_infected_high", new_column_name="n_icp8_pos_high")
    with op.batch_alter_table("counts", schema=None) as batch_op:
        batch_op.alter_column("infected", new_column_name="icp8_pos")
    op.create_table(
        "reviews",
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=True),
        sa.Column("approved_by", sa.String(), nullable=True),
        sa.Column("approved_at", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("sha256", "method"),
    )


def downgrade() -> None:
    op.drop_table("reviews")
    with op.batch_alter_table("counts", schema=None) as batch_op:
        batch_op.alter_column("icp8_pos", new_column_name="infected")
    with op.batch_alter_table("results", schema=None) as batch_op:
        batch_op.alter_column("n_icp8_pos_high", new_column_name="n_infected_high")
        batch_op.alter_column("n_icp8_pos_low", new_column_name="n_infected_low")
        batch_op.alter_column("n_icp8_pos", new_column_name="n_infected")
    with op.batch_alter_table("masks", schema=None) as batch_op:
        batch_op.drop_column("vrc_path")
        batch_op.drop_column("approved_at")
        batch_op.drop_column("approved_by")
