"""Run the Download step: fetch missing tracks and album tracks, convert them."""

from __future__ import annotations

import logging
import shutil
import subprocess  # noqa: S404 - runs ffmpeg with a fixed argument list
import tempfile
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol, Union

from ..db import repository as repo
from ..db.engine import Database
from ..db.models import AlbumTrack, DownloadStatus, Playlist, Track
from ..jobs import JobContext
from ..music.paths import (
    album_path,
    nfc,
    require_folder,
    require_music_folder,
    resolve_stored_path,
    tidal_albums_root,
    to_stored_path,
)
from .candidates import (
    AlbumCandidate,
    DownloadCandidate,
    find_album_candidates,
    find_candidates,
)
from .tidal_dl import DownloadError, TrackUnavailableError, downloader_available

logger = logging.getLogger(__name__)


class Downloader(Protocol):
    """What the runner needs from a downloader (``TidalDownloader`` or a fake)."""

    def download(self, tidal_id: str, target_dir: Path) -> Path:
        """Download one track and return the file."""
        ...


DownloaderFactory = Callable[[], Downloader]


class ConversionError(DownloadError):
    """Raised when ffmpeg fails."""


@dataclass
class DownloadStats:
    """Counters of one Download step."""

    skipped: Optional[str] = None
    candidates: int = 0
    downloaded: int = 0
    failed: int = 0
    unavailable: int = 0
    errors: list[str] = field(default_factory=list)


def run_downloads(
    db: Database,
    music_folder: Path,
    target_format: str,
    ffmpeg_quality: int,
    make_downloader: DownloaderFactory,
    ctx: Optional[JobContext] = None,
    playlist_name: Optional[str] = None,
    *,
    album_ids: Optional[Collection[int]] = None,
    tidal_albums_folder: Optional[Path] = None,
    check_installed: bool = True,
) -> DownloadStats:
    """Download every Tidal track that has no file yet.

    Album tracks follow after the Playlists, unless only one Playlist is wanted. With
    ``album_ids``, only the tracks of these albums are downloaded.
    """
    stats = DownloadStats()
    albums_root = tidal_albums_root(music_folder, tidal_albums_folder)
    with db.session() as session:
        require_music_folder(music_folder, repo.stores_music_files(session))
        candidates: list[Union[DownloadCandidate, AlbumCandidate]] = []
        if album_ids is None:
            candidates += find_candidates(session, music_folder, playlist_name)
        if playlist_name is None:
            if tidal_albums_folder is not None:
                require_folder(tidal_albums_folder, "Tidal albums folder")
            candidates += find_album_candidates(session, albums_root, album_ids)
    stats.candidates = len(candidates)
    if not candidates:
        return stats
    if check_installed and not downloader_available():
        stats.skipped = (
            f"{len(candidates)} tracks need a download, but tidal-dl-ng is not "
            "installed"
        )
        logger.warning(stats.skipped)
        return stats
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise ConversionError(
            "ffmpeg is not installed; it is needed to convert downloads to "
            f"{target_format}"
        )

    downloader = make_downloader()
    for index, candidate in enumerate(candidates, start=1):
        if ctx is not None:
            ctx.check_cancelled()
            ctx.progress(
                index,
                len(candidates),
                f"{candidate.artist} - {candidate.title}",
                candidate.album_id if isinstance(candidate, AlbumCandidate) else None,
            )
        _download_one(
            db,
            downloader,
            candidate,
            music_folder,
            albums_root,
            target_format,
            ffmpeg_quality,
            ffmpeg,
            stats,
        )
    return stats


