# Proposal: popularity signal (D-1) and P-08
Author: Manoj Saxena. Status: step 1 (method) signed off 2026-12-14; step 2 (lists and boundary) signed off 2026-12-17; step 3 (searched uploads and the focus-set size) signed off 2026-12-20: option 1 with the larger search sample. Version 9, 2026-12-20: option 1 built (segments count linked uploads only; `views sample --extend`), linked-only figure corrected to 8,702. Version 8, 2026-12-20: option 1 add-on, a larger search sample of 300 songs per decade (§6a). Version 7, 2026-12-20: search sample results and three options for step 3 (§6a). Version 6, 2026-12-17: four radio lists for day 1, a two-list floor, a single-list watch list, and lists added later as access is gained. Version 5, 2026-12-15: other uploads found by search (fan or official), a 500-song search sample, and curator upload-count checks for the 1950s to the 1980s. Version 4, 2026-12-15: near-identical titles and the check on linked videos added. Version 3, 2026-12-14: adds view counts as a second signal (product manager), combined with curated lists by option 2; popularity is decided per song (same title and lyrics), medleys excluded.
Related: [design.md](design.md) §14.1 and D-1; [spec.md](spec.md) P-08 and open question 2.

## 1. The decision asked for
Increment 1 splits recordings into **popular** and **long-tail**. Every quality figure is reported for each segment separately. The focus set includes every popular recording (FR-05), and the 400-record baseline sample is drawn half from each segment (FR-60, P-10). The baseline costs about 8 weeks of curator time, so the segments must be sound before it is drawn.

This proposal asks the product owner to approve, in two steps:
1. **Now: the method.** The two signals and how they are combined (§2 and §3).
2. **After a trial cut on the real catalog: the actual lists and the boundary rule** (§5 and §6).

## 2. Two signals
**View counts (product manager, 2026-12-14).** Online view counts are a strong signal of what the target listeners know. Newer songs gathering more views is accepted: the signal is used as it is, with an absolute threshold, not ranked within each decade.

**Curated lists.** Nostalgia anthologies and radio programme lists record what was played and collected in each era, including the decades before online video. They keep older songs, whose uploads have fewer views, from being classed long-tail only because of that.

Each signal covers where the other is weak: lists for the decades before 1990, views for the decades after. A song is therefore **popular if either signal says so** (option 2, chosen by the product owner and product manager, 2026-12-14).

## 3. Proposed method
**What "same song" means (product owner, 2026-12-14).** Popularity belongs to the song, not to one recording of it. An original, its remixes and covers, and its happy and sad or male and female versions are all the same song.
- **Same song:** the same title and the same lyrics. Composer, singers and release year are **not** considered: songs are often re-recorded or re-orchestrated later by a different composer.
- **Same title:** equal title comparison keys, or near-identical ones: token-sort similarity of at least **90** (product owner, 2026-12-15), so spelling variants such as *…Hasin Raat…* and *…Hasi Raat…* are one title. The lyrics must still match. Each title is compared with the titles sharing one of its two rarest words.
- **Same lyrics, with tolerance:** the lyrics comparison keys score at least **85** on token-set similarity (rapidfuzz), compared within one script (Roman with Roman, otherwise Devanagari with Devanagari). Token-set similarity also accepts lyrics wholly contained in the other's, such as a remix that uses only the chorus, or a source text missing a verse.
- **Songs without lyrics are never grouped:** a recording with no lyrics in either script stands alone. It keeps its own view and list signals.
- **Traditional texts** (for example *Hanuman Chalisa*, *Vande Mataram*) are one song each, however many tunes they were recorded to.
- **The original recording** of a song is its earliest recording by release year that is not a remix and not a compilation re-release. It carries the song's popularity into the focus set (spec FR-05); remixes keep their category and stay out of the focus set.
- **Calibration (trial catalog, 2026-12-14):** 3,997 recordings share a title with another (excluding the junk title "List of songs", 370 recordings, listed for cleanup); 785 of them have no lyrics. Of 2,036 same-title pairs with lyrics, 1,174 score under 70 (different songs), 685 score 85 or more (same song), and 177 fall between 70 and 85. The trial lists those 177 pairs so the threshold can be checked.
- **Popularity only:** this grouping is used to compute popularity. It merges nothing and creates no review items; proper work detection with review remains in M2 (spec FR-24).

