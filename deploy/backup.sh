#!/usr/bin/env bash
# Black Star NVR - encrypted backup of everything that is not video.
#
#   sudo ./backup.sh                  make a backup now
#   sudo ./backup.sh --install-timer  run it every night at 02:30 (systemd timer)
#   sudo ./backup.sh --remove-timer
#
# Backed up: config/ (settings, database, access periods), .env (passwords, tokens), ntfy/
# (guard accounts), and from the storage folder clips/faces (Face Library) and
# clips/unauthorized (incidents). Not backed up: recordings (size the RAID for them) and
# config/model_cache (./build.sh --models-only downloads it again).
#
# The database is copied with SQLite's online backup, so the NVR keeps running. The archive
# is encrypted with AES-256 using backup.key; without that key a backup cannot be restored,
# so keep a copy of the key somewhere safe away from the server (password manager, safe).
#
# Settings in .env: BACKUP_DIR (default ./backups; ideally a NAS or second disk),
# BACKUP_KEEP (default 14), BACKUP_KEY_FILE (default ./backup.key).
set -euo pipefail
cd "$(dirname "$0")"
SITE_DIR="$(pwd)"

export MSYS_NO_PATHCONV=1 # Git Bash on Windows: leave paths inside the container alone

# tr: an .env saved by a Windows editor has CRLF line endings
env_value() { sed -n "s/^$1=//p" .env 2>/dev/null | tr -d '\r' | tail -1; }

case "${1:-}" in
  --install-timer)
    command -v systemctl >/dev/null || { echo "The nightly timer needs Linux with systemd." >&2; exit 1; }
    [ "$(id -u)" = 0 ] || { echo "Run with sudo." >&2; exit 1; }
    cat > /etc/systemd/system/blackstar-backup.service <<EOF
[Unit]
Description=Black Star NVR backup
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=${SITE_DIR}/backup.sh
EOF
    cat > /etc/systemd/system/blackstar-backup.timer <<'EOF'
[Unit]
Description=Nightly Black Star NVR backup

[Timer]
OnCalendar=*-*-* 02:30
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now blackstar-backup.timer
    systemctl list-timers blackstar-backup.timer --no-pager
    echo "Nightly backup enabled. Logs: journalctl -u blackstar-backup"
    exit 0 ;;
  --remove-timer)
    [ "$(id -u)" = 0 ] || { echo "Run with sudo." >&2; exit 1; }
    systemctl disable --now blackstar-backup.timer 2>/dev/null || true
    rm -f /etc/systemd/system/blackstar-backup.service /etc/systemd/system/blackstar-backup.timer
    systemctl daemon-reload
    echo "Nightly backup removed."
    exit 0 ;;
  -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
  "") ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac

umask 077 # backups and the key are readable by root only
[ -f .env ] || { echo "No .env here; run this in the site folder (/opt/blackstar)." >&2; exit 1; }
BACKUP_DIR="$(env_value BACKUP_DIR)"; BACKUP_DIR="${BACKUP_DIR:-./backups}"
BACKUP_KEEP="$(env_value BACKUP_KEEP)"; BACKUP_KEEP="${BACKUP_KEEP:-14}"
KEY_FILE="$(env_value BACKUP_KEY_FILE)"; KEY_FILE="${KEY_FILE:-./backup.key}"
STORAGE="$(env_value BLACKSTAR_STORAGE)"; STORAGE="${STORAGE:-./storage}"

if [ ! -s "$KEY_FILE" ]; then
  openssl rand -base64 48 > "$KEY_FILE"
  echo "Created the backup key ${KEY_FILE}."
  echo "IMPORTANT: copy this file somewhere safe away from the server. Without it no backup can be restored."
fi
chmod 600 "$KEY_FILE"

mkdir -p "$BACKUP_DIR"
stamp="$(date +%Y-%m-%d_%H%M%S)"
out="${BACKUP_DIR}/blackstar-backup-${stamp}.tar.gz.enc"
work="$(mktemp -d "${BACKUP_DIR}/.work-XXXXXX")"
trap 'rm -rf "$work"' EXIT

# 1. Consistent copy of the database while the NVR runs.
db_copy="config/.backup-frigate.db"
rm -f "$db_copy"
if docker compose ps --status running --services 2>/dev/null | grep -qx blackstar-nvr; then
  docker compose exec -T blackstar-nvr python3 -c "
import sqlite3
src = sqlite3.connect('/config/frigate.db')
dst = sqlite3.connect('/config/.backup-frigate.db')
src.backup(dst)
dst.close(); src.close()"
elif [ -f config/frigate.db ]; then
  cp config/frigate.db "$db_copy"   # NVR stopped: the file is consistent as it is
fi

# 2. One archive: site files, the database copy, Face Library and incidents.
members=(config .env)
[ -d ntfy ] && members+=(ntfy)
storage_members=()
for d in clips/faces clips/unauthorized; do [ -d "${STORAGE}/${d}" ] && storage_members+=("$d"); done

{
  tar -C "$SITE_DIR" -cf - \
    --exclude='config/model_cache' --exclude='config/frigate.db' \
    --exclude='config/frigate.db-wal' --exclude='config/frigate.db-shm' \
    --exclude='config/backup.db' --exclude='config/*.lock' --exclude='config/.last-backup' \
    --transform 's,^config/\.backup-frigate\.db$,config/frigate.db,' \
    "${members[@]}"
} > "$work/site.tar"
if [ "${#storage_members[@]}" -gt 0 ]; then
  tar -C "$STORAGE" -cf "$work/storage.tar" --transform 's,^,storage/,' "${storage_members[@]}"
  tar -A -f "$work/site.tar" "$work/storage.tar"
fi
rm -f "$db_copy"

gzip -c "$work/site.tar" \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass "file:${KEY_FILE}" -out "${out}.part"
mv "${out}.part" "$out"
sha256sum "$out" | sed 's,  .*/,  ,' > "${out}.sha256"

# 3. Keep the newest BACKUP_KEEP backups.
ls -1t "${BACKUP_DIR}"/blackstar-backup-*.tar.gz.enc 2>/dev/null | tail -n +"$((BACKUP_KEEP + 1))" \
  | while read -r old; do rm -f "$old" "${old}.sha256"; done

# 4. Tell the watchdog (it warns when the last backup is too old).
printf '%s %s\n' "$(date +%s)" "$(basename "$out")" > config/.last-backup

echo "Backup written: ${out} ($(du -h "$out" | cut -f1))"
