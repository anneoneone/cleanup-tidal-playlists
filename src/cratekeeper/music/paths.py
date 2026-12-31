"""Folder layout of the Music folder and helpers for names and paths."""

from __future__ import annotations

import os
import platform
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional, Union

PLAYLISTS_DIR = "Playlists"
ARTISTS_DIR = "Artists"
AUDIO_EXTENSIONS = (".mp3", ".flac", ".wav", ".aac", ".m4a", ".mp4", ".aiff", ".aif")

_FAT_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')

# exFAT and FAT32 can't store these characters. macOS writes a private one instead and
# hides that; Linux shows the private one, and refuses to write the real one.
_PRIVATE = {chr(code): chr(0xF000 + code) for code in range(1, 32)}
_PRIVATE |= {char: chr(0xF020 + index) for index, char in enumerate('"*:<>?\\|')}
_PRIVATE_AT_END = {" ": "\uf028", ".": "\uf029"}
_TO_PRIVATE = str.maketrans(_PRIVATE)
_FROM_PRIVATE = str.maketrans(
    {private: char for char, private in (_PRIVATE | _PRIVATE_AT_END).items()}
)


class FolderMissingError(RuntimeError):
    """Raised when a configured root folder does not exist (e.g. drive unplugged)."""


def require_folder(path: Path, label: str) -> Path:
    """Return ``path`` or raise if it is missing.

    Refusing to run on a missing root is what keeps an unplugged drive from looking like
    "all files were deleted".
    """
    if not path.is_dir():
        raise FolderMissingError(_not_found(label, path))
    return path


def _not_found(label: str, path: Path) -> str:
    return f"{label} not found: {path}. Is the drive connected and the setting right?"


def playlists_root(music_folder: Path) -> Path:
    """Return the folder that holds one sub-folder per Playlist."""
    return music_folder / PLAYLISTS_DIR


def tidal_albums_root(music_folder: Path, tidal_albums_folder: Optional[Path]) -> Path:
    """Return the folder that holds the saved Tidal albums, one sub-folder per artist.

    Without a folder of their own, they are in the Music folder.
    """
    return tidal_albums_folder or music_folder / ARTISTS_DIR


def album_path(stored: str, albums_root: Path) -> Path:
    """Return where an album folder or file (stored form, ``Artists/…``) is on disk.

    The stored form does not name the real folder, so albums can move to another one.
    """
    return albums_root / Path(stored).relative_to(ARTISTS_DIR)


def is_playlists_folder(path: Path) -> bool:
    """Return whether ``path`` is named like the Playlists folder.

    A Music folder with that name is the Playlists folder, chosen by mistake.
    """
    return name_key(path.name) == name_key(PLAYLISTS_DIR)


def music_folder_problem(
    music_folder: Path, expect_files: bool = True
) -> Optional[str]:
    """Return why ``music_folder`` can't be used, or ``None``.

    The Music folder holds the Playlists folder. Without it, every stored file would
    look deleted. A new Music folder has no Playlists folder yet: ``expect_files``
    is False while the database stores no files.
    """
    if not music_folder.is_dir():
        return _not_found("Music folder", music_folder)
    if is_playlists_folder(music_folder):
        return (
            f"Music folder {music_folder} is the {PLAYLISTS_DIR} folder. "
            f"Use the folder that holds it: {music_folder.parent}"
        )
    if expect_files and not playlists_root(music_folder).is_dir():
        return f"Music folder {music_folder} has no {PLAYLISTS_DIR} folder."
    return None


def require_music_folder(music_folder: Path, expect_files: bool = True) -> Path:
    """Return ``music_folder``, or raise :class:`FolderMissingError` (see above)."""
    problem = music_folder_problem(music_folder, expect_files)
    if problem is not None:
        raise FolderMissingError(problem)
    return music_folder


def nfc(value: str) -> str:
    """Return ``value`` in NFC form (macOS file names come back as NFD)."""
    return unicodedata.normalize("NFC", value)


def safe_name(value: str, max_bytes: int) -> str:
    """Return ``value`` as a file or folder name that also works on a FAT32 card."""
    cleaned = _FAT_UNSAFE.sub("-", nfc(value)).strip(" .")
    cut = cleaned.encode()[:max_bytes].decode(errors="ignore")
    return cut.strip(" .") or "Unknown"


def file_key(path: Union[str, Path]) -> str:
    """Return one key for every path to a file: symlinks resolved, NFC.

    Rekordbox may store a path through a symlink (``~/Music/DJing`` pointing at
    another drive) while a setting names the real folder.
    """
    return nfc(os.path.realpath(path))


def name_key(value: str) -> str:
    """Return a key for comparing playlist or folder names."""
    return nfc(value).casefold().strip()


def simplify(value: Optional[str]) -> str:
    """Keep only letters and digits (any script), lower-cased."""
    if not value:
        return ""
    return "".join(
        ch for ch in nfc(value).casefold() if unicodedata.category(ch)[0] in "LN"
    )


def is_audio_file(path: Path) -> bool:
    """Return whether ``path`` is a supported audio file (hidden files excluded)."""
    return (
        path.is_file()
        and not path.name.startswith(".")
        and path.suffix.lower() in AUDIO_EXTENSIONS
    )


def list_audio_files(folder: Path, recursive: bool = False) -> list[Path]:
    """Return audio files in ``folder``, sorted by name."""
    if not folder.is_dir():
        return []
    entries: Iterable[Path] = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(p for p in entries if is_audio_file(p))


def resolve_stored_path(raw: str, music_folder: Path) -> Path:
    """Turn a stored path (absolute, or relative to the Music folder) into a path."""
    path = Path(raw)
    if path.is_absolute():
        return path
    if _has_private_names(music_folder):
        path = Path(*map(_private_name, path.parts))
    return music_folder / path


def to_stored_path(path: Path, music_folder: Path) -> str:
    """Store paths under the Music folder relative to it (v1), others absolute."""
    try:
        relative = nfc(str(path.relative_to(music_folder)))
    except ValueError:
        return nfc(str(path))
    if _has_private_names(music_folder):
        return relative.translate(_FROM_PRIVATE)
    return relative


def _private_name(name: str) -> str:
    """Return a file or folder name as macOS writes it to an exFAT drive."""
    name = name.translate(_TO_PRIVATE)
    return name[:-1] + _PRIVATE_AT_END.get(name[-1], name[-1])


def _has_private_names(folder: Path) -> bool:
    """Return whether ``folder`` is on an exFAT or FAT32 drive used with Linux."""
    if platform.system() != "Linux" or not folder.exists():
        return False
    return _filesystem(folder.stat().st_dev) in {"exfat", "vfat", "fuseblk"}


@lru_cache
def _filesystem(device: int) -> Optional[str]:
    """Return the type of a mounted file system (Linux only)."""
    number = f"{os.major(device)}:{os.minor(device)}"
    mounts = Path("/proc/self/mountinfo").read_text(errors="replace").splitlines()
    for line in mounts:  # "36 35 8:1 / /media/drive rw - exfat /dev/sda1 rw"
        if line.split()[2] == number:
            return line.partition(" - ")[2].split()[0]
    return None


def first_existing_file(
    stored_paths: Optional[Iterable[str]], music_folder: Path
) -> Optional[Path]:
    """Return the first stored path that exists on disk."""
    for raw in stored_paths or []:
        candidate = resolve_stored_path(raw, music_folder)
        if candidate.is_file():
            return candidate
    return None
