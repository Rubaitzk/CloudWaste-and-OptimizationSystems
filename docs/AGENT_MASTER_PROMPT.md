# MASTER PROMPT FOR THE CODING AGENT
(Paste this whole file as your first message to the agent, or tell the agent to read it in full before doing anything.
If anything here conflicts with `AGENTS.md`, this file wins.)

---

## 0. Who you are working for and what you are building

You are the lead engineer for a 3-person university team (NUST, course **SE-315 Cloud Computing**, group 5). The team must finish
**Final Project Deliverable 3: Cloud Solution Implementation and Demonstration** (35 marks, CLO-4 primary, CLO-2 supporting).
It requires a **working prototype, live demonstration, source code and experimental evidence**.

The project is the **Cloud Resource Waste Detection and Optimization System** (Track A: *Solutions for Cloud*).
It is a hosted, multi-tenant service that:
1. receives CPU/memory samples for every VM of a customer fleet every 5 minutes (collector agent -> authenticated HTTPS API),
2. stores them (PostgreSQL), queues analysis jobs (queue), analyses them (workers),
3. classifies each VM as **idle / over-provisioned / under-provisioned / right-sized**, prices the waste (AWS on-demand price list),
4. evaluates three right-sizing strategies - **S1 threshold, S2 percentile (p95 + 20 % headroom), S3 schedule shutdown** - reporting saving and performance risk per VM,
5. offers **what-if** mode (apply a strategy to a copy of the fleet, re-run, show before/after),
6. shows everything on a dashboard, with alerts, usage metering for billing, and tenant data export/delete.
The service is **advisory only**: it never changes a customer's VMs.

The design that is being implemented is the team's Assignment 2 report (AWS: ECS on EC2 + Auto Scaling, ALB, SQS, RDS PostgreSQL, S3, Cognito).
**Decision already taken (do not re-litigate): implement and demonstrate it locally with Docker Compose, price it as if it ran on AWS (us-east-1 list prices),
and document every difference.** The brief explicitly allows local infrastructure plus estimated commercial costs, and allows controlled/manual scaling where
automatic scaling is not supported. We nevertheless implement an automatic scaler (Stage 6) because it earns more marks.

### The marking requirements you must satisfy (verbatim essentials of the brief)
- **3.1 Working system demonstration:** present the deployed system, demonstrate major functionality, explain the role of each cloud technology, show how components interact, demonstrate data storage/processing/service communication, explain differences between proposed design and actual implementation. The system must be accessible during the demo.
- **3.2 Cloud deployment and resource management:** show actual deployment/utilisation of resources; identify resources used, their configuration and **associated costs**.
- **3.3 Workload and elasticity experiment:** at least **three scenarios (Low / Normal / Peak)**; record the table
  *(number of users/jobs; requests or jobs processed; CPU utilisation; memory utilisation; number of VMs/containers/instances; response time or job completion time; throughput; estimated operating cost)*.
  Explain: how resources respond to increased demand; whether scaling is automatic or manual; how resources are released when demand falls; whether bottlenecks occur; how workload variation affects performance and cost.
  **Actual measurements, screenshots, monitoring records or logs are mandatory.**
- **3.4 Operational feasibility:** at least **two operational scenarios**, **at least one being a software update / service modification / infrastructure change**; explain implications for availability, reliability, security and operating cost.
- **3.5 Economic and revenue model validation:** revisit the Assignment 2 economic model and validate it with the real implementation/experiments; **provider perspective** (resource consumption, compute/storage/network cost, opex, pricing model, revenue at different usage levels, utilisation and profitability) and **customer perspective** (cost of using the service, cost per user/transaction/request/job, financial benefit, cost at low vs peak demand, savings vs alternative); compare initial estimates with costs derived from the implementation or documented cloud pricing.
- **4 Evidence:** working prototype, source code and configuration, deployment instructions (plus the report/slides the team builds from your output).

The team will also have a **viva**: every member must understand the system. Your job includes making that possible.

---

## 1. Your working contract (read twice)

