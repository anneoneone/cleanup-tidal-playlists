# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Artists page: the albums you saved on Tidal, by artist. A sync downloads them into
  `Artists/<artist>/<album>/` in the Music folder. They never go to Rekordbox.
  "Refresh" loads the album list without a sync. "Download" buttons get the missing
  files of all albums, one artist or one album. The page shows covers and the
  progress of each album
- "Copy" on the Artists page copies missing albums to a music player with Rockbox
  (`player_folder` setting). It only adds files
- The saved Tidal albums can have a folder of their own (`tidal_albums_folder`
  setting). Albums you have as files can stay in another folder
  (`owned_albums_folder` setting); "Copy" puts both on the player
- A sync of all playlists runs your own script that copies the playlists to the
  player, when the player is connected (`player_sync_script` setting)
- Cratekeeper can run from an exFAT drive on other Macs and on Linux
  (`drive/build.py`). A sync there works without Rekordbox (`use_rekordbox` setting):
  it reads Tidal, downloads, and copies playlists and albums to the player
- Linux finds files on an exFAT drive whose names macOS wrote with special characters

### Changed

- Downloads are converted in a temporary folder and then copied into the Music folder,
  so an interrupted download leaves nothing there
- A setting that comes from an environment variable is not written to `config.toml`

### Fixed

- A Plan that a newer sync closed named "a newer Plan" even if that sync made none
- A Music folder set to its `Playlists` folder made every file look deleted: a sync
  dropped Library tracks and downloaded files again into `Playlists/Playlists`.
  Settings now refuse it, and refresh, Plan, download and import stop when the
  Music folder has no `Playlists` folder
- Playlist counts used stored paths while the track rows checked the disk, so they
  disagreed. Counts are now grouped like the columns (Source, Download, Rekordbox),
  don't overlap, and show their tracks when clicked
- The Plan replaced Rekordbox entries it could not match by path: through a
  symlinked folder (`~/Music/DJing` → another drive), or when a track has copies
  in several Playlist folders. It now compares real paths, keeps what the
  Rekordbox playlist already holds (also the same song as another file), and so
  no longer imports the same file twice
- A changed Bandcamp folder setting (symlink or real path) made every Bandcamp
  file a new track
- v1 file paths in NFD gave a file two owners; they are now stored in NFC
- A new version changed the database at its first start without a Backup. It now
  takes a database Backup first
- `cratekeeper migrate --force` deleted the current database without a Backup. It
  now takes one first and prints its ID
- A job failed with "Remote end closed connection without response" when Tidal had
  dropped a connection. The request is now sent again
- Ctrl+C in `cratekeeper ui` waited until the whole job was done. It now stops the
  job after the current item

## [2.0.0] - Cratekeeper

`tidal-cleanup` is now **Cratekeeper**. The command is `cratekeeper`; data moves to
`~/.cratekeeper/` with `cratekeeper migrate`.

### Added

- Local web UI (`cratekeeper ui`): Dashboard, Sync with live progress, Plan review
  per playlist, Playlists, Settings (incl. Playlist tag mapping and Tidal login),
  History and Backups
- Plan → Apply: the Plan writes nothing and lists every change; Apply runs the
  chosen playlist groups, each committed or rolled back on its own. A Plan can be
  applied once, and only while it is the newest one
- Backups before every Apply (database + Rekordbox files) and every Refresh
  (database), with restore
- `config.toml` settings, `migrate`, `status`, `login`, `backups` commands
- Library playlists: Music folder sub-folders without a Tidal playlist
- Playlist view: Source, Download and Rekordbox state per track (unsynced, file
  missing), with sorting and filters
- Settings: a "Choose…" button next to each path opens the macOS Finder dialog
- Playlist view: "Import tracks" copies audio files from this Mac into the
  Playlist's Music folder sub-folder as Library tracks (never overwrites a file)
