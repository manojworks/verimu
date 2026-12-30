# Slice 9 plan: song grader and mark absent

Agreed by the product owner, 2026-12-30 (§6).

Covers spec FR-41 (priority score), FR-43 (mark absent), FR-50, FR-51 and FR-52, and design §13.

## 1. What slice 9 delivers
- Every song gets a **bucket**: text golden or not golden. *Golden* needs the audio link (Increment 2), so it is never given yet.
- A **not golden** song gets its **reasons**: each attribute that holds it back, and each credited person who is not confirmed.
- A focus song that is not golden gets a **priority score**: readiness, popularity and audio, weighted by P-12.
- The curator can **mark an attribute absent** on the item screen (the song page's *Flag or correct*).
- The **publish** shows a text-golden song as *Verified* in the music player.

Slice 10 uses the score: the song screen and the ranked band-1 queue. Slice 9 creates no review items.

## 2. Where the catalog stands (server, 2026-12-29)
- 10,000 focus songs. Every value is **proposed**: one source, never reviewed. None is provisionally accepted or verified.
- 13,689 people, all **proposed**. No person is confirmed.
- No audits yet (M5), so no cohort has passed.
- The 64 baseline songs are reviewed through **labels**, which are kept apart from catalog values (FR-60). The catalog values of those songs are unchanged.
- Lyrics checks: 11 cross-check failures and 2 NUL-byte failures. 51,706 lyrics are *not checkable*, which never holds a song back.
- 9,569 focus songs have views; 318 are on a curated list.

**So on day one every song is not golden**, and the reasons are mostly "unchecked". This is expected. Songs become text golden only through human decisions on catalog values and on people (see the questions in §6).

## 3. The grader
A pure function of one song's inputs:
- its current field values and their statuses;
- its lyrics check results;
- its credited people's confirmation state;
- the latest popularity row.

**Settled attribute** (FR-50):
- verified, including *absent*;
- or provisionally accepted in a cohort that passed its latest audit. There are no audits yet, so a provisionally accepted value is never settled. Its reason is *not audited*.
- Title and lyrics: either script is enough.

**Text golden** when:
- all nine attributes (P-01) are settled;
- none is disputed or unknown;
- every credited person is confirmed;
- no lyrics value has failed a check unless a human has since verified it.

**Reasons**, one entry each:
- `{field, status, cause}`, where cause is one of: unchecked, missing, unknown, disputed, not audited, or failed check (with the check's name);
- `{person_id, role}` for each person who is not confirmed; the name is shown from the catalog, so a renamed person adds no grade row.

**Left out** (product owner, 2026-12-25): records marked *not a song* get no grade. If a graded record is later marked, it gets one row with no bucket and the reason *not a song*. A record restored as a song is graded again.

**All songs, not just the focus set** (design §13). The 69,939 records outside and inside the focus set use the same function. On the first run that is one grade row each, about 70,000 rows.

## 4. Priority score
For each focus song that is not golden (design §13, P-12):
- **Readiness** is the mean over the nine attributes of each attribute's state weight:

  | State | Weight |
  |---|---|
  | settled | 1.0 |
  | names matched to confirmed people only | 0.75 |
  | names matched to proposed people | 0.5 |
  | present, unchecked | 0.25 |
  | missing, unknown or disputed | 0 |

- **Popularity** is the larger of log10(views) ÷ 7, capped at 1, and 0.5 per curated list, capped at 1.
- **Audio** is 0 for every song (deferred, spec open question 7).
- **Score** = 0.5 × readiness + 0.3 × popularity + 0.2 × audio.

**On day one** readiness only changes with missing attributes: no song has anything settled yet. It runs from about 0.11 (only title, film and singers present) to 0.36 (all nine present). So the order is mostly popularity until reviews land. Expected, and a reason to tune P-12 after 4–6 weeks of song review, as planned.

**Storage** (product owner, 2026-12-28):
- `song_priority` is a working table, rebuilt on every grader run: song, readiness, popularity, audio, score, parameter set, run. Slice 10's queue reads it.
- A `grade` row is appended only when a song's bucket or reasons change. It stores the score at that moment. A views refresh moves most scores and adds no grade rows.

## 5. When it runs
- **In full:** `verimu catalog grade`, a stage with a `pipeline_run`. It records a run only when a grade row is added or the scores change. A rerun on the same inputs adds nothing (rule 10).
  - **Nightly**, first in the publish unit: grade, then publish, then the names queue. The publish then uses the bucket.
  - **By hand** after a value-changing stage (seed, categories, focus grow), as the RUNBOOK says.
- **After a decision**, in the same transaction: the songs it touches are regraded, with the grade row pointing at the decision. That means a decision on a song's field value (the item screen, *not a song*), and a decision on a person, which regrades the songs that credit them. Their `song_priority` rows are updated too.

Design §13 says "at the end of every pipeline run". I propose nightly plus by hand, because the value-changing stages are run by hand and rarely. I'll write that into §13 if you agree.

## 6. Questions for you
1. **When is a person confirmed?** The design says: when a curator decision has verified the person's name in one script, or confirmed a merge into them. Nothing does that today. Person merges come in M3, and there's no person screen. So **no song can become text golden until there is a way to confirm people.** Options:
   - **(a) As designed.** Slice 10's song screen gains a *confirm this person* action with evidence. Songs become text golden only from then on.
   - **(b) Also count name links.** A name link decided *same* or *new*, with evidence (slice 15), confirms that person. It's a human decision with evidence about who the person is, but it doesn't check the spelling of their name.

   I recommend **(a)**. Confirming a person settles their name for every song that credits them, so it should be a decision about the person, not about one song. (b) would confirm someone on a single credit.
2. **Applying the baseline labels to the catalog** (FR-60, agreed for M1.5 but not yet scheduled). Without it, the 64 reviewed baseline songs stay not golden: their catalog values are still *proposed*. I recommend a **separate slice right after slice 9** rather than folding it in. It writes catalog values from the labels already recorded (76 songs and 742 labels on 2026-12-30), using the curator's existing decisions, so it needs no curator time. It deserves its own review. It also changes how the after-cleanup error rates are measured: only from a fresh sample, as already agreed.
3. **Published status.** Today every published song is *reviewed*. With the grader, a text-golden song is published as `text_golden` and shown as *Verified*. Others stay *reviewed*. This needs a small change to the published schema. Agree?
4. **Nightly grading** instead of "after every pipeline run" (§5). Agree?

**Decided (product owner, 2026-12-30):** 3 agreed (`text_golden` is published as *Verified*); 4 agreed (nightly, plus by hand after value-changing stages). 1 agreed (a): a person is confirmed once, by a decision about the person; baseline songs are not reviewed again. The person check is a short list ordered by how many focus songs credit each person, with the curator's baseline citation shown as a starting point (233 people on the 76 baseline songs done; the top 200 people cover every credit of about 2,000 focus songs). It is built with slice 10. 2 agreed: the baseline labels are applied to the catalog as verified values with the curator's own decisions, in their own slice right after slice 9; no curator time.

## 7. Build
- **Migration 0014:**
  - The `grade` bucket check changes from gold, silver and bronze to `text_golden`, `golden` and `not_golden`, with no bucket for a record left out. The table is empty, so nothing is lost.
  - `song_priority` (a working table: insert, update and delete for `verimu_app`).
  - Parameter set 4: P-01 lists all nine attributes. Set 3 still lists the six old core fields. It also holds the P-12 weights, P-13 (20 %) and the readiness weights.
  - `published.song.status` allows `text_golden`.
  - Tested in the schema guards.
- **`grade/` package:**
  - `rules.py`: the pure grader and score, unit-tested without a database;
  - `stage.py`: loads every song's inputs in a few set queries, grades, and writes the changed rows and `song_priority`.
- **Mark absent:** the item screen gains *Mark absent* for every attribute but the title. It stores `{"absent": true}` as verified, needs evidence (a justification is enough), and logs time.
- **Song page:** shows the bucket, the reasons and the score (design §11.6). The home page shows golden counts split by popular and long-tail (rule 9).
- **Publish:** reads the latest grade for `status`. The player's labels already show `text_golden` as *Verified*.
- **Units, RUNBOOK and docs:** the publish unit gains `verimu catalog grade` first. Also design §13, plan-m1 §0 and CLAUDE.md.
- **Tests** (design §17):
  - each FR-50 condition, one by one;
  - script fallback for title and lyrics;
  - not checkable vs failed lyrics checks;
  - absent counts as settled;
  - not a song is left out;
  - the score on known inputs;
  - a grade row only on a bucket or reason change;
  - a views change moves the score and adds no grade row;
  - a rerun adds nothing;
  - incremental regrade after a decision;
  - mark absent needs evidence and is refused for the title;
  - the publish status.

**Curator time:** none. Mark absent is one more action on an existing screen.

**Size:** about the size of slice 15.

## 8. Not in slice 9
- The band-1 song items, the song screen and the ranked queue (slice 10).
- Person confirmation (question 1; slice 10 if (a)).
- Applying baseline labels (question 2).
- Cohorts, audits and *provisionally accepted* (M5).
- The audio part of the score (M4 or the end of Increment 1).
