"""SQLAlchemy models for Cratekeeper's database.

The tables are the ones v1 (tidal-cleanup) used, plus ``runs`` and
``playlist_tracks.in_bandcamp``.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return current UTC time with timezone info.

    This is used as default for timestamp columns to avoid deprecation warnings.
    """
    return datetime.now(timezone.utc)


class DownloadStatus(str, Enum):
    """Track download status for unified sync."""

    NOT_DOWNLOADED = "not_downloaded"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    ERROR = "error"


class PlaylistSyncStatus(str, Enum):
    """Playlist sync status for unified Tidal-Filesystem sync."""

    IN_SYNC = "in_sync"
    NEEDS_DOWNLOAD = "needs_download"
    NEEDS_UPDATE = "needs_update"
    NEEDS_REMOVAL = "needs_removal"
    UNKNOWN = "unknown"


class PlaylistSource(str, Enum):
    """Where a Playlist was first seen."""

    TIDAL = "tidal"
    LOCAL = "local"  # Bandcamp folder (v1 name kept for stored values)


class TrackSyncStatus(str, Enum):
    """PlaylistTrack sync status for unified sync."""

    SYNCED = "synced"
    NEEDS_MOVE = "needs_move"
    NEEDS_REMOVAL = "needs_removal"
    UNKNOWN = "unknown"


class Base(DeclarativeBase):
    """Base class for all database models."""

    pass


class Track(Base):
    """Represents a music track across Tidal, local files, and Rekordbox."""

    __tablename__ = "tracks"

    # Primary key
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Tidal identifiers
    tidal_id: Mapped[Optional[str]] = mapped_column(
        String(255), unique=True, nullable=True, index=True
    )

    # Track metadata (basic)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    artist: Mapped[str] = mapped_column(String(500), nullable=False)
    album: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    album_artist: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    genre: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    duration: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # seconds
    isrc: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )  # International Standard Recording Code

    # Tidal-specific metadata
    track_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    volume_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    explicit: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    popularity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    copyright: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tidal_release_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    audio_quality: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True
    )  # e.g., 'HI_RES', 'LOSSLESS'
    audio_modes: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True
    )  # e.g., 'STEREO', 'DOLBY_ATMOS'
    version: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True
    )  # e.g., 'Radio Edit', 'Remix'

    # Album metadata (for quick access without joining)
    album_upc: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True
    )  # Universal Product Code
    album_release_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    album_cover_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True
    )  # Tidal cover image URL

    # Computed fields for matching
    normalized_name: Mapped[str] = mapped_column(
        String(1000), nullable=False, index=True
    )

    # File information
    file_paths: Mapped[Optional[List[str]]] = mapped_column(
        JSON, nullable=True
    )  # Relative file paths for each playlist copy
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    file_format: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    file_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )  # SHA256 hash
    file_last_modified: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )

    # Download state (unified sync)
    download_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=DownloadStatus.NOT_DOWNLOADED.value,
        index=True,
    )  # Enum: not_downloaded, downloading, downloaded, error
    download_error: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )  # Error message if download failed
    downloaded_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # When file was successfully downloaded
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # Last integrity verification
    tidal_unavailable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )  # Track is unavailable in Tidal (404 error)

    # Rekordbox integration
    rekordbox_content_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )
    last_seen_in_tidal: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )

    # Relationships
    playlist_tracks: Mapped[List["PlaylistTrack"]] = relationship(
        "PlaylistTrack", back_populates="track", cascade="all, delete-orphan"
    )

    # Indexes
    __table_args__ = (
        Index("idx_artist_title", "artist", "title"),
        Index("idx_normalized_name", "normalized_name"),
    )

    def __repr__(self) -> str:
        """String representation of Track."""
        return f"<Track(id={self.id}, title='{self.title}', artist='{self.artist}')>"


