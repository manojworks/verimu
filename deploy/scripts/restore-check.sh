#!/usr/bin/env bash
# Restore the newest backup into a scratch database and compare it with the live catalog
# (plan-m1 "Done when" 5: backups have run, with a test restore).
# Passes when the restore succeeds, has the same migration version, and no table holds more
# rows than the live catalog: no role may delete catalog rows, so a restore taken earlier
# can only hold fewer. Prints the counts. The scratch database is dropped afterwards.
set -euo pipefail

DB="${VERIMU_BACKUP_DB:-verimu_catalog}"
DIR="${VERIMU_BACKUP_DIR:-/var/backups/verimu}"
SCRATCH="${DB}_restore_check"

latest=$(ls -1t "$DIR"/verimu-catalog-*.dump 2>/dev/null | head -1 || true)
if [ -z "$latest" ]; then
    echo "error: no backup in $DIR" >&2
    exit 1
fi
cleanup() { dropdb --if-exists "$SCRATCH"; }
trap cleanup EXIT
dropdb --if-exists "$SCRATCH"
createdb "$SCRATCH"
pg_restore --no-owner --no-privileges --exit-on-error --dbname="$SCRATCH" "$latest"

counts() {
    psql --no-psqlrc --tuples-only --no-align --field-separator=' ' --dbname="$1" <<'SQL'
SELECT 'alembic_version', (SELECT version_num FROM catalog.alembic_version);
SELECT table_name, (xpath('/row/c/text()',
       query_to_xml(format('SELECT count(*) AS c FROM catalog.%I', table_name), false, true, '')))[1]::text
FROM information_schema.tables
WHERE table_schema = 'catalog' AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'
ORDER BY table_name;
SQL
}
restored=$(counts "$SCRATCH")
live=$(counts "$DB")

status=0
printf '%-24s %12s %12s\n' table restored live
while read -r table count; do
    now=$(awk -v t="$table" '$1 == t {print $2}' <<< "$live")
    printf '%-24s %12s %12s\n' "$table" "$count" "$now"
    if [ "$table" = alembic_version ]; then
        [ "$count" = "$now" ] || { echo "error: migration version differs" >&2; status=1; }
    elif [ -z "$now" ] || [ "$count" -gt "$now" ]; then
        echo "error: $table has more rows restored than live" >&2
        status=1
    fi
done <<< "$restored"
echo "restore check of $(basename "$latest"): $([ $status = 0 ] && echo passed || echo FAILED)"
exit $status
