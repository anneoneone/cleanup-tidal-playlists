"""The Player: a music player with Rockbox, connected as a drive.

Albums (saved on Tidal, and owned ones) are copied by Cratekeeper, on request, into
``Music/Artists`` on the Player.
Playlists are handed to the user's own sync script, which knows its file layout there.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess  # noqa: S404 - runs the script the user chose in the Settings
import threading
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from .db.engine import Database
from .db.models import Album
from .jobs import JobContext
from .music.paths import (
    ARTISTS_DIR,
    album_path,
    list_audio_files,
    name_key,
    require_folder,
    safe_name,
    tidal_albums_root,
    to_stored_path,
)

logger = logging.getLogger(__name__)

MUSIC_DIR = "Music"
STOP_SECONDS = 60  # a cancelled script gets this long to clean up
SPACE_MARGIN = 64 * 1024 * 1024  # bytes that stay free on the Player
NAME_BYTES = 255  # FAT32
PATH_BYTES = 259  # Rockbox does not open longer paths


class PlayerError(RuntimeError):
    """Raised when albums cannot be copied to the Player."""


@dataclass
class PlayerCopyStats:
    """Result of copying albums to the Player."""

    copied: int = 0
    copied_bytes: int = 0


@dataclass
class PlayerSyncStats:
    """Result of the Playlist sync to the Player."""

    skipped: Optional[str] = None
    result: Optional[str] = None  # last line the script printed
    errors: list[str] = field(default_factory=list)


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


def owned_files(owned_albums_folder: Path, player_folder: Path) -> dict[Path, Path]:
    """Return each file of the owned albums, and where it goes on the Player.

    The sub-folders stay as they are. Only characters FAT32 can't store change.
    """
    root = player_folder / MUSIC_DIR / ARTISTS_DIR
    return {
        file: root.joinpath(
            *(
                safe_name(part, NAME_BYTES)
                for part in Path(to_stored_path(file, owned_albums_folder)).parts
            )
        )
        for file in list_audio_files(owned_albums_folder, recursive=True)
    }


def copy_albums(
    db: Database,
    music_folder: Path,
    player_folder: Optional[Path],
    ctx: JobContext,
    *,
    tidal_albums_folder: Optional[Path] = None,
    owned_albums_folder: Optional[Path] = None,
) -> PlayerCopyStats:
    """Copy the files of saved and owned albums that the Player does not have yet.

    Never overwrites or deletes a file on the Player.
    """
    problem = player_problem(player_folder)
    if problem is not None or player_folder is None:
        raise PlayerError(problem)
    if tidal_albums_folder is None:
        require_folder(music_folder, "Music folder")
    else:
        require_folder(tidal_albums_folder, "Tidal albums folder")
    if owned_albums_folder is not None:
        require_folder(owned_albums_folder, "Owned albums folder")
    albums_root = tidal_albums_root(music_folder, tidal_albums_folder)
    ctx.step("Copy albums to the Player")
    files = _tidal_files(db, albums_root, player_folder)
    if owned_albums_folder is not None:
        owned = owned_files(owned_albums_folder, player_folder)
        files += [(source, target, None) for source, target in owned.items()]
    # An album can be saved on Tidal and owned: the first file with a name wins.
    wanted: dict[str, tuple[Path, Path, Optional[int]]] = {}
    for file in files:
        wanted.setdefault(name_key(str(file[1])), file)
    missing = [file for file in wanted.values() if not file[1].exists()]

    needed = sum(source.stat().st_size for source, _, _ in missing)
    free = shutil.disk_usage(player_folder).free
    if needed + SPACE_MARGIN > free:
        raise PlayerError(
            f"Not enough space on the Player: {needed / 1e9:.1f} GB needed, "
            f"{free / 1e9:.1f} GB free"
        )
    stats = PlayerCopyStats()
    # One fixed name: a leftover of an interrupted copy is overwritten next time.
    part = player_folder / MUSIC_DIR / ARTISTS_DIR / ".cratekeeper.part"
    for index, (source, target, album_id) in enumerate(missing, start=1):
        ctx.check_cancelled()
        label = f"{target.parent.name} - {target.stem}"
        ctx.progress(index, len(missing), label, album_id)
        if len(f"/{target.relative_to(player_folder)}".encode()) > PATH_BYTES:
            logger.warning("Path too long for Rockbox, shorten the name: %s", source)
        target.parent.mkdir(parents=True, exist_ok=True)
        _copy_file(source, part, target)
        stats.copied += 1
        stats.copied_bytes += target.stat().st_size
    logger.info("Copied %d files to the Player", stats.copied)
    return stats


def _tidal_files(
    db: Database, albums_root: Path, player_folder: Path
) -> list[tuple[Path, Path, Optional[int]]]:
    """Return each file of the saved albums, its place on the Player and its album."""
    files: list[tuple[Path, Path, Optional[int]]] = []
    with db.session() as session:
        for album in session.scalars(select(Album).where(Album.in_tidal.is_(True))):
            for path in (track.file_path for track in album.tracks if track.file_path):
                source = album_path(path, albums_root)
                if source.is_file():
                    target = album_file_on_player(player_folder, path)
                    files.append((source, target, album.id))
    return files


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


def sync_playlists(
    script: Path, player_folder: Optional[Path], ctx: JobContext
) -> PlayerSyncStats:
    """Run the user's script that copies the Playlists to the Player.

    A failure is reported but does not stop the sync: Rekordbox does not depend on it.
    """
    stats = PlayerSyncStats(skipped=player_problem(player_folder))
    if stats.skipped is not None:
        logger.info(stats.skipped)
        return stats
    try:
        stats.result = _run_script(script, ctx)
    except (OSError, PlayerError) as exc:
        stats.errors.append(f"{script.name} failed: {exc}")
        logger.error("Playlists were not copied to the Player: %s", stats.errors[0])
    return stats


def _run_script(script: Path, ctx: JobContext) -> str:
    """Run ``script --apply``, log its output and return the last line.

    Raises :class:`PlayerError` with the script's error line if it fails.
    """
    process = subprocess.Popen(  # noqa: S603 - the user's own script, no shell
        [str(script), "--apply"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    finished = threading.Event()

    def stop_on_cancel() -> None:
        while not finished.wait(0.2):
            if ctx.cancelled:
                process.terminate()
                if not finished.wait(STOP_SECONDS):
                    process.kill()
                return

    threading.Thread(target=stop_on_cancel, daemon=True).start()
    lines = deque(["no output"], maxlen=50)
    with process:
        for line in filter(None, map(str.rstrip, process.stdout or ())):
            logger.info(line)
            lines.append(line)
    finished.set()
    ctx.check_cancelled()
    if process.returncode != 0:
        raise PlayerError(
            next((line for line in reversed(lines) if "Error: " in line), lines[-1])
        )
    return lines[-1]
