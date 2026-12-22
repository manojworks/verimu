# Spec: Increment 1, golden catalog
Author: Manoj Saxena. Status: accepted. Date: 2026-12-06. Revised 2026-12-10: the whole collection is processed and curator work concentrates on a focus set (FR-04 to FR-06).
Implements: [intent.md](intent.md), Increment 1.

This is a functional spec. It says what the system must do and how success is checked. It does not choose technology, storage, models or vendors; those belong in a separate design document.

## 1. Purpose and scope

**Purpose.** Turn the existing noisy collection of Hindi song metadata into a catalog with these properties:
- every field carries its source, derivation and confidence;
- records are graded Gold, Silver or Bronze;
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
  - **Review queue:** an item enters the queue (FR-40) only if it affects at least one focus recording. A person merge affects every recording that credits the person. Curators can still flag and correct any recording, in or outside the focus set.
  - **Baseline and audits** draw only from focus recordings (FR-44, FR-60). An audit result applies only to the focus members of a cohort. A provisionally accepted value outside the focus set counts as unaudited, so it cannot support Gold (FR-50) or be labelled verified (FR-52).
  - **Reporting** describes the focus set, and shows coverage for the whole collection (FR-64).
  - **Export** includes the whole collection, with each recording marked as in or outside the focus set (FR-53).
  - **Changes:** the product owner can enlarge the focus set. Every change is recorded with its date, rules and reason. Recordings are not removed from the focus set in this increment.

## 2. Glossary

| Term | Meaning |
|---|---|
| **Recording (song)** | A specific sung performance as released, for example a particular film song. This is the unit the catalog grades. |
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
| **Core fields** | The fields a record must have right to reach Gold (P-01): title, film/album, release year, singers, music director/composer, lyricist. |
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
- **Title.** The core field is satisfied by one form, Devanagari or Roman, that meets the status needed for the grade. The other script form is optional. A form produced by the pipeline (for example by transliteration, FR-21) stays **proposed** until a human verifies it, and its status never affects the record's grade.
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
- **FR-12** History is append-only. A change creates a new field value version. The old version and the reason for the change stay retrievable.
- **FR-13** Merges of duplicate recordings, albums or people are reversible. Undoing a merge restores the prior records and their field histories.
- **FR-14** Original source spellings are always kept as aliases or source values, even when a canonical form is chosen.
- **FR-15** Both lyrics fields (Roman and Devanagari) and the on-screen performers credit are optional. A record is never downgraded for lacking them. When they are present, they follow the same provenance, status and review rules as any other field. A lyrics check that is *not checkable* (FR-32) does not lower the grade either (FR-50).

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

### Cross-source reconciliation
- **FR-30** For each field of each recording, the pipeline classifies the candidate values as one of:
  - **agree**: at least P-02 independent sources give the same comparison-form value, and none disagrees;
  - **conflict**: independent sources disagree;
  - **single-source**: values come from only one independence group;
  - **missing**: no source gives a value.
- **FR-31** Routing by class:
  - **Agree**, with confidence at or above P-04: set to **provisionally accepted**.
  - **Conflict**: set to **disputed**; always goes to review.
  - **Single-source**: stays **proposed**. A single-source value is never provisionally accepted, whatever its confidence. A single-source core field can reach the Gold condition only through human verification. Single-source values go to review as follows:
    - a value with confidence below P-04, or a core field of a long-tail record: normal review routing;
    - a core field of a popular record with confidence at or above P-04: queued in band 5 of FR-48.
  - **Missing**, core field: set to **unknown** and listed in the coverage report.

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
  - **proposed** values that meet the review rule in FR-31, including every single-source core field;
  - every person merge;
  - recording and album merges below P-05;
  - baseline-sample items (FR-60);
  - audit samples (FR-44);
  - every value in a cohort returned to full review (FR-45).

  Only items that affect at least one focus recording enter the queue (FR-06).
- **FR-41** Within each priority band of FR-48, items are ordered:
  1. core fields before other fields;
  2. by the number of records the decision affects (a person merge affects every credit);
  3. long-tail before popular, because long-tail records have fewer sources to fall back on.

  Curators can filter by field, decade, person, album and item type.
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
  - **confirm or split** a merge.

  Every action except *mark unknown* requires evidence of one of two kinds:
  - a **citation**: a source record, an external reference (for example film credits, a record sleeve or a published URL);
  - a **curator assertion**: the curator's own knowledge, with a written justification.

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
  1. conflicts on core fields;
  2. person merges;
  3. the baseline sample (FR-60), which must be complete before any "after cleanup" figure is reported. Because the baseline is verified against a frozen snapshot, cleanup in bands 1 and 2 can go ahead before it is complete;
  4. audit samples;
  5. all other queue items, including single-source core fields of popular records (FR-31).

  The system estimates the time each band needs from logged review times (FR-43). It reports the projected number of weeks to clear each band. It flags any cohort whose values are provisionally accepted but not yet audited; such values cannot support a Gold grade (FR-50).