class Playlist(Base):
    """Represents a playlist across Tidal, local files, and Rekordbox."""

    __tablename__ = "playlists"

    # Primary key
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Tidal identifiers
    tidal_id: Mapped[Optional[str]] = mapped_column(
        String(255), unique=True, nullable=True, index=True
    )

    # Playlist source: tidal or local
    source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=PlaylistSource.TIDAL.value,
        index=True,
    )  # Enum: tidal (from Tidal API), local (local-only custom playlist)

    # Playlist metadata
    name: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Tidal-specific playlist metadata
    creator_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    creator_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    duration: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )  # Total duration in seconds
    num_tracks: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    num_videos: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    popularity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    public: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    picture_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True
    )  # Tidal playlist image URL
    square_picture_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True
    )
    created: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # When created in Tidal
    last_updated: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # When last updated in Tidal
    last_item_added_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    share_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    listen_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # Local mapping
    local_folder_path: Mapped[Optional[str]] = mapped_column(
        String(1000), nullable=True
    )  # Filesystem location: mp3/Playlists/{sanitized_name}/

    # Rekordbox integration
    rekordbox_playlist_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )

    # True while the playlist exists on Tidal (set by each full Tidal refresh)
    in_tidal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    # Sync state (unified Tidal-Filesystem sync)
    sync_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=PlaylistSyncStatus.UNKNOWN.value,
        index=True,
    )  # Enum: in_sync, needs_download, needs_update, needs_removal, unknown
    last_updated_tidal: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # When playlist was last modified in Tidal (from API)
    last_synced_filesystem: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # When we last synced this playlist to filesystem

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_seen_in_tidal: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )

    # Metadata (cached counts)
    track_count_tidal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    track_count_local: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    track_count_rekordbox: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )

    # Relationships
    playlist_tracks: Mapped[List["PlaylistTrack"]] = relationship(
        "PlaylistTrack", back_populates="playlist", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        """String representation of Playlist."""
        return (
            f"<Playlist(id={self.id}, name='{self.name}', tidal_id='{self.tidal_id}')>"
        )


class PlaylistTrack(Base):
    """Many-to-many relationship between playlists and tracks."""

    __tablename__ = "playlist_tracks"

    # Primary key
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Foreign keys
    playlist_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("playlists.id", ondelete="CASCADE"), nullable=False
    )
    track_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False
    )

    # Ordering
    position: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )  # Track position in playlist (Tidal order)

    # Source tracking (see CONTEXT.md: Rekordbox membership)
    in_tidal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Local track: file in the Playlist's Music folder dir, matching no Tidal track
    in_local: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    in_bandcamp: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    in_rekordbox: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Sync status (unified sync)
    sync_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=TrackSyncStatus.UNKNOWN.value,
        index=True,
    )  # Enum: synced, needs_move, needs_removal, unknown
    synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )  # When this playlist-track relationship was last synced to filesystem

    # Timestamps
    added_to_tidal: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    added_to_local: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    added_to_rekordbox: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    removed_from_tidal: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )

    # Metadata
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    # Relationships
    playlist: Mapped["Playlist"] = relationship(
        "Playlist", back_populates="playlist_tracks"
    )
    track: Mapped["Track"] = relationship("Track", back_populates="playlist_tracks")

    # Constraints and indexes
    __table_args__ = (
        UniqueConstraint("playlist_id", "track_id", name="uq_playlist_track"),
        Index("idx_playlist", "playlist_id"),
        Index("idx_track", "track_id"),
        Index("idx_sync_state", "in_tidal", "in_local", "in_rekordbox"),
    )

    def __repr__(self) -> str:
        """String representation of PlaylistTrack."""
        return (
            f"<PlaylistTrack(id={self.id}, playlist_id={self.playlist_id}, "
            f"track_id={self.track_id}, position={self.position})>"
        )


class SyncOperation(Base):
    """Represents a sync operation or pending action."""

    __tablename__ = "sync_operations"

    # Primary key
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Operation type and status
    operation_type: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )  # 'snapshot', 'download', 'sync_rekordbox', 'cleanup'
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True
    )  # 'pending', 'running', 'completed', 'failed'

    # Target information
    playlist_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("playlists.id", ondelete="CASCADE"), nullable=True
    )
    track_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("tracks.id", ondelete="CASCADE"), nullable=True
    )

    # Operation details
    action: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True
    )  # 'add', 'remove', 'update', 'move'
    source: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )  # 'tidal', 'local', 'rekordbox'
    target: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True
    )  # 'tidal', 'local', 'rekordbox'

    # Results
    details: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )  # JSON with operation details
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Relationships
    playlist: Mapped[Optional["Playlist"]] = relationship("Playlist")
    track: Mapped[Optional["Track"]] = relationship("Track")

    def __repr__(self) -> str:
        """String representation of SyncOperation."""
        return (
            f"<SyncOperation(id={self.id}, type='{self.operation_type}', "
            f"status='{self.status}')>"
        )


class SyncSnapshot(Base):
    """Represents a point-in-time snapshot of sync state."""

    __tablename__ = "sync_snapshots"

    # Primary key
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Snapshot details
    snapshot_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # 'tidal', 'local', 'rekordbox'
    snapshot_data: Mapped[str] = mapped_column(
        Text, nullable=False
    )  # JSON dump of state

    # Statistics
    playlist_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    track_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Timestamp
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now
    )

    # Indexes
    __table_args__ = (Index("idx_type_created", "snapshot_type", "created_at"),)

    def __repr__(self) -> str:
        """String representation of SyncSnapshot."""
        return (
            f"<SyncSnapshot(id={self.id}, type='{self.snapshot_type}', "
            f"created_at='{self.created_at}')>"
        )


