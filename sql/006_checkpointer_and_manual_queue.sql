-- 006_checkpointer_and_manual_queue.sql
--
-- 1. Schema for the LangGraph Postgres checkpointer (paused runs survive restarts).
--    Its tables are created by PostgresSaver.setup(), which `triage.db.migrate` runs as
--    triage_owner with search_path=langgraph. triage_app may read/write rows, not DDL.
-- 2. v_manual_queue: items a reviewer rejected, for manual handling.

CREATE SCHEMA IF NOT EXISTS langgraph;
REVOKE ALL ON SCHEMA langgraph FROM PUBLIC;
GRANT USAGE ON SCHEMA langgraph TO triage_app;

ALTER DEFAULT PRIVILEGES FOR ROLE triage_owner IN SCHEMA langgraph
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO triage_app;
ALTER DEFAULT PRIVILEGES FOR ROLE triage_owner IN SCHEMA langgraph
    GRANT USAGE, SELECT ON SEQUENCES TO triage_app;

CREATE VIEW triage.v_manual_queue AS
SELECT w.id            AS work_item_id,
       w.external_ref,
       w.title,
       w.body,
       w.reporter,
       w.source,
       w.created_at,
       hr.reviewer,
       hr.comment,
       hr.created_at   AS rejected_at,
       hr.original     AS agent_proposal,
       hr.run_id
  FROM triage.work_items w
  LEFT JOIN LATERAL (
        SELECT h.reviewer, h.comment, h.created_at, h.original, h.run_id
          FROM triage.human_reviews h
         WHERE h.work_item_id = w.id AND h.action = 'reject'
         ORDER BY h.created_at DESC, h.id DESC
         LIMIT 1) hr ON true
 WHERE w.status = 'rejected';
