# Proposal: popularity signal (D-1) and P-08
Author: Manoj Saxena. Status: proposed, for product owner sign-off. Date: 2026-12-09.
Related: [design.md](design.md) §14.1 and D-1; [spec.md](spec.md) P-08 and open question 2.

## 1. The decision asked for
Increment 1 splits recordings into **popular** and **long-tail**. Every quality figure is reported for each segment separately, and the 400-record baseline sample is drawn half from each (spec FR-60, P-10). The baseline costs about 8 weeks of curator time, so the segments must be sound before it is drawn.

This proposal asks the product owner to approve, in two steps:
1. **Now: the method.** How popularity is measured and cut (§3 and §4).
2. **After a trial cut on the real catalog: the actual lists and the boundary rule** (§5 and §6).

## 2. Why curated lists
- **View counts** favour recent songs, remixes and re-uploads. They say little about what the target users (born 1970s–1990s) grew up with.
- **Chart history** thins out after the early 1990s.
- **Curated lists** record what was played on radio and collected in anthologies in each era. That is closer to what "popular" means for these users: the songs they heard at home and on the radio, mainly from the 1980s to the 2000s, plus the 1950s–70s classics.

## 3. Proposed method
1. **Two kinds of list:**
   - **nostalgia anthologies:** song sets preloaded on retro music players, and compilation series and box sets aimed at this age group;
   - **radio programme lists:** songs played on long-running film-song and classic-song radio programmes.
2. **Score:** a recording's popularity score is the number of distinct lists it appears on. Scores are not weighted.
3. **Cut per decade:** within each decade (by release year), the top P-08 share (10 %) by score is **popular**. A per-decade cut keeps one era from crowding out another.
4. **No list means long-tail.**
5. **Unknown release year:** the recording is cut against the whole catalog.
6. **Popularity only:** list entries are never field-value candidates and never count toward source agreement (design §4).

## 4. What counts as one list
**A list is one editorial selection** (one radio programme, or one compilation series), not one organisation.

**Why.** Before 1990 the Hindi film music market had effectively one record label, Saregama (HMV), and one national broadcaster, Vividh Bharati. Radio Ceylon was a second broadcaster with a smaller but well-respected playlist. Counting by organisation would leave about three lists for the decades the target users heard at home. Separate programmes and compilation series made their own selections. A song that appears across many of them is what popularity meant for listeners of that era. For the same reason, Saregama's anthologies show no label bias before 1990: its catalogue was effectively the market.

**Rules**
- **One editorial selection, one list.** Each radio programme counts once, and so does each compilation series.
- **A reissue is the same list.** A box set repackaged as a player's song set, or a playlist republished elsewhere, counts once.
- **Radio Ceylon programmes count as their own lists.** Few songs appear on them, but each appearance is a strong signal.
- **Binaca/Cibaca Geetmala is one radio list**, whichever broadcaster carried it. Its year-end countdowns are close to chart history. It is included because charts were excluded only for their thin coverage after the early 1990s, and later decades are covered by other lists here.
- **From 1990 on, anthologies must come from at least two labels**, because the market then had several (for example T-Series, Tips and Venus, alongside Saregama).

## 5. Candidate lists
These are candidates to verify, not a final set. For each list, check:
- that it exists and can be obtained;
- which decades it covers;
- whether its entries give the film as well as the title (needed for reliable matching).

