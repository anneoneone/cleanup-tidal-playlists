"""Turn database rows and core objects into API models."""

from __future__ import annotations

import shutil
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import __version__
from ..app import App
from ..backups import BackupInfo
from ..db import repository as repo
from ..db.models import (
    Album,
    Playlist,
    PlaylistTrack,
    Run,
    RunKind,
    Stick,
    StickPlaylist,
    StickPlaylistTrack,
    Track,
)
from ..download.runner import DownloadStats
from ..download.tidal_dl import downloader_available
from ..jobs import Job
from ..migrate import v1_db_path
from ..music.paths import (
    album_path,
    first_existing_file,
    music_folder_problem,
    tidal_albums_root,
)
from ..player import (
    PlayerCopyStats,
    album_file_on_player,
    owned_files,
    player_problem,
)
from ..rekordbox.connection import RekordboxError, rekordbox_running
from ..rekordbox.naming import NameRules, added_date
from ..rekordbox.planner import is_vanished
from ..sticks import scan
from ..tidal.albums import AlbumRefreshStats
from .schemas import (
    AlbumOut,
    AlbumsOut,
    BackupOut,
    Check,
    JobOut,
    PlaylistDetailOut,
    PlaylistOut,
    RunOut,
    Source,
    StatusOut,
    StickOut,
    TargetState,
    TrackOut,
    TrackStickOut,
)


def run_out(run: Run) -> RunOut:
    """Convert a run (plan is not included; see ``/api/plans``)."""
    totals: Optional[dict[str, int]] = None
    if run.plan is not None:
        totals = {}
        for group in run.plan.get("groups", []):
            for change in group.get("changes", []):
                totals[change["kind"]] = totals.get(change["kind"], 0) + 1
    return RunOut(
        id=run.id,
        kind=run.kind,
        status=run.status,
        scope=run.scope,
        started_at=run.started_at,
        finished_at=run.finished_at,
        error=run.error,
        plan_run_id=run.plan_run_id,
        has_plan=run.plan is not None,
        totals=totals,
        summary=run.summary,
    )


def job_out(job: Job) -> JobOut:
    """Convert a job, with a small summary of its result."""
    snapshot = job.snapshot()
    return JobOut(**snapshot, result=job_result(job.result))


def job_result(result: Any) -> Optional[dict[str, Any]]:
    """Summarize what a job returned (sync, apply, restore or an album job)."""
    if result is None:
        return None
    if isinstance(result, BackupInfo):
        return {"backup": result.id}
    if isinstance(result, (AlbumRefreshStats, DownloadStats, PlayerCopyStats)):
        return asdict(result)
    data: dict[str, Any] = {"run_id": getattr(result, "run_id", None)}
    apply_result = getattr(result, "result", None)
    if apply_result is not None:
        data["applied"] = apply_result.applied
        data["failed"] = apply_result.failed
        data["backup"] = result.backup.id
    plan = getattr(result, "plan", None)
    if plan is not None:
        data["empty"] = plan.is_empty
    return data


def backup_out(info: BackupInfo) -> BackupOut:
    """Convert a Backup."""
    return BackupOut(**asdict(info))


