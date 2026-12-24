-- Slice 8b: the list-match threshold P-15 (product owner, 2026-12-24). The list rules match
-- list entries at or above it; the exact rule keeps P-05. Parameter sets never change, so
-- this is a new set copied from the newest one.

SET search_path = catalog;

INSERT INTO parameter_set ("values", note)
SELECT "values" || jsonb_build_object('P-15', 0.90),
       'Product owner, 2026-12-24: list-match threshold P-15 = 0.90 for the list rules '
       '(slice 8b); P-05 stays the merge threshold and the exact list rule.'
FROM parameter_set ORDER BY id DESC LIMIT 1;
