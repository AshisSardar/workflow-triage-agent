-- 003_seed_sla_rules.sql — default priority floors used by triage.sla_priority().
-- Patterns are case-insensitive POSIX regexes; \m and \M are word boundaries.

INSERT INTO triage.sla_rules (pattern, min_priority, category, description) VALUES
    ('\moutages?\M',                           'P1', NULL, 'Outage reported'),
    ('\m(production|prod)\s+(is\s+)?down\M',   'P1', NULL, 'Production down'),
    ('\m(site|service|system)\s+(is\s+)?down\M','P1', NULL, 'Service down'),
    ('\mdata\s+loss\M',                        'P1', NULL, 'Data loss'),
    ('\m(security\s+)?breach\M',               'P1', NULL, 'Security breach'),
    ('\mall\s+users\M',                        'P2', NULL, 'Wide user impact'),
    ('\mdegraded\M',                           'P2', NULL, 'Degraded service'),
    ('\m(cannot|can''t|unable\s+to)\s+log\s*in\M', 'P2', NULL, 'Login blocked'),
    ('\mpayments?\s+(failed|failing|declined)\M',  'P2', NULL, 'Payments failing'),
    ('\murgent\M',                             'P3', NULL, 'Marked urgent by reporter');
