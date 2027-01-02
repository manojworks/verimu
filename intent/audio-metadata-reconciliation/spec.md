# Spec: Increment 1, golden catalog
Author: Manoj Saxena. Status: accepted. Date: 2026-12-06. Revised 2026-12-10: the whole collection is processed and curator work concentrates on a focus set (FR-04 to FR-06).
Implements: [intent.md](intent.md), Increment 1.

This is a functional spec. It says what the system must do and how success is checked. It does not choose technology, storage, models or vendors; those belong in a separate design document.

## 1. Purpose and scope

**Purpose.** Turn the existing noisy collection of Hindi song metadata into a catalog with these properties:
- every field carries its source, derivation and confidence;
- each song unit is graded golden or not golden (two stages: text, then audio; product owner, 2026-12-23);
- quality is measured against a hand-verified sample.

This catalog is the trusted base that Increment 2 (two-way matching) is built and evaluated on.

**In scope**
- Cleaning, normalizing, deduplicating and cross-checking the existing metadata and lyrics, for the **whole collection** (about 70,000 recordings; FR-04).
- Concentrating curator review, auditing and quality measurement on a **focus set** of about 10,000 recordings (FR-05, FR-06).
- Using available audio only to support verification (for example, checking that lyrics belong to the right song, or detecting duplicate recordings).
- A review workflow for curators, including risk-weighted auditing.
- Grading of records and fields.
- Quality measurement and reporting.
- An export of the graded catalog for Increment 2.

**Out of scope**
- Audio-to-record and record-to-audio matching, search UI for end users, and playback (Increment 2).
- Enrichment of songs not already in the collection.
- Video.
- Distribution analysis and plots of the catalog (a later increment). This spec requires only the coverage counts needed for honest reporting.
- Training a singer-identification model.

**Assumption on permissions.** All permissions in `permissions-tracker.xlsx` (P01–P12) are assumed granted for this increment, and the tracker is not consulted during design. It is reviewed against the final terms at the Release gate (NFR-06). Any permission not granted then is handled as a change to this spec.

### Collection and focus set
The existing collection holds about 70,000 recordings, seven times the 10,000 first assumed. At 4 curator hours a week (FR-48) only a small part of it can ever be reviewed by hand. The whole collection is therefore processed by the pipeline, and human effort is concentrated on a focus set.

- **FR-04** **Whole collection.** Every recording in the collection is ingested, normalized, checked for duplicates, reconciled, graded and exported. Duplicate detection always considers the whole collection, so a duplicate is found even when only one of its copies is in the focus set.
- **FR-05** **Focus set.** Curator work in this increment concentrates on a focus set of about P-11 recordings, chosen by these rules, in order:
  1. **Originals only.** Remix recordings are excluded, and so are recordings that repeat another recording of the collection on a compilation album. The original is kept.
  2. **Every popular recording** (P-08) is included.
  3. **The rest is a random draw** of long-tail recordings, stratified by decade in proportion to the collection, with a recorded seed.

  How complete or clean a record looks is never a selection criterion: choosing the cleanest records would make the error rates look better than the catalog really is. The focus set is chosen once the popularity segments exist (open question 2). Its rules, seed and members are recorded, so it can be reproduced. If the popular recordings alone exceed P-11, the product owner decides whether to raise P-11 or to take the highest-scoring ones.
- **FR-06** **Effect of the focus set.**
  - **Review queue:** an item enters the queue (FR-40) only if it affects at least one focus recording. A person merge affects every recording that credits the person. **Exception** (product owner, 2026-12-24): list-entry items (FR-49) may enter band 5 without a focus recording, because an unmatched entry has no recording at all. Curators can still flag and correct any recording, in or outside the focus set.
  - **Baseline and audits** draw only from focus recordings (FR-44, FR-60). An audit result applies only to the focus members of a cohort. A provisionally accepted value outside the focus set counts as unaudited, so it cannot make a song golden (FR-50) or be labelled verified (FR-52).
  - **Reporting** describes the focus set, and shows coverage for the whole collection (FR-64).
  - **Export** includes the whole collection, with each recording marked as in or outside the focus set (FR-53).
  - **Changes:** the product owner can enlarge the focus set. Every change is recorded with its date, rules and reason. Recordings are not removed from the focus set in this increment, except records a curator decided are not songs (FR-16).

## 2. Glossary

