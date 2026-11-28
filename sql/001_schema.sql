-- 001_schema.sql — core schema for the Workflow Triage Agent.
--
-- JSON contract for triage.agent_decisions.output (the views below depend on it):
--   classify        {"category": text, "confidence": 0..1}
--   prioritize      {"priority": "P1".."P4", "llm_priority": ..., "sla_floor": ...}
--   route           {"team_id": int, "team": text}
--   confidence_gate {"decision": "auto_approve" | "human_review", "reason": text}
--   human_review    {"action": "approve" | "edit" | "reject", ...}
--   finalize        {"status": "assigned" | "rejected", ...}

CREATE SCHEMA IF NOT EXISTS triage;

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------

CREATE TABLE triage.teams (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text    NOT NULL UNIQUE,
    description text    NOT NULL DEFAULT '',
    keywords    text[]  NOT NULL DEFAULT '{}'
);

CREATE TABLE triage.work_items (
    id             bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source         text        NOT NULL,
    title          text        NOT NULL,
    body           text        NOT NULL,
    reporter       text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    status         text        NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'triaging', 'pending_review', 'assigned', 'rejected')),
    final_category text,
    final_priority text        CHECK (final_priority IN ('P1', 'P2', 'P3', 'P4')),
    final_team_id  integer     REFERENCES triage.teams (id),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT work_items_assigned_complete CHECK (
        status <> 'assigned'
        OR (final_category IS NOT NULL AND final_priority IS NOT NULL AND final_team_id IS NOT NULL)
    )
);
CREATE INDEX work_items_status_idx ON triage.work_items (status);

CREATE TABLE triage.agent_runs (
    run_id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    work_item_id     bigint      NOT NULL REFERENCES triage.work_items (id),
    thread_id        text        NOT NULL,
    started_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz,
    status           text        NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'awaiting_review', 'completed', 'failed')),
    model            text,
    prompt_version   text,
    total_tokens     integer     CHECK (total_tokens >= 0),
    total_latency_ms integer     CHECK (total_latency_ms >= 0),
    CONSTRAINT agent_runs_finished_after_start CHECK (finished_at IS NULL OR finished_at >= started_at)
);
CREATE INDEX agent_runs_work_item_idx ON triage.agent_runs (work_item_id, started_at DESC);
CREATE INDEX agent_runs_thread_idx ON triage.agent_runs (thread_id);

