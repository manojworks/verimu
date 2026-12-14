"""Time logging (design §11.3; spec FR-66, AC-12).

The item page sends a heartbeat every minute while the curator has used the keyboard or
mouse in that minute. Time between heartbeats counts, unless the gap is over ten minutes:
then that gap is left out and the decision is marked `seconds_capped`.
"""

from datetime import datetime

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.model.tables import decision, review_timer
from verimu.catalog.registry.parameters import current_parameter_set

IDLE_LIMIT_SECONDS = 600


def open_timer(conn: Connection, item_id: int, curator_id: int) -> int:
    return conn.execute(insert(review_timer).values(review_item_id=item_id,
                                                    curator_id=curator_id)
                        .returning(review_timer.c.id)).scalar_one()


def beat(conn: Connection, timer_id: int, curator_id: int,
         now: datetime | None = None) -> tuple[int, bool] | None:
    """Add the time since the last heartbeat. Returns (seconds, capped), or None if the timer
    is unknown, belongs to someone else or is already used by a decision."""
    row = conn.execute(select(review_timer).where(review_timer.c.id == timer_id)
                       .with_for_update()).one_or_none()
    if row is None or row.curator_id != curator_id or row.decision_id is not None:
        return None
    now = now or conn.execute(select(func.now())).scalar_one()
    gap = max(0, int((now - row.last_beat_at).total_seconds()))
    seconds, capped = row.seconds, row.capped
    if gap > IDLE_LIMIT_SECONDS:
        capped = True
    else:
        seconds += gap
    conn.execute(update(review_timer).where(review_timer.c.id == timer_id)
                 .values(seconds=seconds, capped=capped, last_beat_at=now))
    return seconds, capped


def attach(conn: Connection, timer_id: int, decision_id: int) -> None:
    conn.execute(update(review_timer).where(review_timer.c.id == timer_id)
                 .values(decision_id=decision_id))


def week_hours(conn: Connection, curator_id: int) -> tuple[float, float]:
    """Hours logged this week (Monday to Sunday) by the curator, and the weekly budget."""
    seconds = conn.execute(select(func.coalesce(func.sum(decision.c.seconds_spent), 0)).where(
        decision.c.curator_id == curator_id,
        decision.c.created_at >= func.date_trunc("week", func.now()))).scalar_one()
    _, values = current_parameter_set(conn)
    return seconds / 3600, float(values.get("curator_budget_hours_per_week", 0))