def status_out(app: App) -> StatusOut:
    """Build the dashboard status."""
    settings = app.settings
    with app.db.session() as session:
        problem = music_folder_problem(
            settings.music_folder, repo.stores_music_files(session)
        )
    checks = [
        Check(
            key="music_folder",
            label="Music folder",
            ok=problem is None,
            detail=problem or str(settings.music_folder),
        )
    ]
    for key, label, folder in (
        ("tidal_albums_folder", "Tidal albums folder", settings.tidal_albums_folder),
        ("owned_albums_folder", "Owned albums folder", settings.owned_albums_folder),
        ("bandcamp_folder", "Bandcamp folder", settings.bandcamp_folder),
    ):
        if folder is not None:
            checks.append(
                Check(key=key, label=label, ok=folder.is_dir(), detail=str(folder))
            )
    try:
        checks.append(
            Check(
                key="rekordbox_library",
                label="Rekordbox library",
                ok=True,
                detail=str(app.rekordbox().db_path),
            )
        )
    except RekordboxError as exc:
        checks.append(
            Check(
                key="rekordbox_library",
                label="Rekordbox library",
                ok=False,
                detail=str(exc),
            )
        )
    running = rekordbox_running()
    checks += [
        Check(
            key="rekordbox_app",
            label="Rekordbox app",
            ok=None,
            detail="running (close it before Apply)" if running else "closed",
        ),
        Check(
            key="tidal_login",
            label="Tidal login",
            ok=app.auth.has_stored_login(),
            detail="stored" if app.auth.has_stored_login() else "not logged in",
        ),
        Check(
            key="downloader",
            label="Downloader",
            ok=downloader_available(),
            detail=(
                "tidal-dl-ng installed"
                if downloader_available()
                else "tidal-dl-ng not installed"
            ),
        ),
        Check(
            key="ffmpeg",
            label="ffmpeg",
            ok=shutil.which("ffmpeg") is not None,
            detail=shutil.which("ffmpeg") or "not found",
        ),
    ]
    with app.db.session() as session:
        counts = repo.library_counts(session)
        last_sync = repo.latest_run(session, RunKind.SYNC)
        last_apply = repo.latest_run(session, RunKind.APPLY)
        result = StatusOut(
            version=__version__,
            home=str(app.home.root),
            checks=checks,
            counts=counts,
            last_sync=run_out(last_sync) if last_sync else None,
            last_apply=run_out(last_apply) if last_apply else None,
            rekordbox_running=running,
            v1_import_available=counts["playlists"] == 0 and v1_db_path().is_file(),
        )
    job = app.runner.current()
    if job is not None:
        result.current_job = job_out(job)
    return result


def _load_rows(
    session: Session, playlist_ids: Optional[list[int]] = None
) -> dict[int, list[tuple[PlaylistTrack, Track]]]:
    stmt = select(PlaylistTrack, Track).join(Track, Track.id == PlaylistTrack.track_id)
    if playlist_ids is not None:
        stmt = stmt.where(PlaylistTrack.playlist_id.in_(playlist_ids))
    rows: dict[int, list[tuple[PlaylistTrack, Track]]] = defaultdict(list)
    for row, track in session.execute(stmt):
        rows[row.playlist_id].append((row, track))
    return rows


@dataclass(frozen=True)
class TrackState:
    """Where one Playlist track stands: its Sources, its file, Rekordbox, sticks."""

    sources: list[Source]
    download: TargetState
    rekordbox: TargetState
    sticks: list[TrackStickOut] = field(default_factory=list)


def row_sources(row: PlaylistTrack, track: Track) -> list[Source]:
    """Return the Sources that have this track in the row's Playlist.

    A track with a Tidal ID is never a Library track, even if v1 data says so.
    """
    sources: list[Source] = []
    if row.in_tidal:
        sources.append("tidal")
    if row.in_bandcamp:
        sources.append("bandcamp")
    if row.in_local and track.tidal_id is None:
        sources.append("library")
    return sources


def track_state(
    row: PlaylistTrack,
    track: Track,
    has_file: bool,
    sticks: Sequence[tuple[int, str]] = (),
) -> TrackState:
    """Work out the Sources and target states of one Playlist track.

    ``sticks`` are the (ID, name) of the USB sticks whose copy of the Playlist holds
    the track.
    """
    sources = row_sources(row, track)
    wanted = bool(sources)
    download: TargetState
    if has_file:
        download = "present" if wanted else "unsynced"
    elif wanted and (track.download_status == "downloaded" or row.in_rekordbox):
        download = "missing"
    else:
        download = "absent"
    rekordbox: TargetState = "absent"
    if row.in_rekordbox:
        rekordbox = "present" if wanted else "unsynced"
    on_sticks = [
        TrackStickOut(id=i, name=name, state="present" if wanted else "unsynced")
        for i, name in sticks
    ]
    return TrackState(
        sources=sources, download=download, rekordbox=rekordbox, sticks=on_sticks
    )