1. **View signal.**
   - **Source:** the YouTube video linked to each song in the source database (`video_url`): 56,821 songs, 55,090 distinct videos, about 81 % of the collection (2026-12-14). Counts are read through the YouTube Data API.
   - **Snapshot:** the counts are taken once, dated and frozen as a source snapshot, like every other source, so the cut can be reproduced. Later refreshes are new snapshots.
   - **Threshold:** a song whose recordings have **at least 1,000,000 views** in total is popular by views.
   - **Several uploads and recordings:** a song's count is the sum over the uploads of all its recordings, including remixes and covers, fan or official. The trial starts from the linked videos and adds uploads found by search (see *Other uploads* above).
   - **Links to a different song are not credited** (product owner, 2026-12-15). Some linked videos are another song (the 2018 *Lag Ja Gale* links to "Kesariya Jugni"). A link counts only if the video title matches the song title (its first word, or half of its first four words), or the video's own name for the song appears in the song's lyrics or title: video titles often use a hook word ("Gerua" for *Rang De Tu Mohe Gerua*) or, for a title track, the film's name. The video's name for the song is the first part of its title that is not the film name or generic words such as "full video song".
   - **Medleys are excluded** (product manager, 2026-12-14): a medley's views count toward none of its songs. A video whose title or description marks it as a medley, mashup or jukebox is not credited.
   - **Shared videos:** 3,327 songs share their linked video with another song. If all the songs sharing a video are the same song, the video counts once for it. Otherwise, typically a full-album upload, it counts for none of them.
**Other uploads, found by search (product owner, 2026-12-15).** Fan uploads count as much as official ones: for older songs most uploads are by fans. The source links one video per song, often not its most-watched, so other uploads are found with the YouTube search API.
- **Matching a found upload:** the song's title must appear in the video title nearly letter for letter (partial similarity at least 90; a video title shorter than the song title must match it whole), **and** the video title or description names the film or album, a singer or the composer, or the title has three or more words and no other song in the catalog has it. Search results are mostly other songs, so the looser checks used for the source's own links do not apply. Medleys, mashups and jukeboxes (in either script) never count. Each video counts once per song.
- **Cost:** a search costs 100 quota units and the free quota is 10,000 units a day, so about 95 songs a day.
- **Sample first:** 500 songs from before 1990 that the linked videos do not make popular, drawn with a recorded seed in proportion to each decade (1930s 14, 1940s 81, 1950s 126, 1960s 87, 1970s 91, 1980s 101). They are searched about 95 a day, cycling through the decades. The trial reports, per decade, how many now reach 1,000,000 views. If enough do, the product owner applies for a larger quota to search every pre-1990 song; that application includes YouTube's compliance review, which will ask how long view counts are stored (the API terms allow 30 days without refresh).
- **Commands:** `verimu catalog views sample`, `verimu catalog views search --limit 95` (once a day; stops cleanly when the quota is used up), `verimu catalog segment --trial`.

**Curator upload-count checks (product owner, 2026-12-15).** Curators check the automated count for songs from the 1950s to the 1980s, where it is least reliable.
- `verimu catalog views checks --count 100` creates band 5 items (FR-48, "all other queue items") for searched sample songs, spread evenly over the four decades. Each shows the uploads the pipeline counted, with links, and a YouTube search link.
- The curator searches YouTube for the song and chooses: **the count is about right**, **enter the count I found** (total views and the links of the uploads counted), or **cannot tell**. The first two need evidence, as every decision does; "cannot tell" needs none. Results are stored in `view_check` (append-only) with the decision.
- **The metric:** the share of checked songs where the pipeline and the curator agree on popular / not popular (1,000,000 views), overall and per decade, and the median ratio of the curator's count to the pipeline's. It is shown on the curator app's home page and in the trial report, and tells whether the automated count can be trusted for these decades.
- **Curator time:** about 5 minutes a check, so 100 checks take about 8 hours: two weeks of the 4-hour weekly budget. They wait behind bands 1 to 4.

