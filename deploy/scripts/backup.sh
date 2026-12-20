#!/usr/bin/env bash
# Nightly catalog backup (design §16; plan-m1 WP10).
# - pg_dump in custom format, checked readable, kept for VERIMU_BACKUP_KEEP_DAYS (30) days;
# - a second copy to VERIMU_BACKUP_OFFSITE with rsync: a local folder on another disk (the
#   catalog server uses /mnt/bluesea/verimu, product owner 2026-12-20) or host:path.
#   VERIMU_BACKUP_OFFSITE_DAY says when: "daily" (the default) or an ISO weekday (7 = Sunday).
#   If VERIMU_BACKUP_OFFSITE is not set on a copy day, the local dump is kept and the script
#   fails, so the missing copy is noticed.
# - VERIMU_BACKUP_OFFSITE_MOUNT, if set, must be a mounted file system: if the disk is
#   unplugged, its mount point is an empty folder on the server's own disk, and a copy there
#   would protect nothing. The script then fails without copying.
# - Second copies in a local folder are kept VERIMU_BACKUP_OFFSITE_KEEP_DAYS (365) days.
# Connection: libpq settings (PGHOST, PGUSER, ...); on the server, the postgres user by peer.
set -euo pipefail

DB="${VERIMU_BACKUP_DB:-verimu_catalog}"
DIR="${VERIMU_BACKUP_DIR:-/var/backups/verimu}"
KEEP_DAYS="${VERIMU_BACKUP_KEEP_DAYS:-30}"
OFFSITE="${VERIMU_BACKUP_OFFSITE:-}"
OFFSITE_DAY="${VERIMU_BACKUP_OFFSITE_DAY:-daily}"
OFFSITE_MOUNT="${VERIMU_BACKUP_OFFSITE_MOUNT:-}"
OFFSITE_KEEP_DAYS="${VERIMU_BACKUP_OFFSITE_KEEP_DAYS:-365}"

# Whether a path is the top of a mounted file system (works on Linux and macOS).
is_mount_point() {
    local dir
    dir=$(cd "$1" 2>/dev/null && pwd -P) || return 1
    [ "$(df -P "$dir" | awk 'NR == 2 {print $NF}')" = "$dir" ]
}

umask 077
mkdir -p "$DIR"
file="$DIR/verimu-catalog-$(date +%Y%m%d-%H%M%S).dump"
pg_dump --format=custom --dbname="$DB" --file="$file.partial"
pg_restore --list "$file.partial" > /dev/null
mv "$file.partial" "$file"
find "$DIR" -name 'verimu-catalog-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "backup: $file ($(du -h "$file" | cut -f1))"

if [ "$OFFSITE_DAY" = daily ] || [ "$(date +%u)" = "$OFFSITE_DAY" ]; then
    if [ -z "$OFFSITE" ]; then
        echo "error: VERIMU_BACKUP_OFFSITE is not set: no second copy" >&2
        exit 2
    fi
    if [ -n "$OFFSITE_MOUNT" ] && ! is_mount_point "$OFFSITE_MOUNT"; then
        echo "error: $OFFSITE_MOUNT is not mounted: no second copy (is the disk plugged in?)" >&2
        exit 3
    fi
    rsync --archive "$file" "$OFFSITE/"
    if [ -d "$OFFSITE" ]; then
        find "$OFFSITE" -name 'verimu-catalog-*.dump' -mtime +"$OFFSITE_KEEP_DAYS" -delete
    fi
    echo "second copy: $OFFSITE/$(basename "$file")"
fi