def _download_one(
    db: Database,
    downloader: Downloader,
    candidate: Union[DownloadCandidate, AlbumCandidate],
    music_folder: Path,
    albums_root: Path,
    target_format: str,
    ffmpeg_quality: int,
    ffmpeg: str,
    stats: DownloadStats,
) -> None:
    label = f"{candidate.artist} - {candidate.title}"
    try:
        # tidal-dl-ng picks file names that a drive may not be able to store.
        with tempfile.TemporaryDirectory(prefix="cratekeeper-") as temp:
            raw = downloader.download(candidate.tidal_id, Path(temp))
            file = convert(raw, target_format, ffmpeg_quality, ffmpeg)
            if isinstance(candidate, AlbumCandidate):
                stored = f"{candidate.folder}/{candidate.stem}{file.suffix}"
                final = album_path(stored, albums_root)
            else:
                stored = f"{candidate.folder}/{nfc(file.name)}"
                final = resolve_stored_path(stored, music_folder)
            _store(file, final)
    except TrackUnavailableError as exc:
        _record_failure(db, candidate, str(exc), unavailable=True)
        stats.unavailable += 1
        stats.errors.append(f"{label}: not available on Tidal")
        return
    except DownloadError as exc:
        _record_failure(db, candidate, str(exc), unavailable=False)
        stats.failed += 1
        stats.errors.append(f"{label}: {exc}")
        logger.warning("Download failed: %s: %s", label, exc)
        return

    if isinstance(candidate, AlbumCandidate):
        _record_album_file(db, candidate, stored)
    else:
        _record_file(db, candidate, final, music_folder)
    stats.downloaded += 1
    logger.info("Downloaded %s", label)


def _store(file: Path, target: Path) -> None:
    """Copy a finished download to ``target``.

    A file that is already there stays as it is: it may be the only copy.
    """
    if target.exists():
        logger.info("Kept existing file %s", target.name)
        return
    # One fixed name: a leftover of an interrupted copy is overwritten next time.
    part = target.with_name(".cratekeeper.part")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, part)
        part.replace(target)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Can't write {target}: {exc.strerror}") from exc


def _record_album_file(db: Database, candidate: AlbumCandidate, stored: str) -> None:
    with db.session() as session:
        track = session.get(AlbumTrack, candidate.track_id)
        if track is not None:
            track.file_path = stored


def _record_file(
    db: Database, candidate: DownloadCandidate, file: Path, music_folder: Path
) -> None:
    with db.session() as session:
        track = session.get(Track, candidate.track_id)
        playlist = session.get(Playlist, candidate.playlist_id)
        if track is None or playlist is None:
            return
        repo.add_file_path(track, to_stored_path(file, music_folder))
        stat = file.stat()
        track.download_status = DownloadStatus.DOWNLOADED.value
        track.download_error = None
        track.downloaded_at = repo.utc_now()
        track.file_size_bytes = stat.st_size
        track.file_format = file.suffix.lstrip(".").lower()
        track.file_last_modified = datetime.fromtimestamp(
            stat.st_mtime, tz=timezone.utc
        ).replace(tzinfo=None)
        if playlist.local_folder_path is None:
            playlist.local_folder_path = candidate.folder


def _record_failure(
    db: Database,
    candidate: Union[DownloadCandidate, AlbumCandidate],
    error: str,
    unavailable: bool,
) -> None:
    with db.session() as session:
        if isinstance(candidate, AlbumCandidate):
            album_track = session.get(AlbumTrack, candidate.track_id)
            if album_track is not None and unavailable:
                album_track.tidal_unavailable = True
            return
        track = session.get(Track, candidate.track_id)
        if track is None:
            return
        track.download_status = DownloadStatus.ERROR.value
        track.download_error = error[:2000]
        if unavailable:
            track.tidal_unavailable = True


def convert(source: Path, target_format: str, quality: int, ffmpeg: str) -> Path:
    """Convert ``source`` to ``target_format`` with ffmpeg; delete the original.

    Tags are kept (``-map_metadata 0``), so the ISRC stays in the file.
    """
    extension = f".{target_format.lower().lstrip('.')}"
    if source.suffix.lower() == extension:
        return source
    target = source.with_suffix(extension)
    command: list[str] = [
        ffmpeg,
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-map_metadata",
        "0",
    ]
    if extension == ".mp3":
        command += ["-id3v2_version", "3", "-q:a", str(quality)]
    command.append(str(target))
    result: Any = subprocess.run(  # noqa: S603 - fixed command, no shell
        command, capture_output=True, text=True, check=False
    )
    if result.returncode != 0 or not target.is_file():
        target.unlink(missing_ok=True)
        tail = (result.stderr or "").strip().splitlines()[-3:]
        raise ConversionError(f"ffmpeg failed for {source.name}: {' '.join(tail)}")
    source.unlink()
    return target
