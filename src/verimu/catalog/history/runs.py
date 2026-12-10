"""Pipeline runs (design §5.4, NFR-03). Every stage records one run, committed on its own,
so a failed stage still leaves a record of what was tried."""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, func, insert, update

from verimu.catalog.model.tables import pipeline_run as run_table
from verimu.catalog.registry.parameters import current_parameter_set

REPO_ROOT = Path(__file__).resolve().parents[4]


def code_version() -> str:
    """The git commit of the running code, marked "-dirty" if it has uncommitted changes."""
    try:
        return subprocess.run(
            ["git", "describe", "--always", "--dirty", "--abbrev=12"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


@dataclass
class Run:
    id: int
    stage: str
    snapshot_ids: list[int] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


@contextmanager
def pipeline_run(engine: Engine, stage: str) -> Iterator[Run]:
    """Record a run: started before the work, marked succeeded or failed after it."""
    with engine.begin() as conn:
        param_id, _ = current_parameter_set(conn)
        run_id = conn.execute(
            insert(run_table)
            .values(stage=stage, code_sha=code_version(), parameter_set_id=param_id)
            .returning(run_table.c.id)
        ).scalar_one()
    run = Run(run_id, stage)
    status = "failed"
    try:
        yield run
        status = "succeeded"
    except BaseException as e:
        run.report.setdefault("error", f"{type(e).__name__}: {e}"[:2000])
        raise
    finally:
        with engine.begin() as conn:
            conn.execute(
                update(run_table)
                .where(run_table.c.id == run_id)
                .values(status=status, finished_at=func.now(),
                        snapshot_ids=run.snapshot_ids, report=run.report)
            )
