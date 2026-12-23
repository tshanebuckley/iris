"""where the workspace's files are (recap 7.0.0)

Revision ID: 0009
Revises: 0008
Created: 2026-12-23 16:02:56

files: one row per file of the workspace that recap knows (an image's own file, its outputs,
corrected masks and pictures, the workspace's own files), so that a person, a script or an AI
assistant asks recap where something is instead of searching the folders (recap.fileindex,
`recap files`). Empty after the upgrade: filled from the folders the first time it is asked.
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "files",
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("method", sa.String(), nullable=True),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column("modified", sa.String(), nullable=True),
        sa.Column("indexed_at", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("path"),
    )
    with op.batch_alter_table("files", schema=None) as batch_op:
        batch_op.create_index("ix_files_kind", ["kind"], unique=False)
        batch_op.create_index("ix_files_sha256", ["sha256"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("files", schema=None) as batch_op:
        batch_op.drop_index("ix_files_sha256")
        batch_op.drop_index("ix_files_kind")

    op.drop_table("files")
