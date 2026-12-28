#!/usr/bin/env bash
# Black Star NVR - check or restore a backup made by backup.sh.
#
#   ./restore.sh --check backups/blackstar-backup-<date>.tar.gz.enc   test it, change nothing
#   sudo ./restore.sh backups/blackstar-backup-<date>.tar.gz.enc      restore it
#
# Restoring stops the NVR, watchdog and ntfy, moves the current config/, .env, ntfy/,
# Face Library and incidents aside (*.before-restore-<time>, nothing is deleted), unpacks
# the backup and starts everything again. Needs the backup.key the backup was made with
# (BACKUP_KEY_FILE in .env, default ./backup.key).
#
# On a replacement server: build or load the image, copy deploy/ to the site folder, add
# backup.key and the backup file, and run this. No .env is needed: it is in the backup, and
# so is the storage path, so mount the recordings disk at the same place first.
set -euo pipefail
cd "$(dirname "$0")"

export MSYS_NO_PATHCONV=1 # Git Bash on Windows: leave paths inside the container alone

# env_value NAME [FILE]: empty when the file or the name does not exist
env_value() { [ -f "${2:-.env}" ] || return 0; sed -n "s/^$1=//p" "${2:-.env}" | tr -d '\r' | tail -1; }

CHECK=0
if [ "${1:-}" = "--check" ]; then CHECK=1; shift; fi
FILE="${1:-}"
[ -n "$FILE" ] && [ -f "$FILE" ] || { sed -n '2,15p' "$0"; exit 2; }

KEY_FILE="$(env_value BACKUP_KEY_FILE)"; KEY_FILE="${KEY_FILE:-./backup.key}"
[ -s "$KEY_FILE" ] || { echo "Backup key not found: ${KEY_FILE}" >&2; exit 1; }

if [ -f "${FILE}.sha256" ]; then
  expected="$(cut -d' ' -f1 "${FILE}.sha256")"
  [ "$(sha256sum "$FILE" | cut -d' ' -f1)" = "$expected" ] \
    || { echo "Checksum mismatch: the backup file is damaged." >&2; exit 1; }
fi

decrypt() { openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass "file:${KEY_FILE}" -in "$FILE"; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
decrypt | tar -xzf - -C "$work" \
  || { echo "Cannot decrypt or unpack: wrong key or damaged file." >&2; exit 1; }

faces=0; incidents=0
[ -d "$work/storage/clips/faces" ] && faces="$(find "$work/storage/clips/faces" -type f | wc -l)"
[ -d "$work/storage/clips/unauthorized" ] && incidents="$(find "$work/storage/clips/unauthorized" -type f | wc -l)"
echo "Backup contents: $(basename "$FILE")"
echo "  settings:      $( [ -f "$work/config/config.yml" ] || [ -f "$work/config/config.yaml" ] && echo yes || echo MISSING)"
echo "  database:      $( [ -f "$work/config/frigate.db" ] && du -h "$work/config/frigate.db" | cut -f1 || echo none)"
echo "  .env:          $( [ -f "$work/.env" ] && echo yes || echo MISSING)"
echo "  ntfy accounts: $( [ -d "$work/ntfy" ] && echo yes || echo none)"
echo "  Face Library:  ${faces} files"
echo "  incidents:     ${incidents} files"
# the version and storage path that will be in use after the restore
IMAGE="blackstar-nvr:$(env_value BLACKSTAR_VERSION "$work/.env")"
have_image=0; docker image inspect "$IMAGE" >/dev/null 2>&1 && have_image=1
if [ -f "$work/config/frigate.db" ] && [ "$have_image" = 0 ]; then
  echo "  database check: skipped (needs the image ${IMAGE})"
elif [ -f "$work/config/frigate.db" ]; then
  # pwd -W: the Windows form of the path, which Docker Desktop needs
  check_dir="$(cd "$work/config" && { pwd -W 2>/dev/null || pwd; })"
  result="$(docker run --rm --entrypoint= -v "${check_dir}:/check:ro" "$IMAGE" \
    python3 -c "import sqlite3; print(sqlite3.connect('file:/check/frigate.db?immutable=1', uri=True).execute('PRAGMA integrity_check').fetchone()[0])" 2>&1 || true)"
  echo "  database check: ${result}"
  [ "$result" = ok ] || { echo "The database in this backup is damaged; use another backup." >&2; exit 1; }
fi
[ "$CHECK" = 1 ] && { echo "Backup OK."; exit 0; }

[ "$(uname -s)" != Linux ] || [ "$(id -u)" = 0 ] || { echo "Run with sudo to restore." >&2; exit 1; }
[ "$have_image" = 1 ] || { echo "Build or load ${IMAGE} first (the version in the backup's .env)." >&2; exit 1; }
STORAGE="$(env_value BLACKSTAR_STORAGE "$work/.env")"; STORAGE="${STORAGE:-./storage}"
echo "Storage folder: ${STORAGE}"
read -r -p "Replace the current settings, Face Library and incidents with this backup? [y/N] " answer
[ "$answer" = y ] || [ "$answer" = Y ] || { echo "Nothing changed."; exit 0; }

stamp="$(date +%Y-%m-%d_%H%M%S)"
docker compose stop >/dev/null 2>&1 || true

aside() { [ -e "$1" ] && mv "$1" "$1.before-restore-${stamp}"; return 0; }
aside .env
mkdir -p config "config.before-restore-${stamp}"
# keep the downloaded models in place; move everything else in config/ aside
find config -mindepth 1 -maxdepth 1 ! -name model_cache -exec mv {} "config.before-restore-${stamp}/" \;
# only set aside what the backup replaces
[ -d "$work/ntfy" ] && aside ntfy
[ -d "$work/storage/clips/faces" ] && aside "${STORAGE}/clips/faces"
[ -d "$work/storage/clips/unauthorized" ] && aside "${STORAGE}/clips/unauthorized"

cp -a "$work/config/." config/
cp -a "$work/.env" .env
[ -d "$work/ntfy" ] && cp -a "$work/ntfy" ntfy
mkdir -p "${STORAGE}/clips"
[ -d "$work/storage/clips/faces" ] && cp -a "$work/storage/clips/faces" "${STORAGE}/clips/faces"
[ -d "$work/storage/clips/unauthorized" ] && cp -a "$work/storage/clips/unauthorized" "${STORAGE}/clips/unauthorized"

docker compose up -d
echo "Restored. The previous files are kept as *.before-restore-${stamp}; delete them once all is well."
