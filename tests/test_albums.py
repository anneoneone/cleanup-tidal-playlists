import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from tidalapi.exceptions import ObjectNotFound

import cratekeeper.download.runner as runner_module
import cratekeeper.pipeline as pipeline
import cratekeeper.player as player_module
from cratekeeper.api.app import create_app
from cratekeeper.app import App
from cratekeeper.db import (
    Album,
    AlbumTrack,
    Database,
    Playlist,
    PlaylistTrack,
    Track,
)
from cratekeeper.download.runner import DownloadStats, run_downloads
from cratekeeper.download.tidal_dl import TrackUnavailableError
from cratekeeper.jobs import Job, JobCancelled, JobContext
from cratekeeper.music.paths import FolderMissingError, safe_name
from cratekeeper.player import PlayerError, copy_albums, sync_playlists
from cratekeeper.tidal.albums import refresh_albums
from cratekeeper.tidal.client import (
    TidalAlbum,
    TidalClient,
    TidalTrack,
    TrackListing,
    to_album,
)

COVER = "https://resources.tidal.com/images/ab/cd/160x160.jpg"
LP = TidalAlbum(
    id="1",
    title="Kid A: Live?",
    artist="AC/DC",
    year=2000,
    num_tracks=2,
    cover_url=COVER,
)


def song(number: int, title: str, volume: int = 1) -> TidalTrack:
    return TidalTrack(
        id=f"{volume}{number}",
        title=title,
        artist="AC/DC",
        track_number=number,
        volume_number=volume,
    )


class FakeAlbums:
    def __init__(self) -> None:
        self.albums = [LP]
        self.tracks = {"1": [song(1, "One"), song(2, "Two")]}
        self.fetched: list[str] = []

    def saved_albums(self) -> list[TidalAlbum]:
        return self.albums

    def album_tracks(self, album_id: str) -> TrackListing:
        self.fetched.append(album_id)
        expected = next(a.num_tracks for a in self.albums if a.id == album_id)
        return TrackListing(tracks=self.tracks[album_id], expected_count=expected)


class FakeDownloader:
    """Writes the target format and names files like tidal-dl-ng."""

    def __init__(self, gone: str = "") -> None:
        self.gone = gone
        self.calls: list[str] = []

    def download(self, tidal_id: str, target_dir: Path) -> Path:
        self.calls.append(tidal_id)
        if tidal_id == self.gone:
            raise TrackUnavailableError("404")
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / "AC-DC - Same Name.mp3"
        path.write_bytes(tidal_id.encode())
        return path


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "ck.db")
    database.prepare()
    return database


@pytest.fixture
def music(tmp_path: Path) -> Path:
    folder = tmp_path / "music"
    folder.mkdir()
    return folder


@pytest.fixture
def card(tmp_path: Path) -> Path:
    folder = tmp_path / "card"
    (folder / ".rockbox").mkdir(parents=True)
    return folder


@pytest.fixture
def ctx() -> JobContext:
    return JobContext(Job("test"))