2. **List signal.**
   - **Lists:** nostalgia anthologies and radio programme lists (§4 and §5).
   - **Score:** the number of distinct lists a recording appears on, unweighted.
   - **Cut (step 2, 2026-12-17):** a song on two or more lists is popular by lists (§6, option A), whatever its decade. A song on exactly one list stays long-tail and goes on the single-list watch list (§6).
3. **Combined (option 2):** a song is **popular** if it is popular by views **or** by lists, where a song is on a list if any of its recordings is. Every recording of a popular song is in the popular segment; only the original enters the focus set.
   - **No penalty for a missing signal:** a song with no video, or a shared one, can still be popular by lists, and a song on no list can still be popular by views.
   - **Long-tail:** a recording that neither signal makes popular.
   - **Ranking within the popular segment,** where one is needed (for example if the popular recordings exceed the focus set, spec FR-05): recordings popular by both signals first, then by list score, then by views.
4. **Popularity only:** list entries and view counts are never field-value candidates and never count toward source agreement (design §4).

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

**Effect on coverage.** *Bhoole Bisre Geet* and *Purani Filmon Ka Sangeet* strengthen the 1930s–1960s. They add nothing for the 1980s–2000s, which the target users grew up with. View counts now cover those decades too, so rows 3 and 9 strengthen the 1980s–2000s rather than being essential.

**Selection rules for the final set**
- At least five lists in total, covering both kinds.
- Every decade before 1990 covered by at least two lists. From 1990, view counts carry most of the signal, so one list per decade is enough.
- Lists that name the film are preferred. Lists without film names create ambiguous matches, and those cost curator time (band 5).
- Collecting the lists needs no curator time. A published list takes a few hours. A programme list built from episode pages (rows 5 to 8) takes longer, roughly a day or two each, depending on how many episodes are captured.

**Decision for day 1 (product owner, 2026-12-17)**
- **Used:** *Bhoole Bisre Geet* (row 5), *Chhaya Geet* (row 6), *Purani Filmon Ka Sangeet* (row 8) and the Binaca Geetmala year-end lists (row 4).
- **Binaca Geetmala source:** the year-end countdowns 1954–1980 compiled on Sunil's Lists ([page](https://sunilslists.com/hindi-songs/binaca-geetmala-2/binaca-geetmala-collection-all-ranked-songs/)). The compiler follows Ameen Sayani's *Geetmala Ki Chhaon Mein* recordings for Saregama and has left out a few countdown songs. It names the film and year for every song. Its rank is a countdown position; the method counts only presence, so the rank is kept as an attribute and not used. A song that charted in two years counts once. Gaps are not filled from hindigeetmala.net, which is the origin of the source database. The page states no reuse terms, so it is added to the Release permissions review.
- **Set aside until access is gained:** Carvaan (row 1) and the Saregama/HMV series (row 2), which share a parent company whose data is not freely available; the product manager is negotiating access with them and others. Rows 3 and 9 are set aside as well. *Jaimala* (row 7) has no source.
- **Selection rules relaxed for day 1:** four lists instead of five, all radio (three from 2026-12-22, below). The 1980s have only *Chhaya Geet* (Geetmala covers 1980 only). This is disclosed in the report.
- **Lists are added later** as access is gained. The popular segment does not need to be complete on day 1 (design §14.1, *Adding lists later*).

