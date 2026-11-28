"""Build data/work_items.jsonl (160) and data/eval_set.jsonl (40 held out) from the tickets below.

Deterministic (seeded): re-running produces identical files. Edit tickets here, not in the JSONL.

    python -m uv run python scripts/build_dataset.py
"""

import json
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from triage.models.dataset import DatasetItem

ROOT = Path(__file__).resolve().parents[1]
MAIN_FILE = ROOT / "data" / "work_items.jsonl"
EVAL_FILE = ROOT / "data" / "eval_set.jsonl"
SEED = 20261128
EVAL_HARD, EVAL_NORMAL = 14, 26
IST = timezone(timedelta(hours=5, minutes=30))

DB, NET, IAM, APP, BILL, INFRA = (
    "Database", "Network", "Access/IAM", "Application Support", "Billing", "Infra",
)  # fmt: skip


@dataclass(frozen=True)
class Ticket:
    team: str
    category: str
    priority: str
    source: str
    title: str
    body: str
    hard: str | None = None
    review: bool = False
    secondary: tuple[str, str, str] | None = None  # (category, priority, team)
    note: str | None = None
    lang: str = "en"


T = Ticket

TICKETS: list[Ticket] = [
    # ------------------------------------------------------------------ Database
    T(
        DB,
        "incident",
        "P2",
        "email",
        "Deadlock errors in payments batch",
        "Since 01:30 the PAYOUT_SETTLE job fails intermittently with 'ERROR: deadlock detected' "
        "on ledger_entries. 3 of 12 runs failed, retries succeed. Need RCA before the next cycle "
        "at 18:00.",
    ),
    T(
        DB,
        "performance",
        "P2",
        "monitoring",
        "Replication lag on pg-prod-02 above 15 min",
        "ALERT: streaming replica pg-prod-02 is 17 minutes behind primary. Read-only reporting "
        "queries are returning stale data.",
    ),
    T(
        DB,
        "service_request",
        "P4",
        "portal",
        "New read-only DB user for BI team",
        "Please create a read-only login on the warehouse (dw-prod) for the Tableau service "
        "account. Schemas needed: sales, finance.",
    ),
    T(
        DB,
        "performance",
        "P3",
        "email",
        "Monthly sales report query takes 40 min",
        "The month-end sales report used to finish in 5 minutes; since last week it takes 40. "
        "Query plan attached - looks like it stopped using idx_orders_created.",
    ),
    T(
        DB,
        "incident",
        "P1",
        "monitoring",
        "Primary database not accepting connections - orders",
        "CRITICAL: pg-orders-primary refusing connections (FATAL: remaining connection slots are "
        "reserved for superuser). Order placement is failing for every customer.",
    ),
    T(
        DB,
        "service_request",
        "P3",
        "portal",
        "Restore table from last night's backup (UAT)",
        "I accidentally deleted about 300 rows from crm.contacts in UAT around 11:20. Can you "
        "restore the table from last night's backup? UAT only, not prod.",
    ),
    T(
        DB,
        "change_request",
        "P3",
        "portal",
        "Add column to billing.invoices in prod",
        "CR-4471: add nullable column gst_reference varchar(30) to billing.invoices in prod. "
        "Approved by CAB, window Thursday 22:00.",
    ),
    T(
        DB,
        "question",
        "P4",
        "chat",
        "Which DB holds customer address history?",
        "Hi, which database/schema has the history of customer address changes? I need it for an "
        "audit query.",
    ),
    T(
        DB,
        "incident",
        "P2",
        "email",
        "Finance DB backups failing for 3 nights",
        "The nightly pg_basebackup for finance-db has failed three nights in a row with 'could not "
        "write to file: No space left on device'. We currently have no recent backup.",
    ),
    T(
        DB,
        "performance",
        "P3",
        "chat",
        "DB CPU at 95% every day at 14:00",
        "Every day around 14:00 the CPU on sqlsrv-hr-01 hits 95% for ~20 minutes and the HR app "
        "gets sluggish. Looks like some scheduled job.",
    ),
    T(
        DB,
        "service_request",
        "P4",
        "email",
        "Refresh claims UAT database from prod",
        "Please refresh the claims UAT database from Sunday's prod snapshot, with PII masked, "
        "before the 12 Dec test cycle.",
    ),
    T(
        DB,
        "incident",
        "P3",
        "portal",
        "Stored procedure error after release",
        "After yesterday's release usp_calc_commission throws 'division by zero' for agents with "
        "no sales. Only the commission preview screen is affected.",
    ),
    T(
        DB,
        "change_request",
        "P3",
        "email",
        "Increase max_connections on reporting DB",
        "Request to raise max_connections on pg-reporting from 200 to 400 ahead of the Q4 "
        "dashboard rollout. Please advise on memory impact and schedule.",
    ),
    T(
        DB,
        "incident",
        "P2",
        "monitoring",
        "WAL accumulating on pg-analytics - volume 92%",
        "WAL files piling up on pg-analytics, data volume at 92%. Replication slot 'debezium' has "
        "been inactive since Friday.",
    ),
    T(
        DB,
        "question",
        "P4",
        "portal",
        "Best practice for archiving old audit rows",
        "Our audit_events table is 900 GB. What's the recommended way to archive rows older than "
        "2 years - partitioning, or moving them to cold storage?",
    ),
    T(
        DB,
        "incident",
        "P2",
        "email",
        "Mismatch between ledger and GL extract",
        "Totals in today's GL extract don't match ledger_entries by Rs 3.2 lakh for 25 Nov. "
        "Finance close depends on this.",
    ),
    T(
        DB,
        "service_request",
        "P4",
        "portal",
        "Create schema for churn model project",
        "Please create schema 'churn_model' on dw-dev, owned by role churn_dev, for the data "
        "science team.",
    ),
    T(
        DB,
        "incident",
        "P3",
        "email",
        "Duplicate key errors on leads insert",
        "Inserts into crm.leads fail with 'duplicate key value violates unique constraint "
        "leads_pkey' since yesterday's data import. Sales is entering leads manually for now.",
    ),
    T(
        DB,
        "performance",
        "P3",
        "portal",
        "Autovacuum not finishing on events table",
        "Autovacuum on events (1.8B rows) hasn't completed in 4 days. Bloat is about 40% and "
        "queries are getting gradually slower.",
    ),
    T(
        DB,
        "change_request",
        "P4",
        "email",
        "Upgrade dev Postgres 15 to 17",
        "Please plan the upgrade of the dev cluster from PostgreSQL 15 to 17 so we can test before "
        "the prod upgrade next quarter.",
    ),
    T(
        DB,
        "question",
        "P4",
        "chat",
        "How do I get an execution plan in SQL Server?",
        "How do I get the actual execution plan for a query in SSMS? Want to check why my report "
        "is slow.",
    ),
    T(
        DB,
        "incident",
        "P2",
        "phone",
        "Payroll calculation job stuck - run due today",
        "Phoned in by HR ops: the payroll calculation job on sqlsrv-hr-01 has been 'running' for "
        "6 hours (normally 40 min). The payroll run is due at 17:00 today.",
    ),
    T(
        DB,
        "service_request",
        "P3",
        "email",
        "Grant EXECUTE on new procedures to claims_app",
        "Release 4.8 adds procedures usp_get_claim_*. Please grant EXECUTE to claims_app in prod "
        "before go-live on Friday.",
    ),
    T(
        DB,
        "incident",
        "P2",
        "chat",
        "Ad-hoc query holding lock on fact_sales",
        "Someone's ad-hoc query on dw-prod has held a lock on fact_sales for 2 hours; the 11:00 "
        "load is blocked behind it. PID 48213.",
    ),
    T(
        DB,
        "change_request",
        "P4",
        "portal",
        "Index on orders(customer_id, created_at)",
        "Please add an index on orders(customer_id, created_at) in prod. In dev it takes the "
        "customer history page from 3 s to 200 ms.",
    ),
    T(
        DB,
        "incident",
        "P3",
        "email",
        "SQL Agent failure emails not arriving",
        "SQL Server Agent job failure notifications stopped arriving after the Database Mail "
        "profile change last week.",
    ),
    # Database - hard
    T(
        DB,
        "question",
        "P4",
        "chat",
        "Can't log in to pgAdmin - just need new hostname",
        "I can't log in to pgAdmin since the migration - I think I just have the old hostname "
        "saved. What's the new hostname for the reporting server?",
        hard="misleading_keywords",
        note="Contains 'can't log in' (SLA floor P2) but it's a how-to question about a hostname.",
    ),
    T(
        DB,
        "incident",
        "P3",
        "email",
        "database issue",
        "the database is giving problems again since morning, please check asap",
        hard="vague",
        review=True,
        note="No system, symptom or impact given. Best guess; should go to a human.",
    ),
    T(
        DB,
        "incident",
        "P3",
        "chat",
        "ORA-01555",
        "ORA-01555 again on the nightly job",
        hard="very_short",
        note="Snapshot-too-old error on a batch job: clearly Database, single job, no deadline.",
    ),
    T(
        DB,
        "performance",
        "P2",
        "email",
        "Report DB bahut slow hai",
        "Sir, reporting database kal se bahut slow chal raha hai, har query 2-3 minute le rahi "
        "hai. Month end report kal submit karni hai.",
        hard="non_english",
        lang="hi-Latn",
        note="Hinglish: reporting DB very slow since yesterday, month-end report due -> P2.",
    ),
    T(
        DB,
        "incident",
        "P1",
        "email",
        "Restore needed + search a bit slow",
        "Two things: (1) please restore the pricing_rules table in PROD from the 06:00 backup - a "
        "bad script overwrote every row and quotes are being calculated with wrong prices right "
        "now; (2) unrelated, the search page has been a bit slow this week.",
        hard="multi_issue",
        secondary=("performance", "P4", APP),
        note="Primary: prod pricing data corrupted and in use (P1). Secondary: minor slowness.",
    ),
    T(
        DB,
        "question",
        "P4",
        "email",
        "Data loss policy question for ISO audit",
        "Not reporting an incident - for our ISO audit I need to know how much data loss (RPO) we "
        "would have if the finance DB failed. Not urgent.",
        hard="misleading_keywords",
        note="'data loss' (floor P1) and 'urgent' (floor P3) appear, but it's an audit question.",
    ),
    T(
        DB,
        "incident",
        "P2",
        "chat",
        "db down?",
        "db down?",
        hard="very_short",
        review=True,
        note="Possible outage but no system or scope named; P2 until a human confirms.",
    ),
    # ------------------------------------------------------------------ Network
    T(
        NET,
        "incident",
        "P2",
        "email",
        "VPN keeps dropping - Pune office",
        "About 25 people in the Pune office get disconnected from GlobalProtect every 10-15 "
        "minutes since this morning. Home users are fine.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "chat",
        "Internal DNS not resolving - Bengaluru 3rd floor",
        "nslookup for *.corp.internal times out from the Bengaluru 3rd floor since 10:15; external "
        "sites work. Around 60 users affected.",
    ),
    T(
        NET,
        "change_request",
        "P3",
        "portal",
        "Firewall rule: app subnet to DB subnet 5432",
        "Open TCP 5432 from app-subnet 10.20.4.0/24 to db-subnet 10.20.8.0/24 for the new claims "
        "service. CR-4502 approved.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "portal",
        "Wi-Fi drops in conference room Everest",
        "Wi-Fi keeps dropping in conference room Everest (4th floor) during video calls. Other "
        "rooms are fine.",
    ),
    T(
        NET,
        "change_request",
        "P2",
        "monitoring",
        "SSL certificate expires in 5 days",
        "WARNING: TLS certificate for payments.corp.example expires in 5 days (CN=payments.corp."
        "example, issuer DigiCert). Renewal and load balancer update needed.",
    ),
    T(
        NET,
        "performance",
        "P3",
        "monitoring",
        "Latency Mumbai to Frankfurt DC tripled",
        "RTT from Mumbai to the Frankfurt DC rose from 120 ms to 310 ms since 06:00. File "
        "transfers are slow; apps still usable.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "monitoring",
        "F5 pool web-claims members flapping",
        "F5 pool web-claims: members flapping between up and down every few minutes. Users see "
        "intermittent errors on the claims portal.",
    ),
    T(
        NET,
        "service_request",
        "P4",
        "email",
        "Network setup for new Kochi office",
        "We're opening a 20-seat office in Kochi in February. Please plan LAN, Wi-Fi and a "
        "site-to-site VPN.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "chat",
        "Proxy blocking vendor licensing site",
        "The proxy blocks portal.vendorsoft.com (category 'uncategorized'). I need it for the "
        "licence renewal this week.",
    ),
    T(
        NET,
        "question",
        "P4",
        "portal",
        "Does our VPN use split tunnelling?",
        "Does our VPN use split tunnelling? Teams calls seem to go through the VPN and sound "
        "worse.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "monitoring",
        "Packet loss on MPLS link CHN-01",
        "MPLS link CHN-01 showing 8-12% packet loss since 09:40. Chennai branch apps very slow and "
        "VoIP calls unusable.",
    ),
    T(
        NET,
        "service_request",
        "P4",
        "portal",
        "Static IP for new label printer",
        "Please reserve a static IP for the new Zebra label printer in the Bhiwandi warehouse, "
        "MAC 00:07:4D:3A:91:2C.",
    ),
    T(
        NET,
        "service_request",
        "P4",
        "email",
        "CNAME for reports.corp.example",
        "Please create CNAME reports.corp.example pointing to reports-lb-02.corp.internal.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "phone",
        "SFTP to bank timing out after firewall change",
        "After last night's firewall change FW-CR-311 the SFTP transfer to the bank "
        "(203.0.113.10:22) times out. Today's salary file must go by 15:00.",
    ),
    T(
        NET,
        "change_request",
        "P3",
        "email",
        "Access switch replacement SW-PUN-3F-02",
        "Planned replacement of access switch SW-PUN-3F-02 on Saturday 06:00-07:00. Please "
        "approve and notify the floor.",
    ),
    T(
        NET,
        "performance",
        "P2",
        "chat",
        "Internet very slow on Hyderabad 2nd floor",
        "Since lunch the internet is extremely slow for the whole 2nd floor in Hyderabad - "
        "speedtest shows 2 Mbps instead of the usual 200.",
    ),
    T(
        NET,
        "question",
        "P4",
        "chat",
        "Guest Wi-Fi password for visitors",
        "What's the guest Wi-Fi password this week? I have visitors from a client at 2pm.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "email",
        "GlobalProtect certificate error on my laptop",
        "GlobalProtect says 'certificate is not valid' since this morning, only on my laptop. "
        "Colleagues can connect.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "portal",
        "Network port at desk B-214 not working",
        "The network port at desk B-214 stopped working after I plugged in a small switch; the "
        "light is orange.",
    ),
    T(
        NET,
        "incident",
        "P1",
        "monitoring",
        "BGP session to ISP-1 lost, failover failed",
        "CRITICAL: BGP session to ISP-1 lost at DC-Mumbai and failover to ISP-2 did not happen. "
        "Public website and customer APIs unreachable from the internet.",
    ),
    T(
        NET,
        "change_request",
        "P4",
        "email",
        "Bandwidth upgrade for Ahmedabad branch",
        "Ahmedabad branch link is 50 Mbps and regularly saturated in the afternoon. Requesting an "
        "upgrade to 200 Mbps next quarter.",
    ),
    T(
        NET,
        "performance",
        "P3",
        "chat",
        "Video calls choppy from home",
        "My Teams video calls are choppy only when I'm on VPN from home; off VPN they're fine.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "email",
        "WAF blocking policy renewals (rule 942100)",
        "Since this morning's WAF rule update, about 15% of policy renewal submissions are blocked "
        "with 403 (rule 942100 SQLi false positive). Customers are calling.",
    ),
    T(
        NET,
        "question",
        "P4",
        "email",
        "Network diagram for audit",
        "Could you share the current network diagram for the Mumbai DC? The auditors asked for it "
        "by next Friday.",
    ),
    T(
        NET,
        "change_request",
        "P3",
        "monitoring",
        "VPN sessions near licence limit",
        "GlobalProtect concurrent sessions peaked at 1,850 of 2,000 licensed today. Please raise "
        "the licence count before the year-end work-from-home period.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "portal",
        "Printer subnet unreachable from VDI",
        "From VDI desktops we can't reach the printer subnet 10.30.12.0/24 any more; from "
        "physical laptops it works.",
    ),
    # Network - hard
    T(
        NET,
        "incident",
        "P3",
        "email",
        "VPN not connecting + finance share access",
        "My VPN has failed with 'gateway unreachable' since yesterday so I can't work from home "
        "at all. Also, while you're at it, I need write access to \\\\fin-fs01\\close-2026.",
        hard="multi_issue",
        secondary=("access_request", "P4", IAM),
        note="Primary: one user fully blocked by VPN (P3). Secondary: an access request.",
    ),
    T(
        NET,
        "question",
        "P4",
        "email",
        "Outage numbers for Q3 ops review",
        "Can you send the number of network outages and total downtime for Q3? It's for the "
        "quarterly ops review.",
        hard="misleading_keywords",
        note="'outages' (SLA floor P1) but it's a reporting question.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "phone",
        "No hay conexión en la oficina de Madrid",
        "Desde esta mañana nadie en la oficina de Madrid tiene acceso a internet ni a la VPN. "
        "Somos 30 personas sin poder trabajar.",
        hard="non_english",
        lang="es",
        note="Spanish: whole Madrid office (30 people) has no internet or VPN -> P2.",
    ),
    T(
        NET,
        "performance",
        "P3",
        "chat",
        "network slow",
        "network is slow pls check",
        hard="vague",
        review=True,
        note="No location, scope or system. Best guess Network/P3; needs a human.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "chat",
        "VPN",
        "vpn not working",
        hard="very_short",
        note="Two words, but the team and category are clear; single user.",
    ),
    T(
        NET,
        "incident",
        "P3",
        "email",
        "Imprimante réseau inaccessible",
        "L'imprimante du 2e étage (PRN-PAR-2F) n'est plus joignable sur le réseau depuis le "
        "changement de switch ce matin.",
        hard="non_english",
        lang="fr",
        note="French: network printer unreachable since this morning's switch change.",
    ),
    T(
        NET,
        "incident",
        "P2",
        "chat",
        "3rd floor pe WiFi nahi chal raha",
        "Teesri manzil pe WiFi bilkul nahi chal raha, poori team affected hai, client demo 2 baje "
        "hai.",
        hard="non_english",
        lang="hi-Latn",
        note="Hinglish: Wi-Fi down for the whole 3rd-floor team, client demo at 2pm -> P2.",
    ),
    # ------------------------------------------------------------------ Access/IAM
    T(
        IAM,
        "access_request",
        "P4",
        "portal",
        "Access to Sales SharePoint for new joiner",
        "Priya Nair joins Inside Sales on 1 Dec. Please give her read access to the Sales-APAC "
        "SharePoint site. Manager approval attached.",
    ),
    T(
        IAM,
        "account_issue",
        "P3",
        "phone",
        "Locked out after password change",
        "I'm locked out of my Windows account after changing my password; I think my phone still "
        "has the old one. I'm on a client call at 3.",
    ),
    T(
        IAM,
        "account_issue",
        "P3",
        "chat",
        "MFA reset - new phone",
        "Got a new phone and the Authenticator app doesn't have my work account any more. Need an "
        "MFA reset.",
    ),
    T(
        IAM,
        "access_request",
        "P3",
        "portal",
        "Offboarding - revoke access for EMP 10233",
        "Rahul Verma (EMP 10233) leaves on 30 Nov. Please disable AD, email, VPN and SaaS access "
        "at 18:00 that day.",
    ),
    T(
        IAM,
        "security",
        "P1",
        "email",
        "I entered my password on a fake IT page",
        "I clicked a link in an email pretending to be from IT asking me to 'revalidate' my "
        "password and I typed in my credentials. Sorry! It was about 10 minutes ago.",
    ),
    T(
        IAM,
        "access_request",
        "P4",
        "portal",
        "Change SAP role AP to AR",
        "I moved from the AP to the AR team; please replace my SAP role FI_AP_CLERK with "
        "FI_AR_CLERK.",
    ),
    T(
        IAM,
        "incident",
        "P2",
        "email",
        "Salesforce SSO failing for sales team",
        "Since 09:00 SSO into Salesforce fails with 'SAML assertion expired' for the whole sales "
        "team (about 80 people).",
    ),
    T(
        IAM,
        "change_request",
        "P3",
        "monitoring",
        "Service account password expires in 2 days",
        "svc_batch_etl password expires in 2 days. 14 scheduled jobs authenticate with it; "
        "rotation and job updates need to be planned.",
    ),
    T(
        IAM,
        "access_request",
        "P4",
        "portal",
        "Shared mailbox access - procurement@",
        "Please give me send-as access to the procurement@ shared mailbox; I'm covering for Meena "
        "during her leave.",
    ),
    T(
        IAM,
        "access_request",
        "P4",
        "portal",
        "Local admin rights for Python course",
        "Need local admin on my laptop to install Python packages for the analytics course.",
    ),
    T(
        IAM,
        "security",
        "P1",
        "email",
        "Prod DB credentials found in public GitHub repo",
        "Found the prod credentials for orders-db in a public GitHub repo (commit from 3 days "
        "ago). The repo is private now, but they were public.",
    ),
    T(
        IAM,
        "question",
        "P4",
        "email",
        "Who has FIN_ADMIN role? (access review)",
        "For the Q4 access review, where can I get the list of users with the FIN_ADMIN role?",
    ),
    T(
        IAM,
        "access_request",
        "P3",
        "email",
        "Extend contractor account c.dsouza",
        "Contractor account c.dsouza expires on 1 Dec but the contract is extended to 31 Mar. "
        "Please extend; approval attached.",
    ),
    T(
        IAM,
        "incident",
        "P2",
        "chat",
        "Self-service password reset not sending OTP",
        "Self-service password reset isn't sending the SMS OTP. We've had 12 calls this morning "
        "from people who are stuck.",
    ),
    T(
        IAM,
        "access_request",
        "P4",
        "portal",
        "Add me to AD group GRP-Tableau-Creators",
        "Please add me to the AD group GRP-Tableau-Creators so I can publish dashboards.",
    ),
    T(
        IAM,
        "security",
        "P1",
        "phone",
        "Dozens of MFA prompts I didn't trigger",
        "I'm getting dozens of MFA push requests that I didn't initiate, started 15 minutes ago. "
        "I've denied all of them.",
    ),
    T(
        IAM,
        "access_request",
        "P4",
        "portal",
        "VPN group for new hire",
        "New hire Arjun Menon (starts Monday) needs to be in the VPN-Remote-Staff group.",
    ),
    T(
        IAM,
        "service_request",
        "P3",
        "email",
        "Accounts for 12 graduates joining 2 Dec",
        "12 graduates join on 2 Dec; list attached. We need AD, email and standard groups ready by "
        "1 Dec end of day.",
    ),
    T(
        IAM,
        "account_issue",
        "P2",
        "phone",
        "Account disabled by mistake - on-call today",
        "My account was disabled this morning - looks like I was on the leavers list by mistake. "
        "I'm the on-call release manager today.",
    ),
    T(
        IAM,
        "incident",
        "P4",
        "chat",
        "Workday tile missing from Okta dashboard",
        "The Workday tile disappeared from my Okta dashboard. I can still get in via the direct "
        "link.",
    ),
    T(
        IAM,
        "access_request",
        "P3",
        "portal",
        "Temporary sudo on app-prod-07 for patching",
        "Need temporary (48h) sudo on app-prod-07 for the patch window, CR-4519.",
    ),
    T(
        IAM,
        "security",
        "P2",
        "monitoring",
        "Impossible-travel sign-in for a.khan",
        "Impossible-travel alert: user a.khan signed in from Mumbai at 09:02 and from Lagos at "
        "09:20. Account is still active.",
    ),
    T(
        IAM,
        "service_request",
        "P4",
        "portal",
        "New distribution list for Project Falcon",
        "Please create a distribution list dl-project-falcon with the 9 members listed below.",
    ),
    T(
        IAM,
        "access_request",
        "P3",
        "email",
        "HR portal permission error after promotion",
        "Since my promotion I get 'You don't have permission' on the HR portal leave page. I need "
        "to approve my team's leave this week.",
    ),
    T(
        IAM,
        "question",
        "P4",
        "chat",
        "Password expiry policy",
        "How often do we have to change passwords now? I heard it changed to 180 days.",
    ),
    T(
        IAM,
        "security",
        "P3",
        "email",
        "Gift card request from 'CEO'",
        "Got an email from someone claiming to be our CEO asking me to buy gift cards urgently. "
        "I haven't replied or clicked anything. Forwarding as attachment.",
        note="Phishing report, no interaction -> P3 (the word 'urgently' is not 'urgent').",
    ),
    # Access/IAM - hard
    T(
        IAM,
        "account_issue",
        "P2",
        "email",
        "Passwort abgelaufen - SAP",
        "Mein Passwort ist abgelaufen und ich kann mich nicht mehr im SAP anmelden. Bitte dringend "
        "zurücksetzen – heute ist Monatsabschluss.",
        hard="non_english",
        lang="de",
        note="German: expired SAP password on month-end close day -> P2. 'dringend' = urgent.",
    ),
    T(
        IAM,
        "access_request",
        "P4",
        "chat",
        "URGENT!!! access",
        "URGENT!!! need access to the marketing Canva team for a poster next month",
        hard="misleading_keywords",
        note="Says URGENT (SLA floor P3) but it's a low-priority access request due next month.",
    ),
    T(
        IAM,
        "account_issue",
        "P3",
        "chat",
        "still can't get in",
        "still can't get in, same as last time",
        hard="vague",
        review=True,
        note="No system named; probably an account problem. Needs a human to ask which system.",
    ),
    T(
        IAM,
        "account_issue",
        "P3",
        "chat",
        "pwd reset",
        "pls reset pwd",
        hard="very_short",
        note="Clear password reset request despite being tiny.",
    ),
    T(
        IAM,
        "account_issue",
        "P3",
        "phone",
        "Mera account lock ho gaya hai",
        "Mera Windows account lock ho gaya hai, teen baar galat password daal diya. Kripya unlock "
        "kar dijiye.",
        hard="non_english",
        lang="hi-Latn",
        note="Hinglish: Windows account locked after three wrong passwords -> P3.",
    ),
    T(
        IAM,
        "account_issue",
        "P3",
        "email",
        "Locked out of laptop + Jira project access",
        "I'm locked out of my laptop since this morning and can't do anything. Also, separately, "
        "please add me to the Jira project CLAIMS.",
        hard="multi_issue",
        secondary=("access_request", "P4", IAM),
        note="Primary: one user locked out (P3). Secondary: Jira access request.",
    ),
    T(
        IAM,
        "access_request",
        "P3",
        "email",
        "Breach of SLA on my access request",
        "My access request REQ-20931 was raised 9 days ago and still isn't done - that's a breach "
        "of the 5-day SLA. Please expedite read access to the Finance BI workspace.",
        hard="misleading_keywords",
        note="'breach' (SLA floor P1) refers to a missed SLA, not a security breach.",
    ),
    # ------------------------------------------------------------------ Application Support
    T(
        APP,
        "incident",
        "P3",
        "portal",
        "Expense app 500 on PDF upload",
        "Attaching any PDF over about 5 MB to an expense claim gives HTTP 500. Smaller files work; "
        "I can work around it by compressing.",
    ),
    T(
        APP,
        "incident",
        "P2",
        "email",
        "CRM Opportunities page blank after release",
        "Since this morning's release the Opportunities page in CRM shows a blank screen for every "
        "sales user. Console shows 'Cannot read properties of undefined'.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "portal",
        "Excel export shows wrong dates",
        "Exporting the claims register to Excel shifts all dates by one day (looks like a "
        "timezone issue). The on-screen dates are correct.",
    ),
    T(
        APP,
        "change_request",
        "P4",
        "portal",
        "Feature request: bulk approve in leave portal",
        "Managers with large teams would like a 'bulk approve' button in the leave portal.",
    ),
    T(
        APP,
        "performance",
        "P2",
        "monitoring",
        "Claims portal API p95 at 7.8 s",
        "SLO violation warning: p95 response time of claims-portal-api is 7.8 s (SLO 1.5 s) since "
        "10:00. Error budget burning fast.",
    ),
    T(
        APP,
        "question",
        "P4",
        "chat",
        "How do I export my timesheet?",
        "How do I export my timesheet for October as PDF? I can't find the option.",
    ),
    T(
        APP,
        "incident",
        "P2",
        "email",
        "Field-agent app crashes on Android 15",
        "The field-agent app crashes on launch on Android 15 devices after the 3.4.1 update. "
        "About 40 agents are on Android 15 and can't log visits.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "portal",
        "Workflow tool not sending approval emails",
        "Approval emails from the procurement workflow tool stopped going out yesterday. Approvers "
        "can still approve from the dashboard.",
    ),
    T(
        APP,
        "incident",
        "P2",
        "email",
        "Quote tool applying 12% GST instead of 18%",
        "The quote tool applies 12% GST instead of 18% on service items since Monday. Sales has "
        "already sent about 30 wrong quotes.",
    ),
    T(
        APP,
        "service_request",
        "P4",
        "portal",
        "New report: claims ageing by branch",
        "Please add a 'claims ageing by branch' report to the claims app reports menu.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "email",
        "Class not registered error in ERP client",
        "My ERP desktop client shows 'Class not registered (0x80040154)' when I open the GRN "
        "screen. Reinstall didn't help.",
    ),
    T(
        APP,
        "change_request",
        "P4",
        "portal",
        "Longer session timeout in CRM",
        "CRM logs us out after 10 minutes of inactivity. Can it be raised to 30 minutes?",
    ),
    T(
        APP,
        "incident",
        "P1",
        "monitoring",
        "Checkout: card payments failing with 504",
        "CRITICAL: checkout card payments failing with gateway error 504 since 11:40. Conversion "
        "rate dropped to 0 on web and app.",
    ),
    T(
        APP,
        "change_request",
        "P4",
        "email",
        "Upgrade Jira Tempo plugin",
        "Please upgrade the Jira Tempo plugin to the latest version - the current one doesn't "
        "support the new cost tracking fields.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "portal",
        "Duplicate employee records in HR app",
        "The HR app shows duplicate employee records for 14 people who transferred between "
        "entities last month.",
    ),
    T(
        APP,
        "incident",
        "P2",
        "monitoring",
        "invoice-generator job failed - 2,140 invoices",
        "invoice-generator job failed: NullPointerException in TaxService. 2,140 invoices were not "
        "generated for today's dispatch.",
    ),
    T(
        APP,
        "question",
        "P4",
        "chat",
        "Training material for new claims screen",
        "Is there any training material or video for the new claims entry screen?",
    ),
    T(
        APP,
        "incident",
        "P3",
        "portal",
        "Intranet search returns nothing",
        "Intranet search returns 'no results' for everything since Tuesday. Browsing pages still "
        "works.",
    ),
    T(
        APP,
        "service_request",
        "P4",
        "portal",
        "Raise attachment limit in service portal",
        "Can the attachment size limit in the customer service portal go from 10 MB to 25 MB?",
    ),
    T(
        APP,
        "incident",
        "P3",
        "portal",
        "Website contact form not submitting",
        "The contact form on the public website spins forever on submit. We noticed because the "
        "leads inbox has been empty since yesterday.",
    ),
    T(
        APP,
        "change_request",
        "P3",
        "email",
        "Deploy claims-ui 2.9.0 to prod",
        "Please deploy claims-ui 2.9.0 to prod in Thursday's window. Release notes and rollback "
        "plan attached.",
    ),
    T(
        APP,
        "performance",
        "P3",
        "chat",
        "Pricing app recalculation slow",
        "Recalculating a large quote (500+ lines) in the pricing app now takes about 2 minutes; it "
        "used to be 15 seconds.",
    ),
    T(
        APP,
        "incident",
        "P2",
        "email",
        "Customers can't download policy PDFs",
        "Customers get 'document not found' when downloading policy PDFs from the customer portal "
        "since 08:00. Call centre volume is up 3x.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "chat",
        "Reports page broken after Chrome update",
        "Since Chrome updated this morning the reports page layout is broken for me - buttons "
        "overlap. Edge works fine.",
    ),
    T(
        APP,
        "change_request",
        "P4",
        "portal",
        "Marathi labels for customer portal",
        "Business wants Marathi translations for the customer portal labels. Is that something "
        "we can schedule for Q1?",
    ),
    T(
        APP,
        "service_request",
        "P4",
        "portal",
        "Visio licence",
        "I need a Visio licence for process mapping work. Cost centre 5520.",
    ),
    # Application Support - hard
    T(
        APP,
        "performance",
        "P3",
        "chat",
        "it's slow again",
        "it's slow again",
        hard="vague",
        review=True,
        note="No system named. Best guess App Support/performance; needs a human.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "chat",
        "error",
        "getting error",
        hard="very_short",
        review=True,
        note="No system or message. Best guess; needs a human.",
    ),
    T(
        APP,
        "question",
        "P4",
        "chat",
        "'System down' message on leave portal - expected?",
        "The leave portal shows 'System down for scheduled maintenance until 14:00'. Is that "
        "planned? Just checking before I tell my team.",
        hard="misleading_keywords",
        note="'System down' (SLA floor P1) quotes a planned-maintenance banner.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "email",
        "CRM Save button + laptop slow",
        "The CRM 'Save' button does nothing on the Accounts page since today's update - I lost two "
        "edits. And my laptop has been slow for a week.",
        hard="multi_issue",
        secondary=("performance", "P4", INFRA),
        note="Primary: CRM bug for one user (P3). Secondary: slow laptop.",
    ),
    T(
        APP,
        "incident",
        "P2",
        "email",
        "Error al generar factura en el portal",
        "Al intentar generar la factura en el portal de clientes aparece «Error 500». Lo han "
        "reportado 5 clientes hoy.",
        hard="non_english",
        lang="es",
        note="Spanish: customer portal invoice generation fails with 500 for 5 customers -> P2.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "email",
        "Database error message in expense app",
        "The expense app shows 'database connection error' only when I attach a receipt from my "
        "phone; from my laptop it works fine.",
        hard="misleading_keywords",
        note="Says 'database' but only fails from mobile upload: an app issue, not Database.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "chat",
        "Help!!",
        "nothing works since the update, please help",
        hard="vague",
        review=True,
        note="No system, no scope. Needs a human to ask which app.",
    ),
    T(
        APP,
        "incident",
        "P3",
        "phone",
        "Customer portal pe OTP nahi aa raha",
        "Customer portal pe OTP nahi aa raha, 3 customers ne complain kiya hai.",
        hard="non_english",
        lang="hi-Latn",
        note="Hinglish: customer portal OTP not arriving, 3 customers complained -> P3.",
    ),
    # ------------------------------------------------------------------ Billing
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Invoice charged twice",
        "Our card was charged twice for INV-2026-1187 (Rs 48,200) on 2 Nov. Please refund the "
        "duplicate.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P4",
        "email",
        "When will credit note CN-5512 be paid?",
        "The refund for credit note CN-5512 was approved on 4 Nov - when will it reach our "
        "account?",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "portal",
        "Wrong GST rate on invoice",
        "Invoice INV-2026-1240 charges 18% GST but we're an SEZ unit and should be zero-rated. "
        "LUT copy attached.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P4",
        "email",
        "Renewal price for Enterprise plan",
        "What will our Enterprise plan cost at renewal in January for 150 seats?",
    ),
    T(
        BILL,
        "incident",
        "P2",
        "email",
        "Gateway settlement file missing",
        "Today's settlement file from the payment gateway hasn't arrived, so we can't reconcile "
        "yesterday's 4,300 payments. Month-end close is Friday.",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "portal",
        "Copy of September invoice",
        "Please send a copy of our September invoice; our AP team misplaced it.",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "portal",
        "Change billing address",
        "Our registered office moved. Please update the billing address to the one attached from "
        "December invoices onwards.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "October cloud invoice nearly 3x normal",
        "Our October cloud invoice is Rs 6.1 lakh against the usual 2.3 lakh. We need a breakdown "
        "by project before we pay.",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "portal",
        "Update card on file",
        "Please update the card on file for auto-pay; the old card expires this month.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Dispute of late payment fee",
        "We were charged a late fee on INV-2026-1102 but the payment was made on the due date. "
        "Bank reference attached.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "PO number missing on Acme invoices",
        "Invoices for Acme Logistics are missing their PO number so their AP is rejecting them. "
        "6 invoices, Rs 14 lakh outstanding.",
    ),
    T(
        BILL,
        "incident",
        "P2",
        "monitoring",
        "Recurring billing run skipped Enterprise plan",
        "The 1 Dec recurring billing run didn't create invoices for the Enterprise plan (about 220 "
        "customers). Other plans look fine.",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "email",
        "Tax exemption certificate on file",
        "Attaching our updated tax exemption certificate valid to March 2027. Please apply it to "
        "our account.",
    ),
    T(
        BILL,
        "question",
        "P4",
        "chat",
        "How is proration calculated?",
        "If we add 10 seats mid-month, how is the charge prorated?",
    ),
    T(
        BILL,
        "incident",
        "P3",
        "portal",
        "Vendor invoice stuck in pending approval",
        "Vendor invoice VI-7781 is stuck in 'pending approval' even though both approvers "
        "approved it on Monday.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P2",
        "email",
        "Refund sent to closed bank account",
        "A Rs 2.4 lakh refund for customer Shree Traders went to their old, closed bank account. "
        "The customer has escalated to our MD.",
    ),
    T(
        BILL,
        "question",
        "P4",
        "email",
        "Annual price increase letter",
        "Is there a template for the annual price increase letter we send to customers?",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Wrong exchange rate on USD invoice",
        "Our USD invoice used an exchange rate of 86.9 but the contract fixes it at 84.0. Please "
        "reissue.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "portal",
        "Volume discount not applied",
        "Our 15% volume discount (above 500 seats) wasn't applied on the November invoice.",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "portal",
        "Cancel add-on subscription",
        "Please cancel the 'Advanced Analytics' add-on from the next billing cycle.",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "email",
        "Statement of account for FY 2025-26",
        "Please send our statement of account for FY 2025-26 for our auditors.",
    ),
    T(
        BILL,
        "incident",
        "P2",
        "email",
        "Dunning emails sent to customers who paid",
        "Dunning reminder emails went out this morning to about 500 customers who have already "
        "paid. Customers are calling, upset.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "portal",
        "Payment not reflected on account",
        "We paid INV-2026-1199 by NEFT on 18 Nov (UTR attached) but the portal still shows it as "
        "outstanding.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P4",
        "email",
        "Wrong cost code on internal chargeback",
        "The November IT chargeback put our licences under cost code 3300 instead of 3310.",
    ),
    T(
        BILL,
        "question",
        "P3",
        "email",
        "Gap in invoice numbering - auditor query",
        "Auditors found a gap in invoice numbers between INV-2026-0870 and 0874. Can you explain "
        "what happened to those numbers by Wednesday?",
    ),
    T(
        BILL,
        "service_request",
        "P4",
        "portal",
        "Write off small balance on closed account",
        "Requesting approval to write off a Rs 3,200 balance on account 88213 (customer closed).",
    ),
    T(
        BILL,
        "incident",
        "P1",
        "phone",
        "NACH auto-debit file sent twice to the bank",
        "This morning's NACH auto-debit file was submitted twice. About 18,000 customers have been "
        "debited twice and the bank is processing the second batch right now.",
    ),
    # Billing - hard
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Invoice from DNS provider looks wrong",
        "We received invoice #DNSM-88213 from our DNS hosting vendor for 12 zones but we only have "
        "7. Can someone check before AP pays it?",
        hard="misleading_keywords",
        note="Mentions DNS (sounds like Network) but it's a vendor invoice dispute.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Invoice me galat amount hai",
        "Hamare invoice INV-2026-1302 me amount Rs 12,000 zyada lag gaya hai. Kripya check karke "
        "credit note bhejiye.",
        hard="non_english",
        lang="hi-Latn",
        note="Hinglish: invoice overcharged by Rs 12,000, asking for a credit note.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P4",
        "email",
        "about the charges",
        "can you explain these charges",
        hard="vague",
        review=True,
        note="No invoice or amount given. Billing is a safe guess; needs a human.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P4",
        "chat",
        "refund?",
        "refund?",
        hard="very_short",
        review=True,
        note="One word; can't tell what refund. Needs a human.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P4",
        "email",
        "Invoice for server hosting - wrong cost centre",
        "The hosting invoice for the new servers was charged to cost centre 4410 (HR) instead of "
        "5520 (IT). Please re-bill.",
        hard="misleading_keywords",
        note="Mentions servers/hosting (sounds like Infra) but it's a billing correction.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Double charge + billing portal access",
        "We were billed twice for November, and on top of that I can't log into the billing "
        "portal to download invoices - it says my account is disabled.",
        hard="multi_issue",
        secondary=("account_issue", "P3", IAM),
        note="Primary: double billing (P3). Secondary: disabled portal account.",
    ),
    T(
        BILL,
        "billing_inquiry",
        "P3",
        "email",
        "Facture en double",
        "Nous avons reçu deux factures pour la même commande (CMD-44120). Merci d'annuler la "
        "seconde.",
        hard="non_english",
        lang="fr",
        note="French: two invoices for the same order, please cancel the second.",
    ),
    # ------------------------------------------------------------------ Infra
    T(
        INFRA,
        "incident",
        "P1",
        "monitoring",
        "PROD k8s: pods CrashLoopBackOff after upgrade",
        "ALERT: 41/44 pods in namespace portal-prod in CrashLoopBackOff since the node pool "
        "upgrade 1.31 to 1.32. Customer portal returning 502.",
    ),
    T(
        INFRA,
        "service_request",
        "P4",
        "portal",
        "2 VMs for UAT",
        "Please provision 2 RHEL 9 VMs, 8 vCPU / 32 GB / 200 GB, in the UAT VLAN for the claims "
        "project, by 10 Dec.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "monitoring",
        "/var at 97% on app-prod-03",
        "/var on app-prod-03 is at 97%; logs are not rotating. The app will stop writing at 100%.",
    ),
    T(
        INFRA,
        "change_request",
        "P3",
        "email",
        "Patch window for Windows servers",
        "Requesting the December patch window for the 38 Windows servers in group WS-PROD-B, "
        "Sunday 02:00-05:00.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "chat",
        "All GitLab runners in build pool offline",
        "All GitLab runners in the 'build' pool are offline since 08:00 - no team can merge or "
        "deploy.",
    ),
    T(
        INFRA,
        "service_request",
        "P3",
        "portal",
        "Increase memory on erp-app-02",
        "Please increase memory on erp-app-02 from 32 GB to 64 GB; it's swapping during the "
        "nightly MRP run.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "monitoring",
        "Veeam backup for fs-01 failed twice",
        "Veeam job FS01-Daily failed two nights in a row with 'snapshot creation timeout'. "
        "Previous restore points are intact.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "monitoring",
        "Dev AWS account at 140% of budget",
        "AWS budget alert: the dev account is at 140% of its monthly budget. Looks like GPU "
        "instances were left running over the weekend.",
    ),
    T(
        INFRA,
        "service_request",
        "P4",
        "portal",
        "500 GB share for marketing assets",
        "Please create a 500 GB file share for marketing video assets, read/write for "
        "GRP-Marketing.",
    ),
    T(
        INFRA,
        "service_request",
        "P3",
        "email",
        "Reboot of reporting server tonight",
        "Please reboot rpt-srv-01 tonight after 21:00; the vendor asked for it after applying a "
        "fix.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "monitoring",
        "3 of 8 nodes NotReady in prod-east",
        "3 of 8 nodes in Kubernetes cluster prod-east are NotReady (PLEG is not healthy). Pods are "
        "rescheduling and capacity is tight.",
    ),
    T(
        INFRA,
        "change_request",
        "P4",
        "email",
        "Decommission old file servers",
        "fs-old-01 and fs-old-02 have been empty since the migration. Please schedule "
        "decommissioning.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "chat",
        "ArgoCD sync stuck for claims-api",
        "ArgoCD has shown claims-api as 'Progressing' for an hour in staging; the new pods never "
        "become ready.",
    ),
    T(
        INFRA,
        "performance",
        "P3",
        "monitoring",
        "CPU ready time high on VM cluster CL-02",
        "CPU ready time on cluster CL-02 is averaging 12%. Several VMs feel slow; consider "
        "rebalancing.",
    ),
    T(
        INFRA,
        "service_request",
        "P4",
        "portal",
        "New namespace for data platform team",
        "Please create namespace data-platform-dev with a 16 vCPU / 64 GB quota.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "chat",
        "Terraform state locked",
        "Terraform state for the network-staging workspace has been locked for 3 hours; the "
        "person who ran it is on leave.",
    ),
    T(
        INFRA,
        "incident",
        "P1",
        "monitoring",
        "Server room B temperature 34C and rising",
        "CRITICAL: server room B temperature 34C and rising, CRAC unit 2 has failed. Hosts will "
        "start thermal throttling and shutting down soon.",
    ),
    T(
        INFRA,
        "performance",
        "P3",
        "portal",
        "Laptop very slow after Windows update",
        "My laptop has been very slow since the Windows update on Tuesday - Outlook takes 2 "
        "minutes to open.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "monitoring",
        "No metrics from db-replica-04",
        "Prometheus has had no metrics from node-exporter on db-replica-04 for 6 hours; the host "
        "responds to ping.",
    ),
    T(
        INFRA,
        "service_request",
        "P4",
        "portal",
        "GPU instance for model training",
        "Requesting one GPU instance (A10 or similar) for 2 weeks for model training, project "
        "code DS-114.",
    ),
    T(
        INFRA,
        "change_request",
        "P3",
        "email",
        "Kubernetes upgrade for staging cluster",
        "Plan to upgrade the staging cluster to 1.32 next Tuesday; please review the runbook.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "email",
        "Cron job not running on batch-srv-02",
        "The 06:00 cron job that copies bank statements on batch-srv-02 didn't run today or "
        "yesterday. Manual run works.",
    ),
    T(
        INFRA,
        "performance",
        "P2",
        "monitoring",
        "SAN datastore DS-PROD-07 latency 45 ms",
        "Datastore DS-PROD-07 latency at 45 ms (normal under 5). VMs on it are sluggish, including "
        "the ERP app servers.",
    ),
    T(
        INFRA,
        "change_request",
        "P4",
        "email",
        "Schedule DR test for Q1",
        "Please propose dates in January for the annual DR failover test of the ERP stack.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "chat",
        "Harbor registry full - pushes failing",
        "Harbor registry storage is full; image pushes fail and that's blocking all deployments "
        "today.",
    ),
    # Infra - hard
    T(
        INFRA,
        "question",
        "P3",
        "email",
        "Planned outage notice - please confirm",
        "Facilities says there will be a planned power outage in Building B on Sat 14 Dec "
        "06:00-10:00. Can someone confirm the server-room UPS and generator will cover it? Nothing "
        "is broken right now.",
        hard="misleading_keywords",
        note="'outage' (SLA floor P1) but nothing is broken; time-bound planning question -> P3.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "email",
        "server issue",
        "server not responding properly, users complaining",
        hard="vague",
        review=True,
        note="No server or user count named. Needs a human.",
    ),
    T(
        INFRA,
        "incident",
        "P3",
        "chat",
        "disk full",
        "disk full",
        hard="very_short",
        review=True,
        note="Which disk/host is unknown. Infra is clear; needs a human for details.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "phone",
        "Server startet nicht neu",
        "Der Server app-fra-02 hängt seit dem Patch beim Neustart. Die Anwendung für das "
        "Frankfurter Team ist nicht erreichbar.",
        hard="non_english",
        lang="de",
        note="German: app-fra-02 hangs on reboot after patching; Frankfurt team's app unreachable.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "email",
        "Pipeline broken + new VM next week",
        "Our deploy pipeline has been failing since morning (runner build-07 can't pull images) so "
        "nothing ships today. Separately, can we get a new VM for the load-test tool next week?",
        hard="multi_issue",
        secondary=("service_request", "P4", INFRA),
        note="Primary: deployments blocked (P2). Secondary: VM request.",
    ),
    T(
        INFRA,
        "performance",
        "P2",
        "email",
        "Network is slow on ERP",
        "ERP screens take 20 s to load. The network team checked - no packet loss and latency is "
        "normal. Storage graphs show datastore DS-PROD-07 latency spiking.",
        hard="misleading_keywords",
        note="Title blames the network, but the body points at storage -> Infra.",
    ),
    T(
        INFRA,
        "question",
        "P4",
        "chat",
        "Prod down for patching tonight?",
        "Will prod be down for patching tonight? Need to know whether to tell the call centre.",
        hard="misleading_keywords",
        note="'prod down' (SLA floor P1) is a question about planned maintenance.",
    ),
    T(
        INFRA,
        "incident",
        "P2",
        "chat",
        "is everything down??",
        "is everything down?? can't open anything",
        hard="vague",
        review=True,
        note="Could be one laptop or a site-wide outage. P2 until a human scopes it.",
    ),
]