## 8. Functional requirements: grading, abstention and export

- **FR-50** Each record is graded after every pipeline run and every review decision.
  - **Gold**, when all of these hold:
    - every core field is **verified**, or is **provisionally accepted** in a cohort that has passed its latest audit (for title, one script form suffices; see field definitions in §5);
    - no field is **disputed**;
    - no core field is **unknown**;
    - no lyrics field present has failed its checks (FR-32, FR-36), unless a human has since verified it. A *not checkable* result does not block Gold: the field is shown as *unchecked lyrics* and the reason is recorded;
    - every credited person is a confirmed person entity.
  - **Silver**, when all of these hold:
    - no core field is **disputed**;
    - at most P-03 core fields are **unknown** or **proposed**;
    - every other core field meets the Gold condition.
  - **Bronze**: every other record.

  Each record's grade is stored with the reasons for it, that is, which fields keep it from the next grade up.
- **FR-51** Each field carries its own status and confidence, independently of the record's grade.
- **FR-52** No consumer of the catalog sees a value labelled verified unless its status is **verified**, or **provisionally accepted** in a cohort that passed audit. **Unknown** is a valid, visible outcome and is never filled with a guess.
- **FR-53** The whole catalog is exported (FR-04) with, for each record, whether it is in the focus set, its grade and reasons, and for each field: value, status, confidence, sources and provenance. Exports are versioned and can be reproduced from the stored history.

## 9. Quality measurement and reporting

- **FR-60** **Baseline sample.** Before the first cleanup decision is applied, the system takes a **frozen snapshot** of the original data. The snapshot is never changed during this increment. A stratified random sample of P-10 records, drawn from the focus recordings in the snapshot (FR-06), is hand-verified field by field by curators. It is split evenly between popular and long-tail.
  - Cleanup can go ahead while the baseline is being verified, because the baseline refers to the snapshot, not the live catalog.
  - This sample is the reference for error rates. It is kept apart from the review queue and is not used to tune the pipeline.
  - **Known limitation:** while there is one curator (§3), the same person verifies the baseline and does the cleanup, so the two measures are not independent. The report states this.
- **FR-61** **Per-field error rate, before and after.** For each core field, the error rate is measured on the baseline sample against the frozen snapshot (before). After cleanup it is measured against the cleaned catalog, and again on a fresh sample drawn the same way.
- **FR-62** **Gold share and effort.** The report shows the count and share of records at Gold, Silver and Bronze, and the review time per correction (median and 90th percentile) by item type. It also shows the count and share of verified values that rest on a curator assertion rather than a citation (FR-43).
- **FR-63** **Calibration.** Confidence values are grouped into bands (proposed: 0.5–0.7, 0.7–0.9, 0.9–0.97, ≥ 0.97). For each band the report shows the claimed confidence next to the accuracy observed in audits and reference samples.
- **FR-64** **Segmentation and coverage.**
  - Every figure in FR-61 to FR-63 is reported separately for popular and long-tail.
  - No overall figure appears without the segmented figures beside it.
  - The report shows the record count and Gold share per decade (1950s onward), so that uneven coverage is visible.
  - Error rates, calibration and audit figures (FR-61 to FR-63, FR-65) describe the focus set, and the report says so. Record counts and grade shares are shown for the focus set and for the whole collection side by side (FR-06).
- **FR-65** **Audit and reviewer health.** The report lists cohorts audited, cohorts returned to full review, cohorts awaiting audit, and reviewer agreement rates. While FR-46 is suspended, it shows the share of decisions that are *single-reviewer*, and agreement rates as *not yet available*.
- **FR-66** **Curator capacity.** The report shows hours used against the weekly budget, the backlog in each priority band of FR-48, and the projected weeks to clear each band.

## 10. Tunable parameters

These answer intent open question 2 provisionally. **The product owner has decided to keep these values for now and revisit them later.** They are configuration values: changing them does not require changing this spec.

