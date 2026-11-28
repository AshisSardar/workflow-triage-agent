# CLAUDE.md — Workflow Triage Agent with Human Approval

## Project
A multi-step LangGraph agent that takes incoming work items (support tickets / ops requests),
classifies them, assigns priority, routes them to a team, and sends low-confidence cases
to a human for approval. Every agent decision is logged to PostgreSQL for audit and review.

This is a portfolio project: favour clarity, typing, and testability over cleverness.

## Stack
- **Python 3.12** on a Windows dev machine, VS Code
- **Package/env manager: uv** (decided). `pyproject.toml` + `uv.lock` are the source of truth;
  no `requirements.txt`. venv lives in `.venv/`.
  - uv is installed via pip and is not on PATH yet: invoke as `python -m uv ...`
    (e.g. `python -m uv add <pkg>`, `python -m uv run pytest`).
- **LangGraph + LangChain** for the agent
- **LLM provider configurable via `.env`**: support at least one of OpenAI / Gemini / Anthropic
  behind a single factory function
- **PostgreSQL** via **psycopg 3**; **LangGraph Postgres checkpointer** for pause/resume
- **Pydantic** for all structured LLM outputs
- **Streamlit** for the reviewer UI
- **pytest** for tests; **ruff** for lint
- Code layout (uv src layout, import name `triage`):
  - `src/triage/` — `config.py`, `graph/`, `nodes/`, `llm/`, `db/`, `models/`
  - `app/` Streamlit UI · `sql/` migrations · `tests/` · `data/` sample items
- Dependencies are declared in `pyproject.toml` (dev group: pytest, ruff); no requirements.txt.

## Architecture (graph nodes)
1. **ingest** — validate and normalise the work item
2. **classify** — category + confidence (structured output)
3. **prioritize** — P1–P4 + reason (LLM, plus deterministic SLA rules)
4. **route** — target team/queue + reason
5. **confidence_gate** — decides auto-approve vs human review
6. **human_review** — pauses the graph with LangGraph `interrupt()`; resumes with the reviewer's decision
7. **finalize** — writes final assignment, marks item done

## Database (PostgreSQL, schema `triage`)
Tables:
- `work_items`
- `agent_runs`
- `agent_decisions` (audit log)
- `human_reviews`
- `teams`

The owner is a DB engineer and is comfortable owning business rules in SQL:
SLA/priority rules and audit views may live in PL/pgSQL functions and views.
Prefer putting deterministic SLA/priority logic and audit reporting there rather than in Python.

## Rules for Claude Code
- Work in **small phases**; the user gives one phase at a time. **Don't build ahead.**
- **Plan first, then implement.** Keep functions small and typed.
- **Never hardcode secrets**; read from `.env`, and keep `.env.example` updated whenever a new
  setting is introduced.
- **All LLM calls go through one module** so they can be mocked in tests.
- **Every node writes an audit row** to `triage.agent_decisions` — no silent decisions.
- **Check the installed LangGraph version's actual API** (read the installed package source /
  docs for that version) before using `interrupt`, `Command`, or the checkpointer — don't guess
  from memory.
- **After each phase:** run tests, show the output, and update the **Progress** section below.

## Commands
- Install/sync deps: `python -m uv sync`
- Add a dependency: `python -m uv add <pkg>` (dev: `python -m uv add --dev <pkg>`)
- One-time DB setup (superuser): `python -m uv run python -m triage.db.bootstrap`
- Migrate (owner): `python -m uv run python -m triage.db.migrate`
- Rebuild dataset: `python -m uv run python scripts/build_dataset.py`
- Load work items (app role): `python -m uv run python -m triage.data.load`
- Triage one item: `python -m uv run python -m triage.run --ref WI-0042`
- Review queue: `python -m uv run python -m triage.review list` / `... review resume ...`
- Reviewer UI: `python -m uv run streamlit run app/streamlit_app.py`
- Run tests: `python -m uv run pytest`
- Lint: `python -m uv run ruff check .`
- Evaluate: `python -m uv run python scripts/evaluate.py`
- Docker demo (Postgres + app, one command): `docker compose up --build` → http://localhost:8501
- README screenshots (UI on :8599): `python -m uv run --group docs python scripts/screenshots.py`
  (`--audit-item N` re-shoots only the Audit page; makes 2 real LLM calls otherwise)