FIRST = ["Aarav", "Ananya", "Rohan", "Sneha", "Vikram", "Kavya", "Arjun", "Meera", "Rahul",
         "Priya", "Karthik", "Divya", "Sanjay", "Neha", "Amit", "Pooja", "Imran", "Fatima",
         "Joseph", "Lakshmi"]  # fmt: skip
LAST = ["Sharma", "Iyer", "Patel", "Reddy", "Nair", "Mehta", "Khan", "Das", "Kulkarni",
        "Menon", "Gupta", "Joshi", "Pillai", "Banerjee", "Rao", "DSouza"]  # fmt: skip
LOCAL_NAMES = {
    "de": [("Lukas", "Schmidt"), ("Anna", "Weber"), ("Jonas", "Fischer")],
    "es": [("Lucia", "Garcia"), ("Pablo", "Martinez")],
    "fr": [("Camille", "Bernard"), ("Hugo", "Lefevre")],
}


def _reporter(rng: random.Random, t: Ticket) -> str:
    if t.source == "monitoring":
        return "alertmanager@monitoring.corp.example"
    first, last = rng.choice(LOCAL_NAMES[t.lang]) if t.lang in LOCAL_NAMES else (
        rng.choice(FIRST), rng.choice(LAST))  # fmt: skip
    return f"{first.lower()}.{last.lower()}@corp.example"