class RekordboxFolder(Base):
    """Tracks Rekordbox folder IDs to avoid recreating them on every sync."""

    __tablename__ = "rekordbox_folders"

    # Primary key
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Folder path (e.g., "Genre/House/Archived")
    folder_path: Mapped[str] = mapped_column(
        String(500), unique=True, nullable=False, index=True
    )

    # Rekordbox folder ID
    rekordbox_folder_id: Mapped[str] = mapped_column(String(255), nullable=False)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    def __repr__(self) -> str:
        """String representation of RekordboxFolder."""
        return (
            f"<RekordboxFolder(id={self.id}, path='{self.folder_path}', "
            f"rekordbox_id='{self.rekordbox_folder_id}')>"
        )


class RunKind(str, Enum):
    """What a run did."""

    SYNC = "sync"  # Refresh, Download and Plan
    APPLY = "apply"
    RESTORE = "restore"


class RunStatus(str, Enum):
    """Outcome of a run."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Run(Base):
    """One sync, apply or restore.

    A sync run stores its Plan.
    """

    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    scope: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    options: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, index=True
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    summary: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    plan: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    plan_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        """String representation of Run."""
        return f"<Run(id={self.id}, kind='{self.kind}', status='{self.status}')>"


class Stick(Base):
    """A USB stick with a Rekordbox export, as of its last scan."""

    __tablename__ = "sticks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Volume UUID, or "name:<volume name>" when the system has none
    volume_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    scanned_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    tracks_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tracks_matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    def __repr__(self) -> str:
        """String representation of Stick."""
        return f"<Stick(id={self.id}, name='{self.name}')>"


class StickTrack(Base):
    """A Track found on a USB stick in its last scan."""

    __tablename__ = "stick_tracks"

    stick_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sticks.id", ondelete="CASCADE"), primary_key=True
    )
    track_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tracks.id", ondelete="CASCADE"), primary_key=True
    )

    __table_args__ = (Index("idx_stick_track", "track_id"),)


class StickPlaylist(Base):
    """A playlist on a USB stick, as of the stick's last scan."""

    __tablename__ = "stick_playlists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stick_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sticks.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Folder names from the top, e.g. ["Genre", "House", "Archived"]
    folder: Mapped[List[str]] = mapped_column(JSON, nullable=False)
    # The Playlist with this Rekordbox name and folder, found in the scan
    playlist_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("playlists.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        Index("idx_stick_playlist_stick", "stick_id"),
        Index("idx_stick_playlist_playlist", "playlist_id"),
    )

    def __repr__(self) -> str:
        """String representation of StickPlaylist."""
        return f"<StickPlaylist(id={self.id}, name='{self.name}')>"


class StickPlaylistTrack(Base):
    """A Track in a playlist on a USB stick."""

    __tablename__ = "stick_playlist_tracks"

    stick_playlist_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stick_playlists.id", ondelete="CASCADE"), primary_key=True
    )
    track_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tracks.id", ondelete="CASCADE"), primary_key=True
    )

    __table_args__ = (Index("idx_stick_playlist_track", "track_id"),)


class Album(Base):
    """An album saved on Tidal.

    Albums are kept apart from Playlists and Tracks: they never reach Rekordbox.
    """

    __tablename__ = "albums"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tidal_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    artist: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    num_tracks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cover_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Stored form, ``Artists/…`` (see music/paths.py); never changes (keeps the files)
    folder: Mapped[str] = mapped_column(String(1000), unique=True, nullable=False)
    # True while the album is saved on Tidal
    in_tidal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    tracks: Mapped[List["AlbumTrack"]] = relationship(
        "AlbumTrack",
        back_populates="album",
        cascade="all, delete-orphan",
        order_by="AlbumTrack.volume_number, AlbumTrack.track_number",
    )

    def __repr__(self) -> str:
        """String representation of Album."""
        return f"<Album(id={self.id}, artist='{self.artist}', title='{self.title}')>"


class AlbumTrack(Base):
    """A track of a saved album, with its own file."""

    __tablename__ = "album_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    album_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("albums.id", ondelete="CASCADE"), nullable=False
    )
    tidal_id: Mapped[str] = mapped_column(String(255), nullable=False)
    artist: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    volume_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    track_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Stored form, ``Artists/…`` (see music/paths.py)
    file_path: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    tidal_unavailable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    album: Mapped["Album"] = relationship("Album", back_populates="tracks")

    __table_args__ = (
        UniqueConstraint("album_id", "tidal_id", name="uq_album_track"),
        Index("idx_album_track_album", "album_id"),
    )

    def __repr__(self) -> str:
        """String representation of AlbumTrack."""
        return f"<AlbumTrack(id={self.id}, title='{self.title}')>"
