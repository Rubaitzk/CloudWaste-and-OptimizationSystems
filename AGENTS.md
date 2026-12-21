# Instructions for the coding agent (Cline / Claude Code / any agent)

> **Layout note (2026-12-21):** the repository was reorganised and its documentation moved out. The stage text below keeps the
> original names; map them like this: `docs/...` -> `C:\Users\rubai\Downloads\CloudWaste-docs\...` (set by `DOCS_DIR` in `.env`);
> `tools/seed_db.py` -> `scripts/seed_db.py`; `autoscaler/` -> `host/autoscaler/`; `control/` -> `host/control/`;
> `nginx/` and `monitoring/` -> `infra/nginx/` and `infra/monitoring/`. See `README.md` for the project layout.

> **Master prompt:** `docs/AGENT_MASTER_PROMPT.md` is the authoritative, full instruction set (git workflow, stage gates, review packets). If it conflicts with this file, it wins.

You are helping a student team finish **SE-315 Final Project Deliverable 3**: a *working, demonstrable* implementation of the
**Cloud Resource Waste Detection and Optimization System** (Track A: Solutions for Cloud). Read these first, in order:
`README.md`, `docs/PLAN.md`, `docs/DESIGN_VS_IMPLEMENTATION.md`, then the code. The design being implemented is in the
Assignment 2 report (hosted multi-tenant service; ingestion API -> queue -> workers -> PostgreSQL -> dashboard; autoscaling; pricing model).

## Desktop & Browser Automation Rules
To minimize token usage, use tools in this priority order:
- **Web pages & browser tasks:** Prefer running `playwright-cli` shell commands first.
- **Desktop apps (navigation, reading text, clicking):** Prefer `windows-mcp`'s `Snapshot` tool (UI accessibility tree) over taking screenshots. Only call `windows-mcp`'s `Screenshot` when visual layout verification is required.
- **Visual computer-use fallback:** Use `dsh-cua` when native DeepSeek visual grounding/screen interaction is specifically needed or when an app lacks accessible UI tree elements.

## Ground rules (non-negotiable)
1. **Never invent numbers.** Every figure in docs/report (CPU, latency, cost, savings) must come from a real run, saved under `results/`.
   If something was not run, say "not measured".
2. **Work one stage at a time** (below). At the end of each stage: run `make test`, run the stack, update `docs/STATUS.md`
   (what changed, what was verified, how, known problems), then STOP and wait for the human to review and say "next".
3. **The student must understand everything.** For each stage append a short plain-English section to `docs/EXPLAINED.md`:
   what was built, why, how data flows, and 3 questions the instructor might ask with answers. No jargon without a one-line definition.