@pytest.fixture(autouse=True)
def ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ffmpeg findable; the fake downloads need no conversion."""
    tool = tmp_path / "bin" / "ffmpeg"
    tool.parent.mkdir()
    tool.write_text(f"#!{sys.executable}\n")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tool.parent}:/usr/bin:/bin")


def download(
    db: Database, music: Path, fake: FakeDownloader, playlist: str | None = None
) -> DownloadStats:
    return run_downloads(
        db, music, "mp3", 2, lambda: fake, None, playlist, check_installed=False
    )


def files(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_client_reads_saved_albums_and_all_their_tracks() -> None:
    raw = SimpleNamespace(
        id=1,
        name="LP",
        artist=SimpleNamespace(name="Band"),
        year=1999,
        num_tracks=130,
        cover="ab-cd",
    )
    pages: list[int] = []

    def tracks(limit: int, offset: int) -> list[Any]:
        pages.append(offset)
        return [
            SimpleNamespace(id=n, name=f"T{n}", artist=None)
            for n in range(offset, min(offset + limit, 130))
        ]

    raw.tracks = tracks
    client = TidalClient(
        SimpleNamespace(
            album=lambda album_id: raw,
            user=SimpleNamespace(
                favorites=SimpleNamespace(albums_paginated=lambda: [raw])
            ),
        )
    )
    assert client.saved_albums() == [TidalAlbum("1", "LP", "Band", 1999, 130, COVER)]
    listing = client.album_tracks("1")
    assert (len(listing.tracks), listing.complete, pages) == (130, True, [0, 100])
    raw.artist, raw.num_tracks = None, 200  # Tidal promises more than it lists
    raw.cover = None
    assert (to_album(raw).artist, to_album(raw).cover_url) == ("Unknown", None)
    assert client.album_tracks("1").complete is False


def test_safe_name_works_on_a_fat32_card() -> None:
    assert safe_name('AC/DC: "Live?"', 60) == "AC-DC- -Live--"
    assert safe_name("Sigur Rós...", 60) == "Sigur Rós"
    assert safe_name("ééé", 5) == "éé"  # never cuts a character in half
    assert safe_name(" .. ", 60) == "Unknown"


def test_refresh_fetches_tracks_once_and_keeps_removed_albums(db: Database) -> None:
    source = FakeAlbums()
    stats = refresh_albums(db, source)
    assert (stats.albums_created, stats.tracks_added) == (1, 2)
    refresh_albums(db, source)
    assert source.fetched == ["1"]
    refresh_albums(db, source, full=True)
    assert source.fetched == ["1", "1"]

    source.albums = []
    assert refresh_albums(db, source).albums_gone == 1
    with db.session() as s:
        album = s.scalars(select(Album)).one()
        assert (album.in_tidal, len(album.tracks)) == (False, 2)
        assert album.folder == "Artists/AC-DC/Kid A- Live-"

    source.albums = [replace(LP, cover_url="new")]
    refresh_albums(db, source)
    with db.session() as s:
        album = s.scalars(select(Album)).one()
        assert (album.in_tidal, album.cover_url) == (True, "new")


def test_refresh_replaces_tracks_only_from_a_complete_listing(db: Database) -> None:
    source = FakeAlbums()
    refresh_albums(db, source)

    source.tracks["1"] = [song(3, "New ID")]
    assert "listed 1 of 2" in refresh_albums(db, source, full=True).warnings[0]
    with db.session() as s:
        assert len(s.scalars(select(AlbumTrack)).all()) == 3

    source.tracks["1"] = [song(1, "One"), song(3, "New ID")]
    refresh_albums(db, source, full=True)
    with db.session() as s:
        titles = [t.title for t in s.scalars(select(Album)).one().tracks]
    assert titles == ["One", "New ID"]


def test_saved_album_that_tidal_dropped_does_not_stop_the_refresh(
    db: Database,
) -> None:
    class Dropped(FakeAlbums):
        def album_tracks(self, album_id: str) -> TrackListing:
            def album(album_id: str) -> Any:
                raise ObjectNotFound("Album not found")

            return TidalClient(SimpleNamespace(album=album)).album_tracks(album_id)

    refresh_albums(db, FakeAlbums())
    stats = refresh_albums(db, Dropped(), full=True)
    assert stats.warnings == ["AC/DC - Kid A: Live?: no longer on Tidal"]
    with db.session() as s:
        assert len(s.scalars(select(Album)).one().tracks) == 2


def test_two_editions_get_their_own_folder(db: Database) -> None:
    source = FakeAlbums()
    source.albums = [LP, replace(LP, id="2", title="KID A: Live?")]
    source.tracks["2"] = source.tracks["1"]
    refresh_albums(db, source)
    with db.session() as s:
        folders = list(s.scalars(select(Album.folder).order_by(Album.id)))
    assert folders == ["Artists/AC-DC/Kid A- Live-", "Artists/AC-DC/KID A- Live- [2]"]


def test_download_names_files_by_track_number(db: Database, music: Path) -> None:
    source = FakeAlbums()
    refresh_albums(db, source)
    assert download(db, music, FakeDownloader(), playlist="House").candidates == 0

    stats = download(db, music, FakeDownloader())

    assert (stats.candidates, stats.downloaded) == (2, 2)
    folder = music / "Artists" / "AC-DC" / "Kid A- Live-"
    assert files(folder) == ["01 - One.mp3", "02 - Two.mp3"]
    assert (folder / "02 - Two.mp3").read_bytes() == b"12"
    assert download(db, music, FakeDownloader()).candidates == 0
    with db.session() as s:  # albums never turn into Playlists or Tracks
        assert not s.scalars(select(Playlist)).all()
        assert not s.scalars(select(Track)).all()

    (folder / "01 - One.mp3").unlink()
    with db.session() as s:  # e.g. an older Backup was restored
        for track in s.scalars(select(AlbumTrack)):
            track.file_path = None
    fake = FakeDownloader()
    download(db, music, fake)
    assert fake.calls == ["11"]

    source.albums = []
    refresh_albums(db, source)
    (folder / "01 - One.mp3").unlink()
    assert download(db, music, FakeDownloader()).candidates == 0


def test_download_marks_volumes_and_unavailable_tracks(
    db: Database, music: Path
) -> None:
    source = FakeAlbums()
    source.tracks["1"] = [song(1, "One"), song(1, "One", volume=2)]
    refresh_albums(db, source)
    stats = download(db, music, FakeDownloader(gone="21"))
    assert (stats.downloaded, stats.unavailable) == (1, 1)
    assert files(music) == ["Artists/AC-DC/Kid A- Live-/1-01 - One.mp3"]
    assert download(db, music, FakeDownloader()).candidates == 0


def test_albums_can_have_a_folder_of_their_own(
    db: Database, music: Path, tmp_path: Path
) -> None:
    refresh_albums(db, FakeAlbums())
    download(db, music, FakeDownloader(gone="12"))
    tidal = tmp_path / "Library" / "Tidal"

    def run() -> DownloadStats:
        return run_downloads(
            db,
            music,
            "mp3",
            2,
            FakeDownloader,
            album_ids=[1],
            tidal_albums_folder=tidal,
            check_installed=False,
        )

    with pytest.raises(FolderMissingError, match="Tidal albums folder not found"):
        run()  # e.g. the drive is unplugged: nothing is created in its place
    assert not tidal.exists()

    tidal.mkdir(parents=True)
    (music / "Artists" / "AC-DC").rename(tidal / "AC-DC")
    assert run().candidates == 0  # the moved files are found

    (tidal / "AC-DC" / "Kid A- Live-" / "01 - One.mp3").unlink()
    assert run().downloaded == 1
    assert files(tidal) == ["AC-DC/Kid A- Live-/01 - One.mp3"]
    assert files(music) == []


@pytest.fixture
def library(db: Database, music: Path) -> FakeAlbums:
    source = FakeAlbums()
    refresh_albums(db, source)
    download(db, music, FakeDownloader())
    return source


def test_copy_adds_missing_files_only(
    db: Database, music: Path, card: Path, library: FakeAlbums, ctx: JobContext
) -> None:
    folder = card / "Music" / "Artists" / "AC-DC" / "Kid A- Live-"
    folder.mkdir(parents=True)
    (folder / "01 - One.mp3").write_bytes(b"already here")
    (card / "Music" / "Artists" / ".cratekeeper.part").write_bytes(b"interrupted")

    stats = copy_albums(db, music, card, ctx)

    assert (stats.copied, stats.copied_bytes) == (1, 2)
    assert files(card / "Music") == [
        "Artists/AC-DC/Kid A- Live-/01 - One.mp3",
        "Artists/AC-DC/Kid A- Live-/02 - Two.mp3",
    ]
    assert [e.album_id for e in ctx.job.events() if e.kind == "progress"] == [1]
    assert (folder / "01 - One.mp3").read_bytes() == b"already here"
    assert copy_albums(db, music, card, ctx).copied == 0

    (folder / "02 - Two.mp3").unlink()
    library.albums = []
    refresh_albums(db, library)
    assert copy_albums(db, music, card, ctx).copied == 0


def test_copy_adds_owned_albums(
    db: Database,
    music: Path,
    card: Path,
    library: FakeAlbums,
    ctx: JobContext,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    owned = tmp_path / "Owned"
    long_name = "x" * 240 + ".wav"
    for name in (
        "Da Hool/What?/01 - Intro.flac",
        "Da Hool/What?/folder.jpg",
        "Da Hool/What?/._01 - Intro.flac",
        f"Da Hool/What?/{long_name}",
        "ac-dc/Kid A- Live-/01 - One.mp3",  # also saved on Tidal
    ):
        (owned / name).parent.mkdir(parents=True, exist_ok=True)
        (owned / name).write_bytes(b"owned")

    def copy() -> int:
        return copy_albums(db, music, card, ctx, owned_albums_folder=owned).copied

    assert copy() == 4
    assert files(card / "Music" / "Artists") == [
        "AC-DC/Kid A- Live-/01 - One.mp3",
        "AC-DC/Kid A- Live-/02 - Two.mp3",
        "Da Hool/What-/01 - Intro.flac",
        f"Da Hool/What-/{long_name}",
    ]
    one = card / "Music" / "Artists" / "AC-DC" / "Kid A- Live-" / "01 - One.mp3"
    assert one.read_bytes() == b"11"  # the Tidal file
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and long_name in warnings[0]

    owned.rename(tmp_path / "unplugged")
    with pytest.raises(FolderMissingError, match="Owned albums folder not found"):
        copy()


def test_copy_refuses_a_missing_or_full_player(
    db: Database,
    music: Path,
    card: Path,
    library: FakeAlbums,
    ctx: JobContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(PlayerError, match="No Player folder"):
        copy_albums(db, music, None, ctx)
    with pytest.raises(PlayerError, match="not connected"):
        copy_albums(db, music, music, ctx)
    usage = SimpleNamespace(free=player_module.SPACE_MARGIN)
    monkeypatch.setattr(player_module.shutil, "disk_usage", lambda path: usage)
    with pytest.raises(PlayerError, match="Not enough space"):
        copy_albums(db, music, card, ctx)
    assert not (card / "Music").exists()


def test_failed_copy_leaves_no_partial_file(
    db: Database,
    music: Path,
    card: Path,
    library: FakeAlbums,
    ctx: JobContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unplugged(fd: int) -> None:
        raise OSError("Device not configured")

    monkeypatch.setattr(player_module.os, "fsync", unplugged)
    with pytest.raises(OSError, match="not configured"):
        copy_albums(db, music, card, ctx)
    assert files(card) == []


def write_script(tmp_path: Path, body: str) -> Path:
    script = tmp_path / "sync.command"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    return script


def test_player_script_is_run_with_apply(
    tmp_path: Path, card: Path, ctx: JobContext
) -> None:
    script = write_script(tmp_path, 'echo "Scanning"; echo "Done: $@"')
    stats = sync_playlists(script, card, ctx)
    assert (stats.skipped, stats.errors) == (None, [])
    assert stats.result == "Done: --apply"


def test_player_script_failure_names_the_error(
    tmp_path: Path, card: Path, ctx: JobContext
) -> None:
    script = write_script(
        tmp_path, 'echo "Error: Wrong card" >&2; echo "Node.js v24"; exit 1'
    )
    errors = sync_playlists(script, card, ctx).errors
    assert errors == ["sync.command failed: Error: Wrong card"]
    script.unlink()
    assert "No such file" in sync_playlists(script, card, ctx).errors[0]


@pytest.mark.parametrize("body", ["exec sleep 30", "trap '' TERM; exec sleep 30"])
def test_cancel_stops_the_player_script(
    tmp_path: Path,
    card: Path,
    ctx: JobContext,
    monkeypatch: pytest.MonkeyPatch,
    body: str,
) -> None:
    monkeypatch.setattr(player_module, "STOP_SECONDS", 0.2)
    script = write_script(tmp_path, body)
    ctx.job.cancel_event.set()
    with pytest.raises(JobCancelled):
        sync_playlists(script, card, ctx)


def test_albums_api_lists_and_copies(tmp_path: Path, music: Path, card: Path) -> None:
    core = App.open()
    core.settings.music_folder = music
    source = FakeAlbums()
    refresh_albums(core.db, source)
    download(core.db, music, FakeDownloader(gone="12"))
    client = TestClient(create_app(core, 8765, extra_hosts={"testserver"}))

    body = client.get("/api/albums").json()
    assert "No Player folder" in body["player_problem"]
    assert body["player_folder"] is None
    core.settings.player_folder = card
    body = client.get("/api/albums").json()
    assert (body["player_folder"], body["player_problem"]) == (str(card), None)
    album = body["albums"][0]
    assert album["cover_url"] == COVER
    assert (album["artist"], album["title"], album["saved"]) == (
        "AC/DC",
        "Kid A: Live?",
        True,
    )
    counts = [k for k in album if k.startswith("tracks_")]
    assert [album[k] for k in counts] == [2, 1, 1, 0, 0]

    response = client.post("/api/albums/copy", headers={"X-Cratekeeper": "1"})
    assert response.status_code == 202
    job = core.runner.get(response.json()["id"])
    assert job is not None and job.wait(20)
    done = client.get(f"/api/jobs/{job.id}").json()
    assert (done["status"], done["result"]["copied"]) == ("succeeded", 1)
    assert client.get("/api/albums").json()["albums"][0]["tracks_on_player"] == 1


def test_albums_api_uses_both_album_folders(
    tmp_path: Path, music: Path, card: Path
) -> None:
    core = App.open()
    refresh_albums(core.db, FakeAlbums())
    download(core.db, music, FakeDownloader())
    tidal, owned = tmp_path / "Library" / "Tidal", tmp_path / "Library" / "Owned"
    tidal.parent.mkdir()
    (music / "Artists").rename(tidal)
    (owned / "Da Hool" / "LP").mkdir(parents=True)
    (owned / "Da Hool" / "LP" / "01 - Intro.flac").write_bytes(b"flac")
    client = TestClient(create_app(core, 8765, extra_hosts={"testserver"}))
    headers = {"X-Cratekeeper": "1"}

    def save(owned_folder: Path) -> Any:
        values = client.get("/api/settings").json()["values"] | {
            "music_folder": str(music),
            "player_folder": str(card),
            "tidal_albums_folder": str(tidal),
            "owned_albums_folder": str(owned_folder),
        }
        return client.put("/api/settings", json=values, headers=headers)

    # Downloads go into the Tidal folder, so the two must stay apart.
    for wrong in (tidal, tidal.parent, tidal / "Owned"):
        response = save(wrong)
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["owned_albums_folder"]
    assert save(owned).status_code == 200

    body = client.get("/api/albums").json()
    assert (body["owned_files"], body["owned_files_on_player"]) == (1, 0)
    album = body["albums"][0]
    assert album["folder"] == str(tidal / "AC-DC" / "Kid A- Live-")
    assert (album["tracks_with_file"], album["tracks_on_player"]) == (2, 0)
    checks = {c["key"]: c["ok"] for c in client.get("/api/status").json()["checks"]}
    assert checks["tidal_albums_folder"] and checks["owned_albums_folder"]

    job_id = client.post("/api/albums/copy", headers=headers).json()["id"]
    job = core.runner.get(job_id)
    assert job is not None and job.wait(20)
    assert client.get(f"/api/jobs/{job_id}").json()["result"]["copied"] == 3
    body = client.get("/api/albums").json()
    assert body["owned_files_on_player"] == 1
    assert body["albums"][0]["tracks_on_player"] == 2


def test_albums_api_refreshes_from_tidal(monkeypatch: pytest.MonkeyPatch) -> None:
    core = App.open()
    monkeypatch.setattr(core.auth, "session", lambda: object())
    monkeypatch.setattr(core.auth, "persist", lambda: None)
    monkeypatch.setattr(pipeline, "TidalClient", lambda session: FakeAlbums())
    client = TestClient(create_app(core, 8765, extra_hosts={"testserver"}))
    assert client.get("/api/albums").json()["albums"] == []

    response = client.post("/api/albums/refresh", headers={"X-Cratekeeper": "1"})
    assert response.status_code == 202
    job = core.runner.get(response.json()["id"])
    assert job is not None and job.wait(20)
    done = client.get(f"/api/jobs/{job.id}").json()
    assert (done["kind"], done["status"]) == ("albums", "succeeded")
    assert (done["result"]["albums"], done["result"]["albums_created"]) == (1, 1)
    album = client.get("/api/albums").json()["albums"][0]
    assert (album["tracks_total"], album["tracks_with_file"]) == (2, 0)


def test_albums_api_downloads_only_the_chosen_albums(
    music: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = App.open()
    core.settings.music_folder = music
    source = FakeAlbums()
    source.albums = [LP, replace(LP, id="2", title="Amnesiac")]
    source.tracks["2"] = [song(3, "Three"), song(4, "Four")]
    refresh_albums(core.db, source)
    with core.db.session() as s:  # a Playlist track without a file stays out
        playlist = Playlist(name="House", tidal_id="p")
        track = Track(title="Song", artist="X", normalized_name="x", tidal_id="99")
        s.add(PlaylistTrack(playlist=playlist, track=track, in_tidal=True))
    fake = FakeDownloader(gone="14")
    monkeypatch.setattr(core.auth, "session", lambda: object())
    monkeypatch.setattr(core.auth, "persist", lambda: None)
    monkeypatch.setattr(pipeline, "TidalDownloader", lambda *args: fake)
    monkeypatch.setattr(runner_module, "downloader_available", lambda: True)
    client = TestClient(create_app(core, 8765, extra_hosts={"testserver"}))

    def to_download() -> dict[str, int]:
        albums = client.get("/api/albums").json()["albums"]
        return {a["title"]: a["tracks_to_download"] for a in albums}

    assert to_download() == {"Amnesiac": 2, "Kid A: Live?": 2}
    chosen = next(
        a["id"]
        for a in client.get("/api/albums").json()["albums"]
        if a["title"] == "Amnesiac"
    )
    headers = {"X-Cratekeeper": "1"}
    url = "/api/albums/download"
    assert client.post(url, json={"album_ids": []}, headers=headers).status_code == 422
    response = client.post(url, json={"album_ids": [chosen]}, headers=headers)
    assert response.status_code == 202
    job = core.runner.get(response.json()["id"])
    assert job is not None and job.wait(20)

    done = client.get(f"/api/jobs/{job.id}").json()
    assert (done["kind"], done["status"]) == ("download", "succeeded")
    assert (done["result"]["downloaded"], done["result"]["unavailable"]) == (1, 1)
    events = client.get(f"/api/jobs/{job.id}/events").text
    data = [json.loads(e[6:]) for e in events.splitlines() if e.startswith("data: ")]
    assert [e["album_ids"] for e in data if e["kind"] == "step"] == [[chosen]]
    assert {e["album_id"] for e in data if e["kind"] == "progress"} == {chosen}
    assert fake.calls == ["13", "14"]
    assert files(music) == ["Artists/AC-DC/Amnesiac/03 - Three.mp3"]
    assert to_download() == {"Amnesiac": 0, "Kid A: Live?": 2}

    source.albums = [LP]
    refresh_albums(core.db, source)
    (music / "Artists" / "AC-DC" / "Amnesiac" / "03 - Three.mp3").unlink()
    assert to_download()["Amnesiac"] == 0  # no longer saved on Tidal
