# Slice 10 plan: person check, song review and the ranked queue

Proposed to the product owner, 2026-12-31. Agreed 2027-01-01, with the changes in §8, and with the mockups of both screens. 10a (person check) and 10b (song review) built 2027-01-01. Built in 10b beyond this plan: a song with an open baseline item gets no song review until that item is done (design §11.2).

Covers spec FR-41 (song review and ranking), FR-43, FR-48 (bands) and FR-50, and design §11.1, §11.2 and §13. Follows the decisions of 2026-12-30: a person is confirmed once, by a decision about the person, in a list ordered by how many focus songs credit them, with the baseline citation as a starting point.

## 1. What slice 10 delivers
- **Person check** (band 2): one item per unconfirmed person credited on a focus song. The curator confirms the person's name, corrects its spelling, or says they can't tell. A confirmed person counts for every song that credits them.
- **Song review** (band 1): one item per focus song that is not golden and has something left to ask. The curator settles all its open attributes on one screen, with one citation able to support several of them.
- **The ranked queue:** songs by priority score, with every fifth song from the long tail (P-13). People by how many focus songs credit them.
- **The general *Next* keeps strict band order.** It does not hold back time for the baseline; the baseline's share may change (product owner, 2027-01-01).
- **The first text-golden songs.** 37 baseline songs have all nine attributes settled and wait only for their people (137 people). Once those people are confirmed, the songs are text golden and the player shows them as *Verified*.

## 2. Where things stand (server, 2026-12-31)
- **Baseline:** 92 of 400 records done, 308 left. 10–16 a day since 2026-12-25; median 2 minutes a record (90th percentile 3.6). At this pace it ends in late January.
- **Curator time logged:** 1.7 hours in the week of 2026-12-28 (baseline 1.6, name links 0.1). That is under the 4-hour budget.
- **Open items:** 308 baseline, 43 name links. Nothing in bands 1 and 2.
- **Focus songs not golden:** 9,998.
  - 9,908 have all nine attributes open: nobody has looked at them.
  - 53 baseline songs have one to five open attributes (mostly unknowns, or names waiting for a link).
  - 37 have every attribute settled and wait only for people.
  - 22 have only attributes the curator already marked **unknown** (§8, question 1).
- **Priority score:** the top of the ranking is all baseline songs, at readiness 1.0. An unreviewed song scores about 0.45 (popular) or 0.29 (long tail) at the median.
- **People:** 5,176 unconfirmed people are credited on focus songs that are not golden. 2,580 of them are on only one song.

  | Top people checked | Songs whose every person is then confirmed |
  |---|---|
  | 200 | 1,990 |
  | 500 | 4,080 |
  | 1,000 | 5,843 |

## 3. Person check (band 2)
**Items.** A stage, `verimu catalog people queue`, makes one `person_check` item for each unconfirmed person credited on a focus song that is not golden.
- It runs nightly after the grader, and the focus filter holds (rule 8).
- A rerun creates nothing (rule 10).
- An open item whose person gets confirmed some other way (for example, created by a name link) is closed as *superseded*.
- About 5,200 items the first night.

**Order.** The 137 people on songs that wait only for people come first, so the first songs become text golden within about a week (question 3). After them, people go by how many focus songs credit them, most first (`records_affected`).

**Screen.**
```
Person check · 41 of 5,176 left                                  [Skip]
─────────────────────────────────────────────────────────────────────
Name in the catalog:  Mohammed Rafi        Kind: individual
Credited as:  Singer 1,240 · Music director 2        (focus songs: 812)
Example songs:  Chaudhvin Ka Chand Ho (1960), Baharon Phool Barsao (1966), …
Other catalog people with this name or a similar one:  Mohd. Rafi (14 songs), Md Rafi (3)
   (shown for reference; merging them is person merges, M3)
The curator's baseline citations for this person:
   "HFGK vol. 3" on Dil Ka Bhanwar Kare Pukar (1963)        [Use this citation]
   "LP sleeve" on Yeh Duniya Yeh Mehfil (1970)             [Use this citation]
[Google: "Mohammed Rafi" singer]
─────────────────────────────────────────────────────────────────────
( ) The name is right as it is
( ) Correct the spelling: [                    ]
( ) Can't tell
Kind: (•) individual ( ) group
Evidence:  (•) Citation [                              ] URL [        ]
           ( ) How do you know? [                              ]
                                                             [Save]
```
- **The name is right:** action *accept*. The person's current name becomes verified, so the person is **confirmed** (design §13).
- **Correct the spelling:** action *enter*. A new verified name, with its comparison key, supersedes the old one, and the person is confirmed. Every song that credits them shows the new spelling, in the curator app and, after the nightly publish, in the player.
- **Can't tell:** no evidence needed. The item closes and the person stays unconfirmed. The songs that credit them cannot become text golden until someone confirms the person (from the person page's *Check this person*).
- **Kind** (individual or group) is shown and can be corrected in the same decision. Group member links stay with person merges (M3).
- **The Roman name** is the one checked. Devanagari names wait for M2 (product owner decision).
- **Regrade:** every song that credits the person is regraded in the same transaction, inside the focus set and outside it.
- **Baseline citations** come from the curator's label decisions on songs that credit this person. *Use this citation* copies one into the evidence box. The curator still chooses and saves.

