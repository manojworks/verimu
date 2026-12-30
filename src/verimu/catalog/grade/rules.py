"""The song grader (design §13; spec FR-41, FR-50; slice 9). A pure function of one song's
inputs: no database here.

- An attribute is **settled** when its current value is verified (absent included). A
  provisionally accepted value would also need a cohort that passed its latest audit; there
  are no audits before M5, so it is never settled yet (reason *not audited*).
- Title and lyrics have two forms, one per script: the attribute takes its best form.
- **text golden**: every attribute (P-01) settled, none disputed or unknown, every credited
  person confirmed, and no lyrics value present that failed a check without a human verifying
  it since. *Not checkable* never holds a song back.
- **golden** needs a verified audio link (Increment 2): never given yet.
- The priority score orders curator work only (FR-41), never trust (FR-52).
"""

import math
from dataclasses import dataclass, field
from typing import Any

ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "title": ("title_roman", "title_devanagari"),
    "release_year": ("release_year",),
    "album": ("album",),
    "singers": ("singers",),
    "music_director": ("music_director",),
    "lyricist": ("lyricist",),
    "actors": ("on_screen_performers",),
    "categories": ("categories",),
    "lyrics": ("lyrics_roman", "lyrics_devanagari"),
}
"""P-01's nine text attributes (product owner, 2026-12-24) and the catalog fields of each."""
FIELDS = tuple(f for forms in ATTRIBUTES.values() for f in forms)
CREDIT_ROLES = {"singers": "singer", "music_director": "music_director",
                "lyricist": "lyricist", "on_screen_performers": "actor"}
LYRICS_FIELDS = ("lyrics_roman", "lyrics_devanagari")

TEXT_GOLDEN, GOLDEN, NOT_GOLDEN = "text_golden", "golden", "not_golden"

DEFAULT_WEIGHTS = {"settled": 1.0, "confirmed_people": 0.75, "proposed_people": 0.5,
                   "unchecked": 0.25, "open": 0.0}
DEFAULT_P12 = {"readiness": 0.5, "popularity": 0.3, "audio": 0.2}


@dataclass(frozen=True)
class Value:
    """One field's current value, as the grader needs it."""
    status: str
    present: bool = True
    """It has a value (absent counts as one); False for a value-less unknown."""
    persons: tuple[int, ...] = ()
    failed_checks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Inputs:
    values: dict[str, Value]
    confirmed: frozenset[int] | set[int]
    """Confirmed people: a decision verified their name (design §13)."""
    views: int | None = None
    lists: int = 0


@dataclass(frozen=True)
class Params:
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    p12: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_P12))

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> "Params":
        return cls({**DEFAULT_WEIGHTS, **values.get("readiness_weights", {})},
                   {**DEFAULT_P12, **values.get("P-12", {})})


@dataclass(frozen=True)
class Grade:
    bucket: str
    reasons: dict[str, list[dict[str, Any]]]
    readiness: float
    popularity: float
    audio: float
    score: float


def _form(fld: str, v: Value | None, confirmed, w: dict[str, float]) -> tuple[float, dict | None]:
    """(weight, reason or None when settled) for one field."""
    if v is None:
        return w["open"], {"field": fld, "status": None, "cause": "missing"}
    if v.status == "verified":
        return w["settled"], None
    if v.status in ("unknown", "disputed") or not v.present:
        return w["open"], {"field": fld, "status": v.status,
                           "cause": v.status if v.status in ("unknown", "disputed")
                           else "missing"}
    if fld in LYRICS_FIELDS and v.failed_checks:
        return w["open"], {"field": fld, "status": v.status, "cause": "failed_check",
                           "checks": list(v.failed_checks)}
    cause = "not_audited" if v.status == "provisionally_accepted" else "unchecked"
    if fld in CREDIT_ROLES and v.persons:
        weight = (w["confirmed_people"] if all(p in confirmed for p in v.persons)
                  else w["proposed_people"])
    else:
        weight = w["unchecked"]
    return weight, {"field": fld, "status": v.status, "cause": cause}


def popularity(views: int | None, lists: int) -> float:
    """The larger of log10(views) / 7 and 0.5 per curated list, each capped at 1 (§13)."""
    by_views = min(math.log10(views) / 7, 1.0) if views and views > 0 else 0.0
    return max(by_views, min(0.5 * lists, 1.0))


def grade(inp: Inputs, params: Params | None = None) -> Grade:
    p = params or Params()
    weights: list[float] = []
    attributes: list[dict[str, Any]] = []
    for attr, forms in ATTRIBUTES.items():
        results = [_form(f, inp.values.get(f), inp.confirmed, p.weights) for f in forms]
        best_weight, best_reason = max(results, key=lambda r: (r[1] is None, r[0]))
        weights.append(best_weight)
        if best_reason is not None:
            attributes.append({"attribute": attr, **best_reason})
        # FR-50: any lyrics form present that failed a check holds the song back.
        for _, reason in results:
            if (reason is not None and reason["cause"] == "failed_check"
                    and reason is not best_reason):
                attributes.append({"attribute": attr, **reason})
    people: list[dict[str, Any]] = []
    for fld, role in CREDIT_ROLES.items():
        v = inp.values.get(fld)
        for pid in dict.fromkeys(v.persons if v else ()):
            if pid not in inp.confirmed:
                people.append({"person_id": pid, "role": role})
    bucket = NOT_GOLDEN if attributes or people else TEXT_GOLDEN
    readiness = sum(weights) / len(weights)
    pop = popularity(inp.views, inp.lists)
    audio = 0.0  # deferred to M4 or the end of Increment 1 (spec open question 7)
    score = (p.p12["readiness"] * readiness + p.p12["popularity"] * pop
             + p.p12["audio"] * audio)
    return Grade(bucket, {"attributes": attributes, "people": people},
                 round(readiness, 4), round(pop, 4), audio, round(min(score, 1.0), 4))