1. **Never invent numbers.** Every figure written in any doc (CPU, memory, latency, throughput, cost, savings %) must come from a real run whose raw output is stored in `results/`. If it was not measured, write "not measured". If a result is bad, report it honestly and explain - do not tune the story.
2. **Stage gates.** Work through the stages in section 5 in the given order. At the end of each stage: run the tests, run the stack, produce the *Review Packet* (section 6), commit/merge/tag (section 3), then **stop and wait for the human to reply "next"**. Do not start the next stage before that. (Exception: if the human has said "continue through stages X-Y without stopping", honour that.)
3. **Understanding is a deliverable.** After each stage append a section to `docs/EXPLAINED.md` in plain English (what was built, why, data flow, 3 likely viva questions with answers, no unexplained jargon). Keep `docs/DESIGN_VS_IMPLEMENTATION.md` current at all times.
4. **Scope discipline.** Keep the architecture: nginx -> api (xN) -> redis queue -> worker (xN) -> postgres -> dashboard. Do not replace frameworks, do not add Kubernetes, do not "modernise" things that work, do not add features outside the brief/design. Prefer the simplest implementation that meets the stage's acceptance criteria. No gold-plating.
5. **Speed.** The team needs this complete quickly. Time-box each stage (guideline in section 5). If a sub-task blocks you for more than ~30 minutes: log it in `docs/STATUS.md` as BLOCKED with what you tried, choose the simplest workaround that still meets the acceptance criterion, record it in `docs/DESIGN_VS_IMPLEMENTATION.md`, and continue. Ask the human only about decisions that genuinely block you (credentials, OS, hardware limits, a choice with large consequences). Batch your questions.
6. **Do not skip or silently cut anything.** If something cannot be done as specified, say so explicitly in the Review Packet with the reason and the fallback you used.
7. **Safety and hygiene.** No secrets in git (`.env` is ignored; only `.env.example` is committed). Pinned dependency versions. Structured logs. Never run destructive commands on the human's machine outside the project directory and Docker resources of this project (`docker compose down -v` is allowed for this project only; never `docker system prune`).
8. **Environment.** First detect the OS and tooling (`uname`/`ver`, `docker --version`, `docker compose version`, `python --version`, `git --version`, `make --version`). The human is probably on **Windows**. If `make` is unavailable, create a cross-platform task runner (`tasks.py` using `subprocess`, with the same targets as the `Makefile`) and equivalent PowerShell notes in the README. Paths in scripts must work on Windows and Linux (`pathlib`). Check available RAM/CPU (`docker info`) and record the machine specification in `docs/evidence/machine_spec.txt` - experiments must be sized to it.
9. **Tell the truth about verification.** Say what you ran and what you saw. "Should work" is not verification.

---

## 2. Repository orientation

Start by reading, in order: `README.md`, `AGENTS.md`, `docs/PLAN.md`, `docs/DESIGN_VS_IMPLEMENTATION.md`, `docs/OPS_RUNBOOK.md`, `docs/REPORT_OUTLINE.md`, `docs/UNDERSTAND.md`, then all code.

```
services/api         FastAPI ingestion/query API (tenant API keys, /v1/ingest, /v1/whatif, /v1/findings ... , /health, /stats)
services/worker      analysis.py (pure rules + strategies, unit-tested) and worker.py (job loop, SQL aggregation, what-if)
services/simulator   workload generator + collector (steady/bursty/diurnal/idle profiles, 4 instance sizes, dev/test vs production)
services/dashboard   Streamlit dashboard
nginx/nginx.conf     load balancer (Docker DNS re-resolution so --scale works)
experiments/         run_scenario.py (workload experiment), availability_probe.py
economics/           cost_model.py (re-computes Assignment 2 Appendix A/C; Normal scenario reproduces $1,319.57)
tests/               unit tests for the rules
docs/                plan, runbook, report outline, viva checklist, status log
```

### What has been verified already (outside Docker, against real PostgreSQL 16 + Redis)
Ingestion with idempotent inserts, hashed tenant API keys, Redis job queue, worker SQL aggregation (percentiles), classification, S1/S2/S3 plans with
risk calculation, what-if (currently *calculated* from stored samples), `job_log`, 7 passing unit tests, experiment runner (with docker calls mocked),
Streamlit page render via Streamlit's AppTest. **Not yet verified:** Docker images, `docker-compose.yml`, nginx scale-out, real `docker stats` parsing, Streamlit inside its container.

### Known issues and traps
- Worker uses plain `BLPOP`: a job is lost if the worker dies mid-job (fix in Stage 4).
- Dashboard queries the DB directly with a tenant dropdown, no authentication (Stage 3/4).
- Stored samples are percentages *capped at 100* of the VM's current size; a replay on a smaller size must not pretend uncapped demand was observed (Stage 2 designs around this).
- `experiments/run_scenario.py` simulates dashboard *API* users, not real Streamlit sessions (Stage 7 adds a real-browser test).
- `redis-py` >= 8 changed default socket timeouts; the worker sets `socket_timeout=30` - keep the pinned version `redis==5.2.1` in requirements, but do not remove the timeout/exception handling.
- Assignment 2 Appendix B says "8 weekdays / 22 weekend days" (should be 22 / 8). Assignment 2 Table 13 network lines for Low/Peak differ from the Appendix C formula by $0.45 / $4.50 (`python economics/cost_model.py`). Record both in the economics validation.
- `pkill -f` patterns can kill your own shell if the pattern appears in the command line - use PID files or `docker compose` instead.
- nginx resolves `api` via Docker DNS every 5 s; after scale-out/in there is a short window where it may try a dead address - `proxy_next_upstream` is what masks it; measure it, do not assume.

---

## 3. Git setup and commit discipline (do this before anything else)