def _created_at(rng: random.Random, t: Ticket) -> datetime:
    day = datetime(2026, 10, 1, tzinfo=IST) + timedelta(days=rng.randrange(58))
    hour = rng.randrange(24) if t.source == "monitoring" else rng.randrange(9, 19)
    return day.replace(hour=hour, minute=rng.randrange(60))


def _record(rng: random.Random, ref: str, t: Ticket) -> dict[str, object]:
    labels = {"category": t.category, "priority": t.priority, "team": t.team}
    secondary = (
        dict(zip(("category", "priority", "team"), t.secondary, strict=True))
        if t.secondary
        else None
    )
    record = {
        "external_ref": ref,
        "source": t.source,
        "reporter": _reporter(rng, t),
        "created_at": _created_at(rng, t).isoformat(),
        "language": t.lang,
        "title": t.title,
        "body": t.body,
        "labels": labels,
        "difficulty": "hard" if t.hard else "normal",
        "hard_type": t.hard,
        "expected_review": t.review,
        "secondary_labels": secondary,
        "label_note": t.note,
    }
    DatasetItem.model_validate(record)  # fail fast on a bad ticket
    return record


def _round_robin(groups: dict[str, list[Ticket]], n: int) -> list[Ticket]:
    picked: list[Ticket] = []
    keys = sorted(groups)
    while len(picked) < n:
        for k in keys:
            if groups[k] and len(picked) < n:
                picked.append(groups[k].pop())
    return picked


