#!/usr/bin/env bash
# Nightly catalog backup (design §16; plan-m1 WP10).
# - pg_dump in custom format, checked readable, kept for VERIMU_BACKUP_KEEP_DAYS (30) days;
# - on VERIMU_BACKUP_OFFSITE_DAY (ISO weekday, 7 = Sunday) the dump is also copied with rsync
#   to VERIMU_BACKUP_OFFSITE (for example backup@nas:/volume1/verimu). If that is not set,
#   the local dump is kept and the script fails, so the missing weekly copy is noticed.
# Connection: libpq settings (PGHOST, PGUSER, ...); on the server, the postgres user by peer.
set -euo pipefail

DB="${VERIMU_BACKUP_DB:-verimu_catalog}"
DIR="${VERIMU_BACKUP_DIR:-/var/backups/verimu}"
KEEP_DAYS="${VERIMU_BACKUP_KEEP_DAYS:-30}"
OFFSITE="${VERIMU_BACKUP_OFFSITE:-}"
OFFSITE_DAY="${VERIMU_BACKUP_OFFSITE_DAY:-7}"

umask 077
mkdir -p "$DIR"
file="$DIR/verimu-catalog-$(date +%Y%m%d-%H%M%S).dump"
pg_dump --format=custom --dbname="$DB" --file="$file.partial"
pg_restore --list "$file.partial" > /dev/null
mv "$file.partial" "$file"
find "$DIR" -name 'verimu-catalog-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "backup: $file ($(du -h "$file" | cut -f1))"

if [ "$(date +%u)" = "$OFFSITE_DAY" ]; then
    if [ -z "$OFFSITE" ]; then
        echo "error: VERIMU_BACKUP_OFFSITE is not set: no weekly off-server copy" >&2
        exit 2
    fi
    rsync --archive "$file" "$OFFSITE/"
    echo "off-server copy: $OFFSITE/$(basename "$file")"
fi
