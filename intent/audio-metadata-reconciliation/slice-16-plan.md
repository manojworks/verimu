# Slice 16 plan: apply the baseline labels to the catalog

Agreed by the product owner, 2026-12-31 (§7).

Covers spec FR-60 (label reuse) and FR-43, and design §11.2 ("Label reuse"). Follows the decision of 2026-12-30 (plan-m1 §0): the labels are applied as verified values with the curator's own decisions, in a slice of their own, with no curator time.

## 1. What slice 16 delivers
- Each baseline answer of **confirm**, **correct** or **absent** becomes a **verified catalog value**, decided by the curator's own baseline decision.
- The grader then counts those attributes as **settled**. A baseline song stops looking unchecked, and its priority falls to what is really left: unresolved names, unknown attributes and unconfirmed people.
- A new stage, `verimu catalog baseline apply`, does it. It runs **nightly**, first in the publish unit, so each day's new labels and newly decided name links are applied.
- The **labels stay unchanged** (FR-60). The before error rate is still measured on them, against the frozen snapshot.
- The **music player shows no change**: it already publishes the labels.

## 2. Where the labels stand (server, 2026-12-31)
- 80 baseline records done: 78 songs and 2 *not a song*. 782 labels.
- The 2 *not a song* answers are already on the catalog (slice 13). Nothing more to do for them.
- The 78 songs have 780 labels, 10 rows each:

  | Answer | Labels |
  |---|---|
  | confirm | 607 |
  | correct | 109 |
  | absent | 15 |
  | unknown | 49 |

- **Every confirmation still matches the current catalog value.** No source value has changed since it was labelled. For lyrics, the hash of the text still matches.
- **Names.** Labels hold names as text, so each name must be turned into a catalog person or album:
  - 410 names have the same comparison key as the person or film the source credited, so they are that entry;
  - 3 have a reviewer's name link (slice 15);
  - 43 are still waiting for a name link (open band-5 items): 28 matched by name, 15 not linked.
  The 43 waiting names sit in 32 attributes, 15 of them actors.
- **No baseline song has a curator decision** on any attribute other than *not a song*, so no label meets an earlier human decision.
- **Lyrics corrections** (8):
  - 4 with the right text pasted, all Devanagari, all in the Devanagari row;
  - 4 with no text (garbled 3, wrong song 1).

## 3. How a label becomes a catalog value
**The decision is the label's own.** The new field value's `decision_id` is the label's decision, which holds the curator, the evidence and the logged time. Since there is no new decision:
- no time is counted twice (AC-12, FR-62);
- the value and the label point at one decision, so each value can be traced to its label.

**The value** is written with method `baseline_apply`, version 1, and confidence 1. It supersedes the current value, which stays in the history. When it equals the current value, it also copies that value's source links, so it keeps its snapshot reference (AC-06).

**What is written, by attribute:**

| Attribute | Catalog value written |
|---|---|
| Title | The label's text, in the script it records (`title_roman` or `title_devanagari`), with its comparison key. The other script is untouched. |
| Release year | The year. |
| Film / album | The album, resolved from the typed name (below). |
| Singers, music director, lyricist, actors | The people, resolved from the typed names, in the order typed. The order status is kept when the people and their order are unchanged, otherwise *unspecified*. |
| Categories | The category list's names (FR-25). |
| Lyrics, confirmed | The current text, **only** if its hash still matches the confirmed one. Otherwise the label waits, and the run reports it. |
| Lyrics, corrected with text | The pasted text, in its own script's field. |
| Absent | `{"absent": true}`, as *Mark absent* stores it. |

**Names to people and albums.** A typed name resolves in one of two ways:
- it has the same comparison key as the person or album the source credited;
- or a reviewer's name link says which entry it is (*same as*, or *new*, created with that decision).

An attribute is applied only when **every** name in it resolves. *Matched by name* is not enough: two people can share a name (design §11.7). An attribute with a waiting name is applied on the first night after its name link is decided. If the reviewer answered *can't tell*, the attribute is not applied, and the run reports it.