4. Keep the scope: the service is **advisory only** (never changes a customer's VMs). Keep the architecture (nginx -> api -> redis -> worker -> postgres, dashboard).
   Do not swap frameworks or "modernise" things that work. Small, reviewable commits (`git init` if missing), message = stage + what.
5. Keep `economics/cost_model.py`, `docker-compose.yml` resource limits, and `experiments/run_scenario.py` constants in sync.
6. Anything that differs from the Assignment 2 design goes into `docs/DESIGN_VS_IMPLEMENTATION.md` the moment you do it.
7. Python 3.12, pinned dependencies, type hints where cheap, structured logs, no secrets in code.

## What already exists (verified working locally against Postgres 16 + Redis, without Docker)
Simulator -> `POST /v1/ingest` -> Postgres + Redis job -> worker (SQL aggregation + pandas rules) -> findings / S1-S3 recommendations /
what-if runs / job_log. Unit tests for rules in `tests/`. Experiment runner, availability probe and cost model exist.
**Not yet verified:** the Docker images and docker-compose (the scaffold author had no Docker), nginx re-resolving scaled replicas, `docker stats` parsing in `run_scenario.py`.

## Stages
**Stage 0 - Make the scaffold run in Docker.** `cp .env.example .env && docker compose up -d --build`; fix whatever breaks.
Verify: `curl localhost:8080/health`; `make seed`; dashboard at :8501 shows findings; `docker compose up -d --scale api=3` and confirm
nginx spreads requests (`host` field in `/health` responses changes); `python experiments/run_scenario.py --scenario low --vms 60 --ticks 3`
produces a row in `results/summary.csv` with real docker stats. Add `scripts/` helpers if useful.

**Stage 1 - Data layer hardening.** Daily partitioning of `metrics` (or at minimum a retention job), hourly roll-ups table (min/mean/p95/max),
a nightly job that rolls up and deletes raw rows older than 30 days, indexes checked with `EXPLAIN`. Bulk-load tool `tools/seed_db.py` using COPY so
a 14-day history for 1,500 VMs loads in under a minute (needed for realistic experiments). Document row counts and DB size per scenario (compare with Assignment 2 sec. 2.2).

**Stage 2 - Analysis correctness and real what-if.** (a) Replace the calculated what-if "after" with a *re-run of the simulation* using the recommended
sizes (same demand, new capacity -> measured utilisation, saturation and risk), as promised in the design. (b) Run S1/S2/S3 on the 40-VM Assignment 1 fleet
(`--vms-per-tenant 40`, same size mix) and report cost saving % and performance risk %; target: >=20% saving with <=2% risk. Tune thresholds only with
evidence and record the before/after of tuning in `docs/RESULTS_STRATEGIES.md`. (c) Add tests for every rule and the guard.

**Stage 3 - Dashboard to spec (FR8).** Per-VM utilisation charts (from roll-ups, not raw rows), cost view, waste findings, S1/S2/S3 comparison,
before/after view from the what-if run, CSV export + PDF export (reportlab). Measure page load (target p95 < 3 s) and record it. Basic login screen
(tenant API key or simple password per tenant) instead of a free tenant dropdown.

**Stage 4 - Reliability and remaining functional requirements.**
reliable queue (use `BLMOVE jobs processing:<worker>` and requeue orphans on startup; dead-letter list after 3 failures);
collector-silent alert and "new waste found" alert (FR9; SMTP via env, log-only fallback if not configured);
usage metering endpoint + monthly invoice calculation using the pricing plans in Assignment 2 Table 14 (FR10);
tenant export (CSV/Parquet zip) and delete endpoint (FR11); PostgreSQL row-level security on tenant tables + an automated cross-tenant leak test (R3).

**Stage 5 - Observability.** `/metrics` (Prometheus format) on the API and worker (request count, latency histogram, queue length, job duration).
Add a compose profile `monitoring` with cAdvisor + Prometheus + Grafana and a provisioned dashboard showing per-service CPU, memory, queue length, p95 latency.
This is the evidence source for the experiment screenshots.

**Stage 6 - Automatic scaling (strongly recommended).** `autoscaler/autoscaler.py` as its own compose service (mount the docker socket, or run on the host):
implements the Table 11 policies in simplified form - scale `worker` on queue backlog per worker (>5 waiting jobs -> +1, empty for N minutes -> -1, bounds 1..10),
scale `api` on CPU/request rate (bounds 2..6), scale-in only after the cool-down, log every decision to `results/scaling_events.csv`
(timestamp, signal, old->new, reason). Scale-out time must be measured (breach -> new container serving). If a docker-socket autoscaler is not possible on the
student's OS, fall back to a documented manual-scaling script and say so.

**Stage 7 - Experiments and operations evidence.** Make `experiments/run_scenario.py` robust, then run Low / Normal / Peak (document machine specs, time
compression, any reduced VM count, and the scaling state of the stack for each run). Produce `results/summary.csv`, charts in `docs/figures/` (matplotlib script in
`experiments/make_charts.py`), and the filled table from the brief (section 3.3). Operational scenarios from `docs/OPS_RUNBOOK.md`: kill a container, rolling
update of a changed parameter/version with zero failed probes, backup+restore. Save probe CSVs and logs. Write conclusions in `docs/EXPERIMENT_RESULTS.md`
(bottlenecks found, scale-in behaviour, cost vs. workload).

**Stage 8 - Economics validation.** Extend `economics/` with `validate.py`: take measured container counts and DB size from the runs, price them with
`cost_model.py`, compare with Assignment 2 Tables 13/16/17 (estimate vs. measured vs. delta + explanation), compute provider and customer views
(cost per VM, per 1,000 samples, break-even, customer saving on the simulated 40-VM fleet using the *measured* saving % from Stage 2).
Output `docs/ECONOMICS_VALIDATION.md` and a CSV.

**Stage 9 - (Optional, only if time remains) real cloud deployment.** One EC2 or GCE VM running this same compose file (with an elastic IP / firewall limited
to 8080/8501), `docs/CLOUD_DEPLOYMENT.md` with the exact commands, screenshots of the console, and the actual bill/pricing-calculator estimate. Terraform for the
single VM is a bonus. Do not start this stage before stage 7 is done and reviewed.

**Stage 10 - Hand-over polish.** README accuracy, one-command demo script `scripts/demo.sh`, `docs/DEMO_SCRIPT.md` (10-minute talk track with exact commands and
what to point at), final `docs/DESIGN_VS_IMPLEMENTATION.md`, clean repo, tag `v1.0`.

## Known issues the scaffold author already spotted (verify, then handle)
- The worker uses plain `BLPOP`, so a job is lost if a worker dies mid-job (fixed in Stage 4).
- The dashboard queries Postgres directly and has no authentication (Stage 3/4).
- `Assignment 2` Table 13 network lines for Low/Peak differ from the Appendix C formula by $0.45 / $4.50 (`python economics/cost_model.py`); note it in the economics validation.
- Assignment 2 Appendix B says "8 weekdays / 22 weekend days"; it should be 22 weekdays / 8 weekend days (cosmetic, mention in DESIGN_VS_IMPLEMENTATION).
- Dashboard sessions (Streamlit memory per session) are not generated by `run_scenario.py`; it simulates dashboard *API* users. Either add a headless-browser
  load (Playwright) in Stage 7 or state the limitation.
- S3 and the simulator treat off-hours in UTC; real tenants would configure a time zone.
