-- 002_seed_teams.sql — routing targets. Idempotent on team name.

INSERT INTO triage.teams (name, description, keywords) VALUES
    ('Database',
     'PostgreSQL/SQL Server instances, query performance, backups, replication, schema changes.',
     ARRAY['database', 'db', 'sql', 'postgres', 'query', 'deadlock', 'replication', 'backup', 'restore', 'table', 'index']),
    ('Network',
     'Connectivity, DNS, VPN, firewalls, load balancers, latency and packet loss.',
     ARRAY['network', 'dns', 'vpn', 'firewall', 'latency', 'timeout', 'load balancer', 'proxy', 'ssl', 'certificate']),
    ('Application Support',
     'Bugs, errors and behaviour issues in business applications and internal tools.',
     ARRAY['bug', 'error', 'exception', 'crash', 'page', 'button', 'feature', 'app', 'ui', '500']),
    ('Access/IAM',
     'Accounts, logins, passwords, MFA, SSO, roles and permission requests.',
     ARRAY['access', 'login', 'password', 'mfa', 'sso', 'permission', 'role', 'account', 'locked', 'onboarding']),
    ('Billing',
     'Invoices, payments, refunds, subscriptions and pricing questions.',
     ARRAY['invoice', 'billing', 'payment', 'refund', 'charge', 'subscription', 'credit card', 'pricing']),
    ('Infra',
     'Servers, VMs, Kubernetes, storage, cloud resources, CI/CD and capacity.',
     ARRAY['server', 'vm', 'kubernetes', 'k8s', 'disk', 'cpu', 'memory', 'deploy', 'pipeline', 'cloud', 'storage'])
ON CONFLICT (name) DO UPDATE
    SET description = EXCLUDED.description,
        keywords    = EXCLUDED.keywords;