**A spelling correction to a name** (the label spells a credited person's name differently but with the same key) resolves to that person. It does **not** change the person's name. Names are checked once per person in the person check (slice 10).

**Never overwritten** (rule 5, FR-47):
- If the attribute already has any curator decision, the label is not applied. If the two values differ, the run lists the song and attribute.
- Each label is applied once. If any value already carries its decision, it is skipped, even if a later decision has superseded that value.
- So a rerun writes nothing (rule 10).

## 4. Effect on grades and the queue
- **699 attributes are applied on the first run**: 731 confirm, correct and absent answers, less the 32 waiting for a name link. The 32 follow as the name links are decided.
- **Settled attributes per song** after the first run (of nine):

  | Settled | Songs |
  |---|---|
  | 9 | 32 |
  | 8 | 32 |
  | 7 | 8 |
  | 4–6 | 6 |

  With every name link decided, 55 songs have all nine settled.
- **No song becomes text golden yet.** All 249 people credited on these songs are still *proposed*. The person check (slice 10) confirms them. The 32 songs then need nothing else.
- Each touched song is regraded in the same transaction, with the grade row pointing at the run. Its `song_priority` falls, so slice 10's queue puts unreviewed songs first.

## 5. The publish and the curator app
- **Publish.** It already shows the labels. A value applied from a label is treated as that label:
  - The publish reads the value it superseded as the catalog value.
  - The published songs, the "What the curator changed" values and the change log stay exactly as they are.
  - A later decision (song review, *Flag or correct*) wins, as now.
- **Song page.** A baseline song's attributes show as *verified*, with the curator's citation, and the history link shows the source value before it.
- **Home page.** The grades table shows the change in readiness. There are no golden counts yet.

## 6. When it runs
- **Nightly**, first in `verimu-publish.service`: baseline apply, then grade, then publish, then the names queue.
- **By hand:** `vc baseline apply` once after the deploy, then `vc grade`.
- A `pipeline_run` is recorded only when something is written. Its report gives:
  - the counts by attribute;
  - names still waiting for a link;
  - *can't tell* links;
  - lyrics whose text changed;
  - attributes skipped because of an earlier decision.

## 7. Questions for you
1. **Unknown answers (49).** The curator marked an attribute unknown in the baseline (actors 21, Devanagari lyrics 12, Roman lyrics 7, others 9). Options:
   - **(a) Apply them as unknown**, as *mark unknown* does on the item screen. The song page then says the curator looked and could not tell. The grader gives the reason *unknown*, not *unchecked*. The source value stays in the history and in the player.
   - **(b) Leave them proposed.** The grader keeps calling them *unchecked*, as if no one had looked.

   I recommend **(a)**. It is what the curator answered, and it tells the person reviewing the song later that this attribute was already researched once. Either way the song can come back in band 1 for that attribute.
2. **Lyrics marked wrong with no right text (4).** The current text is wrong and the right one isn't known. I recommend writing the attribute as **unknown**, as a *reject* on the item screen does. A wrong text then never counts as settled. The player keeps showing it as *wrong*, as now. The other script can still settle the lyrics attribute.
3. **Nightly, automatically.** The labels are applied every night, with no one choosing them, as agreed on 2026-12-30 ("no curator time"). Design §11.2 says "the curator *may* apply". I'll change that sentence to "the labels are applied nightly" if you agree.

**Decided (product owner, 2026-12-31):** all three recommendations agreed: 1 (a), unknown answers are applied as unknown; 2, lyrics marked wrong with no right text are applied as unknown; 3, the labels are applied nightly and automatically.

## 8. Build
- **No migration.** Values and decisions already exist. `baseline_apply` is a new method name.
- **`review/label_apply.py`**: plan the values from the labels, resolve names (credited key or name link), write and regrade. Planning is a pure function of a song's labels, current values and links, so it is unit-tested without a database.
- **CLI:** `verimu catalog baseline apply`, printing the report (§6).
- **Publish:** an applied value is read as its label (§5).
- **Units, RUNBOOK and docs:**
  - the publish unit gains `baseline apply` first;
  - spec FR-60 and design §11.2 ("Label reuse": built, nightly);
  - plan-m1 §0 and CLAUDE.md (the command list).
- **Tests** (design §17), against PostgreSQL:
  - each attribute kind;
  - title script;
  - names by credited key and by name link;
  - a waiting name holds back only its attribute;
  - *can't tell* is not applied;
  - absent;
  - lyrics hash changed;
  - pasted lyrics;
  - unknown (per question 1);
  - an earlier decision is never overwritten;
  - a label is applied once, even after a later decision;
  - source links copied when the value is unchanged;
  - the decision is the label's (no new decision, no time);
  - regrade;
  - the publish is unchanged after apply;
  - a rerun writes nothing.

**Curator time:** none.

**Size:** smaller than slice 9.

## 9. Not in slice 16
- Confirming people, and correcting their names' spelling (slice 10, the person check).
- Albums' names: an album's spelling is not changed by a song's label.
- The fresh sample for the after-cleanup error rates (FR-61, M5).
- The two *not a song* records (already done in slice 13).
