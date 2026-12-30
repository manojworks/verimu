"""Source registry, parameter sets and the CLI (FR-02, spec §10, design §4)."""

import pytest
from typer.testing import CliRunner

from verimu.catalog.config import get_settings
from verimu.catalog.registry import parameters, sources
from verimu.cli import app

INITIAL = {
    "source_postgresql": (3, "unknown-lineage"),
    "lyrics_files_roman": (3, "unknown-lineage"),
    "lyrics_files_devanagari": (3, "unknown-lineage"),
    "audio_tags_filenames": (3, "unknown-lineage"),
    "musicbrainz": (2, "musicbrainz"),
    "wikidata": (2, "wikidata"),
}


def test_initial_registry(app_conn):
    registered = {s.name: (s.tier, s.independence_group) for s in sources.list_sources(app_conn)}
    for name, expected in INITIAL.items():
        assert registered[name] == expected
    for name in INITIAL:
        assert sources.history(app_conn, name)[0]["change"]["action"] == "add"


def test_add_and_set_append_history(app_conn):
    sources.add_source(app_conn, name="geetmala_year_end", tier=None,
                       independence_group="popularity-only", usage_notes="popularity only",
                       evidence="D-1 proposal", changed_by="test")
    sources.set_source(app_conn, "geetmala_year_end", usage_notes="popularity only; radio",
                       evidence="Clarified kind", changed_by="test")
    rows = sources.history(app_conn, "geetmala_year_end")
    assert [r["change"]["action"] for r in rows] == ["add", "set"]
    assert rows[1]["change"]["previous"] == {"usage_notes": "popularity only"}
    assert sources.get_source(app_conn, "geetmala_year_end").usage_notes.endswith("radio")


@pytest.mark.parametrize("kwargs, message", [
    ({"evidence": " ", "changed_by": "test"}, "needs evidence"),
    ({"evidence": "x", "changed_by": ""}, "who made it"),
    ({"evidence": "x", "changed_by": "test", "tier": 4}, "Tier must be"),
    ({"evidence": "x", "changed_by": "test", "tier": 3}, "Nothing to change"),
])
def test_set_source_refusals(app_conn, kwargs, message):
    with pytest.raises(sources.RegistryError, match=message):
        sources.set_source(app_conn, "source_postgresql", **kwargs)


def test_duplicate_and_unknown_sources_refused(app_conn):
    with pytest.raises(sources.RegistryError, match="already exists"):
        sources.add_source(app_conn, name="wikidata", tier=2, independence_group="wikidata",
                           evidence="x", changed_by="test")
    with pytest.raises(sources.RegistryError, match="No source named"):
        sources.get_source(app_conn, "nope")


def test_current_parameter_set_matches_spec(app_conn):
    """Spec §10; set 2 (migration 0008) adds the signed-off P-08 and P-11 to set 1; set 3
    (migration 0010) adds the list-match threshold P-15 (product owner, 2026-12-24); set 4
    (migration 0014) lists all nine text attributes and adds P-12, P-13 and the readiness
    weights (design §13; slice 9)."""
    set_id, values = parameters.current_parameter_set(app_conn)
    assert set_id == 4 and values["P-15"] == 0.90
    assert values["P-08"]["views"] == 1_000_000 and values["P-08"]["lists"] == 2
    assert values["P-11"] == 10_000
    assert values["P-01"] == ["title", "release_year", "album", "singers", "music_director",
                              "lyricist", "actors", "categories", "lyrics"]
    assert values["P-12"] == {"readiness": 0.5, "popularity": 0.3, "audio": 0.2}
    assert values["P-13"] == 0.2
    assert values["readiness_weights"] == {"settled": 1.0, "confirmed_people": 0.75,
                                           "proposed_people": 0.5, "unchecked": 0.25,
                                           "open": 0}
    assert (values["P-02"], values["P-04"], values["P-05"], values["P-07"]) == (2, 0.9, 0.97, 30)
    assert values["P-10"] == {"total": 400, "popular": 200, "long_tail": 200}
    assert values["curator_budget_hours_per_week"] == 4
    assert values["second_review_enabled"] is False


def test_new_parameter_set_leaves_old_one(app_conn):
    _, values = parameters.current_parameter_set(app_conn)
    new_id = parameters.add_parameter_set(app_conn, {**values, "P-07": 20}, "Smaller audits")
    assert parameters.current_parameter_set(app_conn) == (new_id, {**values, "P-07": 20})
    with pytest.raises(ValueError, match="needs a note"):
        parameters.add_parameter_set(app_conn, values, "")


def test_cli_source_commands(catalog_urls, monkeypatch):
    monkeypatch.setenv("VERIMU_CATALOG_DB_URL", catalog_urls["app"])
    get_settings.cache_clear()
    runner = CliRunner()
    try:
        result = runner.invoke(app, ["catalog", "source", "list"])
        assert result.exit_code == 0, result.output
        assert "musicbrainz" in result.output

        result = runner.invoke(app, ["catalog", "source", "add", "cli_test_list", "--group",
                                     "popularity-only", "--evidence", "test", "--by", "test"])
        assert result.exit_code == 0, result.output
        result = runner.invoke(app, ["catalog", "source", "set", "cli_test_list", "--tier", "9",
                                     "--evidence", "test", "--by", "test"])
        assert result.exit_code == 1
        result = runner.invoke(app, ["catalog", "source", "history", "cli_test_list"])
        assert '"action": "add"' in result.output

        result = runner.invoke(app, ["catalog", "params", "show"])
        assert "Parameter set" in result.output and "P-10" in result.output
    finally:
        get_settings.cache_clear()
