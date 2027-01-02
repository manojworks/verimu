# Slice 11 plan: list-entry review and the catalog-gap list

Proposed to the product owner and agreed, 2027-01-01: all four recommendations in §8 (product owner, 2027-01-01).

Covers spec FR-49 (list-entry review), FR-06 (the list-entry exception) and FR-48 (band 5), and design §14.1 step 3. Follows the decisions of 2026-12-24: ambiguous, weak and unmatched list entries go to a band-5 queue with five outcomes; list-entry items are exempt from the focus filter; the matcher is improved before the queue opens; a list match counts only in popularity.

## 1. What slice 11 delivers
- **A better list matcher (11a).** It finds more of the songs the lists name, with no curator time. Before any match is stored, a dry run gives the numbers and a spot check of new matches, as in slice 8b.
- **List-entry review (11b)** in band 5: one item per distinct entry (list, title and film) that the matcher could not place. One decision covers every play of that entry.
- **Five outcomes** (FR-49): this song; this song, with attributes that look wrong; not in the catalog; not a song; can't tell.
- **The catalog-gap list:** a page and a CSV download for the product manager. It lists the songs the lists name that the catalog does not have.
- **Links count.** A *this song* link is stored like a match. It raises the song's list count, so a song on a second list becomes popular at the next segment run.

## 2. Where things stand (server, read-only survey, 2027-01-01)
- **Lists ingested:** two. *Binaca Geetmala* (738 plays, 717 distinct entries) and *Purani Filmon Ka Sangeet* (16,765 plays, 3,790 distinct entries). *Chhaya Geet* names no films and is not ingested.
- **Matched:** Binaca 622 of 717 distinct entries (87 %), *Purani Filmon Ka Sangeet* 2,552 of 3,790 (67 %).
- **Left for review:** 1,332 distinct entries, 5,336 plays.
  - Binaca 95, *Purani Filmon Ka Sangeet* 1,237.
  - By decade of the entry: 1930s 34, 1940s 365, 1950s 818, 1960s 75, 1970s 36, 1980s 4.
  - *Purani Filmon Ka Sangeet* plays per entry: 442 played once, 211 twice, the most-played 77 times.