| ID | Parameter | Current value |
|---|---|---|
| P-01 | Core fields | title, film/album, release year, singers, music director/composer, lyricist |
| P-02 | Minimum independent agreeing sources for *agree* | 2 |
| P-03 | Core fields allowed to be unknown or proposed for Silver | 1 |
| P-04 | Confidence for provisional acceptance; below it, review | 0.90 |
| P-05 | Confidence for provisionally applying a recording or album merge | 0.97 |
| P-06 | Cohort audit error threshold that triggers full review | 2 % observed error in an audit round |
| P-07 | Minimum audit sample per cohort per round | 30 values |
| P-08 | Popular / long-tail cut | popular if at least 1,000,000 online views (dated snapshot), or on at least two curated lists (day 1: *Bhoole Bisre Geet*, *Chhaya Geet*, *Purani Filmon Ka Sangeet*, Binaca Geetmala 1954–1980; more as access is gained); neither = long-tail (product owner, 2026-12-17) |
| P-09 | Share of reviewer decisions second-reviewed | 10 % |
| P-10 | Baseline reference sample size | 400 records (200 popular, 200 long-tail) |
| P-11 | Focus set size (FR-05) | about 10,000 recordings |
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
| AC-01 | The baseline error rate for each core field is measured on the P-10 sample and reported separately for popular and long-tail. | Success: error rate before |
| AC-02 | The after-cleanup error rate is measured on a fresh sample drawn the same way and reported beside AC-01. | Success: error rate after |
| AC-03 | The report shows Gold/Silver/Bronze counts and shares, and review time per correction (median, p90). | Success: share at Gold, review time |
| AC-04 | In every confidence band with at least 30 audited values, observed accuracy is at least the band's lower bound. | Success: confidence is honest |
| AC-05 | A query of the history finds zero values with a conflict between independent sources that reached **provisionally accepted** or **verified** without a recorded human decision. | Outcome: conflicts always reviewed |
| AC-06 | 100 % of field values in an export carry snapshot reference, method and version, timestamp, confidence and status. | Constraint: auditability |
| AC-07 | A test cohort seeded with errors above P-06 returns to full review, and the affected records' grades drop. | Outcome: audit fallback |
| AC-08 | No exported value is labelled verified without evidence. Records with unresolvable core fields show **unknown**, not a guess. | Constraint: no silent guessing |
| AC-09 | No person merge exists without a reviewer decision, and pipeline reruns leave every human decision unchanged. | Constraint: human verification of names and credits |
| AC-10 | The quality report has no overall accuracy figure without the popular/long-tail split, and it includes record count and Gold share per decade. | Constraint: honest quality reporting; scope: uneven coverage visible |
| AC-11 | The catalog export (FR-53) can be read by a consumer with grades, statuses and provenance intact. | Hand-off to Increment 2 |
| AC-12 | The capacity report's hours match the logged review time. Queue work is drawn in the band order of FR-48. | Curator capacity (§13) |
| AC-13 | The focus set can be rebuilt from its recorded rules and seed. No queue item affects only recordings outside the focus set, except curator-raised items. Every recording of the collection appears in the export. | Scope: whole collection processed; curator effort focused |

The intent's matching measure (the right record in the top result and the top five, for songs with reference audio) belongs to Increment 2 and is not tested here.

While there is one curator (§3), AC-05 and AC-09 are tested as written: a single-reviewer decision is still a recorded human decision. Tests of second review and reviewer agreement (FR-46) are deferred until a second curator joins.

## 13. Open questions

1. **Curator capacity versus parameters.** With 4 person-hours a week, the current parameters imply a long timeline. Rough estimates, to be replaced by measured review times (FR-66):
   - The baseline sample alone (P-10: 400 records × 6 core fields, at about 4–5 minutes per record) needs about 30 hours, roughly **8 weeks** of all curator time.
   - The cohort definition (field × source combination × decade × popularity) could produce 100 or more cohorts. At P-07 = 30 values each, one audit round is about **3,000 items**.
   - Until audits complete, provisionally accepted values cannot support Gold, so the Gold share will stay low at first.
   - Single-source core fields reach Gold only through human verification (FR-31), and much of the long-tail has a single source. The long-tail Gold share is therefore expected to stay low for a long time. This is intended and is reported honestly.

   **P-10 stays at 400** (product owner, 2026-12-22).

   When the thresholds are revisited, the product owner should consider one or more of these options:
   - a smaller baseline;
   - coarser cohorts (for example, field × decade × popularity);
   - a smaller P-07;
   - a larger curator budget.
2. **Popularity signal for P-08.** **Resolved** (product owner, 2026-12-14 and 2026-12-17): online view counts and curated lists, combined so that either signal makes a song popular, with a floor of two lists, as defined in §2 and [design.md](design.md) §14.1. Four radio lists were chosen for day 1; three remain after *Bhoole Bisre Geet* was dropped (product owner, 2026-12-22). Still open: which further lists are added as access is gained (the product manager is negotiating it).
3. **Intent open question 3 (limited availability).** Deferred to the Increment 2 spec; it does not affect Increment 1.
4. **Permissions.** Deferred to the Release gate (NFR-06), by product owner decision.
5. **Widening the focus set.** When should the focus set grow beyond P-11, and by which rules (more popular songs, more long-tail, or a whole decade)? Decided by the product owner once measured review times (FR-66) show spare capacity.
6. **Second curator.** When is a second curator added? Until then, second review and adjudication are suspended (§3, FR-46), and the baseline and the cleanup are done by the same person (FR-60).
