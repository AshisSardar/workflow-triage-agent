# Workflow Triage Agent with Human Approval

[![CI](https://github.com/AshisSardar/workflow-triage-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/AshisSardar/workflow-triage-agent/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1c3c3c)
![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-336791)

A multi-step **LangGraph** agent that triages incoming work items (support tickets and ops
requests). It classifies each item, sets a priority, routes it to a team and decides whether
it can trust itself. Items it isn't sure about **pause for a human reviewer**: the graph
stops with `interrupt()`, is saved to PostgreSQL, and resumes, possibly in another process
days later, with the reviewer's decision. **Every decision, by the agent or a person, is
written to an append-only audit log in PostgreSQL.**

| | |
|---|---|
| Held-out eval (40 items) | routing **100%** · category **88%** · priority **75%** exact / **95%** within one level |
| Human-in-the-loop | 70% auto-approved, 30% sent to a reviewer; P1 and low-confidence items always reviewed |
| Cost / latency | ~2,900 tokens per item, **≈ $0.69 per 1,000 items** (Groq `gpt-oss-120b`), ~3 s per item |
| Quality | 149 tests (real PostgreSQL, mocked LLM) · ruff · CI on every push |

---

## Contents
1. [The problem](#the-problem)
2. [Quick start (Docker, one command)](#quick-start-docker-one-command)
3. [Using the reviewer UI](#using-the-reviewer-ui)
4. [Architecture](#architecture)
5. [The agent graph](#the-agent-graph)
6. [How human approval works](#how-human-approval-works)
7. [Database schema](#database-schema)
8. [Evaluation](#evaluation)
9. [Reliability: retries, timeouts, structured logs](#reliability-retries-timeouts-structured-logs)
10. [Design decisions](#design-decisions)
11. [Limitations and what I'd do next](#limitations-and-what-id-do-next)
12. [Local development](#local-development)

---

## The problem

Ops and support teams spend a lot of time on triage: reading each ticket, working out what
kind of problem it is, how urgent it is and who owns it. Doing it badly is costly. A P1
outage sitting in the wrong queue, or a "planned outage" notice paging someone at 3 a.m.

An LLM can do most of this well, but not all of it, and **it doesn't reliably know which
cases it gets wrong**. So the goal is not "automate triage". It is:

- automate the easy majority,
- send the risky minority to a person **with the reason** they need a look,
- keep a complete, tamper-resistant record of who decided what and why, and
- measure all of it on held-out data, including the cost.

## Quick start (Docker, one command)

Requires Docker and an API key for one LLM provider (Groq's free tier works).

```bash
git clone https://github.com/AshisSardar/workflow-triage-agent.git
cd workflow-triage-agent
echo "GROQ_API_KEY=your-key" > .env        # or LLM_PROVIDER/LLM_MODEL + another provider's key
docker compose up --build
```

Open **http://localhost:8501**. The app container creates the database roles, runs every
migration, loads 160 sample tickets and starts the UI. Every step is idempotent, so
`docker compose up` again is safe. PostgreSQL is also published on `localhost:5433`.

Defaults: `LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-120b`. To use another provider,
put e.g. `LLM_PROVIDER=anthropic`, `LLM_MODEL=…`, `ANTHROPIC_API_KEY=…` in `.env`. Stop
with `Ctrl+C`; `docker compose down -v` also deletes the database volume.

## Using the reviewer UI

The UI has three pages. All screenshots are from the real app with a real LLM
(regenerate them with `scripts/screenshots.py`).

### 1. Submit: watch the agent decide, step by step

Paste a ticket and press **Run triage**. Each node's decision appears as soon as it is made:
the answer, the model's reasoning, confidence, latency and tokens.

Here the two classification passes disagreed (`service_request` vs `billing_inquiry`), so the
combined confidence dropped to 0.47 and the **confidence gate** sent the item to a human,
stating the reason:

![Submit page: node-by-node decisions, gate sends to review](docs/screenshots/01_submit_review.png)

### 2. Review queue: approve, correct or reject

Every paused item shows the agent's proposal, a confidence bar for each field, and **the
gate's reasons in plain language** (red bar = below threshold). The reviewer enters their
name in the sidebar, then:

- **Approve**: accept the proposal as is.
- **Save edit**: change any dropdown. Only the changed fields are recorded as corrections.
- **Reject**: send to the manual queue (a comment is required).

![Review queue: proposals, per-field confidence, gate reasons, actions](docs/screenshots/03_review_queue.png)

### 3. Audit: metrics and the full decision timeline

Headline metrics (auto-approval rate, how often reviewers overrode the agent, latency,
backlog) and, for any item (by id or `WI-` reference), every decision in order, including the
human one. This P1 outage was paused because **P1 is always human-checked**, approved by the
reviewer, then finalized:

![Audit page: metrics and decision timeline](docs/screenshots/04_audit.png)

<details>
<summary>Another Submit example: a P1 outage, paused for review</summary>

![Submit page: P1 paused](docs/screenshots/02_submit_paused.png)
</details>

The same actions are available from the CLI:

```bash
python -m uv run python -m triage.run --ref WI-0042            # triage one item
python -m uv run python -m triage.review list                   # pending reviews
python -m uv run python -m triage.review resume --thread-id wi-12-ab12cd34ef56 \
    --action edit --set priority=P2 --reviewer asha --comment "VPN only, has workaround"
```

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        UI["Streamlit reviewer UI<br/>Submit · Review queue · Audit"]
        CLI["CLIs<br/>triage.run · triage.review"]
        EVAL["scripts/evaluate.py"]
    end

    subgraph Agent["triage package (Python 3.12)"]
        G["LangGraph StateGraph<br/>7 nodes"]
        AUD["audited_node wrapper<br/>1 audit row per node run"]
        LLM["triage.llm<br/>factory + invoke_structured<br/>(retries, timeouts, Pydantic output)"]
        LOG["structured JSON logs"]
    end

    subgraph PG["PostgreSQL 17"]
        T[("schema triage<br/>work items · runs · audit log<br/>reviews · teams · SLA rules")]
        F["PL/pgSQL sla_priority()<br/>+ reporting views"]
        CP[("schema langgraph<br/>checkpoints")]
    end

    P["LLM provider<br/>Groq · OpenAI · Anthropic · Gemini"]

    UI --> G
    CLI --> G
    EVAL --> G
    G --> AUD --> T
    G -->|"pause / resume"| CP
    G --> LLM -->|HTTPS| P
    G -->|"SLA floor"| F
    UI -->|"views"| F
    AUD -.-> LOG
    LLM -.-> LOG
```

- **One LLM boundary.** Every model call goes through `triage.llm.structured.invoke_structured`
  (structured output into Pydantic models, token accounting, retries), so the whole graph is
  tested with a fake model and no network.
- **Business rules in SQL.** Deterministic SLA rules (`triage.sla_priority()`), the audit views
  and the metrics live in PostgreSQL, where a DB engineer would own them.
- **Two database roles.** `triage_owner` owns the schema and runs migrations. `triage_app`, the
  runtime login, has only the DML it needs. It has no UPDATE, DELETE or TRUNCATE on the audit
  log, and a trigger blocks those operations for the owner too.

## The agent graph

```mermaid
flowchart TD
    S((START)) --> ingest
    ingest["<b>ingest</b><br/>validate, normalise,<br/>flag short / truncated"] --> classify
    classify["<b>classify</b> (LLM ×2)<br/>category + confidence<br/>two differently framed passes"] --> prioritize
    prioritize["<b>prioritize</b> (LLM + SQL)<br/>P1–P4 · LLM vs sla_priority() floor"] --> route
    route["<b>route</b> (LLM)<br/>team from triage.teams"] --> gate
    gate{"<b>confidence_gate</b><br/>any review reason?"}
    gate -->|no| finalize
    gate -->|yes| human["<b>human_review</b><br/>interrupt() — state saved<br/>to Postgres checkpointer"]
    human -.->|"Command(resume=decision)<br/>any process, any time later"| human
    human --> finalize["<b>finalize</b><br/>assigned / rejected → manual queue"]
    finalize --> E((END))
```

Every node is wrapped by `audited_node`, which writes **exactly one** row to
`triage.agent_decisions` per execution: input snapshot, output, confidence, reasoning,
model, prompt version, latency and tokens. A failing node writes an error row and the run is
marked failed, so there are no silent decisions. The paused `human_review` node is audited
when it actually completes (on resume), so the one-row-per-node rule holds across the pause.

## How human approval works

The **confidence gate** (`nodes/confidence_gate.py`) sends an item to a person if *any* of
these is true. Every reason is shown in the UI and stored in the audit row:

| Rule | Why |
|---|---|
| category confidence < threshold (default 0.75) | includes the two-pass disagreement penalty (below) |
| route confidence < threshold | vague tickets, e.g. "Help!!", are caught here |
| final priority is **P1** | a wrong P1 is the most expensive mistake in either direction |
| SQL SLA floor is ≥ 2 levels more urgent than the LLM | the keyword rule and the model strongly disagree, e.g. "planned outage" |
| ingest flagged the item (`very_short`, `truncated`, missing fields) | too little signal to trust |

**Two-pass classification.** Self-reported LLM confidence is poorly calibrated: the model says
0.95 for almost everything. So `classify` asks twice, with differently framed prompts (the
second one states the reporter's need first and lists categories in another order):

$$
c = \begin{cases}
\min(c_1, c_2) & \text{if both passes agree} \\
\tfrac{1}{2}\min(c_1, c_2) & \text{if they disagree}
\end{cases}
$$

**Pause and resume.** The pause runs on LangGraph's `interrupt()` and the PostgreSQL checkpointer:

```mermaid
sequenceDiagram
    participant U as Submit page / CLI
    participant G as LangGraph
    participant DB as PostgreSQL
    participant R as Reviewer
    U->>G: run_item(work item)
    G->>DB: audit rows: ingest … confidence_gate
    G->>DB: checkpoint state (schema langgraph)
    G-->>U: paused, run status = awaiting_review
    Note over G,DB: process can exit, nothing is held in memory
    R->>G: resume_run(thread_id, approve / edit / reject)
    G->>G: validate decision (Pydantic) before touching the graph
    G->>DB: human_reviews row (original proposal + changed fields only)
    G->>DB: audit rows: human_review, finalize, work item assigned / rejected
```

A failed resume leaves the run `awaiting_review` with its checkpoint intact, so it can be
retried. A test proves the cross-process case: pause in one OS process, resume with an edit in
a fresh one, and check that the final assignment equals the correction and the audit log
shows both the agent's proposal and the override.

## Database schema

```mermaid
erDiagram
    teams ||--o{ work_items : "final_team_id"
    work_items ||--o{ agent_runs : "has"
    agent_runs ||--o{ agent_decisions : "audit log (append-only)"
    work_items ||--o{ agent_decisions : ""
    agent_runs ||--o{ human_reviews : "reviewed in"
    work_items ||--o{ human_reviews : ""

    teams {
        int id PK
        text name UK
        text description
        text_array keywords
    }
    work_items {
        bigint id PK
        text external_ref UK
        text source
        text title
        text body
        text status "new / triaging / pending_review / assigned / rejected"
        text final_category
        text final_priority "P1-P4"
        int final_team_id FK
    }
    agent_runs {
        uuid run_id PK
        bigint work_item_id FK
        text thread_id "LangGraph checkpoint thread"
        text status "running / awaiting_review / completed / failed"
        text model
        text prompt_version
        int total_tokens
        int total_latency_ms
    }
    agent_decisions {
        bigint id PK
        uuid run_id FK
        text node_name
        jsonb input
        jsonb output
        numeric confidence
        text reasoning
        text model
        int latency_ms
        int tokens
    }
    human_reviews {
        bigint id PK
        uuid run_id FK
        text reviewer
        text action "approve / edit / reject"
        jsonb original "agent proposal"
        jsonb corrected "changed fields only"
        text comment
    }
    sla_rules {
        int id PK
        text pattern "case-insensitive regex"
        text min_priority "P1-P4 floor"
        text category
        bool active
    }
```

- **`sla_rules` + `triage.sla_priority(category, body)`**: data-driven priority floors in
  PL/pgSQL (most urgent matching rule, else P4).
- **Views:** `v_pending_reviews` (the review queue), `v_decision_audit` (timeline per item),
  `v_triage_metrics` (auto-approval and override rate, latency, tokens per category),
  `v_manual_queue`.
- **Migrations:** `sql/001…007`, applied in order by `triage.db.migrate`, checksummed. An
  edited migration is refused.
- **Checkpointer** tables live in a separate `langgraph` schema created by the owner. The app
  role gets DML only, never CREATE.

## Evaluation

`scripts/evaluate.py` runs the **real graph with the real LLM** over a held-out set. Each item
runs inside a transaction that is always rolled back, so evaluation never touches the database.

**Dataset.** 200 synthetic tickets, built deterministically by `scripts/build_dataset.py`: 160
for development and **40 held out** for evaluation. The held-out set has no shared text with
the development set, covers every category, team and priority, and is 35% deliberately hard:

| Hard type | What it tests |
|---|---|
| `misleading_keywords` | "planned **outage**", "**security** training": trips the SQL SLA rules |
| `multi_issue` | two problems in one ticket; label = the most urgent one |
| `non_english` | German, Spanish, French, Hinglish |
| `vague`, `very_short` | "Help!!", "slow" |

### Results: 2026-11-28 · Groq `openai/gpt-oss-120b` · prompts v1 · 40 items · 0 failures

95% confidence intervals are Wilson score intervals. With *n* = 40 they are wide, which is
the honest reading of a 40-item eval.

| Metric | Result | 95% CI |
|---|---|---|
| Routing (team) accuracy | **40/40 = 100%** | [91%, 100%] |
| Category accuracy | 35/40 = 87.5% | [74%, 95%] |
| Priority accuracy, exact | 30/40 = 75.0% | [60%, 86%] |
| Priority accuracy, within one level | 38/40 = 95.0% | [83%, 99%] |
| Priority, LLM alone (before SLA floor) | 31/40 = 77.5% | [62%, 88%] |
| **All three correct** | 25/40 = 62.5% | [47%, 76%] |
| Priority mean absolute error (levels) | 0.325 | 7 too urgent, 3 not urgent enough |

Wilson interval for *k* successes in *n* trials, *z* = 1.96:

$$
\frac{\hat p + \frac{z^2}{2n} \pm z\sqrt{\frac{\hat p(1-\hat p)}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}},
\qquad \hat p = k/n
$$

### The gate as an error detector

Treat "the item is wrong" (any of the three fields wrong) as the positive class and "sent to
a human" as the prediction. At threshold 0.75:

| | sent to human | auto-approved | total |
|---|---|---|---|
| **agent wrong** | TP = 7 | FN = 8 | 15 |
| **agent right** | FP = 5 | TN = 20 | 25 |
| total | 12 (30%) | 28 (70%) | 40 |

$$
\text{precision} = \tfrac{TP}{TP+FP} = \tfrac{7}{12} = 0.58 \qquad
\text{recall} = \tfrac{TP}{TP+FN} = \tfrac{7}{15} = 0.47 \qquad
F_1 = 0.52
$$

- **Accuracy of auto-approved items:** $\frac{TN}{TN+FN} = \frac{20}{28} = 71\%$ (95% CI 53–85%),
  compared with 62.5% for all items. The gate improves what goes out unreviewed, but doesn't
  make it safe on its own.
- **The 8 errors that got through were all routed to the right team**: access_request
  P3-vs-P4 (3), billing category overlap (3), priority off by one (2). None was a wrong team or
  a missed P1.
- 3 of the 5 items labelled `expected_review` were sent to a human.

### Threshold trade-off

The LLM ran once per item and the gate was re-scored offline at each threshold, so the rows
are directly comparable.

| Threshold | Auto-approved | Auto-approved accuracy | Wrong caught (recall) | Wrong slipped through |
|---|---|---|---|---|
| 0.6 | 72% (29) | 72% | 47% | 8 |
| 0.7 | 70% (28) | 71% | 47% | 8 |
| **0.75** (default) | **70% (28)** | **71%** | **47%** | **8** |
| 0.8 | 68% (27) | 74% | 53% | 7 |
| 0.9 | 68% (27) | 74% | 53% | 7 |

Moving the threshold from 0.6 to 0.9 changes the outcome for only 2 items, because the
combined confidence is **bimodal**: ≈ 0.96 when the passes agree, ≤ 0.55 when they disagree.

### Calibration of the category confidence

| Confidence bin | n | mean confidence | actual accuracy |
|---|---|---|---|
| [0, 0.6) | 5 | 0.44 | 0.60 |
| [0.6, 0.9) | 1 | 0.78 | 0.00 |
| [0.9, 1.0] | 34 | 0.96 | 0.94 |

$$
\text{Brier} = \frac{1}{n}\sum_i (c_i - y_i)^2 = 0.092, \qquad
\text{ECE}_{3\text{ bins}} = \sum_b \frac{n_b}{n}\,\lvert \bar c_b - \text{acc}_b \rvert = 0.059
$$

When the two passes agree, category accuracy is 92% (33/36). When they disagree it is 50%
(2/4). Agreement between the two passes is a real signal; the raw number the model reports
is not.

### By item type

| Type | n | Category | Priority exact | Priority ±1 | Routing | All correct |
|---|---|---|---|---|---|---|
| normal | 26 | 85% | 73% | 96% | 100% | 58% |
| misleading_keywords | 3 | 100% | 67% | 67% | 100% | 67% |
| non_english | 3 | 100% | 100% | 100% | 100% | 100% |
| multi_issue | 3 | 67% | 67% | 100% | 100% | 33% |
| vague | 3 | 100% | 100% | 100% | 100% | 100% |
| very_short | 2 | 100% | 50% | 100% | 100% | 50% |

### Cost and latency

| | |
|---|---|
| Tokens per item | mean 2,907 (2,334 in / 574 out), min 2,632, max 3,489; 4 LLM calls per item |
| Cost per 1,000 items | **$0.69** (Groq gpt-oss-120b at $0.15 / $0.60 per 1M tokens in / out) |
| Latency | ~2.6–3.4 s per item when not rate-limited. The eval's mean of 14.8 s is inflated by free-tier rate limiting (retries with back-off) |

Full report with per-item predictions: [`eval/results_2026-11-28.md`](eval/results_2026-11-28.md).
Re-run: `python -m uv run python scripts/evaluate.py`.

## Reliability: retries, timeouts, structured logs

- **Timeouts:** every provider client gets `timeout=LLM_TIMEOUT_SECONDS` (default 60).
- **Retries:** `triage.llm.retry.RetryPolicy` is the single retry layer (SDK retries are set to
  0, so attempts don't multiply). It retries rate limits (honouring `retry-after`), 5xx
  errors, timeouts, connection errors and **unparseable structured output**, with exponential
  back-off (2 s, 4 s, … capped at 30 s), up to `LLM_MAX_ATTEMPTS` (default 3). Auth and
  validation errors fail immediately. Retries happen inside a node, so the audit log still has
  exactly one row per node. The evaluator uses a more patient policy (10 s → 90 s, 7 attempts)
  for free-tier rate limits.
- **Structured logs:** one JSON object per line on stderr (`LOG_FORMAT=json`, or `text` for
  development). Shape of the events (values illustrative):

```json
{"ts": "2026-11-28T12:50:02.114+00:00", "level": "INFO", "logger": "triage.graph.audit", "event": "node_completed", "run_id": "0a067a84-…", "work_item_id": 366, "node": "classify", "latency_ms": 1367, "tokens": 1408, "confidence": 0.98}
{"ts": "2026-11-28T12:50:03.002+00:00", "level": "WARNING", "logger": "triage.llm.retry", "event": "llm_retry", "call": "PrioritizeOutput", "attempt": 1, "max_attempts": 3, "wait_s": 8.0, "error": "RateLimitError", "detail": "…"}
{"ts": "2026-11-28T12:50:04.871+00:00", "level": "INFO", "logger": "triage.run", "event": "run_settled", "run_id": "0a067a84-…", "status": "awaiting_review", "category": "incident", "priority": "P1", "team": "Application Support", "tokens": 2879, "latency_ms": 3133}
```

Events: `node_completed`, `node_failed`, `llm_retry`, `run_settled`, `run_failed`. Logs are for
operations; the **audit log in PostgreSQL is the system of record**.

## Design decisions

| Decision | Why |
|---|---|
| **LangGraph `interrupt()` + Postgres checkpointer** instead of a "pending" flag and re-running | The graph really pauses mid-run. Resume continues from the saved state with no re-classification and no extra LLM spend, and it works across processes and restarts. |
| **Two-pass self-consistency** instead of trusting the model's confidence | The raw confidence is ≈ 0.95 for nearly everything. Disagreement between differently framed prompts flags ambiguous items. It costs one extra call (~700 tokens). |
| **Hard rules in the gate** (P1, big SLA disagreement, ingest flags) alongside the threshold | Some cases deserve a human however confident the model is. |
| **SLA rules in PL/pgSQL, final = more urgent of LLM and rule** | Deterministic, auditable, changeable without a deploy. Large disagreements go to a human instead of being silently overridden. |
| **Audit wrapper around every node** | "No silent decisions" is enforced by construction, not by each node remembering to log. |
| **Append-only audit log, enforced twice** | Missing privileges stop the app role; a trigger stops the owner. Tested both ways. |
| **One LLM module + Pydantic schemas** | Swap providers through `.env`; the whole graph is tested with a fake model and no network. |
| **Eval inside a rolled-back transaction** | Uses the real SQL rules and team list, leaves nothing behind. The threshold sweep re-scores offline at no extra cost. |
| **uv, src layout, typed, small functions** | Reproducible installs (`uv.lock`) and readable code for a portfolio piece. |

## Limitations and what I'd do next

- **LLM confidence calibration.** The model's own confidence is close to meaningless: 0.96 on
  items it gets wrong. Two-pass agreement helps, but it is bimodal, so the threshold is barely
  a dial (0.6–0.9 changes 2 of 40 items), and it **missed vagueness** ("Help!!": both passes
  agreed at 0.95; route confidence caught it). Next: learn a calibrator (e.g. logistic
  regression on agreement, route confidence, SLA disagreement and ingest flags) from reviewer
  outcomes in `human_reviews`, or use token log-probabilities where the provider exposes them.
- **Small, synthetic eval set.** 40 held-out items give ±10–15-point confidence intervals,
  and the labels are mine. A real deployment should evaluate on historical tickets with
  agreed labels, and track drift.
- **The gate catches under half of the errors** (recall 0.47). The errors that slip through are
  low-impact (right team, priority off by one, overlapping categories), but this is not yet
  "set and forget". The override rate in `v_triage_metrics` is the production signal to watch.
- **Priority boundaries** (P3 vs P4 for access requests) are the most common miss. Better
  label guidelines, or a few-shot example per boundary, would likely help more than a bigger model.
- **Rate limits** dominate latency on free tiers. A production setup would use a paid tier
  or a queue with worker concurrency.
- **Not included:** authentication for the reviewer UI (the reviewer name is free text),
  multi-tenant isolation, PII redaction before sending tickets to an external LLM, and
  LangSmith/OpenTelemetry tracing.

## Local development

Windows dev machine, Python 3.12, PostgreSQL 17, [uv](https://docs.astral.sh/uv/).

```powershell
python -m uv sync                                   # .venv + dependencies (incl. dev tools)
copy .env.example .env                              # fill in DB URLs, LLM_* and one API key
python -m uv run python -m triage.db.bootstrap      # once, as superuser: roles + databases
python -m uv run python -m triage.db.migrate        # as triage_owner: schema, seeds, grants
python -m uv run python -m triage.data.load         # 160 sample work items
python -m uv run streamlit run app/streamlit_app.py # http://localhost:8501
```

| Task | Command |
|---|---|
| Tests (needs `TEST_DATABASE_URL`; DB name must contain "test") | `python -m uv run pytest` |
| Lint | `python -m uv run ruff check .` |
| Evaluate on the held-out set | `python -m uv run python scripts/evaluate.py` |
| Rebuild the dataset | `python -m uv run python scripts/build_dataset.py` |
| Regenerate screenshots (UI running on :8599) | `python -m uv run --group docs python scripts/screenshots.py` |

**CI** (`.github/workflows/ci.yml`) runs ruff and the full pytest suite against a PostgreSQL 17
service container. Every LLM call is mocked; the single live test skips without a key. A
second job builds the Docker image, starts the stack with `docker compose up --wait`, checks
the UI health endpoint and that migrations ran and data loaded.

**Configuration** (all from environment / `.env`; see [`.env.example`](.env.example)):
`DATABASE_URL`, `MIGRATION_DATABASE_URL`, `TEST_*`, `ADMIN_DATABASE_URL` · `LLM_PROVIDER`
(openai | anthropic | gemini | groq), `LLM_MODEL`, `LLM_TEMPERATURE`, `LLM_TIMEOUT_SECONDS`,
`LLM_MAX_ATTEMPTS`, provider API keys · `CONFIDENCE_THRESHOLD`, `PROMPT_VERSION` ·
`LOG_LEVEL`, `LOG_FORMAT`.

```
src/triage/
  config.py         typed settings (pydantic-settings)
  logs.py           structured logging
  graph/            state, builder, audit wrapper, deps
  nodes/            ingest, classify, prioritize, route, confidence_gate, human_review, finalize
  llm/              provider factory, invoke_structured, retry policy
  db/               connection, migrate, bootstrap, repository, checkpointer
  models/           Pydantic records, LLM outputs, taxonomy, review decisions
  prompts/v1/       versioned prompt templates
  eval/             runner, metrics, pricing, report
  run.py, review.py CLIs
app/                Streamlit UI (submit, review_queue, audit)
sql/                migrations 001–007
data/               work_items.jsonl (160), eval_set.jsonl (40 held out)
eval/               evaluation reports
tests/              pytest suite (fake LLM, real PostgreSQL)
docker/, Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```
