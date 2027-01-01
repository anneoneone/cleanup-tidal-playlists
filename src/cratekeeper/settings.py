"""User settings, stored in ``config.toml`` inside the home directory."""

from __future__ import annotations

import os
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any, Literal, Optional

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .home import Home

ENV_PREFIX = "CRATEKEEPER_"

DownloadQuality = Literal["LOW", "HIGH", "LOSSLESS", "HI_RES_LOSSLESS"]


class SettingsError(ValueError):
    """Raised when the settings file or an override is invalid."""


class Settings(BaseModel):
    """All user settings.

    Unset optional paths mean "auto" or "not used".
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    music_folder: Path = Field(
        default_factory=lambda: Path.home() / "Music" / "Tidal" / "mp3"
    )
    tidal_albums_folder: Optional[Path] = None
    owned_albums_folder: Optional[Path] = None
    bandcamp_folder: Optional[Path] = None
    use_rekordbox: bool = True  # False: a sync makes no Plan (see pipeline.py)
    rekordbox_db: Optional[Path] = None
    tag_mapping: Optional[Path] = None
    player_folder: Optional[Path] = None
    player_sync_script: Optional[Path] = None
    target_format: Literal["mp3", "flac", "m4a", "aiff", "wav"] = "mp3"
    ffmpeg_quality: int = Field(default=2, ge=0, le=9)
    download_quality: DownloadQuality = "LOSSLESS"
    prune_tracks: bool = True
    backups_keep_full: int = Field(default=20, ge=1)
    backups_keep_db: int = Field(default=10, ge=1)
    port: int = Field(default=8765, ge=1024, le=65535)

    @field_validator(
        "music_folder",
        "tidal_albums_folder",
        "owned_albums_folder",
        "bandcamp_folder",
        "rekordbox_db",
        "tag_mapping",
        "player_folder",
        "player_sync_script",
    )
    @classmethod
    def _expand_user(cls, value: Optional[Path]) -> Optional[Path]:
        return value.expanduser() if value is not None else None

    @classmethod
    def load(cls, home: Home) -> Settings:
        """Read ``config.toml`` and apply ``CRATEKEEPER_*`` environment overrides."""
        data = _read_file(home) | cls.overrides()
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise SettingsError(_format_validation_error(exc)) from exc

    @classmethod
    def overrides(cls) -> dict[str, str]:
        """Return the values set by ``CRATEKEEPER_*`` environment variables."""
        raw = {name: os.environ.get(env_name(name)) for name in cls.model_fields}
        return {name: value for name, value in raw.items() if value is not None}

    def save(self, home: Home) -> None:
        """Write the settings to ``config.toml``.

        Unset optional values are left out. A value from the environment is only for
        this computer: the file keeps its own.
        """
        home.root.mkdir(parents=True, exist_ok=True)
        stored, overrides = _read_file(home), self.overrides()
        data = {
            key: str(value) if isinstance(value, Path) else value
            for key, value in self.model_dump().items()
            if value is not None and key not in overrides
        }
        data |= {key: stored[key] for key in overrides if key in stored}
        home.config_file.write_text(tomli_w.dumps(data), encoding="utf-8")

    def tag_mapping_path(self, home: Home) -> Path:
        """Return the Playlist tag mapping file in use.

        Order: the ``tag_mapping`` setting, then ``tag_mapping.json`` in the home,
        then the mapping shipped with Cratekeeper.
        """
        if self.tag_mapping is not None:
            return self.tag_mapping
        if home.tag_mapping_file.exists():
            return home.tag_mapping_file
        return default_tag_mapping_path()


def env_name(field: str) -> str:
    """Return the environment variable that overrides a setting."""
    return ENV_PREFIX + field.upper()


def _read_file(home: Home) -> dict[str, Any]:
    if not home.config_file.exists():
        return {}
    try:
        return tomllib.loads(home.config_file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{home.config_file}: {exc}") from exc


def default_tag_mapping_path() -> Path:
    """Return the Playlist tag mapping shipped with Cratekeeper."""
    return Path(str(resources.files("cratekeeper") / "defaults" / "tag_mapping.json"))


def _format_validation_error(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        field = ".".join(str(loc) for loc in error["loc"]) or "settings"
        parts.append(f"{field}: {error['msg']}")
    return "Invalid settings: " + "; ".join(parts)
