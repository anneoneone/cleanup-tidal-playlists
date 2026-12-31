"""Sync = Refresh → Download → Plan. Apply and Restore are separate steps.

Without Rekordbox (``use_rekordbox`` off, for the other computers a drive is used on),
a sync makes no Plan and copies the albums to the Player too. It leaves the Bandcamp and
Music folders alone: the next sync on the computer with Rekordbox reads them.

Each function runs inside a job (see ``jobs.py``) and records a run, so the
History screen can show what happened and the Plan can be applied later.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import asdict, dataclass
from typing import Any, Optional

from .app import App
from .backups import (
    BackupError,
    BackupInfo,
    create_backup,
    get_backup,
    restore_backup,
)
from .bandcamp.refresh import refresh_bandcamp
from .db import repository as repo
from .db.models import RunKind, RunStatus
from .download.runner import DownloadStats, run_downloads
from .download.tidal_dl import TidalDownloader
from .jobs import JobCancelled, JobContext
from .music.refresh import refresh_music_folder
from .player import PlayerCopyStats, copy_albums, player_problem, sync_playlists
from .rekordbox.applier import ApplyResult, apply_plan
from .rekordbox.connection import RekordboxLocation, planning_copy, require_closed
from .rekordbox.plan import DELETE_GROUP, Plan
from .rekordbox.planner import Planner
from .tidal.albums import AlbumRefreshStats, refresh_albums
from .tidal.client import TidalClient
from .tidal.refresh import refresh_tidal

logger = logging.getLogger(__name__)


class PlanNotFoundError(LookupError):
    """Raised when a run has no Plan to apply."""


class PlanClosedError(RuntimeError):
    """Raised when a Plan was applied already or a newer sync replaced it."""


@dataclass(frozen=True)
class SyncOptions:
    """What a sync should do."""

    playlist: Optional[str] = None
    download: bool = True
    offline: bool = False  # skip Tidal refresh and Download
    full: bool = False  # fetch every Tidal playlist again
    allow_shrink: bool = False


@dataclass(frozen=True)
class SyncOutcome:
    """Result of a sync run."""

    run_id: int
    plan: Optional[Plan]  # None without Rekordbox
    summary: dict[str, Any]


@dataclass(frozen=True)
class ApplyOutcome:
    """Result of an apply run."""

    run_id: int
    result: ApplyResult
    backup: BackupInfo


def sync(app: App, ctx: JobContext, options: SyncOptions) -> SyncOutcome:
    """Refresh the Sources, download missing tracks, sync the Player, build a Plan."""
    settings = app.settings
    with app.db.session() as session:
        run_id = repo.start_run(
            session, RunKind.SYNC, scope=options.playlist, options=asdict(options)
        ).id
    summary: dict[str, Any] = {}
    plan: Optional[Plan] = None
    try:
        ctx.step("Backup")
        backup = create_backup(
            app.home,
            app.db,
            "before refresh",
            keep_full=settings.backups_keep_full,
            keep_db=settings.backups_keep_db,
        )
        summary["backup"] = backup.id
        if not options.offline:
            ctx.step("Refresh Tidal")
            client = TidalClient(app.auth.session())
            tidal = refresh_tidal(
                app.db,
                client,
                ctx,
                options.playlist,
                full=options.full,
                allow_shrink=options.allow_shrink,
            )
            summary["tidal"] = asdict(tidal)
            if options.playlist is None:
                ctx.step("Refresh albums")
                albums = refresh_albums(app.db, client, ctx, full=options.full)
                summary["albums"] = asdict(albums)
            app.auth.persist()
        if settings.use_rekordbox:
            summary |= _refresh_folders(app, ctx, options.playlist)
        if options.download and not options.offline:
            ctx.step("Download")
            summary["download"] = asdict(_download(app, ctx, options.playlist))
        if options.playlist is None:
            summary |= _sync_player(app, ctx)
        if settings.use_rekordbox:
            ctx.step("Plan")
            plan = build_plan(app, options.playlist)
            summary["plan"] = plan.totals()
    except JobCancelled:
        _finish(app, run_id, RunStatus.CANCELLED, summary)
        raise
    except Exception as exc:
        _finish(app, run_id, RunStatus.FAILED, summary, error=str(exc))
        raise
    _finish(app, run_id, RunStatus.SUCCEEDED, summary, plan=plan)
    return SyncOutcome(run_id=run_id, plan=plan, summary=summary)


def _refresh_folders(
    app: App, ctx: JobContext, playlist: Optional[str]
) -> dict[str, Any]:
    settings = app.settings
    ctx.step("Refresh Bandcamp")
    bandcamp = refresh_bandcamp(app.db, settings.bandcamp_folder, ctx, playlist)
    ctx.step("Refresh Music folder")
    music = refresh_music_folder(app.db, settings.music_folder, ctx, playlist)
    return {"bandcamp": asdict(bandcamp), "music": asdict(music)}


def _sync_player(app: App, ctx: JobContext) -> dict[str, Any]:
    settings = app.settings
    summary: dict[str, Any] = {}
    if settings.player_sync_script is not None:
        ctx.step("Player")
        summary["player"] = asdict(
            sync_playlists(settings.player_sync_script, settings.player_folder, ctx)
        )
    if not settings.use_rekordbox and player_problem(settings.player_folder) is None:
        summary["player_albums"] = asdict(copy_albums_to_player(app, ctx))
    return summary


def copy_albums_to_player(app: App, ctx: JobContext) -> PlayerCopyStats:
    """Copy the album files that the Player does not have yet (records no run)."""
    settings = app.settings
    return copy_albums(
        app.db,
        settings.music_folder,
        settings.player_folder,
        ctx,
        tidal_albums_folder=settings.tidal_albums_folder,
        owned_albums_folder=settings.owned_albums_folder,
    )


def refresh_saved_albums(app: App, ctx: JobContext) -> AlbumRefreshStats:
    """Read the saved albums from Tidal, without a sync (records no run)."""
    ctx.step("Refresh albums")
    stats = refresh_albums(app.db, TidalClient(app.auth.session()), ctx)
    app.auth.persist()
    return stats


def download_albums(
    app: App, ctx: JobContext, album_ids: Collection[int]
) -> DownloadStats:
    """Download the missing files of some albums, without a sync (records no run)."""
    ctx.step("Download", album_ids=list(album_ids))
    return _download(app, ctx, album_ids=album_ids)


def build_plan(app: App, playlist: Optional[str] = None) -> Plan:
    """Build a Plan from the current database and library (writes nothing)."""
    location = app.rekordbox()
    planner = Planner(
        app.db,
        app.rules(),
        app.settings.music_folder,
        app.settings.bandcamp_folder,
        app.settings.prune_tracks,
    )
    with planning_copy(location) as copy:
        return planner.build(copy, str(location.db_path), playlist)


def load_plan(app: App, run_id: int) -> Plan:
    """Return the Plan stored with a sync run."""
    with app.db.session() as session:
        run = repo.get_run(session, run_id)
        if run is None or run.plan is None:
            raise PlanNotFoundError(f"Run {run_id} has no plan")
        return Plan.model_validate(run.plan)


def default_groups(plan: Plan) -> set[str]:
    """Return the groups that are selected unless the user changes it.

    Playlist deletions are never selected by default.
    """
    return {
        g.key
        for g in plan.groups
        if g.selected_by_default and g.changes and g.key != DELETE_GROUP
    }


def check_plan_open(app: App, plan_run_id: int) -> None:
    """Raise :class:`PlanClosedError` if the Plan must not be applied any more.

    After an Apply, Rekordbox has changed. After a newer sync, the database has newer
    Source data. Both need a new Plan. A Plan is for the Rekordbox library of one
    computer.
    """
    if not app.settings.use_rekordbox:
        raise PlanClosedError(
            "Rekordbox is turned off on this computer. Apply the Plan on the computer "
            "with your Rekordbox library."
        )
    with app.db.session() as session:
        applied = repo.plan_apply_run(session, plan_run_id)
        newer = repo.newer_sync_run(session, plan_run_id)
    if applied is not None:
        raise PlanClosedError(
            f"This Plan was applied in run {applied}. Run a new sync first."
        )
    if newer is not None:
        raise PlanClosedError(
            f"Run {newer} is a newer sync. Apply its Plan, or run a new sync."
        )


def apply(
    app: App, ctx: JobContext, plan_run_id: int, groups: Optional[set[str]] = None
) -> ApplyOutcome:
    """Back up, then apply the chosen groups of a stored Plan."""
    plan = load_plan(app, plan_run_id)
    check_plan_open(app, plan_run_id)
    selected = default_groups(plan) if groups is None else groups
    with app.db.session() as session:
        run_id = repo.start_run(
            session,
            RunKind.APPLY,
            scope=plan.scope,
            options={"groups": sorted(selected)},
            plan_run_id=plan_run_id,
        ).id
    summary: dict[str, Any] = {}
    try:
        require_closed()
        location = RekordboxLocation(db_path=app.rekordbox().db_path)
        ctx.step("Backup")
        backup = create_backup(
            app.home,
            app.db,
            "before apply",
            location,
            keep_full=app.settings.backups_keep_full,
            keep_db=app.settings.backups_keep_db,
        )
        summary["backup"] = backup.id
        ctx.step("Apply")
        result = apply_plan(app.db, location, plan, selected, ctx)
        summary["groups"] = [asdict(g) for g in result.groups]
        summary["applied"], summary["failed"] = result.applied, result.failed
    except JobCancelled:
        _finish(app, run_id, RunStatus.CANCELLED, summary)
        raise
    except Exception as exc:
        _finish(app, run_id, RunStatus.FAILED, summary, error=str(exc))
        raise
    status = RunStatus.SUCCEEDED if result.failed == 0 else RunStatus.FAILED
    error = f"{result.failed} groups failed" if result.failed else None
    _finish(app, run_id, status, summary, error=error)
    return ApplyOutcome(run_id=run_id, result=result, backup=backup)


def restore(app: App, ctx: JobContext, backup_id: str) -> BackupInfo:
    """Restore a Backup (a Backup of the current state is taken first)."""
    full = get_backup(app.home, backup_id).kind == "full"
    if full and not app.settings.use_rekordbox:
        raise BackupError(
            "This Backup holds a Rekordbox library, and Rekordbox is turned off on "
            "this computer. Restore it on the computer with that library."
        )
    ctx.step("Restore")
    info = restore_backup(
        app.home,
        app.db,
        backup_id,
        keep_full=app.settings.backups_keep_full,
        keep_db=app.settings.backups_keep_db,
    )
    with app.db.session() as session:
        # A Backup taken during a sync holds that sync as "running".
        repo.mark_interrupted_runs(
            session, "Not finished when the restored Backup was taken"
        )
        run = repo.start_run(session, RunKind.RESTORE, scope=backup_id)
        repo.finish_run(
            session, run.id, RunStatus.SUCCEEDED, summary={"backup": backup_id}
        )
    return info


def _download(
    app: App,
    ctx: JobContext,
    playlist: Optional[str] = None,
    album_ids: Optional[Collection[int]] = None,
) -> DownloadStats:
    settings = app.settings

    def make_downloader() -> TidalDownloader:
        return TidalDownloader(
            app.home.tidal_dl_dir,
            app.auth.session(),
            settings.download_quality,
            ctx.abort_event,
        )

    stats = run_downloads(
        app.db,
        settings.music_folder,
        settings.target_format,
        settings.ffmpeg_quality,
        make_downloader,
        ctx,
        playlist,
        album_ids=album_ids,
        tidal_albums_folder=settings.tidal_albums_folder,
    )
    app.auth.persist()
    return stats


def _finish(
    app: App,
    run_id: int,
    status: RunStatus,
    summary: dict[str, Any],
    *,
    plan: Optional[Plan] = None,
    error: Optional[str] = None,
) -> None:
    with app.db.session() as session:
        repo.finish_run(
            session,
            run_id,
            status,
            summary=summary,
            plan=plan.model_dump(mode="json") if plan is not None else None,
            error=error,
        )