def split(rng: random.Random) -> tuple[list[Ticket], list[Ticket]]:
    """Hold out EVAL_HARD hard tickets (round-robin by hard type) and EVAL_NORMAL normal ones
    (round-robin by category, so every category is in the eval set)."""
    hard_by_type: dict[str, list[Ticket]] = {}
    normal_by_category: dict[str, list[Ticket]] = {}
    for t in TICKETS:
        if t.hard:
            hard_by_type.setdefault(t.hard, []).append(t)
        else:
            normal_by_category.setdefault(t.category, []).append(t)
    for group in (*hard_by_type.values(), *normal_by_category.values()):
        rng.shuffle(group)
    held_out = _round_robin(hard_by_type, EVAL_HARD) + _round_robin(normal_by_category, EVAL_NORMAL)
    held_ids = {id(t) for t in held_out}
    return [t for t in TICKETS if id(t) not in held_ids], held_out


def main() -> None:
    rng = random.Random(SEED)
    main_tickets, eval_tickets = split(rng)
    rng.shuffle(main_tickets)
    rng.shuffle(eval_tickets)
    refs = iter(f"WI-{n:04d}" for n in range(1, len(TICKETS) + 1))
    for path, tickets in ((MAIN_FILE, main_tickets), (EVAL_FILE, eval_tickets)):
        path.parent.mkdir(exist_ok=True)
        lines = [json.dumps(_record(rng, next(refs), t), ensure_ascii=False) for t in tickets]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {len(lines)} items to {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