**Sources rechecked (2026-12-22)**, through vividhbharti.org's own post index:
- *Bhoole Bisre Geet:* 3 episode posts. Below the 20-episode rule.
- *Chhaya Geet:* 32 posts, about 25 to 28 with a numbered song list. Qualifies, narrowly. The lists give the song title only (often its opening words), with **no film and no year**, so most entries are expected to match as ambiguous or weak.
- *Jay Mala* (row 7): 12 posts, about 10 with song lists. *Sadabahar Geet*: about 7 posts. Both below the 20-episode rule. Programmes are not merged to reach it, because a list is one editorial selection (§4).
- The site's posts all date from 2015 to 2018, so these counts are not expected to grow.
- *Purani Filmon Ka Sangeet:* about 2,078 Radio Ceylon uploads on archive.org mention it, through December 2026. Each day's log has a numbered *Purani Filmon Ka Sangeet* part giving film (year), singers, title in both scripts, composer and lyricist.
- Binaca Geetmala: one table of 738 entries (717 distinct title and film pairs), 1954–1980, every entry with film and year. Collected 2026-12-22 with `verimu catalog lists collect binaca`.

**Decision (product owner, 2026-12-22)**
- ***Bhoole Bisre Geet* is dropped** for day 1: it does not meet the 20-episode rule. *Jay Mala* and *Sadabahar Geet* are not added, for the same reason.
- Day 1 therefore has **three lists**: Binaca Geetmala, *Purani Filmon Ka Sangeet* and *Chhaya Geet*.
- *Purani Filmon Ka Sangeet* is built from **every broadcast found** on archive.org, not a sample.
- *Chhaya Geet* is collected, and whether it stays is decided at the trial cut, once its match rate is known. **Changed (product owner, 2026-12-23): deferred** until list matching works on titles alone; Binaca and *Purani Filmon Ka Sangeet* gave only 9 songs on two lists, and a titles-only list would add little. Films are never added to its entries from the catalog or from hindigeetmala.net (rules 4 and 6).
- **Expected effect, to be confirmed by the trial cut:** Binaca (1954–1980) and *Purani Filmon Ka Sangeet* (mostly 1930s–1950s) overlap little, so few songs will be on two lists, and popular status will rest mostly on view counts. Single-list songs go to the watch list. The two-list floor is kept as signed off; the trial cut shows its effect.