- USB sticks: "Scan sticks" on the Dashboard reads the Rekordbox export
  (`export.pdb`) of each plugged-in stick, read-only. The playlist view shows per
  track on which sticks the playlist holds it (or "unsynced" there: removed from
  the playlist's Sources), with a stick filter

### Changed

- One CLI command `sync` replaces `sync`, `db sync`, `sync-rekordbox`, `download`,
  `diff`, `init` and the legacy commands
- One Tidal refresh (with pagination) replaces the two v1 versions; one Tidal login
  serves refresh and downloads
- A track removed from a Tidal playlist now leaves the Rekordbox playlist (its file
  stays on disk)
- A playlist keeps its Music folder sub-folder when renamed
- Each track gets one genre across all its playlists

### Fixed

- Dry runs wrote to the database and never listed track removals
- Stored Rekordbox IDs were never used (pyrekordbox 0.4 lookup bug), so status
  emoji changes created duplicate playlists
- A failed playlist leaked half-done changes into the next commit
- Cratekeeper's database was updated before Rekordbox committed
- An unplugged drive looked like deleted files
- Tests wrote to the real database

### Removed

- MyTag writing (`rekordbox <playlist>`), Rekordbox XML export, `legacy_*`
  commands and the v1 debug scripts

## tidal-cleanup changes after 2.0.0 (never released)

### Fixed

- **Critical**: Fixed bug where playlists were deleted and recreated on every sync instead of being updated in-place
  - Disabled automatic orphan detection during sync operations (was causing false positives)
  - Orphan pruning ran before name matching, incorrectly marking valid playlists as orphans
  - Playlists are now properly matched by ID/name and updated instead of recreated
  - Added fuzzy name matching to handle emoji transformations between DB and Rekordbox names

### Added

- Database service now accepts optional `added_at` timestamp when adding tracks to playlists
  - Enables accurate chronological sorting based on when tracks were added to Tidal playlists
  - Backward compatible: defaults to current time if not provided
- Tidal state fetcher now extracts `user_date_added` timestamp from Tidal API
  - Tracks when each track was added to a Tidal playlist
  - Stored in `PlaylistTrack.added_to_tidal` for chronological sorting
- Rekordbox sync now sorts playlist tracks chronologically (earliest first)
  - Uses Tidal `added_at` timestamp when available
  - Falls back to local file creation time for local-only tracks
  - Ensures consistent playback order across syncs
- Modern project management structure with pyproject.toml
- Comprehensive pre-commit hooks with 15+ quality checks
- GitHub Actions CI/CD pipeline with matrix testing
- Development tooling (Makefile, tox, utility scripts)
- Strict linting configuration (flake8, mypy, bandit)
- Security scanning with Safety and Bandit
- Contribution guidelines and security policy
- Automated dependency vulnerability scanning

### Changed

- Migrated from requirements.txt to pyproject.toml
- Enhanced development workflow with make targets
- Improved code quality standards and enforcement

## [2.0.0] - 2025-10-21

### Added

- Modern package architecture with service-oriented design
- Pydantic models for type safety and data validation
- Rich CLI interface with progress bars and colored output
- Environment-based configuration management
- Structured logging with file rotation
- Comprehensive error handling and recovery
- Fuzzy track matching with thefuzz
- Professional documentation (README, migration guide)
- Test framework with pytest
- Installable package with entry points

### Changed

- **BREAKING**: Complete architecture refactor from monolithic to modular
- **BREAKING**: Configuration moved from hardcoded paths to environment variables
- **BREAKING**: CLI interface completely redesigned with subcommands
- Improved track normalization and comparison algorithms
- Enhanced Rekordbox XML generation with better metadata handling
- Better audio conversion workflow with status tracking

### Removed

- Legacy monolithic main.py and cleanup_tidal_playlists.py
- Hardcoded file paths and German comments
- Basic print-based error handling

### Fixed

- Improved session management for Tidal API
- Better error handling for missing files and directories
- More robust audio file processing

### Security

- Added security scanning to CI/CD pipeline
- Implemented secure configuration management
- Added dependency vulnerability checking

## [1.0.0] - Legacy

### Added

- Basic Tidal playlist synchronization
- M4A to MP3 audio conversion
- Rekordbox XML generation
- Local file cleanup based on Tidal playlists

### Features

- Tidal API integration with OAuth
- Track name normalization
- File format conversion using FFmpeg
- Interactive file deletion confirmation
