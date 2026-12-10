-- Migration 0003: a summary report on each pipeline run (counts, problems found).

SET search_path = catalog;

ALTER TABLE pipeline_run ADD COLUMN report jsonb NOT NULL DEFAULT '{}';
