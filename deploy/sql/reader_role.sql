-- The music player's role (intent/music-player/plan.md §3, §6; slice P2). Run once per
-- PostgreSQL cluster, as a superuser, before migration 0012:
--   psql -v reader_password=... -f deploy/sql/reader_role.sql
-- Migration 0012 grants it SELECT on the published schema only: it cannot read or change
-- the catalog schema.
CREATE ROLE verimu_reader LOGIN PASSWORD :'reader_password';
