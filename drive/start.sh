#!/bin/bash
# Start Cratekeeper from this drive, on a Mac or on Linux. Without arguments it opens the
# web UI. Arguments go to Cratekeeper, e.g. "sync" runs a sync in the terminal.
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
drive="$(dirname -- "$here")"
player="${CRATEKEEPER_PLAYER_FOLDER:-$(dirname -- "$drive")/H2RECOVERY}"
files="$HOME/.cache/cratekeeper-drive" # everything this script puts on the computer

fail() {
  echo "$1" >&2
  exit 1
}

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) computer=mac-arm64 ;;
  Darwin-x86_64) computer=mac-x86_64 ;;
  Linux-aarch64) computer=linux-aarch64 ;;
  Linux-x86_64) computer=linux-x86_64 ;;
  *) fail "Cratekeeper does not run on this computer: $(uname -s) $(uname -m)" ;;
esac

# A missing database must not look like a new, empty Cratekeeper.
[[ -f "$here/home/cratekeeper.db" ]] || fail "No database found in $here/home"

PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
  if command -v brew >/dev/null; then
    install="brew install ffmpeg"
  elif [[ $computer == mac-* ]]; then
    install="brew install ffmpeg (get Homebrew from https://brew.sh first)"
  elif command -v apt >/dev/null; then
    install="sudo apt install ffmpeg"
  elif command -v pacman >/dev/null; then
    install="sudo pacman -S ffmpeg"
  else
    install="install ffmpeg with your package manager"
  fi
  fail "ffmpeg is missing on this computer. Do this once, then start again: $install"
fi

env="$files/env-$(cat "$here/app/version")"
if [[ ! -f "$env/ready" ]]; then
  echo "First start of this version: setting up Cratekeeper in $files."
  echo "This needs internet and takes a few minutes."
  rm -rf -- "$files"/env-* # an older version, or a set-up that was interrupted
  mkdir -p "$files"
  cp "$here/app/uv-$computer" "$files/uv"
  chmod +x "$files/uv"
  export UV_NO_CACHE=1 UV_PYTHON_INSTALL_DIR="$files/python"
  "$files/uv" venv --quiet --managed-python --python 3.12 "$env"
  "$files/uv" pip install --quiet --python "$env/bin/python" --require-hashes \
    --requirement "$here/app/requirements.txt"
  "$files/uv" pip install --quiet --python "$env/bin/python" --no-deps "$here"/app/*.whl
  touch "$env/ready"
fi

PATH="$env/lib/python3.12/site-packages/nodejs_wheel/bin:$PATH"
export PATH
export CRATEKEEPER_HOME="$here/home"
export CRATEKEEPER_USE_REKORDBOX=false
export CRATEKEEPER_MUSIC_FOLDER="$drive/Music/DJing/Tidal/mp3"
export CRATEKEEPER_BANDCAMP_FOLDER="$drive/Music/DJing/Bandcamp/Playlists"
export CRATEKEEPER_TIDAL_ALBUMS_FOLDER="$drive/Music/Library/Tidal"
export CRATEKEEPER_OWNED_ALBUMS_FOLDER="$drive/Music/Library/Owned"
export CRATEKEEPER_PLAYER_FOLDER="$player"
export CRATEKEEPER_PLAYER_SYNC_SCRIPT="$here/h2-music-sync/sync.command"
export H2_SYNC_DRIVE="$drive" H2_SYNC_CARD="$player" H2_SYNC_STATE="$files/player-sync"

[[ $# -gt 0 ]] || set -- ui
exec "$env/bin/cratekeeper" "$@"