| Term | Meaning |
|---|---|
| **Recording (song)** | A specific sung performance as released, for example a particular film song. Its text attributes, and later its audio, form the **song unit** that the catalog grades (§8). |
| **Song unit** | One song's text attributes (P-01) and, in Increment 2, its audio recording. It is the unit of evaluation: a song unit is **golden** or **not golden** (FR-50) (product owner, 2026-12-23). |
| **Absent** | A curator's verified finding that a song has no value for an attribute, for example no lyricist for an instrumental piece. It differs from **unknown**, which means the value could not be established (FR-11). |
| **Work** (song) | The song itself, identified by its title and lyrics (product owner, 2026-12-14). Composer, singers and release year do not decide it, because songs are often re-recorded or re-orchestrated later. One work may have several recordings: happy and sad versions, male and female versions, remixes and covers. A traditional text (for example *Hanuman Chalisa*) is one work, whatever its tune. |
| **Album** | The film, album or single on which a recording appeared. Each album has a type: *film soundtrack*, *non-film album* or *single*. Shown to users as "film/album". |
| **Person** | A singer, composer/music director, lyricist or on-screen performer. Each person is identified once, with a canonical name and any number of aliases. |
| **Field** | One attribute of a recording, for example title, singers or year. |
| **Field value** | A candidate or accepted value for a field, together with its provenance, confidence and status. |
| **Source** | A system or dataset a value came from: the existing metadata database, the lyrics collection, audio-derived data, MusicBrainz, Wikidata, or a curator. |
| **Snapshot reference** | The exact citation of a source record as it was when ingested. It has three parts: the source name, the snapshot date or version, and the record's identifier in that source (for example, a MusicBrainz recording ID taken from the 2026-12-01 data dump). Sources such as Wikidata change daily, so this is what lets anyone see later exactly what a source said when a value was accepted. |
| **Independent sources** | Two sources are independent if neither is known to copy from the other or from a common upstream. Independence is recorded per source in the source registry (FR-02), not assumed. A source of unknown lineage is not independent of other unknown-lineage sources (FR-02). |
| **Evidence** | Anything that supports a value: agreeing source records, a reviewer decision with a citation or a tagged curator assertion (FR-43), or a lyrics or audio check result. |
| **Curator assertion** | A reviewer decision backed by the curator's own knowledge and a written justification, without a citable external reference. It is tagged as such and reported separately (FR-43, FR-62). |
| **Provenance** | Where a value came from (snapshot reference), how it was derived (method and version), and when. |
| **Confidence** | A number from 0 to 1 attached to a field value: the system's estimate that the value is correct. It is checked against audits (FR-63). |
| **Text attributes** | The attributes a song unit must have settled to be golden (P-01): title, release year, film/album, singers, music directors, lyricists, actors (on-screen performers), categories and lyrics (product owner, 2026-12-23). Called *core fields* before 2026-12-23. |
| **Cohort** | The "group of records" from the intent: provisionally accepted field values that were accepted for the same reason. A cohort is defined by *field × agreeing-source combination × decade × popularity segment*. Audits are judged per cohort. |
| **Popular / long-tail** | See below. |
| **Focus set** | The recordings, about P-11 of them, on which curator review, audits, the baseline and quality figures concentrate in this increment (FR-05). Recordings outside it are still processed, graded and exported (FR-04). |
| **Release (milestone)** | The first time catalog data is made available to registered end users. This happens in Increment 2 at the earliest. "Release" is used only in this sense in this spec. |

**Popular and long-tail songs.** Every quality figure is reported separately for these two segments.
- **Popular** songs are the widely known ones (P-08). Popularity belongs to the work, so a popular remix makes its original popular. A work is popular with at least 1,000,000 online views across its recordings (medleys excluded), or when it appears on at least two curated lists. They tend to appear in many sources, are well documented, and errors in them are quickly noticed.
- **Long-tail** songs are all the others: lesser-known songs from smaller films, non-film albums and less-remembered artists. They usually have fewer and weaker sources, and errors are expected to cluster there.
- **Why the split matters.** Popular songs dominate any single overall accuracy figure, so an overall figure can look good while long-tail data stays poor. The intent requires that unevenness to be visible.
- **Where the signal comes from.** The popularity signal must come from outside the sources used for grading, so that it does not simply mirror data quality. Signed off by the product owner (2026-12-14 and 2026-12-17; open question 2):
  - Two signals: **online view counts** of the song's video, popular at 1,000,000 views or more, and the number of independent **curated lists** (nostalgia anthologies and radio programme lists) a song appears on, popular on two or more.
  - A song is popular if either signal says so. A missing signal never penalises a song.
  - View counts are taken as one dated snapshot, so the cut can be reproduced.
  - Lists and view counts are used only for popularity. They are never sources for field values or for agreement.
  - Lists are added as access to them is gained, and the segments are recomputed each time. Songs on exactly one list are kept on a watch list for later lists to confirm.
  - Details are in [design.md](design.md) §14.1.
- **Songs with no signal** are long-tail.

## 3. Actors and roles

| Actor | Responsibilities | Limits |
|---|---|---|
| **Pipeline** (automated steps) | Ingests, normalizes, proposes matches and merges, compares sources, scores confidence, routes work to review, computes grades and reports. | Proposes and flags only. Never sets a value to *verified*. Sets *provisionally accepted* only under FR-31 and FR-23. |
| **Curator / reviewer** | Music enthusiast who resolves review-queue items, baseline-sample items and audit items, citing evidence. | Cannot second-review their own decision. |
| **Adjudicator** | Senior curator who settles reviewer disagreements and cohort escalations. | Decisions stand unless new evidence appears. Role suspended while there is one curator (see below). |
| **Product owner** | Accepts this spec, confirms or changes the parameters in §10, sets the curator budget, and accepts the quality report. | |

**Current staffing.** There is currently **one curator**, who uses the whole weekly budget (FR-48). Until a second curator joins:
- second review (FR-46) and the adjudicator role are **suspended**;
- every human decision is labelled **single-reviewer**, and the quality report says so.

Once a second curator joins, the suspended rules apply from then on. Single-reviewer decisions made earlier are eligible for the FR-46 second-review sample.

