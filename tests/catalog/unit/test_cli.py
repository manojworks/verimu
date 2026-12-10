"""Command-line structure: commands are grouped by package (design §3)."""

from typer.testing import CliRunner

from verimu.cli import app


def test_catalog_group_is_mounted():
    result = CliRunner().invoke(app, ["catalog", "--help"])
    assert result.exit_code == 0
    for group in ("db", "source", "params"):
        assert group in result.output


def test_migrations_are_packaged():
    from verimu.catalog.db import MIGRATIONS_DIR

    versions = sorted(p.name for p in (MIGRATIONS_DIR / "versions").iterdir())
    assert {"0001_schema.py", "0001_schema.sql", "0002_initial_data.py",
            "0002_initial_data.sql"} <= set(versions)
