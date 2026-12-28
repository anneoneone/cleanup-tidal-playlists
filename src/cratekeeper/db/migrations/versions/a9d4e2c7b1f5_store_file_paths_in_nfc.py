"""Store file paths in NFC.

v1 stored some paths in NFD, the form macOS lists file names in. Cratekeeper
stores and compares NFC, so such a file had two owners: a Tidal track and a
Library track.

Revision ID: a9d4e2c7b1f5
Revises: f7c2a9e4b3d1
Create Date: 2026-11-03 00:30:00.000000
"""

import json
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a9d4e2c7b1f5"
down_revision: Union[str, None] = "f7c2a9e4b3d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def upgrade() -> None:
    conn = op.get_bind()
    tracks = conn.execute(
        sa.text("SELECT id, file_paths FROM tracks WHERE file_paths IS NOT NULL")
    ).all()
    for track_id, raw in tracks:
        paths = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(paths, list):
            continue
        fixed = list(dict.fromkeys(_nfc(p) for p in paths))
        if fixed != paths:
            conn.execute(
                sa.text("UPDATE tracks SET file_paths = :paths WHERE id = :id"),
                {"paths": json.dumps(fixed), "id": track_id},
            )
    folders = conn.execute(
        sa.text(
            "SELECT id, local_folder_path FROM playlists "
            "WHERE local_folder_path IS NOT NULL"
        )
    ).all()
    for playlist_id, folder in folders:
        if folder != _nfc(folder):
            conn.execute(
                sa.text("UPDATE playlists SET local_folder_path = :f WHERE id = :id"),
                {"f": _nfc(folder), "id": playlist_id},
            )


def downgrade() -> None:
    # NFC paths name the same files; nothing to undo.
    pass
