"""Build the ``Cratekeeper`` folder that runs Cratekeeper from a drive.

Run it with the Python of an installed Cratekeeper that has tidal-dl-ng: the folder gets
the same package versions. The web UI must be built (``make ui``)::

    <python> drive/build.py <output folder> <h2-music-sync folder>

It writes everything except ``home/`` (the database, settings and Tidal login).
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import subprocess  # noqa: S404 - runs uv with fixed arguments
import sys
import tempfile
import urllib.request
import zipfile
from importlib.metadata import distribution, distributions
from io import BytesIO
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
UV_VERSION = "0.14.0"
UV_WHEELS = {
    "mac-arm64": "macosx_11_0_arm64.whl",
    "mac-x86_64": "macosx_10_12_x86_64.whl",
    "linux-aarch64": "manylinux_2_28_aarch64.whl",
    "linux-x86_64": "manylinux_2_17_x86_64.whl",
}
NODE = "nodejs-wheel-binaries==24.19.0"  # runs the player script


def main() -> None:
    """Write the folder."""
    out, player_sync = Path(sys.argv[1]), Path(sys.argv[2])
    app = out / "app"
    if app.exists():
        shutil.rmtree(app)
    app.mkdir(parents=True)
    build_wheel(app)
    tidal_dl_ng = repack_wheel("tidal-dl-ng", app)
    lock_requirements(app, tidal_dl_ng)
    download_uv(app)
    parts = [app / "requirements.txt", *sorted(app.glob("*.whl"))]
    digest = hashlib.sha256(b"".join(part.read_bytes() for part in parts))
    (app / "version").write_text(digest.hexdigest()[:12] + "\n")

    scripts = out / "h2-music-sync"
    scripts.mkdir(exist_ok=True)
    for file in player_sync.iterdir():
        if file.suffix in {".mjs", ".json", ".command"} and ".test." not in file.name:
            shutil.copyfile(file, scripts / file.name)
    (scripts / "sync.command").chmod(0o755)
    for name in ("Cratekeeper (Mac).command", "cratekeeper-linux.sh"):
        shutil.copyfile(REPO / "drive" / "start.sh", out / name)
        (out / name).chmod(0o755)
    shutil.copyfile(REPO / "drive" / "README.txt", out / "README.txt")


def build_wheel(app: Path) -> None:
    """Build the Cratekeeper wheel with the web UI."""
    if not (REPO / "src/cratekeeper/web/dist/index.html").is_file():
        sys.exit("The web UI is not built. Run: make ui")
    shutil.rmtree(REPO / "build", ignore_errors=True)  # old files would get in
    run("uv", "build", "--quiet", "--wheel", "--out-dir", str(app), str(REPO))
    (app / ".gitignore").unlink(missing_ok=True)


def repack_wheel(name: str, app: Path) -> Path:
    """Make a wheel from an installed package (tidal-dl-ng is not on PyPI any more)."""
    dist = distribution(name)
    if "py3-none-any" not in (dist.read_text("WHEEL") or ""):
        sys.exit(f"{name} is not a pure Python package")
    info = f"{name.replace('-', '_')}-{dist.version}"
    target = app / f"{info}-py3-none-any.whl"
    record = []
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as wheel:
        for file in dist.files or []:
            path = file.as_posix()
            if path.startswith("..") or path.endswith(".pyc"):
                continue  # commands and caches of this installation
            if Path(path).name in {
                "RECORD",
                "INSTALLER",
                "REQUESTED",
                "direct_url.json",
            }:
                continue
            data = Path(str(file.locate())).read_bytes()
            wheel.writestr(path, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
            record.append(f"{path},sha256={digest.rstrip(b'=').decode()},{len(data)}")
        record.append(f"{info}.dist-info/RECORD,,")
        wheel.writestr(f"{info}.dist-info/RECORD", "\n".join(record) + "\n")
    return target


def lock_requirements(app: Path, tidal_dl_ng: Path) -> None:
    """Pin every other package, with hashes, to the versions installed here."""
    with tempfile.TemporaryDirectory() as temp:
        wanted, installed = Path(temp) / "in.txt", Path(temp) / "installed.txt"
        wheel = next(app.glob("cratekeeper-*.whl"))
        wanted.write_text(f"{wheel}\n{tidal_dl_ng}\n{NODE}\n")
        installed.write_text(
            "".join(f"{d.name}=={d.version}\n" for d in distributions())
        )
        run(
            *("uv", "pip", "compile", "--quiet", "--universal", "--generate-hashes"),
            *("--python-version", "3.12", "--no-annotate", "--no-header"),
            *("--constraints", str(installed), str(wanted)),
            *("--no-emit-package", "cratekeeper", "--no-emit-package", "tidal-dl-ng"),
            *("--output-file", str(app / "requirements.txt")),
        )


def download_uv(app: Path) -> None:
    """Get uv (it installs Python and the packages) for each kind of computer."""
    url = f"https://pypi.org/pypi/uv/{UV_VERSION}/json"
    with urllib.request.urlopen(url) as response:  # noqa: S310 - https
        files = json.load(response)["urls"]
    for computer, ending in UV_WHEELS.items():
        file = next(f for f in files if f["filename"].endswith(ending))
        with urllib.request.urlopen(file["url"]) as response:  # noqa: S310 - https
            data = response.read()
        if hashlib.sha256(data).hexdigest() != file["digests"]["sha256"]:
            sys.exit(f"Wrong checksum: {file['filename']}")
        with zipfile.ZipFile(BytesIO(data)) as wheel:
            binary = wheel.read(f"uv-{UV_VERSION}.data/scripts/uv")
        (app / f"uv-{computer}").write_bytes(binary)
        (app / f"uv-{computer}").chmod(0o755)


def run(*command: str) -> None:
    """Run a command, stop if it fails."""
    subprocess.run(command, check=True)  # noqa: S603 - fixed commands


if __name__ == "__main__":
    main()
