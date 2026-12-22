"""The nightly backup and the restore check (design §16; plan-m1 WP10 and "Done when" 5),
run against the PostgreSQL test container with the local PostgreSQL client tools."""

import datetime as dt
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from .conftest import create_catalog_db

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "deploy" / "scripts"

pytestmark = pytest.mark.skipif(not (shutil.which("pg_dump") and shutil.which("rsync")),
                                reason="needs the PostgreSQL client tools and rsync")


def run(script: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(SCRIPTS / script)], env={**os.environ, **env},
                          capture_output=True, text=True, timeout=120)


@pytest.fixture
def backup_env(admin_url, tmp_path):
    if tools_differ_from_server(admin_url):
        pytest.skip("local PostgreSQL client tools differ in version from the test server")
    name = "verimu_catalog_backup_" + tmp_path.name[-8:].lower().replace("-", "_")
    create_catalog_db(admin_url, name)
    return {"PGHOST": admin_url.host, "PGPORT": str(admin_url.port),
            "PGUSER": admin_url.username, "PGPASSWORD": admin_url.password,
            "VERIMU_BACKUP_DB": name, "VERIMU_BACKUP_DIR": str(tmp_path / "backups"),
            "VERIMU_BACKUP_OFFSITE_DAY": "0"}


def tools_differ_from_server(admin_url) -> bool:
    """pg_dump refuses a newer server, and a newer pg_restore emits settings an older server
    rejects. The catalog server's tools match its PostgreSQL 19, so these tests need local
    client tools of the test server's version."""
    out = subprocess.run(["pg_restore", "--version"], capture_output=True, text=True).stdout
    client = int(out.split()[-1].split(".")[0])
    engine = create_engine(admin_url)
    with engine.connect() as conn:
        server = int(conn.execute(text("SHOW server_version_num")).scalar_one()) // 10000
    engine.dispose()
    return client != server


def test_backup_then_restore_check(backup_env, admin_url):
    r = run("backup.sh", backup_env)
    assert r.returncode == 0, r.stderr
    dumps = list(Path(backup_env["VERIMU_BACKUP_DIR"]).glob("verimu-catalog-*.dump"))
    assert len(dumps) == 1 and oct(dumps[0].stat().st_mode)[-3:] == "600"
    # Rows added after the dump: the restore has fewer, which is fine.
    live = create_engine(admin_url.set(database=backup_env["VERIMU_BACKUP_DB"]))
    with live.begin() as conn:
        conn.execute(text("INSERT INTO catalog.curator (name, password_hash) VALUES ('x', 'h')"))
    live.dispose()
    r = run("restore-check.sh", backup_env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "restore check of" in r.stdout and "passed" in r.stdout
    assert "parameter_set" in r.stdout


def mount_of(path: Path) -> str:
    """The mount point holding `path`, as df reports it."""
    out = subprocess.run(["df", "-P", str(path)], capture_output=True, text=True).stdout
    return out.splitlines()[1].split()[-1]


def test_weekly_second_copy(backup_env, tmp_path):
    today = {"VERIMU_BACKUP_OFFSITE_DAY": str(dt.date.today().isoweekday())}
    r = run("backup.sh", {**backup_env, **today})
    assert r.returncode == 2 and "VERIMU_BACKUP_OFFSITE is not set" in r.stderr
    offsite = tmp_path / "offsite"
    offsite.mkdir()
    r = run("backup.sh", {**backup_env, **today, "VERIMU_BACKUP_OFFSITE": str(offsite)})
    assert r.returncode == 0, r.stderr
    assert len(list(offsite.glob("verimu-catalog-*.dump"))) == 1


def test_nightly_copy_to_a_mounted_disk(backup_env, tmp_path):
    """The catalog server copies every night to its external disk (product owner,
    2026-12-20), and only when that disk is mounted."""
    offsite = tmp_path / "disk" / "verimu"
    offsite.mkdir(parents=True)
    nightly = {"VERIMU_BACKUP_OFFSITE_DAY": "daily", "VERIMU_BACKUP_OFFSITE": str(offsite)}
    # Not a mount point, as when the disk is unplugged: refused, nothing copied.
    r = run("backup.sh", {**backup_env, **nightly,
                          "VERIMU_BACKUP_OFFSITE_MOUNT": str(tmp_path / "disk")})
    assert r.returncode == 3 and "is not mounted" in r.stderr
    assert not list(offsite.iterdir())
    assert len(list(Path(backup_env["VERIMU_BACKUP_DIR"]).glob("*.dump"))) == 1   # kept
    # The real mount point holding the folder: copied.
    r = run("backup.sh", {**backup_env, **nightly,
                          "VERIMU_BACKUP_OFFSITE_MOUNT": mount_of(offsite)})
    assert r.returncode == 0, r.stderr
    assert len(list(offsite.glob("verimu-catalog-*.dump"))) == 1


def test_list_collections_go_into_the_second_copy(backup_env, tmp_path):
    """Collections live in /var/lib/verimu/lists and go into the nightly second copy
    (product owner, 2026-12-22; design §14.1). Nothing already copied is removed."""
    offsite = tmp_path / "offsite"
    offsite.mkdir()
    lists = tmp_path / "lists"
    nightly = {"VERIMU_BACKUP_OFFSITE_DAY": "daily", "VERIMU_BACKUP_OFFSITE": str(offsite),
               "VERIMU_BACKUP_FILES": str(lists)}
    r = run("backup.sh", {**backup_env, **nightly})
    assert r.returncode == 0, r.stderr
    assert "does not exist yet; skipped" in r.stdout
    (lists / "binaca" / "20261222T150324Z").mkdir(parents=True)
    (lists / "binaca" / "20261222T150324Z" / "list.csv").write_text("list,entry_no\n")
    r = run("backup.sh", {**backup_env, **nightly})
    assert r.returncode == 0, r.stderr
    copied = offsite / "files" / "lists" / "binaca" / "20261222T150324Z" / "list.csv"
    assert copied.read_text() == "list,entry_no\n"
    (lists / "binaca" / "20261222T150324Z" / "list.csv").unlink()
    r = run("backup.sh", {**backup_env, **nightly})
    assert r.returncode == 0 and copied.exists(), "the second copy keeps what it has"


def test_restore_check_without_a_backup_fails(backup_env):
    r = run("restore-check.sh", backup_env)
    assert r.returncode == 1 and "no backup" in r.stderr