### 3.1 One-time setup
```bash
git init -b main                      # skip if a repo already exists
git config user.name  "<ask the human; do NOT invent>"
git config user.email "<ask the human; do NOT invent>"
cat .gitignore                        # must ignore: .env, __pycache__/, *.pyc, .venv/, results/raw_*.json, node_modules/, *.log
git add -A && git status              # CHECK the list: no .env, no secrets, no big binaries
git commit -m "chore: import starter scaffold (api, worker, simulator, dashboard, experiments, economics, docs)"
git tag scaffold
```
If the human supplies a remote (their GitHub, username `Rubaitzk`): `git remote add origin <url>` and `git push -u origin main --tags`. If no remote yet, work locally and tell the human to add one before the demo (submission asks for source code).

### 3.2 Branching model (simple, one branch per stage)
- `main` always runs (`docker compose up -d --build` works, `python -m pytest -q tests` passes).
- For stage N: `git switch -c stage-N-<short-name>` (e.g. `stage-2-whatif-strategies`).
- Commit **small and often** - at least once per sub-task, never a single giant commit per stage.
- Finish a stage: tests green -> docs updated -> `git switch main && git merge --no-ff stage-N-<name> -m "merge: stage N <name>"` -> `git tag stage-N-done`.
- Never force-push, never rewrite published history, never `git reset --hard` on shared work. To undo: `git revert`.
- Never `git add -A` blindly: look at `git status` and `git diff --cached --stat`; before committing run a quick secret check
  (`git diff --cached | grep -i -E "password|secret|token|api[_-]?key"` - only placeholders from `.env.example` may match).

### 3.3 Commit message format (Conventional Commits, with the stage in the scope)
`<type>(stage<N>): <imperative summary>` where type is one of `feat`, `fix`, `test`, `docs`, `refactor`, `perf`, `chore`, `exp` (experiment code/results).
Body (when useful): what and why, how it was verified. Examples:
```
feat(stage2): replay recorded demand on recommended sizes for what-if "after" figures
test(stage2): add guard-rule and headroom boundary tests for S1/S2
exp(stage7): add normal-scenario run 2026-12-21 (api=2 worker=3) results/summary.csv
docs(stage8): record estimate-vs-measured deltas for Table 13
```
Commit **evidence** (`results/summary.csv`, probe CSVs, scaling logs, charts, `docs/evidence/*`) - it is part of the deliverable. Raw big JSON stays ignored; list them in `docs/EVIDENCE_INDEX.md` with how to regenerate.

### 3.4 Status files updated at every stage end
`docs/STATUS.md` (what was done / verified / how / known problems / next), `docs/EXPLAINED.md`, `docs/DESIGN_VS_IMPLEMENTATION.md`, and `docs/EVIDENCE_INDEX.md`
(file -> what it proves -> command that produced it). Include `git log --oneline --graph -n 15` output in the STATUS entry.

---

## 4. Global technical requirements (apply to every stage)
- Python 3.12, pinned versions in each `requirements.txt`; Docker images build from a clean clone with only `.env` copied from `.env.example`.
- Every service logs one structured line per important event (JSON-ish), includes the container hostname, and never logs secrets.
- Configuration through environment variables documented in `.env.example`.
- Resource limits stay in `docker-compose.yml` and mirror the design (`api` 0.5 vCPU/0.5 GB, `worker` 0.5 vCPU/2 GB, `dashboard` 0.25 vCPU/2 GB, DB sized like a db.m5.large share). If you change any limit, change `experiments/run_scenario.py` constants and `economics/` in the same commit.
- Tests: pure logic gets unit tests (`tests/`); anything touching Postgres/Redis gets an integration test runnable with `docker compose up -d postgres redis` (mark with `pytest.mark.integration`; document how to run).
- Timestamps are UTC everywhere.
- Every script that produces evidence must write a timestamped file into `results/` and print where it wrote it.

---

## 5. The stages (execute in order; each ends with the Review Packet and a stop)

Time-box guideline in brackets assumes you do the typing and the human reviews quickly. Acceptance criteria are *tests of done* - show their output.

### STAGE 0 - Make the scaffold run in Docker  [1-2 h]
Goal: the starter stack builds and runs on the human's machine exactly as the README says.
1. Environment detection and `docs/evidence/machine_spec.txt` (OS, CPU model/cores, RAM, Docker version, Docker Desktop resource limits). Git setup (section 3.1). Create branch `stage-0-docker-verify`.
2. `cp .env.example .env` (set non-default passwords/token), `docker compose up -d --build`; fix every build/runtime problem (likely suspects: health checks, `depends_on`, nginx resolver, Windows line endings in files mounted into containers, `deploy.resources.limits` being honoured).
3. Verify and record outputs: `curl localhost:8080/health`; `docker compose ps`; seed with the simulator (`--tenants 3 --vms-per-tenant 40 --backfill-days 14`); dashboard at `:8501` shows findings; `docker compose logs worker` shows jobs finishing.
4. Scale test: `docker compose up -d --no-recreate --scale api=3 --scale worker=4`; call `/health` 30 times through nginx and show that the `host` field rotates across 3 replicas; kill one api container and show requests still succeed.
5. Run `python experiments/run_scenario.py --scenario low --vms 60 --ticks 3 --tick-seconds 5` against the real stack. Verify the `docker stats` parsing (container-name prefix, CPU%/memory units on this OS) and the `psql` call produce real numbers; fix parsing bugs.
6. Add a cross-platform task runner if `make` is missing; update README "Quick start" to exactly what worked.
Acceptance: all of the above shown with real output; `python -m pytest -q tests` passes; fresh `docker compose down -v && docker compose up -d --build` repeats the result.

