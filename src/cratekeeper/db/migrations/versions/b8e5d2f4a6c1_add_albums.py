"""Add albums and album_tracks.

Revision ID: b8e5d2f4a6c1
Revises: a9d4e2c7b1f5
Create Date: 2026-12-28 22:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8e5d2f4a6c1"
down_revision: Union[str, None] = "a9d4e2c7b1f5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "albums",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tidal_id", sa.String(length=255), nullable=False, unique=True),
        sa.Column("artist", sa.String(length=500), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("num_tracks", sa.Integer(), nullable=False),
        sa.Column("folder", sa.String(length=1000), nullable=False, unique=True),
        sa.Column("in_tidal", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "album_tracks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "album_id",
            sa.Integer(),
            sa.ForeignKey("albums.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tidal_id", sa.String(length=255), nullable=False),
        sa.Column("artist", sa.String(length=500), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("volume_number", sa.Integer(), nullable=False),
        sa.Column("track_number", sa.Integer(), nullable=False),
        sa.Column("file_path", sa.String(length=1000), nullable=True),
        sa.Column("tidal_unavailable", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("album_id", "tidal_id", name="uq_album_track"),
    )
    op.create_index("idx_album_track_album", "album_tracks", ["album_id"])


def downgrade() -> None:
    op.drop_index("idx_album_track_album", table_name="album_tracks")
    op.drop_table("album_tracks")
    op.drop_table("albums")
