"""Which Tidal tracks and album tracks need a Download, and into which folder."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import repository as repo
from ..db.models import Album, AlbumTrack, Playlist, PlaylistTrack, Track
from ..music.paths import (
    AUDIO_EXTENSIONS,
    PLAYLISTS_DIR,
    album_path,
    first_existing_file,
    nfc,
    safe_name,
)

_UNSAFE = re.compile(r"[/:\x00]")
STEM_BYTES = 80  # keeps paths on the Player short enough (see tidal/albums.py)


@dataclass(frozen=True)
class DownloadCandidate:
    """One Tidal track without a file, and the playlist folder it goes into."""

    track_id: int
    tidal_id: str
    artist: str
    title: str
    playlist_id: int
    playlist_name: str
    folder: str  # stored form, relative to the Music folder


@dataclass(frozen=True)
class AlbumCandidate:
    """One album track without a file."""

    track_id: int
    album_id: int
    tidal_id: str
    artist: str
    title: str
    folder: str  # stored form, ``Artists/…``
    stem: str  # file name without extension


def folder_name(playlist_name: str) -> str:
    """Return a safe folder name for a new playlist (keeps emojis)."""
    cleaned = _UNSAFE.sub("-", nfc(playlist_name)).strip().strip(".")
    return cleaned or "Playlist"


def playlist_folder(playlist: Playlist) -> str:
    """Return the playlist's folder (stored form), choosing one if it has none."""
    return playlist.local_folder_path or f"{PLAYLISTS_DIR}/{folder_name(playlist.name)}"


def find_candidates(
    session: Session, music_folder: Path, playlist_name: Optional[str] = None
) -> list[DownloadCandidate]:
    """Return Tidal tracks currently in a Tidal playlist that have no file anywhere.

    A track in several playlists is downloaded once, into the first playlist's folder
    (by playlist ID).
    """
    stmt = (
        select(PlaylistTrack, Track, Playlist)
        .join(Track, Track.id == PlaylistTrack.track_id)
        .join(Playlist, Playlist.id == PlaylistTrack.playlist_id)
        .where(
            PlaylistTrack.in_tidal.is_(True),
            Track.tidal_id.is_not(None),
            Track.tidal_unavailable.is_(False),
        )
        .order_by(Playlist.id, PlaylistTrack.position)
    )
    key = repo.name_key(playlist_name) if playlist_name else None
    seen: set[int] = set()
    result: list[DownloadCandidate] = []
    for _row, track, playlist in session.execute(stmt):
        if track.id in seen:
            continue
        if key is not None and repo.name_key(playlist.name) != key:
            continue
        seen.add(track.id)
        if first_existing_file(track.file_paths, music_folder) is not None:
            continue
        result.append(
            DownloadCandidate(
                track_id=track.id,
                tidal_id=str(track.tidal_id),
                artist=track.artist,
                title=track.title,
                playlist_id=playlist.id,
                playlist_name=playlist.name,
                folder=playlist_folder(playlist),
            )
        )
    return result


def find_album_candidates(
    session: Session, albums_root: Path, album_ids: Optional[Collection[int]] = None
) -> list[AlbumCandidate]:
    """Return tracks of saved albums (all, or only ``album_ids``) that have no file.

    A file that is already in the album folder is recorded instead, so restoring an
    older Backup does not download it again.
    """
    stmt = (
        select(Album)
        .where(Album.in_tidal.is_(True))
        .order_by(Album.artist, Album.year, Album.title)
    )
    if album_ids is not None:
        stmt = stmt.where(Album.id.in_(album_ids))
    result: list[AlbumCandidate] = []
    for album in session.scalars(stmt):
        several_volumes = any(track.volume_number > 1 for track in album.tracks)
        for track in album.tracks:
            stem = album_file_stem(track, several_volumes)
            paths = [f"{album.folder}/{stem}{ext}" for ext in AUDIO_EXTENSIONS]
            if track.file_path:
                paths.insert(0, track.file_path)
            found = next(
                (p for p in paths if album_path(p, albums_root).is_file()), None
            )
            if found is not None:
                track.file_path = found
            elif not track.tidal_unavailable:
                result.append(
                    AlbumCandidate(
                        track_id=track.id,
                        album_id=album.id,
                        tidal_id=track.tidal_id,
                        artist=track.artist,
                        title=track.title,
                        folder=album.folder,
                        stem=stem,
                    )
                )
    return result


def album_file_stem(track: AlbumTrack, several_volumes: bool) -> str:
    """Return ``03 - Title``, or ``2-03 - Title`` when the album has more volumes."""
    volume = f"{track.volume_number}-" if several_volumes else ""
    return safe_name(f"{volume}{track.track_number:02d} - {track.title}", STEM_BYTES)
