# Status log (agent updates this after every stage)

## Scaffold (initial, by the project starter)
- Verified: API ingest/idempotent insert, tenant API keys, Redis job queue, worker aggregation (SQL percentiles), classification, S1/S2/S3 plans, risk calc,
  what-if (calculated), job_log. 7 unit tests pass. Experiment runner works with mocked docker. Cost model reproduces Assignment 2 Normal scenario exactly ($1,319.57).
- NOT verified: Docker images / compose, nginx scale-out, `docker stats` parsing. (Streamlit dashboard passed an AppTest render against the live DB: 4 tabs, no exceptions, 0.4 s build; not yet run inside its container.)

## Stage 0 - Make the scaffold run in Docker (2026-12-20)

**Done**
- Env detection recorded in `docs/evidence/machine_spec.txt` (Windows 10.0.22631, Docker Desktop 29.8.2/WSL2, 8 CPUs, 7.627 GiB, Python 3.10.11 host, git 2.53.0; `make` unavailable).
- Build fix: pip downloads through the Docker Desktop proxy timed out (`ReadTimeoutError`). All four Dockerfiles now set `PIP_DEFAULT_TIMEOUT=300` and use `RUN --mount=type=cache,target=/root/.cache/pip pip install --default-timeout=300 -r requirements.txt` (`# syntax=docker/dockerfile:1`).
- Port fix: host TCP 8080 is held by MiniTool ShadowMaker `MTAgentService`. nginx host port is now `${API_PORT:-8080}:80`; local `.env` sets `API_PORT=8081` + `API_URL=http://localhost:8081`.
- `.gitattributes` (`* text=auto eol=lf`); `.gitignore` extended (docs/stages/, .commandcode/, node_modules/, *.log).
- `tasks.py` cross-platform task runner (up/down/reset/logs/seed/test/scale-low|normal|peak/ps/demo) because `make` is missing on Windows.
- Host experiment scripts (`experiments/run_scenario.py`, `experiments/availability_probe.py`) load repo `.env` when env vars are unset (note: in run_scenario the `.env` load now runs BEFORE importing the simulator, which reads `API_URL` at import time).
- `README.md` quick start rewritten to the commands that actually worked.
- Git: `main` = scaffold baseline (`bb8ce4f`, tag `scaffold`), branch `stage-0-docker-verify` with 9 small commits.

**Verified (outputs in `docs/evidence/stage0_verification.txt`)**
- `docker compose up -d --build` builds and starts all six services; `curl localhost:8081/health` -> `{"status":"ok","host":"...","version":"1.0"}`.
- Seed: `docker compose --profile sim run --rm simulator --tenants 3 --vms-per-tenant 40 --backfill-days 14 --tick-seconds 5 --ticks 3` -> "back-fill done: 3 tenants x 40 VMs x 4032 samples". Dashboard (AppTest inside the container) renders findings: 40 VMs, $6,938 monthly, $3,013 waste, $771 S1 saving, 4 tabs, no exceptions. Worker logs show `job kind=analyze ... status=ok`.
- Analysis correctness note: the first analyze job fires on the first ingest (while the back-fill is still arriving, <7 days of history) and the 60 s throttle (`ANALYSIS_MIN_INTERVAL`) delays the next; after the throttle expires a later tick produced full 14-day findings (16 idle, 40 over-provisioned, 12 under-provisioned, 52 right-sized; S1/S2/S3 savings $2,102.40 / $3,924.48 / $1,937.21).
- Scale: `docker compose up -d --no-recreate --scale api=3 --scale worker=4` -> 30 `/health` calls through nginx split 17/12/1 across three hostnames. `docker kill cloudwaste-api-2` -> 30/30 further requests succeeded (15/15 on the two surviving replicas).
- Experiment runner: `python experiments/run_scenario.py --scenario low --vms 60 --ticks 3 --tick-seconds 5` -> row in `results/summary.csv`, 30 ingest requests, 180 samples, 0 errors, ingest p95 64.8 ms, containers counted from real `docker stats` (worker 4, api 2, nginx/dashboard/postgres/redis 1), 20.6 s.
- `python -m pytest -q tests` -> 7 passed.
- Fresh `docker compose down -v && docker compose up -d --build` -> dashboard layer CACHED, api/worker rebuilt in ~40 s from the BuildKit pip cache; re-ran the README seed (`--tick-seconds 30 --ticks 10`, exit 0) -> identical classifications and recommendations; dashboard AppTest and tests re-verified; experiment runner re-ran in 19.7 s with 1 replica per service.

**Known problems / notes**
- Findings can be incomplete until a re-analysis happens after the back-fill finishes (ingest-triggered + 60 s throttle). README notes it; Stage 4 could enqueue analysis on schedule.
- `docker kill` of a replica leaves it stopped (manual stop is not restarted by `restart: always`) - expected; only a restart policy on crash.
- Host Python is 3.10.11 (scaffold targets 3.12 in containers); pytest installed locally (`pip install pytest`) for `python -m pytest -q tests`.
- `run_scenario.py` defaults to 2-day back-fill / scenario design sizes; only the `--vms 60` smoke test was run in this stage. Real experiments are Stage 7.

**Next**: Stage 1 - data layer hardening (migrations, partitioning, roll-ups, bulk loader, EXPLAIN sizing).

**git log --oneline --graph -n 15** (as of this entry; the STATUS commit itself follows):
```
* c4d5fe9 exp(stage0): re-run low scenario on fresh stack (1 replica per service)
* f447ab6 fix(stage0): load .env before importing simulator in run_scenario
* 57daee3 exp(stage0): low scenario run (60 VMs, 3 ticks) results/summary.csv
* e279867 docs(stage0): add machine spec and end-to-end verification evidence
* 3dc3c2d docs(stage0): update README quick start to what actually worked; load .env in host experiment scripts
* 643ce64 feat(stage0): add cross-platform task runner tasks.py (mirrors Makefile targets)
* bc70995 chore(stage0): normalize line endings to LF and extend ignore rules
* 5d3c1d4 fix(stage0): make nginx host port configurable via API_PORT (default 8080)
* 9ac68de fix(stage0): resilient pip installs for slow proxy (300s timeout + pip cache mount)
* bb8ce4f chore: import starter scaffold (api, worker, simulator, dashboard, experiments, economics, docs)
```

## Pre-Stage-1 hygiene (2026-12-20)

- **Secret audit** (`docs/evidence/secret_audit_2026-12-20.md`): scanned all 12 commits/blobs and the working tree (except the
  local gitignored `.env`) for `cw_...` tenant keys, admin token values and passwords - none found. `.env.example` has
  placeholders only; `.env` was never committed (only `.env.example` blobs exist in git); no dangling objects; no redaction needed.
- **Secret guard**: `scripts/check_secrets.py` (9/9 case checks passed), versioned hook `.githooks/pre-commit` (scans `--staged`),
  `tasks.py hooks` / `tasks.py check-secrets`, README section. Enabled locally via `core.hooksPath=.githooks`; verified it blocks a
  staged fake `ADMIN_TOKEN=...` (exit 1) and ran on the real commits.
- **Crash-recovery recipe** (`docs/evidence/crash_recovery_method.txt`, `docs/OPS_RUNBOOK.md`, Stage 4/6 prompt files):
  `docker kill` is a manual stop (no `restart: always`); `docker exec <c> sh -c "kill -TERM 1"` exits the app and Docker restarts
  it (verified: api and worker RestartCount 0 -> 1). Mid-job abrupt death uses `docker kill` + queue requeue + `docker compose up -d --scale`.
- **No pushes** until the owner confirms (owner will rotate local secrets and force-push a cleaned history).

