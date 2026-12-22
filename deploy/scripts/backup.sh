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
# - On copy days, the folders in VERIMU_BACKUP_FILES (space-separated; default
#   /var/lib/verimu/lists, the list collections, design §14.1) are copied too, to
#   $VERIMU_BACKUP_OFFSITE/files/<folder name>/. Nothing is deleted there: collections are never
#   changed or removed. A folder that does not exist yet is skipped; one that cannot be read
#   fails the script (exit 4), so the missing copy is noticed.
# Connection: libpq settings (PGHOST, PGUSER, ...); on the server, the postgres user by peer.
set -euo pipefail

DB="${VERIMU_BACKUP_DB:-verimu_catalog}"
DIR="${VERIMU_BACKUP_DIR:-/var/backups/verimu}"
KEEP_DAYS="${VERIMU_BACKUP_KEEP_DAYS:-30}"
OFFSITE="${VERIMU_BACKUP_OFFSITE:-}"
OFFSITE_DAY="${VERIMU_BACKUP_OFFSITE_DAY:-daily}"
OFFSITE_MOUNT="${VERIMU_BACKUP_OFFSITE_MOUNT:-}"
OFFSITE_KEEP_DAYS="${VERIMU_BACKUP_OFFSITE_KEEP_DAYS:-365}"
FILES="${VERIMU_BACKUP_FILES-/var/lib/verimu/lists}"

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
    for src in $FILES; do
        if [ ! -e "$src" ]; then
            echo "files: $src does not exist yet; skipped"
            continue
        fi
        if [ -d "$OFFSITE" ]; then mkdir -p "$OFFSITE/files"; fi
        if ! rsync --archive "${src%/}" "$OFFSITE/files/"; then
            echo "error: could not copy $src to $OFFSITE/files/ (can the backup user read it?)" >&2
            exit 4
        fi
        echo "files: $src copied to $OFFSITE/files/$(basename "${src%/}")"
    done
fi
