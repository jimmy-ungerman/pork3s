-- Loads export.py's data.sql in one transaction. Any mismatch rolls everything back and
-- keeps memini from starting on a store that is empty or incomplete.
\set ON_ERROR_STOP on
\set QUIET on
\set source `cat /work/source`
BEGIN;
LOCK TABLE meta;
SELECT coalesce((SELECT value FROM meta WHERE key = 'sqlite_import'), '') AS imported,
       (SELECT count(*) FROM memories) + (SELECT count(*) FROM memory_events)
         + (SELECT count(*) FROM api_keys) + (SELECT count(*) FROM pins) AS existing \gset
SELECT :'imported' = :'source' AS done,
       :'imported' <> '' AS stale,
       :existing > 0 AS occupied \gset
\if :done
  \echo load: this SQLite store is already imported, nothing to do
  ROLLBACK;
  \quit
\endif
\if :stale
  DO $$ BEGIN RAISE EXCEPTION 'SQLite changed since the import; empty the Postgres store before importing again'; END $$;
\endif
\if :occupied
  DO $$ BEGIN RAISE EXCEPTION 'Postgres already holds data that did not come from this import'; END $$;
\endif
CREATE FUNCTION pg_temp.expect(what text, got text, want text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF got IS DISTINCT FROM want THEN
    RAISE EXCEPTION 'check failed: %: got %, want %', what, got, want;
  END IF;
END $$;
\o /dev/null
\i /work/data.sql
\o
COMMIT;
ANALYZE memories;
\echo load: imported and verified