## 4. Song review (band 1)
**Items.** A stage, `verimu catalog songs queue`, makes one `song_review` item for each focus song that is not golden and has at least one attribute to ask.
- It runs nightly after the people queue.
- **An attribute to ask** is one that is open (unchecked, missing, disputed, not audited or failed check). An attribute a curator already decided (verified, absent or unknown) is not asked again.
- So a baseline song is never reviewed again for what the curator already answered (decision of 2026-12-30). The 22 songs with only curator-unknown attributes get no item (question 1).
- An open item whose song becomes golden, leaves the focus set or has nothing left to ask is closed as *superseded*. A rerun creates nothing.
- About 9,960 items the first night (9,908 unreviewed songs and about 53 baseline songs).

**Order** (design §11.1, FR-41):
- curator-raised items in band 1 first, as now;
- then songs by their current `song_priority` score, highest first;
- after every four popular songs done, the highest-scoring long-tail song (P-13, 20 %);
- ties go to the lower recording id.

On day one the first songs are baseline songs with a name waiting or an open lyrics script. Then popular songs by views, since every unreviewed song has the same readiness.

**Screen.** It looks like the baseline screen, but it works on catalog values, so every answer takes effect at once.
```
Song review · popular · score 0.79 · 9,957 left                  [Skip]
─────────────────────────────────────────────────────────────────────
Chaudhvin Ka Chand Ho · Chaudhvin Ka Chand (1960)      [Google] [Song page]
Not golden because: 7 attributes unchecked, 2 missing; 3 people unconfirmed
─────────────────────────────────────────────────────────────────────
Title (Roman)   Chaudhvin Ka Chand Ho          ( ) Confirm ( ) Correct ( ) Unknown
Film / album    Chaudhvin Ka Chand             ( ) Confirm ( ) Correct ( ) Absent ( ) Unknown
Release year    1960                           …
Singers         Mohammed Rafi ✓confirmed       …
Music director  Ravi · to check →              …
Lyricist        Shakeel Badayuni · to check →  …
Actors          —  (missing)                   ( ) Correct ( ) Absent ( ) Unknown
Categories      [x] Romantic Songs  [ ] …      …
Lyrics (Roman)  ▸ chaudhvin ka chand ho…       ( ) Right ( ) Wrong: [problem] ( ) Absent ( ) Unknown
Lyrics (Devanagari)  none in the source        …
  Settled attributes are shown read-only, with who verified them and the citation.
─────────────────────────────────────────────────────────────────────
Same citation for all:  [                              ]   (each row may give its own)
                                                             [Save]
```
- **One decision per answered attribute**, with the shared or the row's own evidence. The logged time is split evenly (AC-12). The song is regraded once, at the end, in the same transaction.
- **Confirm** is *accept*: the current value becomes verified and keeps its sources. **Correct** is *enter*. **Absent** and **Unknown** work as on the item screen. The title cannot be absent. *Unknown* needs no evidence.
- **Credits are corrected with catalog people**, as on the item screen: an existing person from the search by comparison key, or a new one created with the decision (design §11.2). No typed names are left to link later.
- **The film** works the same way, with catalog albums.
- **Title and lyrics** show both scripts. Either settles the attribute (FR-15), so a script the source lacks can be left.
- **Every open attribute needs an answer.** *Unknown* is always possible, and *Skip* leaves the whole song for later.
- **People** are shown with their state. *To check* links to that person's check, which opens in the same tab and comes back to the song.