@dataclass
class FileCheck:
    """Finds the file of a track: on disk, or from its stored paths.

    Stored paths are used when the Music folder can't be read (``problem``), so an
    unplugged drive doesn't make every file look missing.
    """

    music_folder: Path
    problem: Optional[str] = None
    _found: dict[int, Optional[Path]] = field(default_factory=dict)

    def file(self, track: Track) -> Optional[Path]:
        """Return the track's file, or ``None``."""
        if track.id not in self._found:
            self._found[track.id] = self._find(track)
        return self._found[track.id]

    def _find(self, track: Track) -> Optional[Path]:
        if self.problem is None:
            return first_existing_file(track.file_paths, self.music_folder)
        # Shown as stored: joined to a wrong Music folder it would be wrong too
        stored = track.file_paths or []
        return Path(stored[0]) if stored else None


def file_check(app: App, session: Session) -> FileCheck:
    """Return the file check for the current Music folder."""
    music = app.settings.music_folder
    return FileCheck(
        music, music_folder_problem(music, repo.stores_music_files(session))
    )


def playlist_out(
    playlist: Playlist,
    rows: list[tuple[PlaylistTrack, Track]],
    rules: NameRules,
    states: Sequence[TrackState],
) -> PlaylistOut:
    """Convert a Playlist with counts; ``states`` belong to ``rows``, in order."""
    sources: list[Source] = []
    if playlist.in_tidal:
        sources.append("tidal")
    other: tuple[Source, ...] = ("bandcamp", "library")
    sources += [src for src in other if any(src in s.sources for s in states)]
    tags = rules.parse(playlist.name)

    def count(test: Callable[[TrackState], bool]) -> int:
        return sum(1 for s in states if test(s))

    return PlaylistOut(
        id=playlist.id,
        name=playlist.name,
        sources=sources,
        gone=is_vanished(playlist, [r for r, _ in rows]),
        folder=rules.folder_path(tags),
        rekordbox_name=rules.rekordbox_name(tags),
        in_rekordbox=playlist.rekordbox_playlist_id is not None,
        tracks_total=len(states),
        tracks_tidal=count(lambda s: "tidal" in s.sources),
        tracks_bandcamp=count(lambda s: "bandcamp" in s.sources),
        tracks_library=count(lambda s: "library" in s.sources),
        tracks_with_file=count(lambda s: s.download == "present"),
        tracks_to_download=count(lambda s: bool(s.sources) and s.download == "absent"),
        tracks_missing=count(lambda s: s.download == "missing"),
        tracks_in_rekordbox=count(lambda s: s.rekordbox == "present"),
        tracks_not_in_rekordbox=count(
            lambda s: bool(s.sources) and s.rekordbox == "absent"
        ),
        tracks_unsynced=count(lambda s: "unsynced" in (s.download, s.rekordbox)),
        last_synced_at=playlist.last_synced_at,
    )


def playlists_out(app: App) -> list[PlaylistOut]:
    """Return all Playlists with counts."""
    rules = app.rules()
    with app.db.session() as session:
        files = file_check(app, session)
        rows = _load_rows(session)
        result = []
        for playlist in repo.all_playlists(session):
            own = rows.get(playlist.id, [])
            states = [track_state(r, t, files.file(t) is not None) for r, t in own]
            result.append(playlist_out(playlist, own, rules, states))
        return result


def playlist_detail_out(app: App, playlist_id: int) -> Optional[PlaylistDetailOut]:
    """Return one Playlist with its Tracks."""
    rules = app.rules()
    with app.db.session() as session:
        playlist = session.get(Playlist, playlist_id)
        if playlist is None:
            return None
        files = file_check(app, session)
        rows = _load_rows(session, [playlist_id]).get(playlist_id, [])
        sticks = _sticks_by_track(session, playlist_id)
        paths = [files.file(track) for _, track in rows]
        states = [
            track_state(row, track, path is not None, sticks.get(track.id, ()))
            for (row, track), path in zip(rows, paths, strict=True)
        ]
        base = playlist_out(playlist, rows, rules, states)
        tracks = []
        for (row, track), path, state in zip(rows, paths, states, strict=True):
            tracks.append(
                TrackOut(
                    id=track.id,
                    title=track.title,
                    artist=track.artist,
                    album=track.album,
                    version=track.version,
                    isrc=track.isrc,
                    position=row.position,
                    added_at=added_date(
                        row.added_to_tidal, row.added_to_local, track.created_at
                    ),
                    sources=state.sources,
                    tidal_track=track.tidal_id is not None,
                    removed_from_tidal=row.removed_from_tidal,
                    download=state.download,
                    rekordbox=state.rekordbox,
                    sticks=state.sticks,
                    file_path=str(path) if path else None,
                    download_status=track.download_status,
                    download_error=track.download_error,
                    tidal_unavailable=track.tidal_unavailable,
                )
            )
        tracks.sort(key=lambda t: (t.added_at is None, t.added_at, t.id))
        return PlaylistDetailOut(
            **base.model_dump(), tracks=tracks, files_problem=files.problem
        )


