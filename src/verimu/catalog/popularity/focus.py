"""Focus set and baseline draws (design §14.2, §14 baseline workflow; spec FR-05, FR-06,
FR-60, AC-13).

Pure functions of plain data: the same inputs and seed always give the same members.
Strata and candidates are iterated in sorted order and drawn with `random.Random(seed)`.
"""

import random
from dataclasses import dataclass


class DrawError(ValueError):
    """The draw cannot be made; nothing is written."""


def proportional(sizes: dict[str, int], total: int) -> dict[str, int]:
    """Split `total` over strata in proportion to their sizes, by largest remainder, so the
    quotas add up exactly. No stratum gets more than its size. Ties go to the earlier
    stratum in sorted order."""
    available = sum(sizes.values())
    if total > available:
        raise DrawError(f"Cannot draw {total} from {available}.")
    if not total:
        return {k: 0 for k in sizes}
    share = {k: total * n / available for k, n in sizes.items()}
    quota = {k: int(x) for k, x in share.items()}
    order = sorted(sizes, key=lambda k: (-(share[k] - quota[k]), k))
    for k in order[:total - sum(quota.values())]:
        quota[k] += 1
    return dict(sorted(quota.items()))


def stratified(strata: dict[str, list[int]], total: int, rng: random.Random) -> list[int]:
    quotas = proportional({k: len(v) for k, v in strata.items()}, total)
    out: list[int] = []
    for k in sorted(strata):
        out += rng.sample(sorted(strata[k]), quotas[k])
    return sorted(out)


@dataclass(frozen=True)
class Candidate:
    recording: int
    segment: str
    """popular or long_tail."""
    decade: str
    """"1950s", ..., or "unknown"."""


@dataclass
class FocusDraw:
    members: dict[int, str]
    """Recording -> popular or drawn."""
    quotas: dict[str, int]
    popular: int
    drawn: int


def draw_focus(candidates: list[Candidate], size: int, seed: int) -> FocusDraw:
    """Every popular candidate, plus a seeded long-tail draw stratified by decade in
    proportion to the long-tail candidates, up to `size` (P-11). Refused when the popular
    candidates alone exceed `size`: the product owner decides (FR-05)."""
    popular = sorted(c.recording for c in candidates if c.segment == "popular")
    if len(popular) > size:
        raise DrawError(f"{len(popular)} popular originals exceed P-11 ({size}). The product "
                        "owner decides: raise P-11, or keep the highest-ranked (FR-05).")
    strata: dict[str, list[int]] = {}
    for c in candidates:
        if c.segment == "long_tail":
            strata.setdefault(c.decade, []).append(c.recording)
    want = min(size - len(popular), sum(len(v) for v in strata.values()))
    quotas = proportional({k: len(v) for k, v in strata.items()}, want)
    drawn = stratified(strata, want, random.Random(seed))
    members = {r: "popular" for r in popular} | {r: "drawn" for r in drawn}
    return FocusDraw(dict(sorted(members.items())), quotas, len(popular), len(drawn))


def grow(previous: dict[int, str], candidates: list[Candidate],
         not_songs: frozenset[int] = frozenset()) -> dict[int, str]:
    """A new version (FR-06): every earlier member, plus popular candidates not yet in.
    The only members removed are records a curator decided are not songs (product owner,
    2026-12-25)."""
    kept = {r: why for r, why in previous.items() if r not in not_songs}
    added = {c.recording: "popular" for c in candidates
             if c.segment == "popular" and c.recording not in previous
             and c.recording not in not_songs}
    return dict(sorted((kept | added).items()))


def draw_baseline(members: list[Candidate], sizes: dict[str, int], seed: int
                  ) -> list[Candidate]:
    """The baseline sample (P-10): `sizes` per segment, decades in proportion to their size
    within each segment (design §14, baseline workflow step 1)."""
    rng = random.Random(seed)
    by_rec = {c.recording: c for c in members}
    chosen: list[int] = []
    for segment in sorted(sizes):
        strata: dict[str, list[int]] = {}
        for c in members:
            if c.segment == segment:
                strata.setdefault(c.decade, []).append(c.recording)
        have = sum(len(v) for v in strata.values())
        if have < sizes[segment]:
            raise DrawError(f"The focus set has {have} {segment.replace('_', '-')} records; "
                            f"the baseline needs {sizes[segment]} (P-10).")
        chosen += stratified(strata, sizes[segment], rng)
    return [by_rec[r] for r in sorted(chosen)]


def decade_number(decade: str) -> int | None:
    """"1970s" -> 1970; "unknown" -> None (baseline_member.decade)."""
    return int(decade[:4]) if decade[:4].isdigit() else None
