# Intent: Hindi song audio-to-metadata reconciliation tool
Author: Manoj Saxena. Status: accepted. Date: 2026-12-03.

## Problem
Hindi song metadata is messy, noisy and incomplete. Outside the popular songs, it is hard to reliably link a song to its singers, film or album, composers, lyricists, lyrics and other attributes, or to go the other way and find the song from those attributes.

We hold a collection of song metadata, lyrics for most of those songs, and audio for some of them. The metadata is noisy (spelling variants across Devanagari, Roman and Hinglish, duplicates, conflicting or missing credits) and is not yet trustworthy enough to count as a "golden" dataset. Without a trusted dataset there is no way to measure whether any matching tool works.

## Proposed outcome
**Increment 1: a golden catalog.** The metadata collection is cleaned, deduplicated and verified to a defined standard. Every field carries its source and confidence, and each song is graded **golden** or **not golden** (product owner, 2026-12-23; this replaces Gold, Silver and Bronze). Fields where independent sources conflict are always reviewed by a human. Fields where independent sources agree are accepted provisionally, and a risk-weighted sample of them is audited by human reviewers. If the audit finds errors above an agreed threshold, the affected group of records returns to full review.

**The song unit (product owner, 2026-12-23).** The unit of evaluation is the song: its text attributes (title, release year, film/album, singers, music directors, lyricists, actors, categories, lyrics) together with its audio recording. A song becomes golden in two stages:
- **Text golden (Increment 1):** every text attribute is verified, either through agreeing independent sources with a passed audit or by a human, or verified as absent ("this song does not have a lyricist"). Title and lyrics need one script, Roman or Devanagari.
- **Golden (Increment 2):** text golden, plus a verified match to its audio recording.

Songs that are not golden are ranked for curator review by how ready they are, how popular they are and whether audio exists. Text-golden songs are promoted to Increment 2, so the two increments form one pipeline that feeds itself.

**Increment 2: two-way matching.**
- *Audio to record:* given an audio file, the system returns the best-matching record with a confidence score, or says it cannot tell and shows the top candidates. Songs whose reference audio is available to the system get full audio-based matching. For songs without reference audio, matching is best-effort through lyrics and is labelled as lower confidence.
- *Record to audio:* a registered user can browse a catalog, or search by attributes (singer, composer, film, year, solo/duet, and so on, in structured or natural-language form), and gets the best-matching songs. Playback is offered only where it is available and cleared for release.

**Later increments (separate intents):** enrichment of songs missing from the catalog, handling of songs with no available audio, video files, and analysis of how the catalog is distributed along different axes (for example era, singer, composer, genre and quality grade).

## Scope of the catalog
The catalog is meant to cover all kinds of Hindi songs from the 1950s to today. Coverage will not be even across eras, genres or artists. It will depend on the availability of verified data, and the quality reporting must make that unevenness visible rather than hide it.

## Affected users and systems
- **Registered end users:** the product is a public service with limited availability. Users browse the catalog, search by attributes, or submit an audio file.
- **Curators/reviewers:** music enthusiasts who resolve conflicts and low-confidence records in a review queue. Their corrections improve the system.
- **Data sources:** the existing metadata database, the lyrics collection, the available audio files, and open and publicly available sources such as MusicBrainz and Wikidata.
- **Product owner:** Manjo accepts this intent.

## Constraints
- **No silent guessing:** the system must be able to abstain, and no field is presented as verified without evidence.
- **Auditability:** every metadata value records where it came from, how it was derived and when.
- **Human verification of names and credits:** correct values for Hindi names and credits are established by manual verification from music enthusiasts, together with open source and publicly available data. Automated steps propose and flag; they do not have the final say.
- **Honest quality reporting:** accuracy is measured against a hand-verified sample and reported separately for popular and long-tail songs, and later by era and other axes, not as one overall number.
- **Audio first:** video is deferred until the audio path works.

## Success looks like
- A measured error rate per field before and after cleanup, taken from a hand-audited sample.
- The share of the collection reaching golden (text golden in Increment 1), with human review time per correction tracked.
- For songs with available reference audio, the right record is returned in the top result and in the top five, at a stated rate.
- Where the system claims high confidence, it is right at least as often as claimed.

## Out of scope (for now)
Video input; fully autonomous enrichment of songs not in the catalog; matching and playback for songs with no available audio beyond best-effort lyric matching; training a singer-identification model; distribution analysis and plots of the catalog (a later increment).

## Decisions made
- **Audience:** a public service with limited availability.
- **Authority on names and credits:** manual verification by music enthusiasts, in conjunction with open source and publicly available data.
- **Unit and grades (2026-12-23):** the song unit, golden in two stages (text, then audio); two buckets, golden and not golden; a ranking of songs that are not golden for curator review.
- **Era and genre coverage:** all kinds of Hindi songs from the 1950s to today, with uneven spread driven by availability of verified data. No era or genre is prioritized at this stage.

## Open questions
1. What may we do with the audio and the lyrics (store, process, play back, display to users)? These terms are being negotiated and may change. Design will proceed on stated working assumptions, each recorded in `permissions-tracker.xlsx`, and every assumption must be confirmed against the final terms before Release. Assumptions that are costly to reverse will be flagged in the spec and confirmed earlier.
2. What accuracy and confidence thresholds are acceptable for Gold status? *Partly answered (product owner, 2026-12-23): a song is golden only when every text attribute is settled. Still to confirm: the audit error threshold (P-06) and the confidence bands.*
3. What does "limited availability" mean in practice (limited audience, usage caps, or limited hours or regions), and does "registered user" involve any access control or usage limits beyond login?
