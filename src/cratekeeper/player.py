"""The Player: a music player with Rockbox, connected as a drive.

Albums are copied by Cratekeeper, on request, into ``Music/Artists`` on the Player.
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from .db.engine import Database
from .db.models import Album
from .jobs import JobContext
from .music.paths import ARTISTS_DIR, require_folder, resolve_stored_path

logger = logging.getLogger(__name__)

MUSIC_DIR = "Music"
SPACE_MARGIN = 64 * 1024 * 1024  # bytes that stay free on the Player


class PlayerError(RuntimeError):
    """Raised when albums cannot be copied to the Player."""


@dataclass
class PlayerCopyStats:
    """Result of copying albums to the Player."""

    copied: int = 0
    copied_bytes: int = 0


def player_problem(player_folder: Optional[Path]) -> Optional[str]:
    """Return why the Player can't be used, or ``None``."""
    if player_folder is None:
        return "No Player folder is set in the Settings"
    if not (player_folder / ".rockbox").is_dir():
        return f"Player not connected: no Rockbox found at {player_folder}"
    return None


def album_file_on_player(player_folder: Path, stored_path: str) -> Path:
    """Return where an album file (stored form) goes on the Player."""
    return player_folder / MUSIC_DIR / stored_path


def copy_albums(
    db: Database, music_folder: Path, player_folder: Optional[Path], ctx: JobContext
) -> PlayerCopyStats:
    """Copy the files of saved albums that the Player does not have yet.

    Never overwrites or deletes a file on the Player.
    """
    problem = player_problem(player_folder)
    if problem is not None or player_folder is None:
        raise PlayerError(problem)
    require_folder(music_folder, "Music folder")
    ctx.step("Copy albums to the Player")
    missing: list[tuple[Path, Path]] = []
    with db.session() as session:
        for album in session.scalars(select(Album).where(Album.in_tidal.is_(True))):
            for path in (track.file_path for track in album.tracks if track.file_path):
                source = resolve_stored_path(path, music_folder)
                target = album_file_on_player(player_folder, path)
                if source.is_file() and not target.exists():
                    missing.append((source, target))

    needed = sum(source.stat().st_size for source, _ in missing)
    free = shutil.disk_usage(player_folder).free
    if needed + SPACE_MARGIN > free:
        raise PlayerError(
            f"Not enough space on the Player: {needed / 1e9:.1f} GB needed, "
            f"{free / 1e9:.1f} GB free"
        )
    stats = PlayerCopyStats()
    # One fixed name: a leftover of an interrupted copy is overwritten next time.
    part = player_folder / MUSIC_DIR / ARTISTS_DIR / ".cratekeeper.part"
    for index, (source, target) in enumerate(missing, start=1):
        ctx.check_cancelled()
        ctx.progress(index, len(missing), f"{target.parent.name} - {target.stem}")
        target.parent.mkdir(parents=True, exist_ok=True)
        _copy_file(source, part, target)
        stats.copied += 1
        stats.copied_bytes += target.stat().st_size
    logger.info("Copied %d files to the Player", stats.copied)
    return stats


def _copy_file(source: Path, part: Path, target: Path) -> None:
    """Copy through ``part``, so the Player never holds half a file as a track."""
    try:
        with source.open("rb") as reader, part.open("wb") as writer:
            shutil.copyfileobj(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        part.replace(target)
    except OSError:
        part.unlink(missing_ok=True)
        raise
