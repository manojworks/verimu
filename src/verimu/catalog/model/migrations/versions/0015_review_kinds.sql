-- Person check and song review (design §11.1, §11.2, §13; slice 10; product owner,
-- 2027-01-01).
--
-- Two review kinds; no new table, since items, decisions and values already exist.
-- * person_check (band 2): a curator confirms or corrects a credited person's name, once for
--   every song that credits them (slice 10a).
-- * song_review (band 1): a curator settles every open attribute of one focus song on one
--   screen (slice 10b).

SET search_path = catalog;

ALTER TABLE review_item DROP CONSTRAINT review_item_kind_check;
ALTER TABLE review_item ADD CONSTRAINT review_item_kind_check CHECK (kind IN (
    'conflict', 'single_source', 'person_merge', 'record_merge',
    'audio_link', 'lyrics_check', 'baseline', 'audit', 'cohort_recheck',
    'link_external', 'curator_raised', 'view_check', 'name_link',
    'person_check', 'song_review'));