## 4. Sources

- **FR-01** The system ingests: the existing metadata database, the lyrics collection, the available audio files, MusicBrainz and Wikidata. The product owner can add sources; each addition is recorded in the source registry.
- **FR-02** A source registry records, for each source: name, snapshot date or version, reliability tier, independence group, and usage notes. Proposed tiers: 1 = curated reference, 2 = community-edited, 3 = unverified. Sources that share an upstream share an independence group.
  - A source whose lineage is unknown is placed in a shared **unknown-lineage** independence group, together with every other unknown-lineage source. At the start this group holds the existing metadata database and the lyrics collection, so agreement between them alone never counts as *agree* (FR-30).
  - A source leaves the unknown-lineage group only through a recorded decision, with evidence of its lineage. The decision is kept in the registry history.
- **FR-03** Every ingested value keeps its snapshot reference, so it can be traced to the exact source record it came from.

## 5. Conceptual data model

Entities:
- **Recording**
- **Work**
- **Album** (type: film soundtrack / non-film album / single)
- **Person**
- **Credit**: links a Person to a Recording or Work with a role (singer, music director/composer, lyricist or on-screen performer)
- **Audio link**: a reference to an available audio file for a Recording

**Recording fields**

| Field | Required | Core |
|---|---|---|
| Title (Devanagari and/or Roman form; see field definitions) | yes | yes |
| Film/album | yes | yes |
| Release year | yes | yes |
| Singers (ordered) | yes | yes |
| Music director/composer | yes | yes |
| Lyricist | yes | yes |
| Performance type: solo / duet / group (derived from singers) | derived | no |
| Language | optional | no |
| Lyrics (Roman script) | optional | no |
| Lyrics (Devanagari script, Hindi) | optional | no |
| On-screen performers (actors who appear in the song) | optional | no |
| Audio link | optional | no |

**Person fields:** kind (*individual* or *group*), canonical name (in Devanagari and in Roman), aliases (each tagged with its script, Devanagari, Roman or Hinglish, and its source), roles, and, for a group, links to its member persons.

**Field definitions**
- **Title.** The title is satisfied by one form, Devanagari or Roman, that meets the status needed for the grade. The other script form is optional. A form produced by the pipeline (for example by transliteration, FR-21) stays **proposed** until a human verifies it, and its status never affects the record's grade.
- **Release year.** The year of first commercial release of the film or album on which the recording first appeared. It is not the recording date, the film's censor or shooting date, or the year of any re-release or compilation.
- **Music director/composer.** The credit names the person or group as credited on the original release. A duo or group that is credited as one name (for example Shankar–Jaikishan or Laxmikant–Pyarelal) is a single Person of kind *group*, with member links. It is not split into its members. Group merges and member links follow the person-merge rules (FR-23).
- **Language.** Informational only. Every record in the collection is in scope whatever its language. Language is never used to include or exclude records, and it does not affect grading, review routing or reporting.
- **Singers (ordered).** The order is the order credited on the original release. Where no credited order can be found, the order is recorded as *unspecified* rather than guessed. An unspecified order does not by itself lower the grade, but the singers field shows it.

**Requirements**
- **FR-10** Every field value records:
  - the value;
  - its sources, with snapshot references;
  - the derivation method and its version;
  - a timestamp;
  - a confidence;
  - a status;
  - the reviewer, if any, with their cited evidence.
- **FR-11** Field value status is one of:
  - **proposed**: a candidate with no decision yet;
  - **provisionally accepted**: accepted because independent sources agree, and subject to audit;
  - **verified**: confirmed by a human with evidence;
  - **disputed**: there is a conflict, or an audit or check found it wrong;
  - **unknown**: a deliberate abstention when no value can be supported.

  A value may be **absent**: a curator has verified, with evidence, that the song has no value for that attribute. An absent value has status **verified**. Only a curator sets it; the pipeline never turns a missing source value into absent (it stays unknown) (product owner, 2026-12-23).
- **FR-12** History is append-only. A change creates a new field value version. The old version and the reason for the change stay retrievable.
- **FR-13** Merges of duplicate recordings, albums or people are reversible. Undoing a merge restores the prior records and their field histories.
- **FR-14** Original source spellings are always kept as aliases or source values, even when a canonical form is chosen.
- **FR-15** Every text attribute except the title may legitimately not exist for a song: an instrumental piece has no singers, lyricist or lyrics; a non-film song has no actors. A song is never held back for lacking an attribute it does not have, once a curator has marked it **absent** (FR-11, FR-43). The title always exists. Title and lyrics are each satisfied by **one script**, Roman or Devanagari; the other script is welcome but never required (product owner, 2026-12-23). A lyrics check that is *not checkable* (FR-32) does not hold a song back (FR-50). *(Until 2026-12-23: lyrics and on-screen performers were optional and never counted.)*
- **FR-16** **Not a song** (product owner, 2026-12-25). A curator may decide, with evidence, that a record is no song at all: a list page, an empty record, a stub. The decision is the attribute *Is it a song?* (`record_kind`); no value means a song.
  - A record that is not a song is left out of later focus-set versions, grading and the export. Nothing is deleted: the source stays read-only, the decision is kept in the history, and a later decision restores the record.
  - A real song with bad data is a song: its attributes are corrected instead.
  - In the baseline (FR-60), such a record stays in the sample as an outcome. The share of records that are not songs is reported; they count toward no attribute's error rate (FR-61), and no replacement is drawn.