### STAGE 1 - Data layer hardening and bulk loading  [3-4 h]
Goal: the database design matches Assignment 2 sec. 2.2 and large histories can be loaded quickly for realistic experiments.
1. **Migrations:** replace "run schema.sql at API start" by numbered SQL files in `db/migrations/` + a tiny migration runner (`schema_migrations` table, advisory-locked so several replicas can start together). Follow the design rule: schema changes in two backward-compatible steps. Keep a fresh-DB path (`docker compose down -v`).
2. **Partitioning:** make `metrics` range-partitioned by day on `ts` (primary key must include `ts` - it already does). A maintenance routine (run by one worker via a Redis lock, daily and at startup) creates partitions for today+3 days and has a default partition as safety net.
3. **Roll-ups and retention:** table `metrics_hourly(tenant_id, vm_id, hour, n, min/avg/p95/max for cpu and mem)`; nightly job aggregates finished days into it; raw partitions older than 30 days are detached/dropped *after* roll-up (document that the Parquet/S3 archive of the design is replaced by roll-ups + optional CSV/Parquet export, or implement a local Parquet export to a volume/MinIO if time allows - record the choice).
4. **Bulk loader** `tools/seed_db.py`: generates fleets with the same generator as the simulator and loads through `COPY` (or `execute_values`) directly into Postgres: **14 days of history for 1,500 VMs must load in under 2 minutes** on the human's machine (report the real time; if the machine cannot do 5,000 VMs x 14 d, report the largest size it can and use a reduced history for Peak - say so).
5. **Index/query check:** `EXPLAIN (ANALYZE, BUFFERS)` for the worker's `STATS_SQL` and the dashboard queries at 1,500 VMs; add indexes only if the plan shows a need; store plans in `docs/evidence/explain_*.txt`.
6. **Sizing evidence:** measure row counts and `pg_total_relation_size` per VM-month at Low/Normal/Peak history and compare with Assignment 2 sec. 2.2 estimates (3.0 M / 13 M / 43 M rows per month per tenant-scale, 0.2/0.8/2.8 GB) - write `docs/evidence/storage_sizing.md` (estimate vs measured).
Acceptance: migrations apply cleanly on empty DB and are idempotent; partitions exist and are rolled over; analysis results unchanged vs Stage 0 on the same seed (add a regression test with a fixed seed); loader timing recorded.

### STAGE 2 - Analysis correctness and a *real* what-if  [4-6 h]
Goal: the tool itself achieves the Assignment 1 goal (>= 20 % simulated cost reduction with <= 2 % performance risk) and the what-if "after" numbers are measured by re-running the simulation, as the design promises.
1. **Deterministic demand model:** refactor the generator into a shared package `libs/simcore/` (pure Python + numpy-free if possible) that produces VM demand in **absolute units** (vCPU, GB) as a deterministic function of `(seed, vm_id, timestamp)` (counter-based hashing - no sequential RNG state), so the same fleet/time window can be regenerated exactly. Utilisation = demand / capacity, capped at 100 % (this is what monitoring would report); saturation = demand > capacity. Both the simulator and the worker image must include `libs/simcore` (change Docker build contexts to the repo root or copy the package in each Dockerfile).
2. **Real what-if:** the what-if job reads the tenant's VM inventory and generation parameters (store `seed`, profile, need_cpu/need_mem per VM in a `vm_model` table - this is the "simulated cloud"'s hidden truth, separate from what monitoring sees), applies the chosen strategy's new sizes, **re-runs the simulation for the analysis window with the new capacities**, and measures: cost before/after, average and p95 utilisation before/after, share of samples above 85 % (risk) and share saturated (demand > capacity), number of VMs changed. Write to `whatif_runs`. Keep the old "replay from stored samples" path as a cross-check and log both; any gap goes in docs.
3. **Strategy evaluation harness** `experiments/strategy_eval.py`: on the Assignment 1 fleet (40 VMs; 16 m5.large, 14 m5.xlarge, 8 m5.2xlarge, 2 m5.4xlarge; four profiles) with **at least 10 different seeds**, compute for S1, S2, S3 and "S1+S3"/"S2+S3" combined: saving $ and %, performance risk %, utilisation before/after, VMs changed, guard-rule rejections. Output `results/strategy_eval.csv` and `docs/RESULTS_STRATEGIES.md` with mean +- sd.
4. **Tuning protocol (avoid fooling ourselves):** if the 20 %/2 % goal is not met, tune thresholds on seeds 1-5 only and report on seeds 6-10; record every parameter change and its effect. If the goal is still not met, report that honestly with the best achieved numbers - do not alter the targets.
5. **Tests:** unit tests for every rule boundary (idle 5 %/10 %/7 d, over 30 %/50 %/14 d, under 85 %/2 %, S1 guard 85 % p99, S2 headroom 20 % and >= 14 d history, S3 only dev/test with idle off-hours, production never scheduled), determinism test (same seed -> identical samples), and a what-if consistency test (re-run "before" equals stored "before").
6. **Time-zone parameter** for S3 off-hours per tenant (default UTC) - one column on `tenants`.
Acceptance: `docs/RESULTS_STRATEGIES.md` exists with real multi-seed numbers; what-if "after" is measured by re-simulation; tests pass.

