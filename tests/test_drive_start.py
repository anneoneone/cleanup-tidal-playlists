"""The start file of the drive (``drive/start.sh``), with fake tools."""

import platform
import shutil
import subprocess  # noqa: S404 - runs the start file
from pathlib import Path

import pytest

START = Path(__file__).parent.parent / "drive" / "start.sh"
SYSTEM = {"Darwin": "mac", "Linux": "linux"}.get(platform.system())
FAKE_UV = """#!/bin/bash
echo "$1 $2" >> "$HOME/uv.log"
[[ ! -e "$HOME/broken" ]] || exit 1
if [[ $1 == venv ]]; then
  mkdir -p "${@: -1}/bin"
  printf '#!/bin/bash\\necho "args: $*"; env\\n' > "${@: -1}/bin/cratekeeper"
  chmod +x "${@: -1}/bin/cratekeeper"
fi
"""


@pytest.fixture
def drive(tmp_path: Path) -> Path:
    root = tmp_path / "media" / "My Drive"
    folder = root / "Cratekeeper"
    (folder / "app").mkdir(parents=True)
    (folder / "home").mkdir()
    (folder / "home" / "cratekeeper.db").touch()
    (folder / "app" / "version").write_text("v1\n")
    (folder / "app" / f"uv-{SYSTEM}-{platform.machine()}").write_text(FAKE_UV)
    shutil.copyfile(START, folder / "start.sh")
    for tool in ("ffmpeg", "ffprobe"):
        path = tmp_path / "bin" / tool
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/bin/bash\n")
        path.chmod(0o755)
    return root


def start(tmp_path: Path, drive: Path, *args: str) -> subprocess.CompletedProcess[str]:
    home = tmp_path / "me"
    home.mkdir(exist_ok=True)
    return subprocess.run(  # noqa: S603 - our own script
        ["/bin/bash", str(drive / "Cratekeeper" / "start.sh"), *args],
        env={"HOME": str(home), "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


def test_start_sets_up_once_and_points_everything_at_the_drive(
    tmp_path: Path, drive: Path
) -> None:
    first = start(tmp_path, drive)
    assert first.returncode == 0, first.stderr
    lines = first.stdout.splitlines()
    assert "args: ui" in lines
    for line in (
        f"CRATEKEEPER_HOME={drive}/Cratekeeper/home",
        "CRATEKEEPER_USE_REKORDBOX=false",
        f"CRATEKEEPER_MUSIC_FOLDER={drive}/Music/DJing/Tidal/mp3",
        f"CRATEKEEPER_PLAYER_FOLDER={drive.parent}/H2RECOVERY",
        f"H2_SYNC_DRIVE={drive}",
        f"H2_SYNC_CARD={drive.parent}/H2RECOVERY",
    ):
        assert line in lines

    again = start(tmp_path, drive, "sync", "--offline")
    assert "args: sync --offline" in again.stdout
    assert "setting up" in first.stdout and "setting up" not in again.stdout
    log = (tmp_path / "me" / "uv.log").read_text().splitlines()
    assert log == ["venv --quiet", "pip install", "pip install"]


def test_an_interrupted_set_up_runs_again(tmp_path: Path, drive: Path) -> None:
    (tmp_path / "me").mkdir()
    (tmp_path / "me" / "broken").touch()
    assert start(tmp_path, drive).returncode != 0
    (tmp_path / "me" / "broken").unlink()
    assert "args: ui" in start(tmp_path, drive).stdout


def test_start_refuses_a_drive_without_a_database(tmp_path: Path, drive: Path) -> None:
    (drive / "Cratekeeper" / "home" / "cratekeeper.db").unlink()
    result = start(tmp_path, drive)
    assert result.returncode == 1 and "No database found" in result.stderr