| # | List | Kind | Organisation | Decades (expected) | Film named? | Availability |
|---|---|---|---|---|---|---|
| 1 | Song set preloaded on Saregama Carvaan players | Anthology | Saregama | 1950s–1990s | to check | to check |
| 2 | Saregama/HMV compilation and box-set series (each series is one list; series to be named) | Anthology | Saregama | 1950s–1980s | usually | to check |
| 3 | 1990s–2000s compilation series from at least two labels (e.g. T-Series, Tips, Venus) | Anthology | several | 1990s–2000s | usually | to check |
| 4 | Binaca/Cibaca Geetmala year-end lists | Radio | Radio Ceylon, later Vividh Bharati | 1950s–early 1990s | yes | year-end lists are widely published |
| 5 | *Bhoole Bisre Geet* | Radio | Vividh Bharati | 1930s–1960s (old-film songs) | usually | **Available, partial:** episode pages with numbered song lists on vividhbharti.org, a fan-run site (not Prasar Bharati's own); accepted as a source by the product owner, 2026-12-09 |
| 6 | *Chhaya Geet* | Radio | Vividh Bharati | 1950s onward (broad) | to check | **Available, partial:** episode pages on vividhbharti.org, some with recordings on archive.org; track lists to be checked per episode |
| 7 | *Jaimala* | Radio | Vividh Bharati | 1950s onward | — | **No source found.** Good to have: add it if a playlist source turns up. |
| 8 | *Purani Filmon Ka Sangeet* | Radio | Radio Ceylon (SLBC) | 1930s–1950s (old-film songs) | yes | **Available:** listener uploads of Radio Ceylon broadcasts on archive.org (2020–2024), each with a track log giving film, year, singer and composer |
| 9 | Retro film-song programmes on FM radio, for 1990s–2000s coverage | Radio | to be named | 1990s–2000s | to check | to check |

**Building a list from radio programme episodes (rows 5 to 8)**
These programmes have no single published playlist. Each programme's list is built from the episodes that can be found:
- the list is every distinct song played in the captured episodes, so a song played in ten episodes still counts once;
- each list records which episodes were captured (date and source page), so it can be rebuilt and its coverage judged;
- the captured episodes are mostly recent broadcasts (about 2016 onward), so they show the programme's current choice of old songs, not its historical playlists. This is accepted: the programmes play the songs their listeners remember;
- a programme with very few captured episodes is weak evidence. As a starting rule, a programme list needs at least 20 captured episodes to be used.

**Not to be confused:**
- the *Bhoole-Bisre Geet* posts on the Atul's Song A Day blog are a series on obscure and missing films, not the radio programme. They are not used;
- an archive.org upload titled *Bhoole Bisare Geet vol. 4* is a fifty-song compilation of unknown origin, not a programme log. It is not used unless its origin is established.

**Effect on coverage.** *Bhoole Bisre Geet* and *Purani Filmon Ka Sangeet* strengthen the 1930s–1960s. They add nothing for the 1980s–2000s, which the target users grew up with, so rows 3 and 9 remain essential.

**Selection rules for the final set**
- At least five lists in total, covering both kinds.
- Every decade covered by at least two lists. The 1990s and 2000s need particular care, because the radio lists above lean towards older songs.
- Lists that name the film are preferred. Lists without film names create ambiguous matches, and those cost curator time (band 5).
- Collecting the lists needs no curator time. A published list takes a few hours. A programme list built from episode pages (rows 5 to 8) takes longer, roughly a day or two each, depending on how many episodes are captured.

**Sources found (2026-12-09)**
- *Bhoole Bisre Geet:* [programme page](https://www.vividhbharti.org/vividh-bharti/program-bhoole-bisre-geet/), [episodes by tag](https://www.vividhbharti.org/tag/bhoole-bisre-geet/).
- *Chhaya Geet:* [episode category](https://www.vividhbharti.org/category/chhaya-geet/), [episodes by tag](https://www.vividhbharti.org/tag/chhaya-geet/).
- *Purani Filmon Ka Sangeet:* Radio Ceylon broadcast uploads on archive.org, for example [6 October 2020](https://archive.org/details/radio-ceylon-06-10-2020-tuesday-morning-) and [27 May 2024](https://archive.org/details/radio-ceylon-27-05-2024-monday-). The segment appears in each day's track log.
- *Jaimala:* none found.

## 6. Trial cut
Once the catalog has been seeded from the source database (plan-m1.md, WP7), the chosen lists are ingested and matched, and a trial cut is run. The trial changes nothing in the catalog. It reports, per decade:
- the number of recordings;
- how many recordings each list matched, and how many entries matched nothing or were ambiguous;
- how many recordings are on 0, 1, 2, 3 and more lists;
- the resulting popular share under each boundary option below.

**Boundary rule.** With lists counted by editorial selection, the classic decades may have far more than 10 % of their songs on two or more lists. The options are:

| Option | Rule | Effect |
|---|---|---|
| A | Every recording on at least two lists is popular (current proposal) | Simple, but the popular share may far exceed 10 % in the classic decades. |
| B | Raise the floor to three lists | Keeps closer to 10 % where lists overlap heavily. |
| C | No floor: strict top 10 % by score, with all recordings tied at the boundary included | Closest to P-08; the share overshoots only by the tie. |

**Recommendation:** decide on the trial figures. If option A keeps every decade at or below about 15 % popular, keep it. Otherwise use option C.

## 7. Known bias, to be disclosed
- Curated lists favour famous singers and composers. A well-made song by a lesser-known artist may be long-tail.
- Radio lists favour what was broadcast most, and anthologies favour each era's best-known hits. The report shows each song's count from each kind as well as the total.
- Decades come from release years in the uncleaned source data, which may be wrong for some records.

The quality report names the lists used and states these biases (design §14.1).

## 8. Sign-off
**Step 1: method (now)**
- [ ] Curated lists as the popularity signal, with the two kinds of list (§3).
- [ ] A list is one editorial selection, with the rules in §4.
- [ ] Per-decade cut at P-08 = 10 %; no list means long-tail.

**Step 2: lists and boundary (after the trial cut)**
- [ ] The final set of lists (§5).
- [ ] The boundary rule (§6), and the resulting P-08 wording in spec.md, which then loses its "proposed" label.

The baseline draw (plan-m1.md, WP8) runs only after step 2.