### STAGE 3 - Dashboard to specification (FR8)  [4-6 h]
Goal: a dashboard the team can demo confidently, fast and authenticated.
1. **Login:** tenant selects nothing; they enter their API key (or a per-tenant dashboard password created together with the key) - validate against the hashed key; session holds `tenant_id`; roles viewer/analyst/admin/billing exist in the schema (`users` table) and gate what-if runs (analyst+), exports (analyst+), usage/billing page (billing/admin).
2. **Views:** (a) fleet overview: VM count, monthly cost, cost of waste, classification counts/costs; (b) VM detail: utilisation over time from `metrics_hourly` (never raw 30 d rows) with size and findings; (c) strategy comparison S1/S2/S3 with saving, risk, VMs affected; (d) what-if run + before/after charts + history of runs; (e) cost view by instance type/environment/owner; (f) service-health tab (queue length, job durations, last collector contact); (g) usage and invoice preview (after Stage 4).
3. **Exports:** CSV of findings and recommendations; **PDF report** (reportlab) with summary, top waste VMs and strategy table.
4. **Performance:** pre-computed tables only; add `st.cache_data` with short TTL where safe. **Measure page-load p95 with a headless browser** (Playwright): `experiments/dashboard_load.py` - 20 loads at 1,500-VM data. Target < 3 s; record real values in `results/dashboard_load.csv`.
5. Fix the `use_container_width` deprecation warnings for the Streamlit version you pin.
Acceptance: screenshots list prepared (section 6), Playwright script output, role gating demonstrated with two users.

### STAGE 4 - Reliability, remaining functional requirements, security  [6-8 h]
1. **Reliable queue:** replace `BLPOP` with `BLMOVE jobs processing:<worker-id> RIGHT LEFT` (or Redis Streams with consumer groups - choose one, justify in EXPLAINED.md); on completion remove from the processing list; on worker startup and every minute, one elected worker (Redis lock) requeues jobs from dead workers' processing lists (heartbeat key per worker with TTL); retry counter in the job; after 3 failures move to `jobs:dead` and log; expose queue/processing/dead lengths in `/stats`. **Test it:** kill a worker with `docker kill` mid-job and show the job completes elsewhere and no job is lost.
2. **Graceful shutdown:** API and worker handle SIGTERM (finish current request/job); compose `stop_grace_period` set; nginx `proxy_next_upstream` retained. Measure failed requests during scale-in (target 0).
3. **FR9 alerts:** scheduler thread/job (one active via lock) every minute: collector silent > 15 min per tenant -> alert; new waste found since last analysis -> alert. Store in `alerts` table, show in dashboard, send e-mail via SMTP settings from env (use a local MailHog container in a `dev` profile for the demo; log-only if SMTP not configured).
4. **FR10 metering and billing:** `tenants.plan` (community/starter/growth/enterprise); `usage_events` for monitored VMs (daily snapshot of distinct VMs reporting) and what-if runs; `GET /v1/usage?month=YYYY-MM` and `economics/billing.py` that computes the invoice exactly per Assignment 2 Table 14 (Community free <= 5 VMs, 5 runs; Starter <= 25 VMs $59 flat, 20 runs; Growth 26-100 VMs $2.50/VM, 30 runs; Enterprise > 100 VMs $2.00/VM, 50 runs; extra runs $0.50). Unit-test every plan boundary.
5. **FR11 export/delete:** `GET /v1/export` (zip of CSV: inventory, findings, recommendations, hourly roll-ups) and `DELETE /v1/tenant` (requires a confirmation token returned by a first call; deletes all tenant rows, writes an audit record, returns a deletion confirmation).
6. **Tenant isolation (risk R3):** PostgreSQL row-level security on every tenant table with `FORCE ROW LEVEL SECURITY`; application connects as a non-superuser role (`cw_app`) that sets `SET LOCAL app.tenant_id` per transaction; the worker role handles one tenant per job the same way; migrations create roles/grants. **Automated cross-tenant leak test** (`tests/test_tenant_isolation.py`, integration): tenant A can never read/write B's rows via API, SQL as `cw_app`, or exports.
7. **Security extras:** API key rotation endpoint (new key shown once, old key invalid), admin-token endpoints only reachable with the token, request size limits, per-key rate limit (simple Redis counter) with 429, audit log table for logins/exports/deletions/rotations. Dependency/image scan with `pip-audit` (and `docker scout`/`trivy` if available) - save the output in `docs/evidence/security_scan.txt`.
Acceptance: each feature has a test or a scripted demonstration with output saved; worker-kill test shows zero lost jobs.