- **Why they were not placed:**

  | What the probe found | Entries |
  |---|---|
  | Candidates exist, none strong enough or in one song (ambiguous, weak) | 128 |
  | The film is in the catalog and a song on it has a close title (similarity 75–90, under the matcher's 90) | 495 |
  | The film is in the catalog, but no song on it is close | 659 |
  | Neither the film nor the title is found | 42 |
  | The title is found on another film (for example "CID" against the catalog's "C. I. D.") | 8 |

  The 495 look like spelling variants ("Leke pehla pehla pyaar" on *C.I.D.*, "Dunya mein hum aaye hain to" on *Mother India*). The 659 and 42 looked like songs the catalog does not have. One example given here, "Chanda maama door ke" on *Vachan* (1955), was wrong: the spelling rule matched it to the catalog's "Chandaamaamaa Dur Ke Pue Pakaaen Bur Ke" (2027-01-01).
- **Effect on popularity:** small.
  - Only **4** open entries could put a song on a second list and make it popular (2 on each list).
  - Only **10** have a candidate in the focus set.
  - 2,901 songs are on exactly one list (the single-list watch list).
- **So the main product of slice 11 is the catalog-gap list,** not the popularity change. It is mostly 1940s and 1950s film songs.
- **Curator time logged:** 2.2 hours in the week of 2026-12-28 (baseline 2.0, name links 0.2). Bands 1–3 hold 9,641 song reviews, 5,176 person checks and 298 baseline records.

## 3. The better matcher (11a)
The rules of 8b stay, and run first, so no match they make is lost or moved. Only for an entry they do not place:
- **Spelling variants:** a fold used only for list titles, on top of the comparison key. It merges common romanizations ("eh" and "ah", doubled vowels, "w" and "v", "z" and "j", a dropped final "a"), so "pehla" meets "pahla".
- **Short film names:** a film of three letters or fewer ("CID") is compared with the spaces and dots removed, as longer names already are.
- **Alternative film names** the list gives ("Rang Raliyan aka Pathan"): each name is tried.
- **Candidates down to 75:** when the film matches, a song whose title is 75–90 similar becomes a candidate. It is never matched automatically: the entry becomes *weak*, so the curator sees the candidate and needs one click.

**Measured before stored.** `verimu catalog lists match --dry-run` reports the new matches and candidates per list, and a sample of 50 new matches for a spot check. I show you the numbers and the sample. Matches are stored only after you agree, as in 8b. My guess, before measuring: about 150–300 new automatic matches, and about 400 entries move from *unmatched* to *weak* with a candidate.

**Measured (dry run on the server, 2027-01-01):**
- **509 more distinct entries matched** (2,134 plays): Binaca 39 plays, *Purani Filmon Ka Sangeet* 2,095. All by the spelling rule (33 plays as version families).
- **Spot check:** 50 sampled new matches (seed 11) and the 20 with the lowest scores. None is wrong. Three of the lowest-scored are likely but not certain ("aa jaa re nindiya" = "Aaja Ri Aa Nindiya", "le lo le lo do phool" = "Lelo Lelo Phuldani Lelo", "ye hum naachtay hai.n, good dancer" = "Ye Hum Nachto Re Good Dancer Rambha").
- **Left for review:** 825 distinct entries (Binaca 58, *Purani Filmon Ka Sangeet* 767): 10 ambiguous, 386 weak with a candidate, 429 with no candidate. With decision 1, about 396 review items and about 429 probable gaps.
- One safeguard more than planned: an entry the earlier rules find in two songs stays ambiguous; the spelling rule does not decide it.

## 4. List-entry review (11b)
**Items.** A stage, `verimu catalog lists queue`, makes one `list_entry` item per distinct entry (list, title key, film key) that no rule placed and no curator decided.
- Band 5, with no focus filter (FR-06, CLAUDE.md rule 8).
- `records_affected` is the number of plays.
- It runs nightly, after the songs queue. A rerun creates nothing (rule 10).
- An open item whose entry the matcher now places (a better rule, a new catalog song) is closed as *superseded*.
- About 1,330 items the first night, fewer after 11a. Question 1 could cut this to about 600.

**Order** (FR-49):
1. entries whose match would put a song on a second list (a segment change);
2. entries with a candidate in the focus set;
3. Binaca entries;
4. *Purani Filmon Ka Sangeet* entries, by plays, most first.

Within each group, entries with candidates come first, then ties go to the lower entry id.

**Screen** (sample data; a mockup comes before building).
```
List entry · Purani Filmon Ka Sangeet · played 77 times                  [Skip]
─────────────────────────────────────────────────────────────────────
As the list gives it:  "ai phool ha.ns ke ... jeenay ka Dhang dikhaye jaa"
                       Parwaana (1947) · singers: Suraiya · music: Khurshid Anwar
                       first played 2011-03-04 · archive.org link
Candidates in the catalog:
  ( ) Ae Phool Hans Ke Jeene Ka Dhang · Parwana (1947) · Suraiya · K. Anwar   title 0.82
      "ae phool hans ke jeene ka dhang dikhaye ja…"                [Song page]
  ( ) Other songs on Parwana (1947): 6 more ▸
Find another song: [                    ] [Search]
─────────────────────────────────────────────────────────────────────
( ) This song (the one chosen above)
( ) This song, but its attributes look wrong
( ) Not in the catalog: note [                              ]
( ) Not a song (an announcement, a filler)
( ) Can't tell
Evidence: (•) Citation [              ]  ( ) How do you know? [              ]
                                                              [Save]
```
- **This song:** the entry is linked to the chosen song, for every play. The song's lists gain this list at the next segment run.
- **This song, attributes look wrong:** the same link. Then the screen opens the song's review (band 1) if it has one, else its song page, to flag the attributes. The fix needs its own evidence; the list entry is never evidence (rule 7).
- **Not in the catalog:** the entry goes on the catalog-gap list, with the curator's note.
- **Not a song:** the entry is closed and counts for nothing.
- **Can't tell:** needs no evidence. The item closes, and the nightly queue does not raise it again. The gap page's *Check this entry* opens a new item.
- The other four need evidence, as every curator action does. A short *How do you know?* is enough ("same title, film and singer", "searched the catalog by title and film").
- **Find another song** searches the catalog by title, as the header search does. A found song can be chosen like a candidate.

**Storage.**
- `list_link`: a new append-only table. It holds the list, the title and film keys, the outcome, the recording (for the two *this song* outcomes), the note and the decision. It gets the append-only trigger, and no UPDATE or DELETE for `verimu_app`.
- A *this song* link also writes `popularity_match` rows (with `decision_id`) for every play of the entry in the list's latest snapshot.
- When a list is ingested again, `lists match` applies each `list_link` to the new snapshot's entries by key (rule `decision`). So a decision is never lost, and never asked again.

**Segments.** A link changes popularity only through a segment run. I suggest adding `verimu catalog segment` to the nightly unit, after the lists queue (question 2). It writes nothing when its inputs have not changed. A song that becomes popular joins the focus set only with `verimu catalog focus grow`, which stays a step you approve, with your reason.

## 5. The catalog-gap list
- **A page** (`/lists/gaps`, linked from the home page): one row per distinct entry.
  - Title, film and year as the list gives them, the lists it is on, plays, and the singers and music director the list names.
  - The outcome: *not in the catalog* (the curator's note, who and when), or *probable gap* (question 1).
- **Download as CSV,** for the product manager.
- **Popular and long-tail:** an entry that is not in the catalog has no segment. The page gives counts by list and by decade instead (rule 9 applies to catalog figures).
- **No song is added** to the catalog in this increment: the sources are read-only (rule 2). Filling gaps is a later decision.

## 6. What it takes in curator time
The budget is 4 hours a week, one curator. Band 5 comes after song review, person checks and the baseline, so the general *Next* reaches list entries only when the other bands are empty. The curator works on list entries with the *Start* button.
- **An entry with a candidate:** about 1 minute (check the candidate, one click, a short justification). About 600 entries after 11a: about 10 hours.
- **An entry with no candidate:** about 2 minutes (search, then usually *not in the catalog*). About 700 entries: about 23 hours.
- **All of them:** about 33 hours, or 8 weeks of the whole budget. With question 1, about 10 hours.
- **The high-value ones first:** the 4 segment changers and the 10 with a focus candidate take about 20 minutes.

These are estimates. The capacity slice (12) replaces them with measured times.

## 7. Build
- **11a, matcher:**
  - `popularity/lists.py`: the spelling fold, short film names, alternative film names, candidates down to 75 (weak only); matcher version `list-matcher-3`;
  - `lists match --dry-run`, with the spot-check sample;
  - tests: each new rule, no earlier match lost or moved, a 75–90 title never matched automatically.
- **11b, review:**
  - migration 0016: review kind `list_entry`; table `list_link` (append-only, grants); tested in the schema guards;
  - `review/list_entries.py`: the queue stage, the screen context (the entry, its plays, candidates, other songs on the film, search) and the decision (the five outcomes; the links; `popularity_match` rows with the decision);
  - `popularity/lists.py`: `lists match` applies `list_link` decisions by key;
  - `review/queue.py`: band-5 order for list entries;
  - templates: `list_entry.html`, the gap page, home page counts;
  - CLI: `verimu catalog lists queue`, and `lists gaps --out <file>` for the CSV on the server;
  - nightly unit: lists queue, and segment (question 2);
  - docs: design §14.1 step 3 and §11.2, spec FR-49 where the wording changes, plan-m1 §0, RUNBOOK and CLAUDE.md.
- **Tests** (design §17), against PostgreSQL:
  - items for unplaced entries only, with no focus filter; a rerun creates nothing; superseded when the matcher places an entry;
  - order: segment changers, focus candidates, Binaca, then plays;
  - each outcome: the link and its `popularity_match` rows for every play; *attributes look wrong* opens the song's review; *not in the catalog* on the gap list; *not a song*; *can't tell* with no evidence and not raised again;
  - a link survives a new snapshot of the list;
  - a link that puts a song on a second list makes it popular at the next segment run;
  - the gap page and its CSV.

**Size:** smaller than slice 10: one screen, one queue, one report. Two commits, in this order:
- **11a:** the matcher, after you agree to the dry-run numbers and the spot check;
- **11b:** the review and the gap list, with a mockup of the screen before building and screenshots before the commit.

## 8. Decisions (product owner, 2027-01-01)
The product owner agreed to all four recommendations below.

1. **Entries with no candidate at all** (about 700 after 11a). Each would cost about 2 minutes, and most will end *not in the catalog*. I suggest they go straight onto the gap list as **probable gaps** (the matcher found no candidate; not reviewed by a curator), not into the queue. The curator reviews any of them from the gap page with *Check this entry*. This saves about 23 hours. Review items would then be made only for entries with a candidate, about 600.
2. **Segment run nightly.** I suggest `segment` runs nightly after the queues, so a link's effect on popularity shows the next day. Adding songs to the focus set stays a manual `focus grow`, with your reason.
3. **"Attributes look wrong"** links the song and then opens its song review, or its song page for *Flag or correct*. No new kind of item is needed. FR-49 says "a curator-raised review item on the song"; the song review, or a flag, is that item.
4. **Is now the right time?** Slice 11 costs no curator time to build, but its queue waits behind bands 1–3. Only 4 entries could change a song's segment. The gap list is the main result. I suggest building it now, in the order above, and leaving the curator's time on people, songs and the baseline until they run low.

## 9. Not in slice 11
- Adding gap songs to the catalog (a later decision; sources are read-only).
- *Chhaya Geet* and other lists without films.
- The §7 scorer for list matching (M2).
- Measured projections for band 5 (slice 12, capacity).