## 6. Functional requirements: pipeline

### Normalization
- **FR-20** The pipeline detects the script of each text value (Devanagari, Roman or mixed). It produces a normalized comparison form, so that spelling variants across Devanagari, Roman and Hinglish can be compared. The comparison form is used only for matching; it is never shown as a verified value.
- **FR-21** The pipeline proposes Devanagari ↔ Roman pairings for names and titles. Each pairing is recorded as a proposed alias with its confidence.

### Entity resolution
- **FR-22** The pipeline proposes duplicates among recordings, people and albums, and records the evidence for each. Examples of evidence: matching comparison-form title, same album, overlapping credits, lyrics similarity, the same audio.
- **FR-23** Merges are handled as follows:
  - **Person** merges are always confirmed by a reviewer, because names and credits require human verification.
  - **Recording and album** merges with confidence at or above P-05 are applied provisionally and are subject to audit (FR-44).
  - All other merges go to the review queue.
- **FR-24** The pipeline distinguishes different recordings of the same work (for example male and female versions) from true duplicates. It does not merge them without review.
- **FR-25** **One category list** (product owner, 2026-12-25). Categories use one list of names, for curators and for users of the golden data.
  - The list names each category and the source tags merged into it (for example *Romantic Songs* into *Love Songs*, *Religious Songs* into *Devotional Songs*). It is versioned, and it may grow or be merged later.
  - Tags that are not a mood (remix, title song, awards and the like) are kept as they are. Curators see them in their own group and may correct them.
  - The pipeline renames each recording's categories to the list's names as a new proposed value with the same sources. It never changes a value set by a curator (FR-47).
  - Curators tick one or more names from the list, or type a new one when the list lacks it. Typed names are reported so the list can grow.

### Cross-source reconciliation
- **FR-30** For each field of each recording, the pipeline classifies the candidate values as one of:
  - **agree**: at least P-02 independent sources give the same comparison-form value, and none disagrees;
  - **conflict**: independent sources disagree;
  - **single-source**: values come from only one independence group;
  - **missing**: no source gives a value.
- **FR-31** Routing by class:
  - **Agree**, with confidence at or above P-04: set to **provisionally accepted**.
  - **Conflict**: set to **disputed**; always goes to review.
  - **Single-source**: stays **proposed**. A single-source value is never provisionally accepted, whatever its confidence. A single-source text attribute can make a song golden only through human verification. Single-source values go to review as follows:
    - every single-source text attribute of a focus song is reviewed in song review (FR-41), whatever its confidence (2026-12-23; until then, popular records at or above P-04 went to band 5).
  - **Missing**: set to **unknown** and listed in the coverage report. Only a curator can turn it into **absent** (FR-11).

### Lyrics checks
- **FR-32** For each recording that has lyrics, the pipeline checks that the lyrics belong to that recording. The check runs on each lyrics field that is present, Roman and Devanagari.
  - Where audio is available, the lyrics are compared with a transcript of the sung audio.
  - Where it is not, title words are checked against the lyric text and the lyrics are compared with other lyrics sources in either script.

  The result (pass / fail / not checkable) and its evidence are recorded on each lyrics field.
- **FR-33** Lyrics that fail the check are set to **disputed** and routed to review.
- **FR-36** Where both Roman and Devanagari lyrics are present, the pipeline checks that they are the same lyric (by comparing their comparison forms). A mismatch sets both to **disputed** and routes them to review.

### Confidence
- **FR-34** Each field value gets a confidence from the pipeline. At least these inputs are used:
  - the number of independent agreeing sources;
  - their reliability tiers;
  - how closely their variants match;
  - the lyrics and audio check results;
  - the past error rate of the value's cohort.
- **FR-35** A human-verified value counts as confidence 1.0 for grading. It remains subject to the reviewer-agreement checks in FR-46.

## 7. Functional requirements: review and audit

### Review queue
- **FR-40** These items enter the review queue:
  - all **disputed** values (conflicts, failed lyrics checks, audit failures);
  - **proposed** values that meet the review rule in FR-31, including every single-source text attribute;
  - every person merge;
  - recording and album merges below P-05;
  - baseline-sample items (FR-60);
  - audit samples (FR-44);
  - every value in a cohort returned to full review (FR-45);
  - curated-list entries the matcher could not place (FR-49).

  Only items that affect at least one focus recording enter the queue (FR-06), except list-entry items.
