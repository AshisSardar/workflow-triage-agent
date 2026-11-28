-- 004_app_privileges.sql — least-privilege grants for the runtime role.
--
-- Runs as triage_owner. Roles are created once by `python -m triage.db.bootstrap`.
-- triage_app owns nothing, so it cannot ALTER/DROP tables or disable triggers.
--
--   table            triage_app may
--   ---------------  ------------------------------
--   teams            SELECT                (config; owner-managed)
--   sla_rules        SELECT                (config; owner-managed)
--   work_items       SELECT, INSERT, UPDATE
--   agent_runs       SELECT, INSERT, UPDATE
--   agent_decisions  SELECT, INSERT        (append-only: privilege + trigger)
--   human_reviews    SELECT, INSERT        (append-only by privilege)
--   views            SELECT
--   schema_migrations SELECT

REVOKE ALL ON SCHEMA triage FROM PUBLIC;
GRANT USAGE ON SCHEMA triage TO triage_app;

GRANT SELECT ON ALL TABLES IN SCHEMA triage TO triage_app;   -- tables and views
GRANT INSERT, UPDATE ON triage.work_items, triage.agent_runs TO triage_app;
GRANT INSERT ON triage.agent_decisions, triage.human_reviews TO triage_app;

-- Functions are executable by PUBLIC by default; make it explicit instead.
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA triage FROM PUBLIC;
GRANT EXECUTE ON FUNCTION triage.sla_priority(text, text) TO triage_app;

-- Objects created by later migrations: readable by the app; writes stay explicit per migration.
ALTER DEFAULT PRIVILEGES FOR ROLE triage_owner IN SCHEMA triage
    GRANT SELECT ON TABLES TO triage_app;
ALTER DEFAULT PRIVILEGES FOR ROLE triage_owner IN SCHEMA triage
    REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