**Sources found (2026-12-09)**
- *Bhoole Bisre Geet:* [programme page](https://www.vividhbharti.org/vividh-bharti/program-bhoole-bisre-geet/), [episodes by tag](https://www.vividhbharti.org/tag/bhoole-bisre-geet/).
- *Chhaya Geet:* [episode category](https://www.vividhbharti.org/category/chhaya-geet/), [episodes by tag](https://www.vividhbharti.org/tag/chhaya-geet/).
- *Purani Filmon Ka Sangeet:* Radio Ceylon broadcast uploads on archive.org, for example [6 October 2020](https://archive.org/details/radio-ceylon-06-10-2020-tuesday-morning-) and [27 May 2024](https://archive.org/details/radio-ceylon-27-05-2024-monday-). The segment appears in each day's track log.
- *Jaimala:* none found.

## 6. Trial cut
The trial uses the seeded catalog and the `video_url` links. It changes nothing in the catalog. It runs in two parts.

**Part 1, views (can run now):** the view counts of the 55,090 linked videos are fetched (about 1,100 API requests, within one day's free quota) and reported per decade:
- songs with a usable video, a shared video, or none;
- songs at or above 1,000,000 views, and the distribution below it (100,000 to 1,000,000; under 100,000);
- the share of each decade that is popular by views alone.

**Part 1 results (trial catalog, 2026-12-15; views snapshot of 2026-12-14):**
- 55,090 linked videos: 54,126 available, 964 removed or private; 77 medleys; 1,303 shared between different songs; 1,382 links to a different song not credited (2,167 more accepted because the video names a lyric).
- 69,940 recordings form 69,291 songs (573 with several recordings; 22 joined by near-identical titles).
- Popular by views: 8,702 songs (12.6 %): under 1 % before the 1960s, 4 % in the 1960s, 8 % in the 1970s, 10 % in the 1980s, 16–18 % in the 1990s and 2000s, 24 % in the 2010s, 42 % in the 2020s.
- **Old songs are under-counted.** The source mostly links classics to small fan channels (*Lag Ja Gale*, Woh Kaun Thi, 1964: 3,694 views), not to the labels' uploads. Finding those uploads needs searches at 100 quota units each, 100 a day on the free quota: too few for the about 22,000 pre-1990 songs under 100,000 views. Decided (product owner, 2026-12-15): fan uploads count; other uploads are searched for a 500-song sample first, and curators check the counts for the 1950s to the 1980s (§3).

**Part 2, lists (after the lists are collected):** for each decade,
- how many recordings each list matched, and how many entries matched nothing or were ambiguous;
- how many recordings are on 0, 1, 2, 3 and more lists;
- the popular share by lists under each boundary option below, by views, by both, and by either (the combined rule).

**Boundary rule for the list signal.** With lists counted by editorial selection, the classic decades may have far more than 10 % of their songs on two or more lists. The options are:

| Option | Rule | Effect |
|---|---|---|
| A | Every recording on at least two lists is popular by lists | Simple, but the share may far exceed 10 % in the classic decades. |
| B | Raise the floor to three lists | Keeps closer to 10 % where lists overlap heavily. |
| C | No floor: strict top 10 % by list score, with all recordings tied at the boundary included | Closest to P-08; the share overshoots only by the tie. |

**Decided (product owner, 2026-12-17): option A, two or more lists.** The cut is the same for every decade. With four day-1 lists, a song's list score is 0 to 4 (0 to 3 with the three lists kept on 2026-12-22).

**Single-list watch list.** Songs on exactly one list are not popular by lists, but they are kept for later: the song, the list, and the entry's attributes as the list gives them (title, film, year, and any singers, rank or other details). Each segment run writes the list, and the report shows its size per decade and per list. As lists are added, these songs are checked again: a song a new list confirms becomes popular by the normal rule. Like all list data, the watch list is popularity only and never evidence for catalog values.

The trial cut (Part 2) still runs once the day-1 lists are collected (three from 2026-12-22), to show the popular share per decade before the segments are used.

**What to look for.**
- **The popular share per decade.** Under the combined rule it is no longer about 10 % by design: newer decades may have a large popular share from views. That is accepted, but the trial shows it before sign-off.
- **The size of the popular segment against the focus set.** The focus set includes every popular recording, up to about 10,000 (P-11). If the popular recordings exceed that, the product owner raises P-11 or keeps the highest-ranked ones (spec FR-05).

## 6a. Search sample results and the focus-set size (2026-12-20)
The 500-song search sample (§3) finished on 2026-12-20. The views trial cut was rerun on the trial catalog the same day (`verimu catalog segment --trial`; views snapshot of 2026-12-14, searches of 2026-12-15 to 2026-12-20).

**Linked videos only.**
- 69,291 songs: **8,702 popular by views (12.6 %), 60,589 long-tail**, as on 2026-12-15.
  - The first rerun showed 8,743 because it counted the searched uploads of the 41 sampled songs that searching makes popular. Under option 1 they count for no song (corrected 2026-12-20).
- The popular share per decade: 0 % in the 1930s, 0.1 % in the 1940s, 0.3 % in the 1950s, 4.3 % in the 1960s, 7.6 % in the 1970s, 10.1 % in the 1980s, 18 % in the 1990s, 16 % in the 2000s, 24 % in the 2010s and 43 % in the 2020s.
- Grouping used the lyrics columns of the source database. The trial's lyrics-file snapshots are empty, but the seeded lyrics values are not (57,183 Roman, 47,325 Devanagari).

**Searched uploads, per decade.** "Now popular" means the song reaches 1,000,000 views once its other uploads are counted. The range is a 95 % Wilson interval. The estimate scales the rate to the decade's songs that the linked videos do not make popular.

| Decade | Sampled | Uploads found | Now popular | Rate (95 % range) | Not yet popular | Estimated new popular songs |
|---|---|---|---|---|---|---|
| 1930s | 14 | 7 | 0 | 0 % (0–22 %) | 933 | 0 (0–200) |
| 1940s | 81 | 51 | 1 | 1.2 % (0.2–6.7 %) | 5,426 | 70 (10–360) |
| 1950s | 126 | 93 | 12 | 9.5 % (5.5–16 %) | 8,434 | 800 (470–1,340) |
| 1960s | 87 | 63 | 11 | 12.6 % (7–21 %) | 5,846 | 740 (420–1,240) |
| 1970s | 91 | 56 | 6 | 6.6 % (3–14 %) | 6,136 | 410 (190–840) |
| 1980s | 101 | 65 | 11 | 10.9 % (6–19 %) | 6,804 | 740 (420–1,260) |
| **Total** | **500** | **335** | **41** | **8.2 %** | **33,579** | **about 2,750 (1,500–5,200)** |

- Two thirds of the sampled songs have other uploads that match. About one in twelve crosses 1,000,000 views.
- The decades 1950s–1980s gain the most: the linked videos under-count them, as §6 expected.
- Curator upload checks so far: 10 done (8 count about right, 1 corrected, 1 cannot tell) of 100.

**The problem.** If every pre-1990 song were searched, about 8,702 + 2,750 = 11,450 songs would be popular by views. That is before any list is added (the four day-1 lists are not yet collected). It is above P-11 = 10,000, so `verimu catalog focus draw` refuses (FR-05; design §14.2). Searching every song is also costly: 33,079 songs are left to search, about 350 days at 95 a day on the free quota.

**Options for the product owner** (option 1 decided, see below).

| Option | Rule | Cost | Effect |
|---|---|---|---|
| 1 | **Linked uploads only for M1.** Searched uploads count for no song, so the 500 sampled songs are treated like the rest. The sample result is disclosed as a known bias (§7), with the rate per decade. | None. The cutover and the draws (plan-m1 WP8) can go ahead. | Popular stays 8,702 plus the lists, under P-11, so the long-tail draw still fills the focus set. About 2,750 classic songs (1950s–1980s) stay long-tail unless a list names them; the day-1 lists cover those decades. Songs a later search makes popular are added with `focus grow`, while P-11 allows. |
| 2 | **Search every pre-1990 song, then raise P-11** to hold every popular song (likely 12,000 or more with the lists). | A larger YouTube quota, which needs YouTube's compliance review (§3). The draws wait until the searches finish: weeks to months. | The most accurate popular segment. A larger focus set means more pipeline review items within the same 4 hours a week, so each recording is reviewed later. |
| 3 | **Search every pre-1990 song, keep P-11 = 10,000,** and fill the focus set with the highest-ranked popular songs (design §14.1, step 5). | The same quota and delay as option 2. | The focus set stays the planned size, but holds almost no long-tail draw, so long-tail recordings get no pipeline review items in M1. Popular songs below the cut are left out of the focus set, so FR-05 ("every popular recording") is not met and needs a recorded exception. |

**Option 1 add-on: a larger search sample (product owner's suggestion, 2026-12-20).** Under option 1 the sample measures the bias; it never changes a segment.
- **Why:**
  - The sample covers only pre-1990 songs, so the bias is unmeasured for the 1990s–2010s, which hold about 25,200 songs the linked videos do not make popular.
  - About 100 songs per decade give ranges like 7–21 %, too wide to report.
- **Size:** 300 songs per decade from the 1950s to the 2010s. The 1950s stay in: they have the largest estimated gain.
  - Each decade's rate is then known to about ±3.5 points. 833 per decade (5,000 songs) would give ±2 points for 50 days of searching, without changing the disclosure or any decision.
  - Even per decade, so each decade's rate is equally precise. The estimate for the whole catalog still weights each decade by its number of songs.

| Decade | Sampled now | Added | Sample |
|---|---|---|---|
| 1930s | 14 | 0 | 14 |
| 1940s | 81 | 0 | 81 |
| 1950s | 126 | 174 | 300 |
| 1960s | 87 | 213 | 300 |
| 1970s | 91 | 209 | 300 |
| 1980s | 101 | 199 | 300 |
| 1990s | 0 | 300 | 300 |
| 2000s | 0 | 300 | 300 |
| 2010s | 0 | 300 | 300 |
| **Total** | **500** | **1,695** | **2,195** |

- **Draw:** the 500 sampled songs stay. The added songs are drawn from each decade's songs that the linked videos do not make popular, with a new stored seed (rule 10): `verimu catalog views sample --extend --seed <n>` (default 300 per decade). Rerunning it adds nothing once every decade is full.
- **Cost:** 1,695 searches, about 18 days at 95 a day on the free quota. The searches can continue on the server after the cutover, because the import carries the sample over. No curator time: the 100 upload checks are unchanged.
- **Disclosure:** the rate and its range per decade, from the 1950s to the 2010s. Sampled songs that searching shows to be popular stay long-tail. That is about 150–200 songs, listed in the trial report and disclosed with the bias.
- **Does not wait for it:** the cutover and the draws. The rates are needed for the quality report only.

**Decided (product owner, 2026-12-20): option 1, with the add-on.** The author recommended option 1. It costs nothing, keeps the focus set within P-11 with a long-tail draw, and the bias is measured and disclosed. Searching can follow if the quota is granted, with `focus grow` adding the songs it finds.

## 7. Known bias, to be disclosed
- **Views favour recent songs.** Online video only exists from 2005, and newer films are promoted online. This is accepted by the product manager; lists keep the older decades represented.
- **Views count every viewer,** not only the target listeners (born 1970s–1990s). Views may be inflated by promotion, and an upload may be removed or merged later. The dated snapshot fixes the numbers used.
- **Curated lists** favour famous singers and composers, and each kind of list has its own slant: radio favours what was broadcast most, anthologies each era's best-known hits.
- **Decades** come from release years in the uncleaned source data, which may be wrong for some records.
- **Searched uploads** (step 3, §6a): under option 1, songs whose other uploads would make them popular stay long-tail: about 8 % of pre-1990 songs the linked videos do not make popular (search sample, 2026-12-20). With the add-on, the rate is reported per decade from the 1950s to the 2010s.

The quality report names the lists and the view snapshot used, shows per decade how many songs each signal made popular, and states these biases (design §14.1).

**Permissions.** The YouTube API terms limit how long API data such as view counts may be stored. Permissions are deferred to the Release gate (NFR-06), so this does not block the trial, but it is added to the permissions review.

## 8. Sign-off
**Step 1: method. Signed off by the product owner, 2026-12-14.**
- [x] Two popularity signals: online view counts and curated lists (§2).
- [x] Same song: same title and same lyrics (token-set similarity at least 85), composer, singer and year not considered; songs without lyrics not grouped; traditional texts one song each (§3).
- [x] Views: summed over all uploads of all recordings of a song, medleys excluded, dated snapshot, popular at 1,000,000 views or more (§3).
- [x] Lists: nostalgia anthologies and radio programme lists, a list is one editorial selection (§4), per-decade cut at P-08 = 10 % by list score.
- [x] Combined: popular if either signal says so (option 2); a missing signal never penalises a song.

**Step 2: lists and boundary. Signed off by the product owner, 2026-12-17.**
- [x] Day-1 lists: *Bhoole Bisre Geet*, *Chhaya Geet*, *Purani Filmon Ka Sangeet* and Binaca Geetmala 1954–1980; others added as access is gained (§5).
- [x] Boundary rule: two or more lists (§6, option A), with single-list songs kept on a watch list. P-08 in spec.md is updated and loses its "proposed" label.

**Step 3: searched uploads and the focus-set size. Signed off by the product owner, 2026-12-20.**
- [x] Option 1 (§6a): linked uploads only for M1. Searched uploads count for no song; the bias is measured and disclosed. Options 2 and 3 not taken.
- [x] Option 1 add-on: extend the search sample to 300 songs per decade, 1950s to 2010s (§6a).

The focus-set and baseline draws (plan-m1.md, WP8) run once the day-1 lists (three from 2026-12-22) are collected, matched and the trial cut has been reviewed.