- **FR-41** **Song review and ranking** (product owner, 2026-12-23). Open questions on a song's text attributes are reviewed **one song at a time**: the curator opens a song that is not golden and settles its open attributes together, with one citation able to support several of them. Songs are presented in order of a **priority score**:
  - **readiness** (0 to 1): how many of the song's text attributes are settled, and how firmly. Each attribute counts by its state: verified or absent; matched to a curator-confirmed person; matched to a pipeline-proposed person; present but unchecked; missing, unknown or disputed (zero). A disputed attribute is also flagged on the song;
  - **popularity** (0 to 1): from online views, and from curated lists;
  - **audio** (0 or 1): whether an audio recording is linked to the song.

  The score is P-12 weights applied to these three parts. About P-13 of the songs presented are long-tail songs, so the long tail is not left behind. The score only orders curator work: it is never shown to consumers as a measure of trust (FR-52). A curated-list match counts only in popularity, never in readiness (product owner, 2026-12-24). It may raise a song's place; it never changes a value's status (rule 7). When a curator finds a song's attributes wrong while resolving a list entry, the fix is a curator decision with its own evidence, and that is what improves the song (FR-49). Ties are broken by recording id, and every ranking run records its parameter set. An attribute a curator already decided (verified, absent or unknown) is not asked again, so a song whose only open attributes the curator marked unknown is not presented (product owner, 2026-12-30 and 2027-01-01). A song in the baseline sample is presented only after its baseline item is done.

  Other item kinds (person merges, baseline, audits, other checks) keep the order of FR-48. Curators can filter by field, decade, person, album and item type.
- **FR-42** For each item, the reviewer sees:
  - all candidate values side by side, in their original scripts;
  - each candidate's source, with its tier and snapshot reference;
  - the pipeline's classification and confidence;
  - related records (same album, same people);
  - lyrics and audio check results, where relevant.
- **FR-43** Reviewer actions:
  - **accept** a candidate;
  - **enter** a corrected value;
  - **reject** all candidates (the field becomes unknown);
  - **mark unknown**;
  - **mark absent**: this song does not have this attribute (not for the title) (product owner, 2026-12-23);
  - **confirm or split** a merge.

  Every action except *mark unknown* requires evidence of one of two kinds:
  - a **citation**: a source record, an external reference (for example film credits, a record sleeve or a published URL);
  - a **curator assertion**: the curator's own knowledge, with a written justification.

  *Mark absent* needs evidence like any other action; a written justification is enough, including for release year and film/album (product owner, 2026-12-23).

  A value verified on an assertion is tagged *curator assertion*. It is always included in second review (FR-46) once second review is active; until then it is flagged *pending second review*. The time spent on each item is logged.

### Audit of provisionally accepted values
- **FR-44** The pipeline draws a risk-weighted sample of **provisionally accepted** values and provisionally applied merges of focus recordings (FR-06), for **blind** review. The reviewer sees the evidence but not the pipeline's chosen value. The risk weight increases with:
  - the long-tail segment;
  - credit (name) fields compared with non-name fields;
  - large spelling distance between agreeing variants;
  - lower source reliability tiers;
  - the cohort's error rate in earlier audits;
  - the decade's error rate in the baseline sample (FR-60).

  No decade is assumed to be riskier in advance; the baseline data decides. Every cohort receives at least P-07 samples per audit round, or all its values if it has fewer. Audits check pipeline decisions, not the curator's own, so they run as written while there is one curator.
- **FR-45** If a cohort's observed error rate in an audit round exceeds P-06, every value in it returns to **proposed** and enters full review. Records that depended on those values lose their grade until the review is complete.
- **FR-46** A share (P-09) of reviewer decisions is re-reviewed blind by a second reviewer, plus every decision resting on a curator assertion (FR-43). Disagreements go to an adjudicator. Agreement rates are reported per reviewer and per field.
  - **While there is one curator (§3), this requirement is suspended.** Every decision is labelled *single-reviewer*. The report shows agreement rates as *not yet available* and states how many decisions are waiting for second review.

### Feedback
- **FR-47** Reviewer decisions update the person alias tables and are used by later pipeline runs, so a resolved spelling variant is recognized everywhere it appears. A pipeline rerun never overwrites a human decision. If new source data contradicts a human decision, the field is routed back to review.

### Curator capacity
- **FR-48** The product owner sets a weekly curator budget in person-hours (current value: **4 person-hours per week**). Review work is drawn from these priority bands, in order:
  1. song review (FR-41), which takes in conflicts and single-source values of text attributes (product owner, 2026-12-23);
  2. people: person checks, which confirm each credited person once (product owner, 2026-12-30), and person merges;
  3. the baseline sample (FR-60), which must be complete before any "after cleanup" figure is reported. Because the baseline is verified against a frozen snapshot, cleanup in bands 1 and 2 can go ahead before it is complete;
  4. audit samples;
  5. all other queue items (upload checks, record merges below P-05, external and audio links, list entries (FR-49)).

  **Baseline share** (P-14, product owner, 2026-12-24): until the baseline is complete, P-14 of the weekly budget goes to band 3 and the rest to the other bands in order, so song review never starves the baseline. The share is a guide for the curator, not a queue rule: the general *Next* stays in band order, and the share may change (product owner, 2027-01-01). *Pick next* (product owner, 2027-01-02) holds to it: it alternates baseline records and person checks by curator time this week, the lane behind first (design §11.1).

  The system estimates the time each band needs from logged review times (FR-43). It reports the projected number of weeks to clear each band. It flags any cohort whose values are provisionally accepted but not yet audited; such values cannot make a song golden (FR-50).
