"""Curator upload-count checks (design §14.1, product owner 2026-12-15).

A curator looks at the uploads the pipeline counted for a 1950s-1980s song (the source's
linked video plus uploads found by search), searches YouTube for the song, and either
confirms the total or enters the total they find. Their results measure how well the
automated count works: the agreement metric below is shown in the app and the trial report.
"""

import re
import statistics
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.model.tables import decision, review_item, view_check
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import timelog
from verimu.catalog.review.decisions import DecisionError, Evidence

POPULAR_VIEWS = 1_000_000
VERDICT = {"accept": "confirmed", "enter": "corrected", "unknown": "unknown"}
_URL = re.compile(r"https?://\S+")


def parse_views(text: str) -> int:
    """A view count as curators type it: 1234567, 1,234,567, 1.2M, 850k, 12 lakh, 1.5 crore."""
    t = text.strip().lower().replace(",", "").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(k|m|lakh|lac|crore|cr)?", t)
    if not m:
        raise DecisionError("Enter the total views as a number, such as 2500000, 2.5M or "
                            "25 lakh.")
    factor = {None: 1, "k": 1_000, "m": 1_000_000, "lakh": 100_000, "lac": 100_000,
              "crore": 10_000_000, "cr": 10_000_000}[m.group(2)]
    return round(float(m.group(1)) * factor)


def upload_links(text: str) -> list[str]:
    return _URL.findall(text or "")


def decide_views(conn: Connection, item_id: int, curator_id: int, action: str,
                 evidence: Evidence, views_text: str = "", uploads_text: str = "",
                 timer_id: int | None = None) -> int:
    """Record one upload-count check. Raises DecisionError, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None or item.kind != "view_check":
        raise DecisionError("No such upload-count check.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    if action not in VERDICT:
        raise DecisionError("Choose: the count is about right, enter the count you found, "
                            "or mark unknown.")
    if action == "unknown" and not (evidence.citation.strip() or evidence.justification.strip()):
        evidence = Evidence("none")
    evidence.check(action)
    curator_views = parse_views(views_text) if action == "enter" else None
    links = upload_links(uploads_text) if action == "enter" else None
    if action == "enter" and not links:
        raise DecisionError("List the links of the uploads you counted, one per line.")

    seconds, capped = 0, False
    if timer_id is not None:
        timed = timelog.beat(conn, timer_id, curator_id)
        if timed is not None:
            seconds, capped = timed
    _, params = current_parameter_set(conn)
    decision_id = conn.execute(insert(decision).values(
        review_item_id=item_id, curator_id=curator_id, action=action,
        evidence_kind=evidence.kind, citation=evidence.citation.strip() or None,
        citation_url=evidence.citation_url.strip() or None,
        justification=evidence.justification.strip() or None, seconds_spent=seconds,
        seconds_capped=capped, single_reviewer=not params.get("second_review_enabled", False),
    ).returning(decision.c.id)).scalar_one()
    if timer_id is not None:
        timelog.attach(conn, timer_id, decision_id)
    automated = item.target.get("automated", {})
    conn.execute(insert(view_check).values(
        review_item_id=item_id, recording_id=int(item.target["entity_id"]),
        automated_views=int(automated.get("views", 0)),
        automated_uploads=automated.get("uploads", []), verdict=VERDICT[action],
        curator_views=curator_views, curator_uploads=links, decision_id=decision_id))
    conn.execute(update(review_item).where(review_item.c.id == item_id)
                 .values(state="done", closed_at=func.now()))
    return decision_id


@dataclass
class Metrics:
    checked: int
    open: int
    unknown: int
    confirmed: int
    corrected: int
    agree_popular: int
    """Checks where the automated count and the curator's are on the same side of 1M."""
    median_ratio: float | None
    """Median of curator total / automated total, over corrected checks."""
    by_decade: dict[str, dict[str, int]]

    @property
    def agreement(self) -> float | None:
        judged = self.confirmed + self.corrected
        return self.agree_popular / judged if judged else None


def metrics(conn: Connection) -> Metrics:
    rows = conn.execute(
        select(view_check.c.verdict, view_check.c.automated_views, view_check.c.curator_views,
               review_item.c.target["decade"].astext.label("decade"))
        .join(review_item, review_item.c.id == view_check.c.review_item_id)).all()
    open_items = conn.execute(select(func.count()).where(
        review_item.c.kind == "view_check", review_item.c.state == "open")).scalar_one()
    agree, ratios = 0, []
    by: dict[str, dict[str, int]] = {}
    for r in rows:
        d = by.setdefault(r.decade or "unknown", {"checked": 0, "agree": 0, "judged": 0})
        d["checked"] += 1
        if r.verdict == "unknown":
            continue
        d["judged"] += 1
        curator = r.automated_views if r.verdict == "confirmed" else r.curator_views
        same = (curator >= POPULAR_VIEWS) == (r.automated_views >= POPULAR_VIEWS)
        agree += same
        d["agree"] += same
        if r.verdict == "corrected" and r.automated_views:
            ratios.append(r.curator_views / r.automated_views)
    count = {v: sum(1 for r in rows if r.verdict == v) for v in VERDICT.values()}
    return Metrics(len(rows), open_items, count["unknown"], count["confirmed"],
                   count["corrected"], agree, statistics.median(ratios) if ratios else None,
                   dict(sorted(by.items())))


def as_dict(m: Metrics) -> dict[str, Any]:
    return {"checked": m.checked, "open": m.open, "confirmed": m.confirmed,
            "corrected": m.corrected, "unknown": m.unknown, "agree_popular": m.agree_popular,
            "agreement": m.agreement, "median_ratio": m.median_ratio,
            "by_decade": m.by_decade}
