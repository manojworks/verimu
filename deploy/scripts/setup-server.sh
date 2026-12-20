#!/usr/bin/env bash
# Root steps of the catalog server setup (deploy/RUNBOOK.md section 1). Run with sudo:
#   sudo /opt/verimu/deploy/scripts/setup-server.sh db         # roles, database, env files
#   sudo /opt/verimu/deploy/scripts/setup-server.sh services   # systemd units, backup folder,
#                                                              # first backup, restore check
#
# `db` generates the two catalog role passwords and writes them only into
# /etc/verimu/verimu.env (owner verimu, mode 600): nobody types or sees them (rule 11). It asks
# for the source database's read-only password and the YouTube API key without echoing them.
# Roles and database that already exist are kept, with new passwords, but only while the
# database holds no pipeline run, snapshot or freeze. It never overwrites the env file.
set -euo pipefail

ETC=/etc/verimu
ENV_FILE=$ETC/verimu.env
BACKUP_ENV=$ETC/backup.env
DB=verimu_catalog
CODE=/opt/verimu
SOURCE_HOST=10.0.0.27
SOURCE_DB=manjodb
SOURCE_USER=claude-read
LYRICS=/srv/verimu/lyrics
BACKUP_DIR=/var/backups/verimu
BACKUP_DISK=/mnt/bluesea

cd /
[ "$(id -u)" = 0 ] || { echo "error: run with sudo" >&2; exit 1; }

psql_postgres() { sudo -u postgres psql --no-psqlrc -v ON_ERROR_STOP=1 -q "$@"; }

setup_db() {
    if [ -e "$ENV_FILE" ]; then
        echo "error: $ENV_FILE already exists; not overwritten" >&2
        exit 1
    fi
    local roles db_owner used=0
    roles=$(psql_postgres -Atc "SELECT count(*) FROM pg_roles
            WHERE rolname IN ('verimu_owner', 'verimu_app')")
    db_owner=$(psql_postgres -Atc "SELECT pg_get_userbyid(datdba) FROM pg_database
            WHERE datname = '$DB'")
    if [ -n "$db_owner" ]; then
        if [ "$db_owner" != verimu_owner ]; then
            echo "error: database $DB is owned by $db_owner, not verimu_owner" >&2
            exit 1
        fi
        used=$(psql_postgres -d "$DB" -Atc "SELECT CASE WHEN to_regclass('catalog.pipeline_run')
            IS NULL THEN 0 ELSE (SELECT count(*) FROM catalog.pipeline_run)
            + (SELECT count(*) FROM catalog.source_snapshot)
            + (SELECT count(*) FROM catalog.snapshot_freeze) END")
    fi
    if [ "$used" != 0 ]; then
        echo "error: database $DB already holds runs, snapshots or a freeze; not touched" >&2
        exit 1
    fi
    if [ "$roles" != 0 ] && [ "$roles" != 2 ]; then
        echo "error: only one of verimu_owner and verimu_app exists; not touched" >&2
        exit 1
    fi
    local host
    host=$(ip -4 -o route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
    read -rsp "Password of the source database account $SOURCE_USER: " source_pw; echo
    read -rsp "YouTube Data API key (Enter to skip): " youtube_key; echo
    [ -n "$source_pw" ] || { echo "error: no source password given" >&2; exit 1; }

    local owner_pw app_pw secret source_quoted
    owner_pw=$(openssl rand -hex 24)
    app_pw=$(openssl rand -hex 24)
    secret=$(openssl rand -base64 32 | tr -d '\n')
    source_quoted=$(SOURCE_PW="$source_pw" python3 -c \
        'import os, urllib.parse; print(urllib.parse.quote(os.environ["SOURCE_PW"], safe=""))')

    # Passwords go to psql on stdin, never on a command line.
    if [ "$roles" = 2 ]; then
        echo "Keeping roles verimu_owner and verimu_app; setting new passwords."
        psql_postgres <<SQL
ALTER ROLE verimu_owner LOGIN PASSWORD '$owner_pw';
ALTER ROLE verimu_app LOGIN PASSWORD '$app_pw';
SQL
    else
        psql_postgres <<SQL
CREATE ROLE verimu_owner LOGIN PASSWORD '$owner_pw';
CREATE ROLE verimu_app LOGIN PASSWORD '$app_pw';
SQL
    fi
    if [ -n "$db_owner" ]; then
        echo "Keeping the empty database $DB."
    else
        psql_postgres -c "CREATE DATABASE $DB OWNER verimu_owner"
    fi
    install -d -m 755 -o root -g root "$ETC"
    umask 077
    cat > "$ENV_FILE" <<ENV
# Catalog server settings (deploy/RUNBOOK.md). Written by setup-server.sh on $(date -I).
VERIMU_CATALOG_DB_URL=postgresql+psycopg://verimu_app:$app_pw@localhost:5432/$DB
VERIMU_CATALOG_OWNER_DB_URL=postgresql+psycopg://verimu_owner:$owner_pw@localhost:5432/$DB
VERIMU_SOURCE_DB_URL=postgresql+psycopg://$SOURCE_USER:$source_quoted@$SOURCE_HOST:5432/$SOURCE_DB
VERIMU_LYRICS_ROMAN_DIR=$LYRICS/roman
VERIMU_LYRICS_DEVANAGARI_DIR=$LYRICS/devanagari
VERIMU_SESSION_SECRET=$secret
VERIMU_SERVE_HOST=$host
VERIMU_SERVE_PORT=8765
VERIMU_YOUTUBE_API_KEY=$youtube_key
ENV
    chown verimu:verimu "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    cat > "$BACKUP_ENV" <<ENV
VERIMU_BACKUP_DB=$DB
VERIMU_BACKUP_DIR=$BACKUP_DIR
VERIMU_BACKUP_OFFSITE=$BACKUP_DISK/verimu
VERIMU_BACKUP_OFFSITE_MOUNT=$BACKUP_DISK
VERIMU_BACKUP_OFFSITE_DAY=daily
ENV
    chmod 600 "$BACKUP_ENV"
    echo "Roles verimu_owner and verimu_app, database $DB: ready. $ENV_FILE and $BACKUP_ENV written."
    echo "The curator app will listen on $host:8765."
}

setup_services() {
    [ -e "$ENV_FILE" ] || { echo "error: run the db step first" >&2; exit 1; }
    install -d -m 700 -o postgres -g postgres "$BACKUP_DIR"
    install -m 644 "$CODE"/deploy/systemd/verimu-curator.service \
        "$CODE"/deploy/systemd/verimu-backup.service \
        "$CODE"/deploy/systemd/verimu-backup.timer /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now verimu-curator.service verimu-backup.timer
    systemctl --no-pager --lines=0 status verimu-curator.service | head -3
    systemctl list-timers verimu-backup.timer --no-pager | head -2
    echo "First backup:"
    systemctl start verimu-backup.service
    journalctl -u verimu-backup.service -n 3 --no-pager -o cat
    echo "Restore check:"
    # backup.env holds no secrets, but only root can read it: pass its settings on.
    (cd / && sudo -u postgres env $(grep -v '^#' "$BACKUP_ENV" | xargs) \
        "$CODE"/deploy/scripts/restore-check.sh)
}

case "${1:-}" in
    db) setup_db ;;
    services) setup_services ;;
    *) echo "usage: $0 db|services" >&2; exit 2 ;;
esac