- **FR-49** **List-entry review** (product owner, 2026-12-24). Curated-list data is kept after it adds to popularity, and the entries the matcher could not place are resolved by the curator.
  - **Items.** One band-5 item per distinct entry (list, title, film) that is ambiguous, weak or unmatched. One decision covers every play of that entry.
  - **The matcher is improved first** (title variants, opening-words titles, suffixes, alternative film names), so the queue opens with as few items as possible.
  - **Order:** first entries whose match would put a song on a second list (a segment change, §2), then Binaca entries, then *Purani Filmon Ka Sangeet* entries by number of plays.
  - **Outcomes:**
    1. **This song:** the entry is linked to the song, and the song's list count changes.
    2. **This song, attributes look wrong:** the link, plus a curator-raised review item on the song. The fix needs its own evidence; the list entry is never evidence (rule 7 in CLAUDE.md).
    3. **Not in the catalog:** the entry goes on the **catalog-gap list**, a report for the product manager with title, film, year, the lists it is on and the curator's note. Songs are not added in this increment (sources are read-only); filling gaps is a later decision.
    4. **Not a song** (an announcement, a filler): the entry is closed.
    5. **Can't tell:** like *mark unknown*; needs no evidence and may be raised again.
  - No outcome deletes an entry. List snapshots stay append-only, and every outcome is a recorded decision with logged time.
  - Estimated at about 1.5 minutes per entry, more for *not in the catalog*. At 4 hours a week band 5 may wait months; the capacity report (FR-66) says so.

## 8. Functional requirements: grading, abstention and export

- **FR-50** **Golden or not golden** (product owner, 2026-12-23). Each song unit is graded after every pipeline run and every review decision. There are two buckets, golden and not golden; they replace Gold, Silver and Bronze. A song becomes golden in two stages:
  - **Stage 1, text golden (Increment 1)**, when all of these hold:
    - the title is verified in at least one script, or provisionally accepted in a cohort that passed its latest audit;
    - every other text attribute (P-01) is verified, absent, or provisionally accepted in a cohort that passed its latest audit; for lyrics, one script suffices;
    - no attribute is **disputed** or **unknown**;
    - every credited person is a confirmed person entity;
    - no lyrics field present has failed its checks (FR-32, FR-36), unless a human has since verified it. A *not checkable* result does not block it.
  - **Stage 2, golden (Increment 2)**: text golden, plus a verified link to the song's audio recording. Stage 2 is defined here and built in Increment 2.
  - **Not golden**: every other song, with the reasons it is not golden and its priority score (FR-41).

  A song can lose golden status, for example when new data contradicts a value (FR-47) or an audit fails (FR-45). Every change of bucket is kept in the history.

  Each record's grade is stored with the reasons for it, that is, which fields keep it from the next grade up.
- **FR-51** Each field carries its own status and confidence, independently of the record's grade.
- **FR-52** No consumer of the catalog sees a value labelled verified unless its status is **verified**, or **provisionally accepted** in a cohort that passed audit. **Unknown** is a valid, visible outcome and is never filled with a guess. An **absent** value is exported as an explicit, verified "none", never as an empty value that could be read as unknown (product owner, 2026-12-23).
- **FR-53** The whole catalog is exported (FR-04) with, for each record, whether it is in the focus set, whether it is golden and why not, and for each field: value, status, confidence, sources and provenance. Exports are versioned and can be reproduced from the stored history.

## 9. Quality measurement and reporting

- **FR-60** **Baseline sample.** Before the first cleanup decision is applied, the system takes a **frozen snapshot** of the original data. The snapshot is never changed during this increment. A stratified random sample of P-10 records, drawn from the focus recordings in the snapshot (FR-06), is hand-verified field by field by curators. It is split evenly between popular and long-tail.
  - Cleanup can go ahead while the baseline is being verified, because the baseline refers to the snapshot, not the live catalog.
  - This sample is the reference for error rates. It is kept apart from the review queue and is not used to tune the pipeline.
  - **Label reuse** (product owner, 2026-12-24; built in slice 16, 2026-12-31). Once a baseline record is labelled, its labels are applied to the catalog every night, with no curator time (product owner, 2026-12-31). Each applied label becomes a catalog value decided by the label's own curator decision (FR-43), with its evidence; names must resolve to existing or newly created people and albums (design §11.2). Unknown answers are applied as unknown. The labels themselves stay unchanged. Because applied labels make those songs correct, the after-cleanup error rate is taken **only** from a fresh sample (FR-61, AC-02), never from the baseline records.
  - **Known limitation:** while there is one curator (§3), the same person verifies the baseline and does the cleanup, so the two measures are not independent. The report states this.