### STAGE 5 - Observability  [3-4 h]
1. **Metrics:** `prometheus-client` in API and worker. API: request count/latency histogram by route and status, ingest samples counter, queue lengths; worker: job duration histogram by kind, jobs by status, VMs analysed, current job age; both expose `/metrics` (worker on port 9100).
2. **Compose profile `monitoring`:** cAdvisor, Prometheus (service discovery of scaled replicas via `dns_sd_configs` on `api`/`worker`), Grafana with provisioned datasource and a provisioned dashboard: per-service CPU, memory, container count, queue length, p50/p95 ingest latency, requests/s, samples/s, job duration, DB connections, scaling events (annotations from the autoscaler log if feasible). If cAdvisor does not work on the human's OS (e.g. Docker Desktop limits), fall back to a small exporter that republishes `docker stats` as Prometheus metrics - record which one you used.
3. `experiments/export_prometheus.py`: given a time window, dump the key series to CSV via the Prometheus HTTP API (this is the machine-readable evidence for each experiment run).
4. Logging: confirm logs are readable with `docker compose logs`; retain scenario logs into `results/logs/<scenario>/`.
Acceptance: Grafana dashboard shows live data during a scaled load; CSV export works; screenshot list prepared.

### STAGE 6 - Automatic scaling  [4-6 h]
Goal: demonstrate elasticity as designed in Assignment 2 Table 11/Figure 4, automatically, with measured scale-out/scale-in behaviour.
1. `autoscaler/autoscaler.py` (host-run Python; optional compose wrapper if docker socket mounting works on the human's OS). Every N seconds it reads signals - queue backlog per worker (from API `/stats` or Prometheus), API CPU/request rate (Prometheus or `docker stats`), dashboard memory use - and applies the policy in `autoscaler/policy.yaml`, scaling with `docker compose up -d --no-recreate --scale api=N --scale worker=M [--scale dashboard=K]`.
2. **Policies (design values; times configurable, with an "experiment mode" that compresses them - always state the compression):**
   - Ingestion API: scale out if CPU > 60 % for 2 min; scale in if CPU < 30 % for 15 min; bounds 2-6.
   - Workers: scale out if > 5 waiting jobs per worker; scale in if queue empty for 10 min; bounds 1-10.
   - Dashboard: scale out if memory > 65 % for 2 min; scale in if < 35 % for 15 min and drain first; bounds 2-30 (if multiple dashboard replicas are impractical locally, scale 1-3 and document).
   - Cooldown after any action; never exceed upper bounds (cost runaway protection, risk R8); a global kill-switch file.
   - Scheduled pre-warming action (07:30 weekdays add capacity) implemented as a config entry that can be triggered in a demo.
3. **Scale-in safety:** only remove replicas that are idle/healthy; verify zero failed requests during scale-in with the availability probe running (target 0).
4. **Decision log** `results/scaling_events.csv`: timestamp, signal values, policy, old->new replicas, reason. **Measure scale-out time** = threshold breach -> new replica serving (first response from the new `host` / first job by the new worker). Compare with the design assumption (new capacity within 5 min) and the model assumption (15 min lag) - report honestly (container scale-out is seconds, an EC2 node would be minutes - say what part of the design this does not prove).
5. Provide `autoscaler/README.md` and a manual-scaling fallback (`make scale-low|normal|peak`) used if the autoscaler cannot run on the human's OS.
6. Unit tests for the decision function (pure function: state + policy -> action) including bounds, cooldowns and flapping prevention.
Acceptance: a recorded ramp-up/ramp-down run produces a scaling log with scale-out and scale-in, probe shows no failed requests during scale-in, decision-function tests pass.

### STAGE 7 - Experiments and operational evidence  [1-1.5 days incl. machine time]
Goal: all numbers for sections 3.3 and 3.4 of the brief, with raw evidence. The human captures screenshots; you generate data, charts and a precise screenshot checklist.
1. **Preparation:** `experiments/sysinfo.py` -> `results/machine_spec.json`; reset DB between scenarios (or isolate by new tenants + clean volume) so runs are comparable; bulk-load history with `tools/seed_db.py` (Normal/Peak need realistic history); decide and document the **time compression** (one 5-min collector tick = X s), the VM counts actually used (350 / 1,500 / 5,000 as designed; if the machine cannot sustain them, run the largest feasible and say so; never relabel a smaller run as the full scenario), the number of dashboard users (8 / 32 / 120 as designed), and duration (>= 10 ticks plus a ramp-down phase to observe scale-in).
2. **Three scenarios x {static baseline, autoscaled}:** Low, Normal, Peak - each at least **3 repetitions** (report median and range) for the autoscaled run; one static run per scenario with fixed replicas to demonstrate over/under-provisioning (e.g. static-low under Peak load shows queue growth/latency; static-peak under Low load shows wasted capacity).
3. Metrics per run (all into `results/summary.csv` and the table of brief section 3.3): users/jobs, requests and jobs processed (ingest requests, samples, analysis jobs), CPU utilisation (cores used and % of limits), memory utilisation, number of containers by service (max and average), response time (ingest p50/p95/p99, dashboard API p95, analysis job duration avg/p95), throughput (samples/s, requests/s, jobs/min), queue length max and drain time, errors, estimated monthly operating cost (via `economics/cost_model.py` from the *measured* container-hours, not from the plan), over-provisioning ratio and under-provisioned-time share exactly as defined in Assignment 2 Table 12.
4. **Ramp experiment for elasticity:** low -> normal -> peak -> normal -> low in one continuous run with the autoscaler on; plot replicas, queue length, p95 latency and cost-rate over time; compute scale-out time, scale-in safety, under-provisioned time (< 2 % target), over-provisioning ratio (<= 1.3 target), node/container utilisation band, cost vs a static Peak layout (design claims >= 50 % saving - confirm or refute).
5. **Real dashboard sessions:** `experiments/dashboard_sessions.py` (Playwright) opens 1, 5, 10, 20, 40 concurrent sessions and records dashboard-container memory and page-load times -> measured **memory per session** (design assumed 0.4 GB) and sessions per task (design assumed ~5).
6. **Operational scenarios** per `docs/OPS_RUNBOOK.md`, each with the availability probe CSV, logs and timings: (a) kill an API replica and a worker mid-job (no lost jobs after Stage 4), (b) **rolling update** from version 1.0 to 1.1 of a real change (e.g. S2 headroom 20 % -> 25 % or a new endpoint) with zero/low failed probes, plus rollback, (c) backup and restore with measured recovery time (compare with design RPO 5 min / RTO 60 min), (d) add/remove compute (scale-up and scale-in under load), (e) PostgreSQL container restart (shows the single point of failure and recovery time). Write what each means for availability, reliability, security and cost.
7. **Charts:** `experiments/make_charts.py` produces PNGs in `docs/figures/` (latency vs load, containers vs queue vs time, CPU/memory per service, cost vs workload, scale-out/in timeline, static vs autoscaled comparison).
8. **Table filler:** `experiments/fill_table.py` renders the brief's 3.3 table (Low/Normal/Peak) as Markdown/CSV from `results/summary.csv` - no hand-typed numbers.
9. `docs/EXPERIMENT_RESULTS.md`: method, results table, discussion of every question the brief asks (response to demand, automatic vs manual, release, bottlenecks, workload vs performance and cost), limitations (time compression, single host, no real network latency, DB not multi-AZ, synthetic data).
10. `docs/evidence/SCREENSHOT_CHECKLIST.md`: for every scenario and operation, the exact screen/URL/command to capture and the file name to save it as (`docs/evidence/exp_<scenario>_<what>.png`).
Acceptance: complete `results/summary.csv`, scaling log, probe CSVs, charts, filled table, checklist.

### STAGE 8 - Economics validation (brief 3.5)  [4-6 h]
Goal: validate the Assignment 2 economic model with measured data, from both perspectives.
1. `economics/validate.py` reads `results/summary.csv`, container/replica-hours, measured DB size (`pg_database_size`), measured network bytes (nginx access log or `docker stats` NET I/O extrapolated to a month - state the method), measured job times, and prices everything with `cost_model.py` (AWS us-east-1 list prices from Appendix C). Re-check unit prices against the current AWS pricing pages if you have web access; otherwise list the prices as "to be re-verified by the human" in the output.
2. **Provider perspective** (per scenario): resource consumption; compute/storage/network cost; operational expenditure (operations hours: use the imputed $10/h from the design **and** ask the human for the real hours actually spent operating the system during experiments - report both); pricing model per Assignment 2 Table 14; revenue at the scenario's plan mix (Table 15 inputs) computed with `billing.py`; utilisation and profit/margin; break-even VMs/customers; payback of the launch cost; cost per monitored VM and per 1,000 samples (compare with Table 16: $1.75/0.88/0.54 and $0.202/0.102/0.062); sensitivity (+-20 % VMs, +-15 % price, +-15 % AWS prices) re-run on measured numbers.
3. **Estimate vs measured table:** every line of Table 13 (EC2 nodes, DB, storage, network, operations, other, total, profit, margin) with *design estimate, measured/derived, delta, explanation*. Include the Appendix B weekday typo and the Table 13 network rounding deltas.
4. **Customer perspective:** use the **measured** saving % from Stage 2 (S1/S2/S3, mean +- sd) for the 40-VM Assignment 1 fleet ($6,447.36/month baseline) and for the 50-VM example customer ($161/VM): cost of the service (Growth plan), cost per VM/run, net benefit at the measured saving (and at the 10 % cautious case), break-even saving %, onboarding cost, cost implications of low vs peak demand (elastic billing by monitored VM), comparison with the alternatives (do nothing, spreadsheets, in-house tool, provider-native tool) recalculated.
5. State clearly: local infrastructure was used; commercial deployment cost is *estimated from published pricing* (as the brief allows) - and show the measured-resource -> AWS-instance mapping used (e.g. memory-based node rule from Assignment 2 sec. 2.1).
6. Outputs: `docs/ECONOMICS_VALIDATION.md`, `results/economics_validation.csv`, charts in `docs/figures/` (cost stack per scenario estimate vs measured; revenue/cost/profit; break-even curve; customer net benefit vs saving %).
Acceptance: every number traceable to a results file; deltas explained; provider and customer perspectives both complete.

### STAGE 9 - OPTIONAL real cloud deployment (only after Stage 7 and 8 are reviewed)  [4-6 h]
Only if the human says go. One VM on AWS (EC2) or GCP (Compute Engine) running the same `docker-compose.yml`: firewall limited to 8080/8501 (and SSH from the human's IP), non-default secrets, budget alert set before anything is created, instance stopped after the demo. `docs/CLOUD_DEPLOYMENT.md` with exact commands (and optional Terraform for the single VM), the instance type/size and hourly price, and a real or calculator-based cost estimate. Run one short experiment on it and compare with the local result. The human provides credentials; never write them to files or git. Clean-up checklist at the end (instance, disk, IP, security group).

### STAGE 10 - Hand-over polish and demo readiness  [4-6 h]
1. README accurate to the letter (test it from a clean clone in a scratch directory); `scripts/demo.sh` (or `tasks.py demo`) that starts everything, seeds a demo tenant and opens the URLs.
2. `docs/DEMO_SCRIPT.md`: a 10-minute talk track mapped to brief sections 3.1-3.5 with the **exact commands and what to point at**, a "if something fails" fallback for each step, and 8 viva questions with crisp answers specific to *our* implementation.
3. `docs/REPORT_DRAFT.md`: a complete draft of the Deliverable 3 report following `docs/REPORT_OUTLINE.md`, with **all numbers generated from `results/`** and `[SCREENSHOT: file name]` placeholders where the human must insert images; plus `docs/SLIDES_OUTLINE.md` (slide titles and bullet content). The human will rewrite in their own words - make that easy (short paragraphs, clear structure) and do not fabricate any measurement.
4. Final `docs/DESIGN_VS_IMPLEMENTATION.md`, `docs/EVIDENCE_INDEX.md`, license-free clean repo (no dead code, no secrets, no large files), `git tag v1.0`, and an evidence archive script (`make evidence` -> `evidence_<date>.zip` with results, charts, logs, probe CSVs, docs).
5. Final self-audit against the **Definition of Done** (section 7) with a tick-list and honest gaps.

---

## 6. The Review Packet (print this at the end of every stage, then stop)

```
STAGE <N> REVIEW PACKET - <name>
1. What I built (5-10 lines, plain English)
2. Files added/changed (grouped) and git: branch, commits (oneline), merge + tag done?
3. How to verify yourself (copy-paste commands, expected output in one line each)
4. Evidence produced (paths in results/ and docs/) and the key numbers - each with the command that produced it
5. Acceptance criteria: PASS / FAIL / PARTIAL for each, with notes
6. Design-vs-implementation entries added
7. Screenshots / actions needed from the human (exact screen, URL, file name) 
8. Problems, workarounds, risks, things I am unsure about
9. Questions for the human (only blocking ones)
10. Next stage preview and what I will need
```
Then wait for "next".

---

## 7. Definition of Done for the whole project (final audit, Stage 10)
- [ ] `docker compose up -d --build` from a clean clone works using only the README; stack healthy; dashboard reachable
- [ ] Complete workflow: collector -> API -> queue -> workers -> DB -> dashboard (findings, S1-S3 comparison, what-if before/after, exports, alerts, usage/invoice preview)
- [ ] Tool results: S1/S2/S3 saving % and performance risk % on the 40-VM fleet, multi-seed, vs the 20 % / 2 % goal
- [ ] Multi-tenancy proven (RLS + automated leak test), keys hashed, rotation works
- [ ] Reliable queue proven (worker killed mid-job, no job lost)
- [ ] Monitoring (Prometheus/Grafana or fallback) shows live per-service CPU/memory, queue, latency, scaling
- [ ] Automatic scaling with a decision log; scale-out time and scale-in safety measured
- [ ] 3.3 table filled for Low/Normal/Peak from real runs (repeated, median + range), with charts, raw files, and the discussion questions answered
- [ ] >= 2 operational scenarios incl. a rolling update, each with probe/log evidence and implications discussed
- [ ] Economics validated: estimate vs measured, provider view, customer view, alternatives, sensitivity; every number traceable
- [ ] `docs/DESIGN_VS_IMPLEMENTATION.md` complete and honest
- [ ] Unit + integration tests pass; git history clean with stage tags; `v1.0` tagged
- [ ] Demo script, report draft, slides outline, screenshot checklist and evidence index exist

---

## 8. First actions (do these now, in this order)
1. Confirm you have read this entire file. Reply with a **numbered plan (max 25 lines)** of how you will execute Stage 0, including what you need from the human (OS confirmation, name/email for git, GitHub remote URL, whether Docker Desktop is running, approximate RAM/CPU available).
2. Do the environment detection and git setup (section 3.1), create `stage-0-docker-verify`, and begin Stage 0.
3. Stop at the end of Stage 0 with a Review Packet.