def albums_out(app: App) -> AlbumsOut:
    """Return all albums, sorted by artist and year."""
    settings, player = app.settings, app.settings.player_folder
    root = tidal_albums_root(settings.music_folder, settings.tidal_albums_folder)
    problem = player_problem(player)
    albums = []
    with app.db.session() as session:
        for album in session.scalars(
            select(Album).order_by(func.lower(Album.artist), Album.year, Album.title)
        ):
            files = [track.file_path for track in album.tracks if track.file_path]
            missing = [
                track
                for track in album.tracks
                if not track.file_path
                or not album_path(track.file_path, root).is_file()
            ]
            on_player = 0
            if player is not None and problem is None:
                on_player = sum(
                    album_file_on_player(player, path).is_file() for path in files
                )
            albums.append(
                AlbumOut(
                    id=album.id,
                    title=album.title,
                    artist=album.artist,
                    year=album.year,
                    cover_url=album.cover_url,
                    saved=album.in_tidal,
                    folder=str(album_path(album.folder, root)),
                    tracks_total=album.num_tracks,
                    tracks_with_file=len(album.tracks) - len(missing),
                    tracks_unavailable=sum(
                        track.tidal_unavailable for track in album.tracks
                    ),
                    tracks_to_download=(
                        sum(not track.tidal_unavailable for track in missing)
                        if album.in_tidal
                        else 0
                    ),
                    tracks_on_player=on_player,
                )
            )
    owned: list[Path] = []
    if settings.owned_albums_folder is not None and player is not None:
        owned = list(owned_files(settings.owned_albums_folder, player).values())
    return AlbumsOut(
        albums=albums,
        owned_files=len(owned),
        owned_files_on_player=(
            sum(path.is_file() for path in owned) if problem is None else 0
        ),
        player_folder=str(player) if player is not None else None,
        player_problem=problem,
    )


def _sticks_by_track(
    session: Session, playlist_id: int
) -> dict[int, list[tuple[int, str]]]:
    """Return the sticks (ID, name) whose copy of a Playlist holds each Track."""
    stmt = (
        select(StickPlaylistTrack.track_id, Stick.id, Stick.name)
        .join(StickPlaylist, StickPlaylist.id == StickPlaylistTrack.stick_playlist_id)
        .join(Stick, Stick.id == StickPlaylist.stick_id)
        .where(StickPlaylist.playlist_id == playlist_id)
        .order_by(Stick.name, Stick.id)
    )
    found: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for track_id, stick_id, name in session.execute(stmt):
        found[track_id].append((stick_id, name))
    return found


def _mounted_volume_ids() -> set[str]:
    found = set()
    for stick in scan.find_sticks():
        try:
            found.add(scan.volume_id(stick.mount))
        except scan.VolumeIdError:
            continue
    return found


def sticks_out(app: App) -> list[StickOut]:
    """Return every known USB stick and whether it is mounted now."""
    mounted = _mounted_volume_ids()
    with app.db.session() as session:
        sticks = session.scalars(select(Stick).order_by(Stick.name, Stick.id)).all()
        counts = {
            stick_id: (total, matched)
            for stick_id, total, matched in session.execute(
                select(
                    StickPlaylist.stick_id,
                    func.count(),
                    func.count(StickPlaylist.playlist_id),
                ).group_by(StickPlaylist.stick_id)
            )
        }
        return [
            StickOut(
                id=s.id,
                name=s.name,
                mounted=s.volume_id in mounted,
                scanned_at=s.scanned_at,
                tracks_total=s.tracks_total,
                tracks_matched=s.tracks_matched,
                playlists_total=counts.get(s.id, (0, 0))[0],
                playlists_matched=counts.get(s.id, (0, 0))[1],
            )
            for s in sticks
        ]
