"""Extending the upload-search sample to 300 songs per decade, 1950s to 2010s (D-1 §6a
add-on, product owner 2026-12-20)."""

from collections import Counter

import pytest
from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.model.tables import pipeline_run
from verimu.catalog.popularity import trial

from .test_lists import catalog  # noqa: F401  (the fixture catalog)


def sample_runs(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(pipeline_run).where(
            pipeline_run.c.stage == "view_search_sample")).scalar_one()


def test_extend_keeps_the_sample_and_fills_each_decade(catalog):  # noqa: F811
    with pytest.raises(stages.StageError, match="draw it with `views sample` first"):
        stages.views_sample_extend(catalog, seed=9, per_decade=5)
    first = stages.views_sample(catalog, 6, 5)
    added = stages.views_sample_extend(catalog, seed=9, per_decade=5)
    assert added
    with catalog.connect() as conn:
        songs = stages.latest_sample(conn)
        report = conn.execute(select(pipeline_run.c.report).where(
            pipeline_run.c.stage == "view_search_sample")
            .order_by(pipeline_run.c.id.desc()).limit(1)).scalar_one()
        c = trial.compute(trial.load(conn))
    assert songs[:len(first)] == first                       # the drawn songs stay
    assert report["seed"] == 9 and report["extends"]["size"] == len(first)
    assert len({c.grouping.song_of[e["recording"]] for e in songs}) == len(songs)
    assert all(c.views.get(c.grouping.song_of[e["recording"]], 0) < trial.VIEWS_POPULAR
               for e in added)
    have = Counter(e["decade"] for e in songs)
    for d in trial.EXTEND_DECADES:
        eligible = sum(1 for s in c.members if trial.song_decade(c, s) == d
                       and c.views.get(s, 0) < trial.VIEWS_POPULAR)
        assert have[d] == min(5, eligible) or (have[d] > 5 and not any(
            e["decade"] == d for e in added))

    # Rerunning, even with another seed, adds nothing and records no run (rule 10).
    runs = sample_runs(catalog)
    assert stages.views_sample_extend(catalog, seed=9, per_decade=5) == []
    assert stages.views_sample_extend(catalog, seed=10, per_decade=5) == []
    assert sample_runs(catalog) == runs
