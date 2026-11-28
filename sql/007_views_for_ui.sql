-- 007_views_for_ui.sql — extra columns the reviewer UI needs.
-- CREATE OR REPLACE VIEW may only append columns, so existing columns keep their order.

CREATE OR REPLACE VIEW triage.v_pending_reviews AS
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
       g.created_at                            AS waiting_since,
       -- 007
       w.external_ref,
       p.confidence                            AS priority_confidence,
       rt.confidence                           AS route_confidence,
       coalesce(g.output -> 'reasons', '[]'::jsonb) AS review_reasons,
       p.output ->> 'llm_priority'             AS llm_priority,
       p.output ->> 'sla_floor'                AS sla_floor,
       c.output ->> 'check_category'           AS category_check,
       c.reasoning                             AS category_reason
  FROM triage.work_items w
  JOIN triage.v_latest_runs r            ON r.work_item_id = w.id
  LEFT JOIN triage.v_latest_decisions c  ON c.run_id = r.run_id AND c.node_name = 'classify'
  LEFT JOIN triage.v_latest_decisions p  ON p.run_id = r.run_id AND p.node_name = 'prioritize'
  LEFT JOIN triage.v_latest_decisions rt ON rt.run_id = r.run_id AND rt.node_name = 'route'
  LEFT JOIN triage.v_latest_decisions g  ON g.run_id = r.run_id AND g.node_name = 'confidence_gate'
  LEFT JOIN triage.teams t               ON t.id = (rt.output ->> 'team_id')::integer
 WHERE w.status = 'pending_review';

CREATE OR REPLACE VIEW triage.v_triage_metrics AS
WITH gated AS (
    SELECT r.work_item_id,
           c.output ->> 'category' AS category,
           g.output ->> 'decision' AS gate_decision,
           hr.action               AS review_action,
           r.total_latency_ms,
           r.total_tokens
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
                                                                             AS override_rate,
       -- 007
       round(avg(total_latency_ms))::integer                                 AS avg_latency_ms,
       round(avg(total_tokens))::integer                                     AS avg_tokens
  FROM gated
 GROUP BY coalesce(category, '(unknown)');