### Running the reviewer UI
1. **Prerequisites** (once per machine, already done on the dev box):
   - PostgreSQL 17 service running (`Get-Service postgresql-x64-17` → Running).
   - `.env` has `DATABASE_URL` (triage_app), `MIGRATION_DATABASE_URL` (triage_owner),
     `LLM_PROVIDER`, `LLM_MODEL` and that provider's API key (dev: Groq, `openai/gpt-oss-120b`).
   - Bootstrap done, and items loaded (`python -m uv run python -m triage.data.load`).
2. **Bring the schema up to date:** `python -m uv run python -m triage.db.migrate`
   (prints `applied: nothing (up to date)` when current; also creates the checkpointer tables).
3. **Start:** `python -m uv run streamlit run app/streamlit_app.py`
   (add `--server.port 8599` if 8501 is busy). `.streamlit/config.toml` runs it headless, so no
   browser opens — go to **http://localhost:8501** yourself.
4. **Check it's up:** `Invoke-WebRequest -UseBasicParsing http://localhost:8501/_stcore/health`
   → `ok`.
5. **Use it:** *Submit* (new ticket → live node cards → assignment or review pause),
   *Review queue* (enter reviewer name in the sidebar first; Approve / Save edit / Reject —
   reject needs a comment), *Audit* (metrics + per-item decision timeline, by id or `WI-NNNN`).
   Submitting makes real LLM calls (~3k tokens/item) and writes to the dev DB.
6. **Stop:** Ctrl+C in that terminal (or stop the background task / kill the python process).
- Troubleshooting: `DatabaseConfigError` → `DATABASE_URL` missing; LLM errors on Submit →
  check key/model in `.env`; Groq 429 → rate limit, retry after a few seconds.

## Progress

### Phase 1 — Project skeleton (done, 2026-11-28)
- Folder layout created; package renamed from the uv placeholder to `triage`
  (`[tool.uv.build-backend] module-name = "triage"`).