- **FR-61** **Per-field error rate, before and after.** For each text attribute (P-01: title, film/album, release year, singers, music directors, lyricists, actors, categories, lyrics in one script; all nine measured, product owner, 2026-12-24), the error rate is measured on the baseline sample against the frozen snapshot (before). After cleanup it is measured on a fresh sample drawn the same way, against the cleaned catalog. Since labels may be applied (FR-60), the baseline records' own after-cleanup rate is not reported as an error rate. A value the label marks absent counts as an error if the source has one. For categories, the source and the label are compared through the category list (FR-25), so a renamed tag is not an error; only a category that clearly does not fit is an error; a missing category is an error only if the curator was sure one applies (product owner, 2026-12-24). For lyrics, the wrong song, incomplete text or garbled words are errors. Lyrics are labelled in each script the source has (product owner, 2026-12-24): the error rate is reported per script, and the lyrics attribute, which needs one script, is in error only when no script in the source is right.
- **FR-62** **Golden share and effort.** The report shows the count and share of golden and text-golden songs, popular and long-tail separately (product owner, 2026-12-23), and the review time per correction (median and 90th percentile) by item type. It also shows the count and share of verified values that rest on a curator assertion rather than a citation (FR-43).
- **FR-63** **Calibration.** Confidence values are grouped into bands (proposed: 0.5–0.7, 0.7–0.9, 0.9–0.97, ≥ 0.97). For each band the report shows the claimed confidence next to the accuracy observed in audits and reference samples.
- **FR-64** **Segmentation and coverage.**
  - Every figure in FR-61 to FR-63 is reported separately for popular and long-tail.
  - No overall figure appears without the segmented figures beside it.
  - The report shows the song count and golden share per decade (1950s onward), so that uneven coverage is visible.
  - Error rates, calibration and audit figures (FR-61 to FR-63, FR-65) describe the focus set, and the report says so. Record counts and grade shares are shown for the focus set and for the whole collection side by side (FR-06).
- **FR-65** **Audit and reviewer health.** The report lists cohorts audited, cohorts returned to full review, cohorts awaiting audit, and reviewer agreement rates. While FR-46 is suspended, it shows the share of decisions that are *single-reviewer*, and agreement rates as *not yet available*.
- **FR-66** **Curator capacity.** The report shows hours used against the weekly budget, the backlog in each priority band of FR-48, and the projected weeks to clear each band.

## 10. Tunable parameters

These answer intent open question 2 provisionally. **The product owner has decided to keep these values for now and revisit them later.** They are configuration values: changing them does not require changing this spec.

| ID | Parameter | Current value |
|---|---|---|
| P-01 | Text attributes | title (always; one script suffices), release year, film/album, singers, music directors, lyricists, actors, categories, lyrics (one script suffices) (product owner, 2026-12-23) |
| P-02 | Minimum independent agreeing sources for *agree* | 2 |
| P-03 | *Retired 2026-12-23*: there is no Silver bucket. Kept in earlier parameter sets. | — |
| P-04 | Confidence for provisional acceptance; below it, review | 0.90 |
| P-05 | Confidence for provisionally applying a recording or album merge | 0.97 |
| P-06 | Cohort audit error threshold that triggers full review | 2 % observed error in an audit round |
| P-07 | Minimum audit sample per cohort per round | 30 values |
| P-08 | Popular / long-tail cut | popular if at least 1,000,000 online views (dated snapshot), or on at least two curated lists (day 1: *Purani Filmon Ka Sangeet* and Binaca Geetmala 1954–1980; *Bhoole Bisre Geet* dropped 2026-12-22, *Chhaya Geet* deferred 2026-12-23; more as access is gained); neither = long-tail (product owner, 2026-12-17) |
| P-09 | Share of reviewer decisions second-reviewed | 10 % |
| P-10 | Baseline reference sample size | 400 records (200 popular, 200 long-tail) |
| P-11 | Focus set size (FR-05) | about 10,000 recordings |
| P-12 | Priority score weights (FR-41): readiness, popularity, audio | 0.5, 0.3, 0.2; to be tuned after 4–6 weeks of curator work (product owner, 2026-12-23) |
| P-13 | Share of songs presented for review that are long-tail (FR-41) | about 20 %; revisit if the long tail stays too long (product owner, 2026-12-23) |
| P-14 | Share of the weekly curator budget for the baseline until it is complete (FR-48) | 50 % (2 of 4 hours; product owner, 2026-12-24) |
| P-15 | List-match threshold: the list rules, and the spelling rule (slice 11a), match a curated-list entry at or above it (design §14.1 step 3) | 0.90 (product owner, 2026-12-24; the spelling rule, 2027-01-01); the exact rule keeps P-05 |
| — | Weekly curator budget (FR-48) | 4 person-hours |

## 11. Non-functional requirements

- **NFR-01 Auditability.** For any value, the system can show its full history:
  - every candidate, with its source and snapshot reference;
  - the method and version that produced it;
  - every human decision, with its evidence and the time spent.
- **NFR-02 Reversibility.** Any merge, decision or pipeline run can be undone without loss of history.
- **NFR-03 Reproducibility.** The same source snapshots, parameters and human decisions always produce the same catalog and grades.
- **NFR-04 Access.** Only authenticated curators and adjudicators can make review decisions, and every decision is attributed to a named reviewer.
- **NFR-05 Reviewer efficiency.** Given the small curator budget, reviewer time is the scarcest resource.
  - A review item can be decided from one screen, without other tools.
  - Batch actions are allowed only where one decision applies to many values (for example, confirming one alias across many credits). Each affected value is logged individually.
- **NFR-06 Release gate.** Before Release, the permissions tracker is reviewed against the final terms. Any permission not granted is handled as a change to this spec before Release goes ahead.

## 12. Acceptance criteria

