# Implementation plan: Milestone M1 (Foundations)
Author: Manoj Saxena. Status: in progress: slices 1–6, 7a, 7b and the popularity trial delivered (catalog on the server since 2026-12-21); the slice 6 steps on the server done 2026-12-24 (lists, trial cut, segments, draws); the curator baseline next. Date: 2026-12-09.
Implements: [design.md](design.md) §18, milestone M1. Spec: [spec.md](spec.md).

This plan splits M1 into work packages, gives their order and says when M1 is done. Section numbers (§) refer to design.md. Requirement IDs refer to spec.md.

## 0. Status
Updated when a slice finishes, in that slice's commit. Last update: 2027-01-01.

| WP | Slice | State | Commit | Notes |
|---|---|---|---|---|
| WP0 Repository and tooling | 1 | done | 4eb525d | |
| WP1 Catalog DB schema | 1 | done | 4eb525d | Later migrations up to 0007 added with slices 3 to 5 and the trial. |
| WP2 Source registry | 1 | done | 4eb525d | |
| WP6 Comparison keys | 2 | done | b16679a | |
| WP3 Survey and `pg_source` | 3 | done | 7656562 | Mapping reviewed (version 2, 5363f7e). |
| WP4 `lyrics_files` | 3 | done | 7656562 | |
| WP5 Frozen baseline | 3 | done | 7656562 | Frozen on the catalog server on 2026-12-20 (snapshots 1–3, slice 7b). |
| WP7 Seed | 4 | done | 9f8e944 | Checked on a local copy of the real data. |
| WP9 Curator web app | 5 | done, except the baseline layout | 887c23d | The baseline item layout moves to slice 6. |
| WP8 Popularity: views and trial | trial | in progress | fa3ca98 | Daily 95-song upload search: 1,055 songs left on 2026-12-29, about 11 more days. From 2026-12-29 a timer runs it at 04:00 (`verimu-views-search.timer`, product owner); once the sample is done it records nothing. Curator upload checks done 2026-12-24: 110 (10 from the trial, 100 on the server), none open; 76 count about right, 29 corrected (all upward, median 5.8 times), 5 cannot tell; popular / not popular agree for 97 of 105 judged; 8 songs cross 1,000,000 views on the curator's count (4 entered as exactly 1M); 1.9 hours logged, median 52 seconds a check. No segment changes (option 1). Report for the product manager: [doc](https://claude.ai/artifact/XoDTwP4czMdnqyBim1irPW). |
| WP8 Popularity: lists, matching, segments (6a) | 6a | done | 83e2200 | Migration 0008 (four list sources, parameter set 2, `popularity`, watch-list view); `ingest lists`, `lists match`, `segment`, list part of `segment --trial`. Tested on a fixture catalog. Real run waits for the day-1 lists (three from 2026-12-22). |
| WP8 Focus set, baseline draw, baseline screen (6b) | 6b | done | 62ea38c | Migration 0009 (`focus_set`, `focus_member`); `focus draw`, `focus grow`, `baseline draw`; baseline screen (all fields, shared citation, split time). End-to-end fixture run reproducible. Real draws after slice 7. Name suggestions while typing not built. |
| WP10 Deployment: export, import, service, backups, runbook (7a) | 7a | done | d7b44bb | Slice 7 proposal approved by the product owner 2026-12-19 ([doc](https://claude.ai/artifact/Rm33N96xztmHPw8YTUJRyD)). `export trial` / `import trial` (round trip tested; real trial export checked: 55,090 videos, 475 searched songs, 10 checks); systemd units; backup and restore-check scripts (tested on PostgreSQL 18; skipped here on 16 because the local client is 18); `deploy/RUNBOOK.md`. |
| WP10 Deployment on the server (7b) | 7b | done | c9c522f, cutover 2026-12-21 | Server (product owner, 2026-12-20): `verimu-catalog`, 10.0.0.179 (DHCP until a reservation is set), Ubuntu 26.04 LTS, reached over SSH from the Mac; the product owner runs the `sudo` steps. PostgreSQL 19 for the catalog (design D-2, 2026-12-20). Code from the public repository github.com/manojworks/verimu. Source database: `manjodb` on 10.0.0.27 (PostgreSQL 16), read through `claude-read` (SELECT only, checked 2026-12-20). Lyrics: copied once from `manjo` to `/srv/verimu/lyrics/{roman,devanagari}` (57,174 and 47,325 files, checksums match), owned by root and read-only (2026-12-20). Backups (product owner, 2026-12-20): the second copy goes every night to the external ext4 disk `/mnt/bluesea` on the server (folder `verimu`, owned by postgres, mode 700); off-disk, not off-server. Server catalog (2026-12-20): source and both lyrics folders ingested and **frozen** (snapshots 1–3; the source snapshot is identical to the trial's of 2026-12-13), then seeded: 69,940 recordings, 13,689 people, 11,410 albums, 718,760 values, as on the trial. **Left on the trial (product owner, 2026-12-20):** six curator decisions made under the shared `trial` login on 2026-12-14 while reviewing the app, citing only "Google" (release year of recordings 19661 and 6136; Devanagari titles of 30979, 43947 and 64935; singers of 62839). They are not imported; a curator may raise them again on the server. Cutover (product owner, 2026-12-20): 2026-12-21 00:00 Pacific (03:00 Eastern, the server's time zone), after the server setup, ingest, freeze and seed; curators stop work from the trial export until the server is live. D-1 step 3 decided (product owner, 2026-12-20): option 1, linked uploads only for M1, with the search sample extended to 300 songs per decade, 1950s–2010s (d1-popularity-proposal.md §6a). Built 2026-12-20: segments count linked uploads only (`segment-2`), and `views sample --extend` adds the larger sample; the extension was drawn on the trial (seed 20261220; 1,695 songs added, 2,195 in all). **Cutover done 2026-12-21** (about 13:00 Eastern, later than the planned 03:00): the trial app was stopped, backed up and exported; the import matched the export (the view and search snapshots, 10 checks with 622 seconds, the 2,195-song sample with 570 searched). `views checks --count 100` created 100 new open checks (the trial's 90 plus 10 more, 25 per decade; `--count` is new checks, not a total, now said in the CLI help and the runbook). First server search the same day: 95 songs, 1,530 left (about 16 daily runs). Curators work at http://10.0.0.179:8765. The trial container and its volume were deleted on 2026-12-21 (product owner, 2026-12-21); its backups and exports stay on the Mac for 30 days, until 2027-01-20. |
| WP8 List collection (6c) | 6c | in progress | | Decisions (product owner, 2026-12-22): *Bhoole Bisre Geet* dropped (3 episodes, below the 20-episode rule); *Jay Mala* (12) and *Sadabahar Geet* (about 7) not added; day 1 has three lists; *Chhaya Geet* (titles only, no film) kept until the trial cut. `lists collect` with the `binaca` collector built; real Binaca page collected 2026-12-22: 738 entries, none left out, all with film and year. Also decided 2026-12-22: *Purani Filmon Ka Sangeet* is built from every broadcast found, not a sample; collections live on the catalog server under `/var/lib/verimu/lists/<list>/`, one folder per list so other sources of a list sit beside it, never in the repository, and the folder is added to the nightly second copy (first copied 2026-12-23 02:30). On the catalog server (2026-12-22): code at 0f16541; `/var/lib/verimu/lists` created with read access for `postgres` (ACL); Binaca collected to `/var/lib/verimu/lists/binaca/20261222T153048Z` (page SHA-256 38a4c46e…) and ingested as **snapshot 14** (738 entries, 0 bad rows; a rerun said unchanged). Matched 2026-12-23: 405 of 738 entries matched, 32 ambiguous, 75 weak, 226 unmatched (a rerun stored nothing new). Trial cut 2026-12-23 (`/var/lib/verimu/reports/popularity-trial-20261223`): with one list no song is popular by lists; 393 songs on the watch list (1950s 66, 1960s 159, 1970s 155). Unmatched entries include well-known songs that are in the catalog under a longer or differently spelled title, or on a compilation album instead of the film (e.g. "Bindiya Chamkegi" on a 2006 album, not *Do Raaste*); to be reviewed with the product owner before the matcher is changed. `pfks` collector built 2026-12-23 and run on the server: 2,079 uploads read (none failed), 2,073 episodes (20-episode rule met), 16,765 plays of 4,083 distinct title and film pairs, 568 tracks left out (fillers, unreleased films, non-film songs, alternative film titles); collection `/var/lib/verimu/lists/pfks/20261223T224036Z` (rebuilt offline after the filler fix), ingested as **snapshot 16**. Match 2026-12-23: 3,052 plays matched, 48 ambiguous, 3,177 weak, 10,488 unmatched. Trial cut with both lists (`/var/lib/verimu/reports/popularity-trial-20261223b`): **9 songs popular by lists** (on both), 1,064 on the watch list; distinct entries without a clear match: 2,722 unmatched and 851 ambiguous or weak (about 3,573; about 89 curator hours at 1.5 minutes each). Next: the *Purani Filmon Ka Sangeet* and *Chhaya Geet* collectors, then ingest, match and the trial cut on the server. |
| WP8 Baseline screen, nine attributes (8a) | 8a | done | | Product owner, 2026-12-24. Actors, categories and lyrics added to the baseline screen; *absent* for every attribute but the title; title and lyrics fall back to Devanagari; lyrics confirmations tied to the text shown (SHA-256); categories take the curator's judgement. No migration (labels are JSON; absent is action `enter`). Changed 2026-12-24 (product owner), before any label was saved: a Google search button right after the title; lyrics shown and labelled in both scripts, one row each (`lyrics_roman`, `lyrics_devanagari`). The justification box is renamed *How do you know?* on every screen (product owner, 2026-12-24), after the first baseline song gave a mood note as the evidence for all ten rows. |
| WP8 Matcher improvements (8b) | 8b | done | | Product owner, 2026-12-24. `list-matcher-2`: the exact rule first, unchanged; then list rules at P-15 = 0.90 (migration 0010, parameter set 3): cleaned titles, old-style spelling, version words, opening words and lyrics, film spacing, credits as a tie-breaker, version families counted for each version. Dry run on the server: Binaca 622 of 717 distinct entries matched (was 393), *Purani Filmon Ka Sangeet* 2,552 of about 3,791 (was 761); 50 new matches spot-checked, none wrong. **On the server (2026-12-24):** migration 0010 applied (parameter set 3); `lists match` stored 8,703 new matches (Binaca 639 of 738 entries, *Purani Filmon Ka Sangeet* 11,521 of 16,765 plays). Trial cut `/var/lib/verimu/reports/popularity-trial-20261224`: popular by lists 66 songs (was 9; 1 also by views), watch list 2,901 songs on one list, popular 8,767 originals, under P-11 (10,000). |
| WP8 Segments and draws on the server | 6b | done | | 2026-12-24, after the curator app restart (product owner). Trial cut of 2026-12-24 approved by the product owner on 2026-12-24. `segment` (run 22): 8,767 popular originals, 60,524 long-tail. `focus draw --seed 20261224 --approval "product owner, 2026-12-24"` (run 23): **focus set version 1**, 10,000 recordings: 8,567 popular and 1,433 long-tail drawn, from 67,659 candidates; 200 popular songs have only a remix-tagged original and are left out by the remix rule (design §14.2). `baseline draw --seed 202612241` (run 24): **baseline sample 1**, 400 records (200 popular, 200 long-tail), 400 band-3 items open. |
| WP8 Not a song (13) | 13 | done | | Product owner, 2026-12-25 (spec FR-16). Attribute *Is it a song?* (`record_kind`, choice `song` / `not_a_song`; no value means a song); *Not a song* button on the baseline screen (one decision, shared evidence, label `record_kind` and the catalog decision); *Flag or correct* on the song page marks or restores a record, with a notice on its page; `focus grow` drops such records and never adds them (`removed_not_songs`). No migration. Grading (slice 9) and the export must leave these records out when they are built. 370 records are titled "List of songs" (14 in the focus set, 6 in the baseline, none popular); the one checked is a real song, so these are corrected, not marked. |
| WP8 Category list (14) | 14 | done | | Product owner, 2026-12-25 (spec FR-25, design §6.1). `config/categories.yaml` version 1: 15 categories, Sentimental Songs separate; non-mood tags kept and shown to curators under *Other tags*. Stage `verimu catalog categories` renames current categories as new proposed values with the same sources; curator values never changed; rerun writes nothing. Baseline screen and *Flag or correct*: tick boxes, one or more, plus a box for a category the list lacks. No migration. "Remix Songs" kept, so the remix rule is unchanged. **On the server (2026-12-25):** all 111 source tags are on the list; `vc categories` renamed 21,601 of 30,105 categories values (no curator values); a rerun said they already match. The 11 category labels saved before the list all map to list names (for example "Love Song" to Love Songs, "Sentimental" to Sentimental Songs). |
| Music player P1: published schema and sync | P1 | done | | Product owner, 2026-12-26 (`intent/music-player/plan.md` §5). Migration 0011: schema `published` (song, film, person, song_credit, category, song_category, song_lyrics, song_search, song_attribute, song_change). Stage `verimu catalog publish`: only baseline songs count as reviewed; value precedence decision, label, catalog; typed names linked in three steps; writes only differences; records a run only when something changed. `VERIMU_PUBLISH_CHANGE_LOG` (default on). Nightly timer at 02:00. `verimu_app` may delete in `published` only. **On the server (2026-12-26):** migration 0011 applied; first `vc publish` published 29 songs (all long-tail; 251 attributes from labels, 39 from the catalog; 43 lyrics texts, all confirmed right); 10 names matched by name and 3 not linked, listed for the product owner to check; a rerun said nothing changed. Empty JSON values are stored as SQL NULL from the next change. |
| Music player P2: read API | P2 | done | | Product owner, 2026-12-28 (`intent/music-player/plan.md` §6, §7.1, §7.2). Package `src/verimu/player/`, command `verimu player serve`, service `verimu-player` on port 8770, role `verimu_reader` (SELECT on `published` only). Endpoints for home, search, song, artist, film, category and decade. Search folds the query to a comparison key and uses `pg_trgm` (threshold 0.6); title matches rank first, then credits and film, ties by popularity. `VERIMU_PLAYER_INTERNAL` (default off) allows the internal view; when off, no internal field is returned. Migration 0012: `pg_trgm` and search indexes, `song_search.title_keys`, `song_attribute.source_value` (the catalog's value before a curator correction), `published.summary` (catalog and reviewed counts, popular and long-tail side by side). On the server since 2026-12-29 (http://10.0.0.179:8770). |
| Music player P3: web pages | P3 | done | | Product owner, 2026-12-29 (`intent/music-player/plan.md` §7.3). Angular 22 in `web/player/`, plain CSS from the approved design, fonts served with the app. Built on the Mac and committed in `src/verimu/player/web/`; `verimu-player` serves it on the same port; CI rebuilds it and fails if the committed build is stale. Screens: home, search (as you type, tabs, top result), song, artist, film, mood, decade, not found. The player bar says *Playback coming soon* on every width; phones get bottom tabs. The internal switch is in the header when the server allows it; the Devanagari choice is in the internal view only until M2. Browser tests (Playwright) at desktop and phone sizes. Server: pull and restart `verimu-player` (product owner, sudo). |
| WP8 Baseline queue order | | done | | Product owner, 2026-12-26 (design §11.1). The general band rule (long-tail before popular, then id) served all 200 long-tail baseline records first, in recording-id order: the first 29 done were all long-tail, ids 348 to 8,253. Now the next baseline record comes from the segment with fewer done (popular on a tie), and each segment follows a seeded random order. No migration; the 29 saved answers stand; the next 29 records are popular, then the segments alternate. Needs a curator app restart. |
| WP9 Song grader and mark absent (9) | 9 | done | | Product owner, 2026-12-30 (`slice-9-plan.md`, design §13). Migration 0014: grade buckets `text_golden` / `golden` / `not_golden`, `grade.score`, derived table `song_priority`, parameter set 4 (nine attributes, P-12, P-13, readiness weights), published status `text_golden`. `verimu catalog grade` (nightly, first in `verimu-publish.service`; a rerun writes nothing); regrade after every decision. Item screen: *Mark absent* for every attribute but the title. Song page: bucket, reasons, score; home page: grades by popular and long-tail. Server: pull, `vc db upgrade`, `vc grade`, reinstall the publish unit, restart the curator app (product owner, sudo). Next: apply the baseline labels (slice 16, done 2026-12-31), then slice 10 with the person check. |
| WP9 Name links (15) | 15 | done | | Product owner, 2026-12-29 (design §11.7). Migration 0013: review kind `name_link`; append-only `name_link` (song, field, typed name and key, outcome same / new / unknown, person or album, decision). `verimu catalog names queue` makes one band-5 item per typed name the publish could not link (matched by name, or not linked), after each publish (`verimu-publish.service`). Item screen: candidates by key and similar spelling with songs, years and examples; same as, new to the catalog (created with the decision), or can't tell. The publish uses the link first (step `decision`, or `unknown`). Server: pull, `vc db upgrade`, reinstall the publish unit, restart the curator app, add the reviewer's account (product owner, sudo). |
| WP9 Baseline answers applied (16) | 16 | done | | Product owner, 2026-12-31 (`slice-16-plan.md`, spec FR-60, design §11.2). No migration. `verimu catalog baseline apply`, nightly, first in `verimu-publish.service`: each confirm, correct and absent answer becomes a verified catalog value decided by the label's own decision (no new decision, no curator time); unknown answers, and lyrics marked wrong with no right text, become unknown. Names resolve by the credited entry's key or a name link; an attribute waits until all its names resolve. An attribute with a curator decision is never overwritten; each label is applied once; a rerun writes nothing. Touched songs are regraded; the publish reads an applied value as its label, so the player does not change. Dry run on the server (2026-12-31): 90 songs; 860 answers to apply, 800 as verified and 60 as unknown; 40 attributes wait for a name link; nothing held back for any other reason. Server: pull, `vc baseline apply`, `vc grade`, reinstall the publish unit, restart the curator app (product owner, sudo). |
| WP9 Person check (10a) | 10a | done | | Product owner, 2027-01-01 (`slice-10-plan.md`, design §11.1, §11.2, §13). Migration 0015: review kinds `person_check` and `song_review`. `verimu catalog people queue`, nightly, last in `verimu-publish.service`: one band-2 item per unconfirmed person credited on a focus song that is not golden; people on songs that wait only for people first, then by focus songs; counts refreshed, items no longer needed closed as superseded; a rerun writes nothing. Screen: credits by role, example songs with their state, the curator's earlier citations (*Use this citation*), similar names for reference; the name is right (accept), correct the spelling (a new keyed name) or can't tell (no evidence, not asked again); the kind is decided with the name; every crediting song regraded. *Check this person* on the person page. Server: pull, `vc db upgrade`, `vc people queue`, reinstall the publish unit, restart the curator app (product owner, sudo). Next: song review and the ranked band 1 (10b). |
| WP9 Song review (10b) | 10b | done | | Product owner, 2027-01-01 (`slice-10-plan.md`, spec FR-41, design §11.1, §11.2). No migration (0015 added `song_review`). `verimu catalog songs queue`, nightly, last in `verimu-publish.service`: one band-1 item per focus song that is not golden with an attribute to ask; attributes a curator decided are not asked again, and a song with only those gets no item (counted on the home page); songs with an open baseline item wait for it; a rerun writes nothing. Next: by score, every fifth pick from the long tail (P-13). Screen: all nine attributes, open ones asked, settled ones greyed; confirm, correct, absent or unknown per row, with shared or own evidence; credits and the film resolved to catalog entries or created; people shown with *to check →*. One decision per row, time split, one regrade. Song page: *Review this song*. Server: pull, `vc songs queue`, reinstall the publish unit, restart the curator app (product owner, sudo). |
| WP8 List matcher, spelling rule (11a) | 11a | done | | Product owner, 2027-01-01 (`slice-11-plan.md` §3, design §14.1 step 3). No migration. `list-matcher-3`: the exact rule and the list rules first, unchanged; then, for weak and unmatched entries only, a spelling rule at P-15: a spelling fold (one vowel, d = r, glide y and final nasal dropped, no spaces), films by every name the entry gives (aka, /), folded film names, short film names equal ("CID"), titles without leading calls; titles 75–90 similar are candidates only (weak). `lists match --dry-run` writes nothing and shows 50 sampled and the 20 lowest-scored new matches. Dry run on the server: 509 more distinct entries matched (2,134 plays: Binaca 39, *Purani Filmon Ka Sangeet* 2,095); the 70 shown checked, none wrong. 825 distinct entries left for review (10 ambiguous, 386 weak with a candidate, 429 with none). **On the server (2027-01-01):** pulled; `lists match` stored 2,134 new matches (Binaca 678 of 738 plays matched, *Purani Filmon Ka Sangeet* 13,616 of 16,765); a dry run after it finds 0 new. Trial cut `/var/lib/verimu/reports/popularity-trial-20270101`: popular by lists 86 songs (was 66; 1 also by views), watch list 3,295 (was 2,901), popular 8,787 originals (was 8,767), under P-11; the 20 newly popular songs are all outside the focus set. Segments not rerun yet. |
| WP9 Pick next | | done | | Product owner, 2027-01-02 (design §11.1, spec P-14). No migration. *Pick next* on the home page (`/next?mix=pick`): baseline records and person checks in parallel, each pick from the lane with less curator time this week (all curators, Monday to Sunday), a tie to the baseline; the other lane when one is empty. Next and Skip stay in the stream; the home page shows each lane's time and open items. Needs the curator app restarted after the pull. |
| WP11 Audio benchmark | | not started | | Optional; independent of the rest. |

**Decisions of 2027-01-01 (product owner):** the slice 10 plan (`slice-10-plan.md`) is agreed, with the mockups of both screens.
- Songs whose only open attributes the curator marked unknown are left out of song review. **Revisit every unknown later** (attributes marked unknown and people marked *can't tell*) and decide its fate: research again, or accept it as unknown for good. Not yet placed in a milestone. An unknown attribute keeps a song from text golden; an absent one does not.
- No baseline share on the general *Next*: it stays in band order, and the baseline's share of the week may change.
- People credited on songs that wait only for people come first in the person check (137 people on 37 songs on 2026-12-31), then everyone else by focus songs.
- Two commits: 10a (person check), then 10b (song review and the ranked band 1), each with screenshots of the built screens first.
- Built in 10b: a song with an open baseline item gets no song review until that item is done, so the curator is never asked the same attribute twice.

**Decisions of 2026-12-31 (product owner):** the slice 16 plan (`slice-16-plan.md`) is agreed, with all three recommendations.
- Baseline answers of *unknown* are applied to the catalog as unknown, as *mark unknown* does.
- Lyrics marked wrong with no right text are applied as unknown, as a *reject* does.
- The labels are applied nightly and automatically, not chosen by the curator (design §11.2 changed from "the curator may apply").

**Decisions of 2026-12-30 (product owner):** the slice 9 plan (`slice-9-plan.md`) is agreed.
- A person is confirmed once, by a decision about the person (design §13), not again for each song. Baseline songs are not reviewed again. The person check is a list ordered by how many focus songs credit each person, showing the curator's baseline citation as a starting point; built with slice 10.
- The baseline labels are applied to the catalog (spec FR-60) as verified values with the curator's own decisions, in a slice of their own right after slice 9. No curator time. After-cleanup error rates come from a fresh sample.
- A text-golden song is published as `text_golden` and shown as *Verified*.
- The grader runs nightly before the publish, and by hand after value-changing stages, rather than at the end of every pipeline run.

**Decisions of 2026-12-29 (product owner):**
- Name links (slice 15, design §11.7): a human checks every typed name the publish could not link to the credited person or film. A new kind of item in band 5; a reviewer the product owner assigns works at their own pace, as extra capacity outside the curator's 4 hours. Built before slice 9.
- The upload search runs daily by timer (WP8).
- Order after slice 15: slice 9 (grader), slice 10 (song screen and ranked queue), so band 1 is ready when the baseline ends (336 left on 2026-12-29, about five weeks at 10 a day), then slices 11 and 12.

**Decisions of 2026-12-28 (product owner):**
- Slice 9: score changes do not add `grade` rows; only a change of bucket or reasons does. The current score is kept in a rebuildable `song_priority` table (design §13).
- Release points: when M1.5 is complete, tag `main`; that tag is the executive cut-off. Later iterations go on their own branches and merge back when they have a tangible deliverable (design §18).
- Curator time: the gap between the curator's estimate and the logged time (about 30 against 16 minutes, 2026-12-21) came from the holidays, learning the app and feedback discussions that led to app changes. No change to time logging. The curator now does about 10 baseline songs a day, at a median of about 2 minutes a song, faster than planned.

**Decisions of 2026-12-24 (product owner):** audio in the priority score deferred to M4 or the end of Increment 1 (spec open question 7); the baseline measures all nine text attributes (open question 9), so the baseline screen gains actors, categories and lyrics before the real draw, and the baseline estimate grows to about 50 curator hours. All nine attributes count equally in readiness (an experiment). List-entry review (spec FR-49): a band-5 queue of ambiguous, weak and unmatched list entries with five outcomes (this song; this song with attributes to review; not in the catalog, onto a catalog-gap list for the product manager; not a song; can't tell); list-entry items are exempt from the focus filter (FR-06, CLAUDE.md rule 8); the matcher is improved before the queue opens. A list match counts only in popularity, not in readiness. Slices agreed: 8a baseline screen with nine attributes, 8b matcher improvements, then the focus and baseline draws, ending M1; 9 song grader and mark absent, 10 song screen and ranked queue, 11 list-entry review, 12 capacity, as **M1.5**. Baseline labels may be applied to the catalog (spec FR-60; after-cleanup rates from a fresh sample only), built in M1.5. P-14: half the weekly budget goes to the baseline until it is complete. Not built yet.

**Decisions of 2026-12-23 (product owner)**, written into intent.md, spec.md (glossary, FR-11, FR-15, FR-41, FR-43, FR-48, FR-50, FR-52, FR-53, FR-61, FR-62, P-01, P-03, P-08, P-12, P-13, AC-01, AC-03, AC-08, AC-10, open questions 7–9) and design.md (§5.2, §11.1, §11.2, §13, §15, §14.1):
- The unit of evaluation is the **song**: its text attributes and, in Increment 2, its audio. Golden comes in two stages: text golden (Increment 1), then golden with a verified audio match (Increment 2).
- **Two buckets**, golden and not golden, replace Gold, Silver and Bronze. P-03 is retired.
- **Text attributes:** title (always; one script), release year, film/album, singers, music directors, lyricists, actors, categories, lyrics (one script).
- **Mark absent:** a curator may verify that a song does not have an attribute (not the title), with evidence; a justification is enough.
- **Song review:** one song at a time, ranked by a priority score of readiness, popularity and audio (P-12: 0.5, 0.3, 0.2), with about 20 % long-tail songs (P-13). Audio is a weight, not a gate.
- A curated-list match may raise a song's place; it never changes a value's status (CLAUDE.md rule 7).
- *Chhaya Geet* deferred.
- **Not built yet.** These change the grader, the queue, the curator app and the export. They need a slice plan before code, and the capacity slice (projection, admission guard) should be planned with them. List-match review for the curator is still under discussion.

**Follow-ups** (each with its date; remove a line once done, in the commit that does it):
- After 2027-01-20: delete the trial backups and exports in `~/verimu-backups` on the Mac (kept 30 days after the trial was deleted; product owner, 2026-12-21).
- When the product owner sets the DHCP reservation for 10.0.0.179: check the address, then confirm it with the curators (open since 2026-12-20).
- Daily until done: `vc views search --limit 95` on the server; 1,150 songs left on 2026-12-26, about 13 runs.

## 1. Scope

**M1 delivers (design §18):**
- the catalog DB schema, with append-only guards;
- the source registry;
- the `pg_source` and `lyrics_files` adapters;
- the frozen baseline snapshot;
- the curator app skeleton: login, item screen, evidence form, time logging, song page and search;
- the baseline draw, once D-1 is decided.

**At the end of M1 the curator can** start the baseline sample (band 3) and raise and fix problems they notice on the song page.

**Not in M1:** MusicBrainz and Wikidata, the reconciler, transliteration proposals and scoring (M2); merges and batch alias actions (M3); audio (M4), except the early audio benchmark (WP11); audits, grading, report and export (M5).

## 2. Gaps in the design that M1 must close
Building M1 as written exposed these gaps. Their resolutions are now part of design.md (2026-12-09): §4 (G-4, G-7, G-9), §5.2 (G-6), §5.4 and §11.2 (G-5), §5.6 (G-1, G-3), §6 (G-2), §11.4 (G-10) and §14.1 (G-4, G-8).

| ID | Gap | Proposed resolution |
|---|---|---|
| G-1 | The song page and search need recordings and field values, but the reconciler that creates them arrives in M2. | Add a **seed** stage to M1. It creates one recording per source song row. Each mapped column becomes a *proposed* field value with `method = source_seed` and links to its source record. In M2 the reconciler supersedes these values in the normal way. |
| G-2 | Search (§11.6) and popularity-list matching (§14.1) need comparison keys, which §6 places in M2. | Bring §6 steps 1–5 into M1: script detection, Devanagari and Roman normalization, the cross-script key and similarity. Transliteration proposals (step 6) stay in M2. |
| G-3 | The seed needs persons for the credit fields, but person merges must always be reviewed (FR-23). | The seed creates **one person per distinct raw spelling** (after NFC and whitespace trimming), so nothing is merged automatically. M3 proposes the merges for review. |
| G-4 | The baseline draw needs popularity segments, which need the curated lists ingested and matched. Neither is listed in M1. | Add a `popularity_lists` adapter that reads a spreadsheet template the product owner fills in. Add a simple matcher: title key plus film key, with year as a tie-breaker. At or above P-05 it matches automatically; ambiguous entries become `link_external` items in band 5. |
| G-5 | §5.4 has no table for baseline truth labels, and does not say how a baseline item is laid out. | Add `baseline_sample(id, seed, drawn_at, parameter_set_id)`, `baseline_member(sample_id, recording_id, source_record_id, segment, decade)` and an append-only `baseline_label(member_id, field, value, evidence_kind, citation, justification, decision_id)`. Use **one item per record**: the screen shows an identity anchor (title and film from the snapshot, plus the first line of the lyrics), and the curator enters or confirms all six core fields. The anchor fields are highlighted; the other four are shown below them (product owner, 2026-12-17; first proposed hidden). |
| G-6 | "Append-only" does not say which tables. `review_item.state` has to change. | **History tables:** `source_history`, `source_snapshot` (once closed), `source_record`, `field_value`, `field_value_source`, `field_value_check`, `decision`, `merge_event`, `grade` and `baseline_label`. **Working tables:** `review_item`, `curator` and sessions, which may change. |
| G-7 | The source database's schema is not documented. | First task: a read-only survey (WP3) that produces a column-to-field mapping file. The mapping is reviewed before the seed runs. |
| G-8 | Decades for the popularity cut and the baseline strata come from the release years in the noisy snapshot. | Accept this and disclose it in the report. Records with no usable year are cut against the whole catalog (§14.1). |
| G-9 | FR-60 says the frozen snapshot must exist before the first cleanup decision. Nothing enforces it. | A database trigger rejects any `decision` that changes a value while no frozen baseline exists. |
| G-10 | §11.4 asks for TLS on the LAN, but does not say where the certificate comes from. | Use a reverse proxy (Caddy) with a certificate from a small internal CA, installed once on the curator's browser. **Superseded 2026-12-13:** M1 uses the simple LAN login over plain HTTP (design §11.4); HTTPS moves to enhancement E-1 (design §22). |

## 3. Work packages

### WP0. Repository and tooling
- Python 3.12 project (`pyproject.toml`, uv), with all catalog code in the `src/verimu/catalog/` package (design §3). Commands are grouped under `verimu catalog`.
- ruff and pytest; Hypothesis for property tests.
- A PostgreSQL test container for database tests: version 19 since 2026-12-20 (design D-2).
- A GitHub Actions workflow that runs lint and tests on every push.
- Typer CLI skeleton, `verimu catalog --help`. Configuration comes from an environment file (§16).
- Every CLI stage writes a `pipeline_run` row with its code SHA, `parameter_set` and snapshot IDs.

### WP1. Catalog DB schema
- Alembic migration 001 with the M1 tables:
  - from §4 and §5: source, snapshot, entity, field-value, review, decision, curator, `parameter_set` and `pipeline_run` tables;
  - from G-5: the baseline tables;
  - the popularity-list tables;
  - `merge_event` and `grade` as empty tables, so later migrations do not have to restructure keys.
- Two database roles:
  - `verimu_owner` runs migrations;
  - `verimu_app` has no UPDATE or DELETE on history tables (G-6).
- Triggers:
  - reject UPDATE and DELETE on history tables;
  - reject inserts into a closed snapshot;
  - the FR-60 precondition (G-9).
- The `field_value_current` view.
- Seed `parameter_set` 1 with P-01 to P-10 and the 4-hour weekly budget, copied from spec §10.

### WP2. Source registry
- CLI: `verimu catalog source list | add | set`. Every change appends to `source_history`.
- Load the initial registry from §4, including the *popularity only* row.

### WP3. Source survey and `pg_source` adapter
- **Survey** (`verimu catalog survey pg`), read-only. It reports:
  - tables, columns, types, primary keys and row counts;
  - null rates and encoding problems;
  - which columns hold lyrics.
  
  The output is a draft `config/source_mapping.yaml`, which the developer reviews (G-7).
- **Adapter** (`verimu catalog ingest pg`):
  - reads in one REPEATABLE READ transaction, so the snapshot is consistent;
  - stores every row as JSON, ordered by primary key;
  - writes the content hash and record count, then closes the snapshot.

### WP4. `lyrics_files` adapter
- `verimu catalog ingest lyrics` walks the Roman and Devanagari folders. It gets the primary key from each filename.
- Text is checked as UTF-8. For a file with invalid bytes, the raw bytes are kept (base64) next to the decoded text, and a flag is set (§4).
- Problems are listed, not dropped:
  - files whose primary key has no row in the snapshot;
  - two files with the same key;
  - files with unexpected names.

### WP5. Frozen baseline
- `verimu catalog snapshot freeze` marks the first complete `pg_source` snapshot and both lyrics snapshots as the frozen baseline.
- It refuses if a frozen baseline already exists or if any snapshot is incomplete.

### WP6. Comparison keys (G-2)
- Build `normalize/` (script, devanagari, roman, keys) as §6 steps 1–5 describe.
- Add the curated variant list from §6 as a regression test. It grows from curator decisions.

### WP7. Seed stage (G-1, G-3)
- `verimu catalog seed`:
  - creates recordings, albums and persons;
  - creates *proposed* field values from the mapping, with sources and snapshot references;
  - takes lyrics fields from both the database columns and the files.
- The seed is idempotent: rerunning it on the same snapshot creates nothing new.
- Store comparison keys for titles, albums and person names, so search can use them.

### WP8. Popularity lists and baseline draw (G-4, G-5)
This package depends on D-1, which is signed off in two steps ([d1-popularity-proposal.md](d1-popularity-proposal.md)). Building it needs step 1 (the method). Running the baseline draw needs step 2 (signed off 2026-12-17: four day-1 lists and a two-list floor) and the lists collected. Everything else in M1 can be built and accepted without D-1.
- **View counts.** `verimu catalog ingest views` reads the YouTube video ids from the `video_url` column of the source snapshot, fetches their view counts through the YouTube Data API (about 1,100 requests), and stores them as one dated `video_views` snapshot (popularity only). It needs a YouTube Data API key in `.env`. Part 1 of the trial cut reports the counts per decade.
- **Other uploads and checks.** `verimu catalog views sample|search|checks` (design §14.1): a 500-song pre-1990 sample whose other uploads are searched about 95 songs a day, and band 5 upload-count checks for curators (1950s to 1980s) with an agreement metric on the home page.
- **Popularity table (for production use).** The `segment` step writes `popularity` rows, one per recording per run: song (the recording group of design §14.1), total views, list score, popular by views, popular by lists, segment, and the snapshots used. It is append-only, and the newest run is the current answer. Popularity is added to the catalog export (design §15) and to a public view, so other packages read it from there and never from the raw snapshots.
- **Monthly refresh of view counts.** `verimu catalog ingest views --refresh` re-reads the counts of every known video, both the linked ones and the uploads already found by search, as a new dated snapshot: 1 quota unit per 50 videos, about 1,500 units a month. Searching (100 units a song) is done once per song and is not repeated. The refresh keeps stored counts within the YouTube API terms (about 30 days); the Release permissions review confirms which data may be kept longer (video ids, our derived popularity).
- **Template.** `config/popularity_list_template.csv` (UTF-8), one row per entry: `list`, `entry_no`, `title`, `film`, `year`; optional `singers`, `music_director` (several names separated by semicolons), `rank`, `episode_date`, `source_url`. `list` and `entry_no` together identify an entry; ingest refuses a repeated pair.
- **Ingest.** `verimu catalog ingest lists` reads the template. Each list becomes a snapshot.
- **Match.** `verimu catalog lists match` matches entries to recordings and creates band 5 review items for ambiguous ones.
- **Trial cut.** `verimu catalog segment --trial` reports, per decade, the matches per list, the recordings on 0, 1, 2, 3 and more lists, and the popular share under the two-list floor, by lists, by views and combined. It also reports the single-list watch list per decade and per list. It writes nothing to the catalog. The product owner reviews these totals, not individual songs, before the segments are used ([d1-popularity-proposal.md](d1-popularity-proposal.md) §6): is the popular share per decade plausible; are ambiguous and unmatched entries few enough, or does list matching need its own threshold instead of P-05; do popular originals exceed P-11 (then raise P-11 or keep the highest-ranked, FR-05). Their approval releases the segments for the focus draw.
- **Segment.** `verimu catalog segment` computes list scores and segments with the two-list floor, and writes the single-list watch list. It is recorded as a run, and reruns whenever a list is added (design §14.1).
- **Focus set.** `verimu catalog focus draw` draws the focus set (design §14.2; spec FR-05): originals only, every popular recording, then a seeded long-tail draw stratified by decade, up to P-11 (about 10,000). A migration adds the `focus_set` and `focus_member` tables and parameter set 2 with P-11 and the signed-off P-08 (1,000,000 views, or two or more lists; no per-decade share). Parameter set 1 keeps the old proposed P-08, since parameter sets never change.
- **Draw.** `verimu catalog baseline draw` draws P-10 records from the focus set in the frozen snapshot:
  - half popular, half long-tail, spread across decades in proportion to their size within each segment;
  - with a stored seed, so the same seed gives the same sample;
  - creating one band-3 item per record.

### WP9. Curator web app
- FastAPI, Jinja2 and HTMX. Devanagari uses the operating system's fonts (design §11.4a).
- **Accounts:**
  - simple LAN login (design §11.4): one account per person, scrypt password hashes, a signed 12-hour session cookie, SameSite and Origin checks;
  - `verimu catalog curator add` to create accounts;
  - no TLS proxy in M1: the formal login with HTTPS is enhancement E-1 (design §22).
- **Queue:**
  - the next-item query from §11.1, with band and filters;
  - in M1 it holds band 3 (baseline), `curator_raised` items (bands 1 and 5) and `link_external` items (band 5).
- **Item screen (§11.2):**
  - a generic layout;
  - a baseline layout: the anchor fields highlighted, the other four core fields shown below them, one shared citation with per-field overrides (G-5);
  - the evidence form (citation or curator assertion);
  - the actions;
  - creating a new person or album within a decision;
  - keyboard shortcuts.
- **Time logging (§11.3):**
  - the page reports activity, and the server applies the 10-minute idle cap and sets `seconds_capped`;
  - the header shows hours used this week against the budget.
- **Song page and search (§11.6):**
  - search in either script on comparison keys;
  - every field with its status and sources;
  - the history view (NFR-01);
  - a **Flag or correct** button on each field.
- **One-curator mode (§11.5).** `single_reviewer = true` on every decision, and the *pending second review* tag on assertions.

### WP10. Deployment and operations
- systemd units for the app, and an environment file readable only by the service user.
- Source credentials are read-only and separate from the catalog credentials.
- Backups: nightly `pg_dump` kept for 30 days, plus a second copy: since 2026-12-20, every night to an external disk on the server, kept 365 days (design §16).
- A short runbook: first ingest, freeze, seed, lists, draw.
- **Carry the popularity data over from the trial.** `verimu catalog export popularity` writes the `youtube_views` and `youtube_search` snapshots of the trial catalog to a file, each record keyed by the source song key (the trial's recording ids mean nothing on the server), with their original dates and adapter versions. `verimu catalog import popularity` loads them on the server as snapshots of the same sources, recording where they came from. The search quota already spent is then not spent again.
- **Carry the curator upload checks over from the trial** (product owner, 2026-12-17). Curators do the upload-count checks (design §14.1) in the trial app before the server exists, and that work must not be redone.
  - The export also writes every `view_check` with its `decision`: verdict, the automated and curator counts and upload links, the evidence (citation or assertion), the curator's name, `seconds_spent`, `seconds_capped`, `single_reviewer` and the original time. Each check is keyed by the source song key.
  - The import runs after the freeze and the seed, because a decision needs the frozen baseline (G-9). It is one pipeline run. For each check it creates a closed `view_check` review item, whose target records the trial item id and "imported from the trial", then the decision and the `view_check` row, keeping the original times. Weekly hours therefore count in the weeks the work was done.
  - Curator accounts are created on the server under the same names first. The import refuses a check whose curator has no account, or whose song key has no recording.
  - A test checks the round trip: the counts of checks, decisions and seconds match, and so does the agreement metric.
- **Delivered in slice 7a:** `verimu catalog export trial --out <file>` and `verimu catalog import trial <file> [--skip-unmatched]`. The file is gzipped JSON. The import refuses a check whose curator has no account; a song missing on the server refuses the import unless `--skip-unmatched`. The search sample is imported too, so the remaining searches and `views checks` work on the server. The steps are in `deploy/RUNBOOK.md`.
- **Keep the trial until the copy is checked.** Until the import has run and its counts match the trial, the trial container is kept and backed up daily: a `pg_dump` to a folder outside the repository, kept for 30 days. After that it is deleted, together with its Docker volume.

### WP11. Audio benchmark on the Mac Mini (optional, early M4 work)
- Pick 20 representative songs: different decades, solo and duet, and heavy and light orchestration.
- On the Mac Mini (M4 Pro), run Demucs (PyTorch on the Apple GPU) and ASR with mlx-whisper and with whisper.cpp (Metal).
- Measure the time per minute of audio, and read the transcripts against the known lyrics.
- Output: the chosen ASR runtime and model, real throughput figures to replace the estimates in design §9.6, and an early read on the sung-Hindi ASR risk (design §20).
- It needs no catalog server and no curator time, so it can run at any point during M1.

## 4. Order

```
WP0 ─► WP1 ─► WP2 ─► WP3 ─► WP4 ─► WP5 ─► WP7 ─► WP8 (needs D-1)
               │                     ▲      │
               └─► WP6 ──────────────┘      └─► WP9 ─► WP10
```

- WP6 (keys) can run alongside WP2 to WP5.
- WP11 (audio benchmark) is independent and can run at any time.
- WP9 can start on fixture data as soon as WP1 is done. It needs WP7 for real data.
- **When the catalog server is needed.** Development and testing up to WP4, and WP6 and WP9, run on a developer machine with a PostgreSQL test container. The survey in WP3 can run from any machine on the LAN. The catalog server (a standalone Linux machine on the same LAN as the sources) must be ready for the first real ingest and freeze (WP5), and always before the curator's first decision (FR-60). Start setting it up while WP3 and WP4 are built: PostgreSQL 19 (16 until 2026-12-20, design D-2), an off-server backup target, and read-only access to the source database and lyrics folders. Waiting has no data-quality cost; it only moves the curator's start date. A snapshot frozen elsewhere and moved with `pg_dump` is a fallback, not the plan.
- **Freeze early.** Take and freeze the snapshot (WP5) as soon as the adapters work, before any curator decision.
- **If D-1 is still open when the rest is done:** deploy M1 without WP8. The curator can still use search, the song page and Flag or correct, so the app gets real use before the baseline starts.

## 5. Tests (from §17, M1 subset)
- **Property tests:**
  - history tables reject UPDATE and DELETE, both through the app role and through triggers;
  - closed snapshots reject inserts;
  - a decision is rejected while no frozen baseline exists.
- **Adapter fixtures:** a synthetic source database and lyrics folders, including invalid UTF-8, orphan files, duplicate keys and mixed-script values.
- **Keys:** the curated variant list, and the cross-script pairs.
- **Seed:** idempotent; every field value has a snapshot reference, method, version, timestamp and status (the same fields that AC-06 checks).
- **Baseline draw:**
  - the same seed gives the same sample;
  - the segment split is exact, and the decade spread is proportional;
  - a template test checks every core field renders on a baseline item, the four source fields below the highlighted ones.
- **Queue:** band order and the FR-41 tie-breaks (AC-12, queue part).
- **Time logging:** the idle cap, and that weekly totals equal the sum of `seconds_spent` (AC-12, capacity part).
- **Decisions:** citation or assertion is required, and an assertion needs a justification. A correction supersedes the old value and keeps it in the history.
- **AC-05 and AC-09** queries run and return zero (they are trivially true in M1).

## 6. Done when
1. The frozen baseline snapshot of the real source database and both lyrics folders exists, and the triggers protect it.
2. Every source song row has a recording with proposed field values traceable to snapshot references.
3. The curator can log in on the LAN (simple login, design §11.4), search in either script, open a song page, view field history, and flag and correct a field with evidence. The time spent is logged.
4. *If D-1 is signed off:* the lists are ingested and matched, segments are computed, and the 400-record baseline sample is drawn with band-3 items in the queue.
5. All tests pass in CI, and backups have run at least once, with a test restore.

## 7. Needed from the product owner and the environment
Already decided (2026-12-09): the stack and hosting (D-2), and no GPU on the catalog server, with the Mac Mini as the audio worker (D-3).

- **Access:**
  - read-only credentials for the source database;
  - read access to both lyrics folders;
  - the catalog server, with PostgreSQL 19 (design D-2).
- **D-1:** signed off (step 1 on 2026-12-14, step 2 on 2026-12-17). Still needed: the day-1 lists collected into the template. Non-curator time. *Bhoole Bisre Geet* dropped (product owner, 2026-12-22), so three lists: Binaca collected 2026-12-22; *Purani Filmon Ka Sangeet* and *Chhaya Geet* next.
- **Design updates:** done. G-1 to G-10 were incorporated into design.md on 2026-12-09.
- **Capacity:** the baseline needs about 30 curator hours, roughly 8 weeks at 4 hours a week (spec open question 1). **P-10 stays at 400** (product owner, 2026-12-22).