- `config.py`: pydantic-settings `Settings` + cached `get_settings()`. Secrets are `SecretStr`.
  Env vars: `DATABASE_URL`, `LLM_PROVIDER` (openai|anthropic|gemini), `LLM_MODEL`,
  `LLM_TEMPERATURE`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`,
  `CONFIDENCE_THRESHOLD` (default 0.75).
- `llm/factory.py`: `get_llm()` builds ChatOpenAI / ChatAnthropic / ChatGoogleGenerativeAI
  (lazy imports; raises `LLMConfigError` if model or key missing). Constructor kwargs
  (`model`, `api_key`, `temperature`) verified against installed packages.
- `tests/test_smoke.py`: 10 offline tests + 1 `live` test (skips without key/model).
- Result: ruff clean; pytest 10 passed, 1 skipped (no API key in `.env` yet).
- Added Groq provider (2026-11-28): `LLM_PROVIDER=groq`, `GROQ_API_KEY`, `langchain-groq`
  (`ChatGroq(model=, api_key=, temperature=)` verified against langchain-groq 1.2.1).
- Live test passes against Groq with `LLM_MODEL=openai/gpt-oss-120b`
  (`llama-3.3-70b-versatile` returned 404 model_not_found for this account's key).
  Note: gpt-oss models on Groq don't support parallel tool calls.

### Phase 2 — Database layer (done, 2026-11-28)
- `sql/001_schema.sql`: schema `triage` — teams, work_items, agent_runs, agent_decisions,
  human_reviews, plus `sla_rules` (data-driven floors) and `schema_migrations` (created by
  the runner). Enumerations are CHECK constraints, not ENUM types.
  - Append-only guard: BEFORE UPDATE/DELETE (row) + BEFORE TRUNCATE (statement) triggers on
    `agent_decisions` raise `append-only`. FKs to it don't cascade.
  - `triage.sla_priority(category, body)` → most urgent matching rule's floor, else 'P4'.
  - Views: `v_latest_decisions`, `v_latest_runs` (helpers), `v_pending_reviews`,
    `v_decision_audit`, `v_triage_metrics`.
  - **Node output JSON contract** is documented at the top of 001 — nodes must follow it
    (classify→category/confidence, prioritize→priority, route→team_id/team,
    confidence_gate→decision/reason) or the views break.
- `002_seed_teams.sql` (6 teams + keywords), `003_seed_sla_rules.sql` (10 rules).
- `db/connection.py` (`connect()`, dict rows), `db/migrate.py` (ordered, checksummed,
  one transaction per file, `--create-db`), `db/repository.py` (typed; never commits —
  caller owns the transaction). Row models in `models/records.py`.
- `set_run_status()` derives run token/latency totals from its decisions.
- Tests: `tests/test_db.py` (26, marker `db`) against `TEST_DATABASE_URL`; conftest refuses
  any DB whose name lacks "test", drops/rebuilds schema once per session, rolls back per test.
- DBs: `triage` (dev) and `triage_test` created and migrated on local PostgreSQL 17.
- **Role split (2026-11-28)** — two non-superuser LOGIN roles:
  - `triage_owner` owns both DBs and every object in `triage`; used by migrations and the
    pytest schema rebuild (`MIGRATION_DATABASE_URL`, `TEST_MIGRATION_DATABASE_URL`).
  - `triage_app` is the runtime role (`DATABASE_URL`, `TEST_DATABASE_URL`); owns nothing.
    Grants in `sql/004_app_privileges.sql`: SELECT everywhere; INSERT+UPDATE on work_items,
    agent_runs; INSERT only on agent_decisions, human_reviews; EXECUTE on sla_priority.
    teams/sla_rules are read-only config. Default privileges give it SELECT on future tables;
    **any new table that the app must write needs an explicit GRANT in its migration.**
  - Audit log is append-only twice: no privilege for the app, and the trigger for the owner.
  - `python -m triage.db.bootstrap` (superuser via `ADMIN_DATABASE_URL`, one-time, idempotent):
    creates/syncs both roles, creates or re-owns the DBs, `REASSIGN OWNED BY triage_app`,
    restricts CONNECT to the two roles, writes the MIGRATION_* URLs to `.env` if missing.
  - `migrate` now defaults to `MIGRATION_DATABASE_URL`; `--create-db` removed (bootstrap's job).
  - Future: the LangGraph Postgres checkpointer creates its own tables — run its setup as
    the owner and grant the app what it needs, don't give the app CREATE.
- Result after split: ruff clean; pytest 55 passed (adds app-denied, owner-trigger, and
  cannot-disable-trigger tests).

### Phase 3 — Data (done, 2026-11-28)
- **Label vocabulary** in `models/taxonomy.py` (single source for dataset, agent outputs, eval):
  categories incident | performance | service_request | access_request | account_issue |
  change_request | billing_inquiry | security | question; priorities P1–P4; the 6 team names.
  Priority meaning: P1 business down / many users / active security incident; P2 major
  degradation or critical person/process blocked with a deadline; P3 single user/team,
  workaround; P4 request/question/no current impact.
- **Dataset source of truth: `scripts/build_dataset.py`** (tickets as Python data, seeded,
  deterministic). Edit tickets there and re-run; never hand-edit the JSONL.
  → `data/work_items.jsonl` (160, 19% hard) and `data/eval_set.jsonl` (40 held out, 35% hard;
  covers every category, team, priority and hard type). Record schema: `models/dataset.py`.
  - Hard types: vague, multi_issue (primary label = most urgent/blocking issue, other in
    `secondary_labels`), misleading_keywords, non_english (de/es/fr/Hinglish), very_short.
  - `expected_review: true` = the confidence gate *should* send it to a human (eval target).
  - Misleading-keyword items deliberately trip `sla_priority` (e.g. "planned outage" → floor
    P1, truth P3/P4): the prioritize node must be able to argue against the rule, with reason.
- `sql/005_work_item_external_ref.sql`: `work_items.external_ref text UNIQUE`.
  `repo.insert_work_item_if_new()` (ON CONFLICT DO NOTHING); `NewWorkItem` takes optional
  `external_ref`, `created_at`.
- **Loader** `python -m triage.data.load [--file …] [--dry-run]`: validates every line, inserts
  as triage_app in one transaction, idempotent. Labels are never written to the DB.
  Dev DB loaded with the 160 main items; the eval set is NOT loaded (eval phase does that).
- Tests `tests/test_dataset.py`: sizes, disjoint split + no text leakage, hard share, eval
  coverage, team balance; **DB-checked: every non-trap label is at least as urgent as the
  SLA floor**, and ≥8 traps really trip the rules; loader insert/skip/field preservation.
- Result: ruff clean; pytest 67 passed.

### Phase 4 — Graph, no human review (done, 2026-11-28)
- Verified against installed langgraph 1.2.24 / langchain-core 1.8.5 / langchain-groq 1.2.1:
  `StateGraph(state)`, `add_node`, `add_edge(START|END)`, `compile(checkpointer=)`;
  `ChatGroq.with_structured_output(schema, method='function_calling' (default), include_raw=)`.
- Graph (`graph/builder.py`): START → ingest → classify → prioritize → route →
  confidence_gate → finalize → END. State `graph/state.py` (TypedDict; `work_item` is a
  `TicketInput` model). Deps (conn, llm, model_name, prompt_version) are closed over via
  `TriageDeps`, not put in state.
- **Audit:** every node is wrapped by `graph/audit.py::audited_node`, which writes exactly one
  `agent_decisions` row per execution (input = state snapshot, output, confidence, reasoning,
  latency, tokens, model/prompt_version for LLM nodes). A failing node writes an error row
  (`{"error", "message"}`) and re-raises; the run is marked failed and the item reset to new.
- **LLM boundary:** `llm/structured.py::invoke_structured` is the only LLM call site
  (`with_structured_output(schema, include_raw=True)` → parsed + `usage_metadata.total_tokens`).
  Output schemas in `models/outputs.py` (category/priority/team + confidence + reasoning).
  Tests use `tests/fakes.py::FakeStructuredLLM`.
- prioritize: final = more urgent of LLM priority and `triage.sla_priority()`; output records
  `llm_priority`, `sla_floor`, `sla_override`. route: team list rendered from `triage.teams`.
  confidence_gate: pass-through (`auto_approve`).
- Prompts: `src/triage/prompts/v1/{classify,prioritize,route}.md` (`---system---`/`---user---`,
  `$placeholders`); `PROMPT_VERSION` setting (default v1).
- CLI: `python -m triage.run --item-id N | --ref WI-NNNN` (autocommit, so audit rows persist).
- Tests `tests/test_graph.py` (14): end-to-end one-row-per-node, output contract + audit view,
  SLA override, LLM-more-urgent kept, team list in route prompt, failure path, helpers.
- Live run (Groq gpt-oss-120b) on WI-0010, WI-0037, WI-0103: all 6 rows per run, ~2.2–2.5k
  tokens and ~2.3–3.1 s per item. Observations for later phases:
  - WI-0037 "Outage numbers for Q3" (truth question/P4): LLM said P4, SLA floor forced P1 —
    the hard "max(LLM, SLA)" rule is wrong on keyword traps (by design of the dataset).
  - WI-0010 backups failing due to full disk (truth Database): routed Infra (conf 0.78) with a
    defensible reason — label is arguably ambiguous.
- Result: ruff clean; pytest 81 passed.

### Phase 5 — Human-in-the-loop (done, 2026-11-28)
- Verified against installed langgraph 1.2.24 / langgraph-checkpoint 4.3.2 /
  langgraph-checkpoint-postgres 3.2.1: `interrupt(value)`, `Command(resume=...)`,
  `graph.get_state(config).interrupts[0].value`, `PostgresSaver(conn, serde=).setup()`.
  **`GraphInterrupt` subclasses `Exception`** → `audited_node` re-raises `GraphBubbleUp`
  without writing a row (the node re-runs on resume and is audited then).
- **Two-pass classify:** second call with a differently framed prompt
  (`prompts/v1/classify_check.md`: state the reporter's need first, categories reordered),
  same model/temperature. Agree → confidence = min of the two; disagree → min × 0.5
  (`DISAGREEMENT_PENALTY`). Both answers in the single classify audit row
  (`check_category`, `check_confidence`, `agreement`, `llm_confidence`).
- **confidence_gate** (`review_reasons()`): category conf < threshold (names the disagreeing
  categories), route conf < threshold, final P1, SLA floor ≥2 levels more urgent than LLM
  (floor P4 = "no rule", never a disagreement), any ingest flag (`missing_title`,
  `missing_body`, `missing_reporter`, `very_short`, `truncated`). Reasons in
  `state.review_reasons` and the gate row; review → item `pending_review`.
- **human_review:** `interrupt(payload)` (item, proposal, confidences, reasons); nothing with
  side effects before it. On resume validates `ReviewDecision` (`models/review.py`), writes
  `human_reviews` (original = agent proposal, corrected = changed fields only) + audit row.
  **finalize:** assigned (human or agent values, `decided_by`) or rejected (final fields NULL).
- **Checkpointer:** `sql/006` creates schema `langgraph` (owner triage_owner; app has DML via
  default privileges, no CREATE) and `v_manual_queue`. `migrate` runs `PostgresSaver.setup()`
  as owner with `search_path=langgraph`. `db/checkpointer.py`: own autocommit connection,
  serializer allowlist `[TicketInput]` (add any new class stored in state!).
- **Runs:** `run_item(..., checkpointer=)` → status `awaiting_review` when paused.
  `review.resume_run(thread_id, action, corrected_fields, reviewer, comment, conn=,
  checkpointer=)` validates before touching the graph; a failing resume leaves the run
  `awaiting_review` (retryable). CLI: `python -m triage.review list | resume --thread-id …
  --action approve|edit|reject [--set field=value] --reviewer … [--comment …]`.
- Tests `tests/test_human_review.py` (+ `tests/pause_worker.py` subprocess): gate rules,
  disagreement math, ingest flags, decision validation, pause, disagreement → review, P1 →
  review, approve, reject → manual queue, resume validation/idempotency, and **pause in a
  separate process → resume (edit) in a fresh one: final assignment = correction, audit shows
  agent proposal + override**.
- Live (Groq): WI-0070 "Prod down for patching tonight?" paused (P1 + SLA disagrees by 3) →
  edit P4 → assigned question/P4/Infra. WI-0063 "Help!!" paused (route conf 0.55) → reject →
  manual queue. Each step a separate process. Note: both classify passes agreed at 0.95 on
  the vague "Help!!" — self-consistency doesn't catch vagueness; route confidence did.
- Result: ruff clean; pytest 102 passed.

### Phase 6 — Streamlit reviewer UI (done, 2026-11-28)
- Verified against installed streamlit 1.67.0: `st.navigation`/`st.Page`, `st.status`,
  forms with several `form_submit_button`s (keys), `st.html`, `AppTest`. LangGraph
  `stream(stream_mode="updates")` yields `{node: update}` per node and `__interrupt__` on pause.
- `app/streamlit_app.py` (entry, navigation, theme) + pages `submit.py`, `review_queue.py`,
  `audit.py`; `app/components.py` = CSS + HTML render helpers + short-lived connections
  (`ui.db()`, `ui.checkpointer()`); `.streamlit/config.toml` (light theme, usage stats off).
  Run: `python -m uv run streamlit run app/streamlit_app.py`.
- Thin UI: pages only call `repo.*`, `run_item`, `resume_run`, `diff_corrections`.
  **All ticket/LLM text is `html.escape`d** before `st.html` (tickets are untrusted input).
- Live node display: `run_item(..., on_node=cb)` / `resume_run(..., on_node=cb)`; `settle()`
  now uses `graph.stream(..., stream_mode="updates")` and calls `cb(node_name, run)` after
  each node (its audit row already exists, the page renders it).
- `sql/007_views_for_ui.sql`: `v_pending_reviews` += external_ref, priority/route confidence,
  `review_reasons` (jsonb), llm_priority, sla_floor, category_check, category_reason;
  `v_triage_metrics` += avg_latency_ms, avg_tokens (columns appended, CREATE OR REPLACE).
- Repository: `find_work_item` (id or WI-ref), `get_decision_audit`, `list_triage_metrics`,
  `get_metrics_summary`; models `DecisionAudit` (with `.timeline()`), `TriageMetrics`,
  `MetricsSummary`.
- Review page: reviewer name in sidebar (required); Approve / Save edit (only changed
  dropdowns are sent) / Reject (comment required). Errors from `ReviewError` shown inline.
- Test seam: `st.session_state["llm_override"]` replaces the configured LLM (AppTest only).
- Tests `tests/test_app.py` (12, AppTest on the test DB via DATABASE_URL override): submit
  renders every node + assigns, title required, queue renders proposal/reasons and escapes
  ticket HTML, approve, edit applies dropdowns (human_reviews.corrected = changed fields),
  no-op edit refused, reject needs comment, reviewer required, audit metrics + timeline,
  unknown item, entry script navigation.
- Live: server healthy on :8599; Submit page driven with real Groq → all 6 node cards,
  assigned Network incident/P2, 3,001 tokens, 3.4 s.
- Result: ruff clean; pytest 114 passed.

### Phase 7 — Evaluation (done, 2026-11-28)
- `scripts/evaluate.py` (thin CLI) over `src/triage/eval/`: `runner.py` (runs the real graph per
  item inside `conn.transaction(force_rollback=True)` + `InMemorySaver(serde=SERDE)`, so the DB is
  untouched; `UsageMeter` wraps the LLM to count input/output tokens; 429 → backoff + retry),
  `metrics.py` (pure), `pricing.py` (gpt-oss-120b $0.15/$0.60 per 1M, Groq models page,
  2026-11-28), `report.py`. Gate re-scored offline per threshold (no extra LLM calls).
  Output: `eval/results_<date>.md` + `.jsonl` predictions.
- Tests `tests/test_eval.py` (13). Suite: 127 passed.
- **Run 2026-11-28 (40 held-out, gpt-oss-120b, v1, 0 failures):** routing 100%, category 88%,
  priority 75% exact / 95% ±1 (LLM alone 78%), all-three 62%; auto-approved 70% at 0.75 with
  71% accuracy; gate caught 47% of wrong items; 2,907 tokens/item; ~$0.69 per 1,000 items.
  Threshold 0.6–0.9 changes only 2 items (confidence is bimodal: ~0.96 when passes agree,
  ≤0.55 when they disagree). Slipped errors: access_request P3-vs-P4 (3), billing category
  overlap (3), priority ±1 (2) — all routed correctly. Avg latency 14.8 s is inflated by Groq
  rate limiting (first items ~3 s); 429s were not logged.
- Interview guide (Claude Docs): https://claude.ai/artifact/9x11M72yD4gU3jW4a71eNb
- Result: ruff clean; pytest 127 passed.
- `DATABASE_URL` stays optional in Settings; `db.connection.database_url()` raises
  `DatabaseConfigError` when it's needed and missing.

### Phase 8 — Production polish (done, 2026-11-28)
- **Repo review:** no unused functions/classes (ruff ARG/F + reference scan). Fixed: dead
  `LANGSMITH_*` in `.env.example` (nothing read them) → removed; bootstrap rewrote `.env`
  unconditionally and crashed without one → now writes MIGRATION_* keys only when not
  configured (env or .env) and creates the file if needed; eval's private 429 loop folded
  into the shared retry policy; stale Phase 7 test count; README "work in progress".
- **Retries/timeouts:** `llm/retry.py` `RetryPolicy(max_attempts, base_delay, max_delay,
  sleep)` — the only retry layer. Provider SDK retries are 0 and `timeout=LLM_TIMEOUT_SECONDS`
  (kwargs verified in langchain-openai/anthropic/google-genai/groq: all accept `timeout`,
  `max_retries`). Retries: 429 (honours retry-after), 5xx, timeouts/connection errors, and
  `LLMOutputError` (unparseable structured output). `invoke_structured(..., retry=)` default
  is single attempt; nodes pass `deps.retry`; `run_item(retry=None)` → settings policy
  (`LLM_MAX_ATTEMPTS`, default 3). Eval: `EvalConfig.retry_policy()` 7 attempts, 10 s→90 s.
  Retries stay inside one node → still one audit row per node.
- **Structured logging:** `triage/logs.py` (`log_event`, JSON/text formatters,
  `configure_logging` idempotent, `configure_from_settings`); `LOG_LEVEL`, `LOG_FORMAT`.
  Events: node_completed / node_failed (audit wrapper), llm_retry, run_settled / run_failed.
  Configured in triage.run, triage.review, Streamlit entry; eval script at WARNING.
- **Docker:** `Dockerfile` (python:3.12-slim, uv 0.13.10, non-root, healthcheck),
  `docker/entrypoint.sh` (bootstrap → migrate → load → streamlit on 0.0.0.0), compose with
  postgres:17 (host port 5433) — compose only interpolates LLM_* / keys from `.env`, DB URLs
  are set in compose. Docker isn't installed on the dev box: the stack is verified in CI.
- **CI** `.github/workflows/ci.yml`: job 1 ruff + bootstrap + pytest against a postgres:17
  service (no API key → live test skips); job 2 `docker compose up --wait`, health endpoint,
  ≥160 work items loaded.
- **README:** problem, Mermaid architecture / graph / sequence / ER diagrams, gate rules,
  real screenshots (`docs/screenshots/`, via Playwright driving installed Edge; `docs`
  dependency group), eval with Wilson CIs, gate confusion matrix (P 0.58 / R 0.47),
  calibration (Brier 0.092, ECE 0.059), design decisions, limitations.
- Audit page shows avg latency in seconds (ms value was truncated in the metric tile).
- Author email in pyproject + repo-local git `user.email` = GitHub noreply (public repo).
- Result: ruff clean; pytest 149 passed.