## 5. The queue
- Bands stay in order: 1 songs, 2 people, 3 baseline, 4 audits, 5 the rest.
- **The general *Next*** (the home page's *Next item*) stays as it is: the top of the lowest band with open items. Once slice 10 runs, that is song review, then person checks, then the baseline.
- **No P-14 rule on *Next*.** The baseline's share of the week may change (product owner, 2027-01-01). The curator keeps the baseline going with its Start button.
- **The Start buttons by kind** stay as they are. A curator working through people keeps getting people (design §11.1, "Working on one kind").
- **The home page** shows each new kind with its open count, and the number of songs left out because only unknowns remain.

## 6. What it takes in curator time
The budget is 4 hours a week, one curator. Until the baseline is done, half goes to the baseline and half (2 hours) to bands 1 and 2.
- **Person check:** about 1–1.5 minutes a person (name links took a median of 93 seconds, on 3 items). 2 hours is about 80–120 people a week.
  - The 137 people for the 37 waiting songs take about 1.5 weeks.
  - The top 200 people by focus songs take about 2 more weeks. After them, 1,990 songs have every person confirmed.
- **Song review:** an unreviewed song asks all nine attributes, like a baseline record, so about 2 minutes. That is about 60 songs a week once the baseline is done and 4 hours go to bands 1 and 2.
- **So the first golden songs come from the person check**, and song review starts in earnest when the baseline ends (late January). I suggest the curator spends the non-baseline time on people first, with the person check's Start button. The general *Next* gives song review first, by band order.

These are estimates. The capacity slice (12) replaces them with measured projections per band (FR-48, FR-66).

## 7. Build
- **Migration 0015:** the review kinds `song_review` and `person_check`. No new table, since items, decisions and values already exist. Tested in the schema guards.
- **`review/people.py`:** the people queue stage, the screen context (credits by role, similar names, baseline citations) and the person decision (name and kind, regrade of crediting songs).
- **`review/songs.py`:** the songs queue stage, the screen context (each attribute's value, status, sources and checks; what to ask), and the song decision (one decision per attribute, reusing the item screen's value parsing and entity creation).
- **`review/queue.py`:** band 1 order by `song_priority` with the P-13 interleave; band 2 order with the waiting-songs people first. The general *Next* is unchanged.
- **Templates:** `song_review.html` and `person_check.html`, sharing parts with the baseline and item screens; the home page's new counts; *Check this person* on the person page.
- **CLI:** `verimu catalog people queue` and `verimu catalog songs queue`.
- **Nightly unit:** baseline apply, grade, publish, names queue, people queue, songs queue.
- **Docs:**
  - design §11.1 (no P-14 rule on *Next*, band 2 order, song items), §11.2 (the two screens) and §13 (person check built);
  - spec FR-41 and FR-48 where the wording changes;
  - plan-m1 §0, RUNBOOK and CLAUDE.md.
- **Tests** (design §17), against PostgreSQL:
  - Items:
    - the queues create items only for focus songs and people on them, and a rerun creates nothing;
    - an item is superseded when its song becomes golden or its person is confirmed elsewhere;
    - curator-decided attributes are not asked again, and a song with only those gets no item.
  - Order:
    - band 1 by score, with every fifth pick from the long tail;
    - band 2 with waiting-song people first, then by focus songs;
    - kind streams give only their own kind.
  - Person check:
    - confirming makes the person confirmed and regrades every crediting song;
    - correcting the spelling writes a new keyed name;
    - *can't tell* needs no evidence and leaves the person unconfirmed;
    - the baseline citations are shown.
  - Song review:
    - one decision per attribute, with time split and the song regraded;
    - every open attribute needs an answer, and the title is never absent;
    - credits and the film are resolved to catalog entries, or created.
  - End to end: a baseline song becomes text golden once its last person is confirmed, and is published as *Verified*.

**Size:** larger than slice 9: two screens, two queues and the queue rule. I propose two commits, in this order:
- **10a:** person check. It gives the first golden songs.
- **10b:** song review and the ranked band 1.

Each commit carries its code, tests and docs, and I'll show you screenshots of each screen before it is committed.

## 8. Decisions (product owner, 2027-01-01)
1. **Songs whose only open attributes the curator marked unknown** (22 now) are left out of song review. The home page counts them, and *Flag or correct* on the song page reopens any attribute. **Revisit all unknowns later** and decide their fate (see §9).
2. **No baseline share on *Next*.** The general *Next* stays in band order, and the baseline's share of the week may change (§5).
3. **The 137 people on the 37 songs that wait only for people go first**, then everyone else by focus songs. This refines the decision of 2026-12-30.
4. **Two commits, 10a then 10b.** Mockups of both screens are shown before building, and screenshots of the built screens before each commit.

## 9. Not in slice 10
- Person merges and group member links (M3, band 2). Similar names are shown for reference only.
- Devanagari names (M2).
- Measured projections and the admission guard (slice 12, capacity).
- List-entry review (slice 11).
- Cohorts, audits and *provisionally accepted* (M5).
- **Revisiting unknowns** (product owner, 2027-01-01). Every attribute and person marked *unknown* or *can't tell* is reviewed again later, to decide its fate: research it again, or accept it as unknown for good. Not yet placed in a milestone.