| ID | Criterion | Traces to (intent) |
|---|---|---|
| AC-01 | The baseline error rate for each of the nine text attributes is measured on the P-10 sample and reported separately for popular and long-tail. | Success: error rate before |
| AC-02 | The after-cleanup error rate is measured on a fresh sample drawn the same way and reported beside AC-01. | Success: error rate after |
| AC-03 | The report shows golden and text-golden counts and shares, popular and long-tail separately, and review time per correction (median, p90). | Success: share at Gold, review time |
| AC-04 | In every confidence band with at least 30 audited values, observed accuracy is at least the band's lower bound. | Success: confidence is honest |
| AC-05 | A query of the history finds zero values with a conflict between independent sources that reached **provisionally accepted** or **verified** without a recorded human decision. | Outcome: conflicts always reviewed |
| AC-06 | 100 % of field values in an export carry snapshot reference, method and version, timestamp, confidence and status. | Constraint: auditability |
| AC-07 | A test cohort seeded with errors above P-06 returns to full review, and the affected records' grades drop. | Outcome: audit fallback |
| AC-08 | No exported value is labelled verified without evidence. Records with unresolvable attributes show **unknown**, not a guess, and **absent** values are verified curator findings with evidence. | Constraint: no silent guessing |
| AC-09 | No person merge exists without a reviewer decision, and pipeline reruns leave every human decision unchanged. | Constraint: human verification of names and credits |
| AC-10 | The quality report has no overall accuracy figure without the popular/long-tail split, and it includes song count and golden share per decade. | Constraint: honest quality reporting; scope: uneven coverage visible |
| AC-11 | The catalog export (FR-53) can be read by a consumer with grades, statuses and provenance intact. | Hand-off to Increment 2 |
| AC-12 | The capacity report's hours match the logged review time. Queue work is drawn in the band order of FR-48. | Curator capacity (§13) |
| AC-13 | The focus set can be rebuilt from its recorded rules and seed. No queue item affects only recordings outside the focus set, except curator-raised items. Every recording of the collection appears in the export. | Scope: whole collection processed; curator effort focused |

The intent's matching measure (the right record in the top result and the top five, for songs with reference audio) belongs to Increment 2 and is not tested here.

While there is one curator (§3), AC-05 and AC-09 are tested as written: a single-reviewer decision is still a recorded human decision. Tests of second review and reviewer agreement (FR-46) are deferred until a second curator joins.

## 13. Open questions

1. **Curator capacity versus parameters.** With 4 person-hours a week, the current parameters imply a long timeline. Rough estimates, to be replaced by measured review times (FR-66):
   - The baseline sample alone (P-10: 400 records × 9 text attributes, at about 7–8 minutes per record, estimated) needs about 50 hours, roughly **12–13 weeks** of all curator time, or about **25 weeks** at the P-14 share of half the budget. It was 30 hours (8 weeks) for six fields; all nine were chosen on 2026-12-24 (open question 9).
   - The cohort definition (field × source combination × decade × popularity) could produce 100 or more cohorts. At P-07 = 30 values each, one audit round is about **3,000 items**.
   - Until audits complete, provisionally accepted values cannot make a song golden, so the golden share will stay low at first.
   - Single-source attributes make a song golden only through human verification (FR-31), and much of the long-tail has a single source. The long-tail golden share is therefore expected to stay low for a long time. This is intended and is reported honestly.

   **P-10 stays at 400** (product owner, 2026-12-22).

   When the thresholds are revisited, the product owner should consider one or more of these options:
   - a smaller baseline;
   - coarser cohorts (for example, field × decade × popularity);
   - a smaller P-07;
   - a larger curator budget.
2. **Popularity signal for P-08.** **Resolved** (product owner, 2026-12-14 and 2026-12-17): online view counts and curated lists, combined so that either signal makes a song popular, with a floor of two lists, as defined in §2 and [design.md](design.md) §14.1. Four radio lists were chosen for day 1; three remain after *Bhoole Bisre Geet* was dropped (product owner, 2026-12-22). *Chhaya Geet* is deferred until list matching works on titles alone (product owner, 2026-12-23). Still open: which further lists are added as access is gained (the product manager is negotiating it).
3. **Intent open question 3 (limited availability).** Deferred to the Increment 2 spec; it does not affect Increment 1.
4. **Permissions.** Deferred to the Release gate (NFR-06), by product owner decision.
5. **Widening the focus set.** When should the focus set grow beyond P-11, and by which rules (more popular songs, more long-tail, or a whole decade)? Decided by the product owner once measured review times (FR-66) show spare capacity.
6. **Second curator.** When is a second curator added? Until then, second review and adjudication are suspended (§3, FR-46), and the baseline and the cleanup are done by the same person (FR-60).
7. **Audio in the priority score (FR-41).** **Deferred** (product owner, 2026-12-24): the audio part of the score is zero for every song until the audio inventory (M4), or until Increment 1 is complete. The inventory is not brought forward, and the focus set is unchanged. Revisit then.
8. **Readiness weights.** The weight of each attribute state in readiness (FR-41) is set in design §13 as a starting proposal, and confirmed or tuned with P-12. **Partly resolved** (product owner, 2026-12-24): all nine attributes count equally, as an experiment, revisited once some songs have been reviewed. A list match counts only in popularity, not in readiness.
9. **Baseline fields.** **Resolved** (product owner, 2026-12-24): the baseline measures all nine text attributes, since they would have to be measured later anyway. Each record takes longer (open question 1). P-10 stays at 400 unless the product owner decides otherwise once real times are measured (FR-66).
