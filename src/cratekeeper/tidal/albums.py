"""Refresh the albums saved on Tidal into the database.

An album keeps its folder for good, and its files stay on disk when it is no longer
saved. Albums share nothing with Playlists, so they never reach Rekordbox.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.engine import Database
from ..db.models import Album, AlbumTrack
from ..jobs import JobContext
from ..music.paths import ARTISTS_DIR, name_key, safe_name
from .client import AlbumNotFoundError, TidalAlbum, TrackListing

logger = logging.getLogger(__name__)

# With the file name (see download/candidates.py), a path on the Player stays below
# Rockbox's limit of 260 bytes.
ARTIST_BYTES = 60
TITLE_BYTES = 80


class AlbumSource(Protocol):
    """What the refresh needs from Tidal (``TidalClient`` or a test fake)."""

    def saved_albums(self) -> list[TidalAlbum]:
        """Return the albums the user saved."""
        ...

    def album_tracks(self, album_id: str) -> TrackListing:
        """Return all tracks of one album."""
        ...


@dataclass
class AlbumRefreshStats:
    """Counters of one album refresh."""

    albums: int = 0
    albums_created: int = 0
    albums_gone: int = 0
    tracks_added: int = 0
    warnings: list[str] = field(default_factory=list)


def refresh_albums(
    db: Database,
    source: AlbumSource,
    ctx: Optional[JobContext] = None,
    *,
    full: bool = False,
) -> AlbumRefreshStats:
    """Read the saved albums into the database.

    Tracks are only fetched for new or incomplete albums, or with ``full``.
    """
    stats = AlbumRefreshStats()
    remote = source.saved_albums()
    for index, item in enumerate(remote, start=1):
        if ctx is not None:
            ctx.check_cancelled()
            ctx.progress(index, len(remote), f"{item.artist} - {item.title}")
        with db.session() as session:
            _refresh_album(session, source, item, full, stats)
        stats.albums += 1

    saved = {item.id for item in remote}
    with db.session() as session:
        for album in session.scalars(select(Album).where(Album.in_tidal.is_(True))):
            if album.tidal_id not in saved:
                album.in_tidal = False
                stats.albums_gone += 1
                logger.info("No longer saved on Tidal: %s", album.folder)
    for warning in stats.warnings:
        logger.warning(warning)
    return stats


def _refresh_album(
    session: Session,
    source: AlbumSource,
    remote: TidalAlbum,
    full: bool,
    stats: AlbumRefreshStats,
) -> None:
    album = session.scalars(select(Album).where(Album.tidal_id == remote.id)).first()
    if album is None:
        album = Album(tidal_id=remote.id, folder=_free_folder(session, remote))
        session.add(album)
        stats.albums_created += 1
    album.artist = remote.artist
    album.title = remote.title
    album.year = remote.year
    album.num_tracks = remote.num_tracks
    album.cover_url = remote.cover_url
    album.in_tidal = True
    if not full and len(album.tracks) == remote.num_tracks:
        return

    try:
        listing = source.album_tracks(remote.id)
    except AlbumNotFoundError:
        stats.warnings.append(f"{remote.artist} - {remote.title}: no longer on Tidal")
        return
    known = {track.tidal_id: track for track in album.tracks}
    listed: list[AlbumTrack] = []
    for position, item in enumerate(listing.tracks, start=1):
        track = known.get(item.id)
        if track is None:
            track = AlbumTrack(tidal_id=item.id)
            known[item.id] = track
            stats.tracks_added += 1
        track.artist = item.artist
        track.title = item.full_title or item.title
        track.volume_number = item.volume_number or 1
        track.track_number = item.track_number or position
        listed.append(track)
    if listing.complete:
        album.tracks = listed  # drops tracks that Tidal replaced by a new ID
    else:
        album.tracks = list(known.values())
        stats.warnings.append(
            f"{remote.artist} - {remote.title}: Tidal listed {len(listing.tracks)} of "
            f"{listing.expected_count} tracks"
        )


def _free_folder(session: Session, remote: TidalAlbum) -> str:
    artist = safe_name(remote.artist, ARTIST_BYTES)
    title = safe_name(remote.title, TITLE_BYTES)
    folder = f"{ARTISTS_DIR}/{artist}/{title}"
    taken = {name_key(used) for used in session.scalars(select(Album.folder))}
    if name_key(folder) in taken:  # e.g. two editions with the same title
        folder = f"{folder} [{remote.id}]"
    return folder