-- Append-only audit log: every node writes one row per execution.
CREATE TABLE triage.agent_decisions (
    id             bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id         uuid         NOT NULL REFERENCES triage.agent_runs (run_id),
    work_item_id   bigint       NOT NULL REFERENCES triage.work_items (id),
    node_name      text         NOT NULL CHECK (node_name IN (
        'ingest', 'classify', 'prioritize', 'route', 'confidence_gate', 'human_review', 'finalize'
    )),
    input          jsonb        NOT NULL DEFAULT '{}',
    output         jsonb        NOT NULL DEFAULT '{}',
    confidence     numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
    reasoning      text,
    model          text,
    prompt_version text,
    latency_ms     integer      CHECK (latency_ms >= 0),
    tokens         integer      CHECK (tokens >= 0),
    created_at     timestamptz  NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX agent_decisions_run_idx ON triage.agent_decisions (run_id, node_name, created_at DESC);
CREATE INDEX agent_decisions_item_idx ON triage.agent_decisions (work_item_id, created_at);

CREATE TABLE triage.human_reviews (
    id           bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id       uuid        NOT NULL REFERENCES triage.agent_runs (run_id),
    work_item_id bigint      NOT NULL REFERENCES triage.work_items (id),
    reviewer     text        NOT NULL,
    action       text        NOT NULL CHECK (action IN ('approve', 'edit', 'reject')),
    original     jsonb       NOT NULL,
    corrected    jsonb,
    comment      text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT human_reviews_edit_has_correction CHECK (action <> 'edit' OR corrected IS NOT NULL)
);
CREATE INDEX human_reviews_item_idx ON triage.human_reviews (work_item_id, created_at DESC);
CREATE INDEX human_reviews_run_idx ON triage.human_reviews (run_id);

-- Keyword/SLA rules that set a priority floor. Data-driven so rules change without code.
CREATE TABLE triage.sla_rules (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pattern      text    NOT NULL,           -- case-insensitive POSIX regex matched against body
    min_priority text    NOT NULL CHECK (min_priority IN ('P1', 'P2', 'P3', 'P4')),
    category     text,                       -- NULL = applies to every category
    description  text    NOT NULL DEFAULT '',
    active       boolean NOT NULL DEFAULT true
);

-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------

CREATE FUNCTION triage.set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER work_items_set_updated_at
    BEFORE UPDATE ON triage.work_items
    FOR EACH ROW EXECUTE FUNCTION triage.set_updated_at();

CREATE FUNCTION triage.reject_audit_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'triage.agent_decisions is append-only: % is not allowed', TG_OP
        USING HINT = 'Insert a new decision row instead of changing an existing one.';
END;
$$;

CREATE TRIGGER agent_decisions_append_only
    BEFORE UPDATE OR DELETE ON triage.agent_decisions
    FOR EACH ROW EXECUTE FUNCTION triage.reject_audit_change();

CREATE TRIGGER agent_decisions_no_truncate
    BEFORE TRUNCATE ON triage.agent_decisions
    FOR EACH STATEMENT EXECUTE FUNCTION triage.reject_audit_change();

-- ---------------------------------------------------------------------------
-- Functions
-- ---------------------------------------------------------------------------

-- Lowest-numbered (most urgent) priority required by any matching active rule; 'P4' if none.
-- The agent's final priority is the more urgent of its own choice and this floor.
CREATE FUNCTION triage.sla_priority(p_category text, p_body text) RETURNS text
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_floor text;
BEGIN
    SELECT min(r.min_priority)          -- 'P1' < 'P2' < 'P3' < 'P4'
      INTO v_floor
      FROM triage.sla_rules r
     WHERE r.active
       AND (r.category IS NULL OR r.category = p_category)
       AND coalesce(p_body, '') ~* r.pattern;

    RETURN coalesce(v_floor, 'P4');
END;
$$;

-- ---------------------------------------------------------------------------
-- Views
-- ---------------------------------------------------------------------------

-- Latest decision per (run, node).
CREATE VIEW triage.v_latest_decisions AS
SELECT DISTINCT ON (d.run_id, d.node_name) d.*
  FROM triage.agent_decisions d
 ORDER BY d.run_id, d.node_name, d.created_at DESC, d.id DESC;

-- Latest run per work item.
CREATE VIEW triage.v_latest_runs AS
SELECT DISTINCT ON (r.work_item_id) r.*
  FROM triage.agent_runs r
 ORDER BY r.work_item_id, r.started_at DESC;

CREATE VIEW triage.v_pending_reviews AS
SELECT w.id                                    AS work_item_id,
       w.title,
       w.body,
       w.reporter,
       w.source,
       w.created_at,
       r.run_id,
       r.thread_id,
       c.output ->> 'category'                 AS proposed_category,
       c.confidence                            AS category_confidence,
       p.output ->> 'priority'                 AS proposed_priority,
       p.reasoning                             AS priority_reason,
       (rt.output ->> 'team_id')::integer      AS proposed_team_id,
       t.name                                  AS proposed_team,
       rt.reasoning                            AS route_reason,
       g.output ->> 'reason'                   AS review_reason,
       g.created_at                            AS waiting_since
  FROM triage.work_items w
  JOIN triage.v_latest_runs r            ON r.work_item_id = w.id
  LEFT JOIN triage.v_latest_decisions c  ON c.run_id = r.run_id AND c.node_name = 'classify'
  LEFT JOIN triage.v_latest_decisions p  ON p.run_id = r.run_id AND p.node_name = 'prioritize'
  LEFT JOIN triage.v_latest_decisions rt ON rt.run_id = r.run_id AND rt.node_name = 'route'
  LEFT JOIN triage.v_latest_decisions g  ON g.run_id = r.run_id AND g.node_name = 'confidence_gate'
  LEFT JOIN triage.teams t               ON t.id = (rt.output ->> 'team_id')::integer
 WHERE w.status = 'pending_review';

-- One row per work item (latest run) with every node's latest decision.
CREATE VIEW triage.v_decision_audit AS
SELECT w.id                         AS work_item_id,
       w.title,
       w.status,
       w.final_category,
       w.final_priority,
       ft.name                      AS final_team,
       r.run_id,
       r.thread_id,
       r.status                     AS run_status,
       r.model,
       r.prompt_version,
       r.total_tokens,
       r.total_latency_ms,
       (SELECT jsonb_object_agg(
                   d.node_name,
                   jsonb_build_object(
                       'output',     d.output,
                       'confidence', d.confidence,
                       'reasoning',  d.reasoning,
                       'latency_ms', d.latency_ms,
                       'tokens',     d.tokens,
                       'at',         d.created_at))
          FROM triage.v_latest_decisions d
         WHERE d.run_id = r.run_id) AS decisions,
       hr.action                    AS review_action,
       hr.reviewer,
       hr.comment                   AS review_comment
  FROM triage.work_items w
  LEFT JOIN triage.v_latest_runs r ON r.work_item_id = w.id
  LEFT JOIN triage.teams ft        ON ft.id = w.final_team_id
  LEFT JOIN LATERAL (
        SELECT h.action, h.reviewer, h.comment
          FROM triage.human_reviews h
         WHERE h.run_id = r.run_id
         ORDER BY h.created_at DESC, h.id DESC
         LIMIT 1) hr ON true;

-- Per agent-proposed category, over items whose latest run passed the confidence gate.
CREATE VIEW triage.v_triage_metrics AS
WITH gated AS (
    SELECT r.work_item_id,
           c.output ->> 'category' AS category,
           g.output ->> 'decision' AS gate_decision,
           hr.action               AS review_action
      FROM triage.v_latest_runs r
      JOIN triage.v_latest_decisions g
        ON g.run_id = r.run_id AND g.node_name = 'confidence_gate'
      LEFT JOIN triage.v_latest_decisions c
        ON c.run_id = r.run_id AND c.node_name = 'classify'
      LEFT JOIN LATERAL (
            SELECT h.action
              FROM triage.human_reviews h
             WHERE h.run_id = r.run_id
             ORDER BY h.created_at DESC, h.id DESC
             LIMIT 1) hr ON true
)
SELECT coalesce(category, '(unknown)')                                       AS category,
       count(*)                                                              AS items,
       count(*) FILTER (WHERE gate_decision = 'auto_approve')                AS auto_approved,
       count(*) FILTER (WHERE gate_decision = 'human_review')                AS sent_to_review,
       count(*) FILTER (WHERE review_action IS NOT NULL)                     AS reviewed,
       count(*) FILTER (WHERE review_action = 'approve')                     AS review_approved,
       count(*) FILTER (WHERE review_action = 'edit')                        AS review_edited,
       count(*) FILTER (WHERE review_action = 'reject')                      AS review_rejected,
       round(count(*) FILTER (WHERE gate_decision = 'auto_approve')::numeric
             / count(*), 3)                                                  AS auto_approval_rate,
       round(count(*) FILTER (WHERE review_action IN ('edit', 'reject'))::numeric
             / nullif(count(*) FILTER (WHERE review_action IS NOT NULL), 0), 3)
                                                                             AS override_rate
  FROM gated
 GROUP BY coalesce(category, '(unknown)');
