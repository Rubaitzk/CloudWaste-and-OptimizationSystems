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

## Disk-space investigation (2026-12-20, read-only - no prune or move executed)

**Decision (pending owner confirmation):**
- **Move the Docker Desktop data disk image from C: to E:** using Docker Desktop Settings > Resources >
  Advanced > Disk image location (target e.g. `E:\Docker\wsl`), then Apply & restart. If done via CLI instead,
  stop Docker Desktop first (`wsl --shutdown`), use `wsl --manage docker-desktop --move E:\WSL\docker-desktop`
  (WSL 3.0.5 supports `--move`; UI is preferred because it moves the Docker data image setting). Verify the new
  `docker_data.vhdx` location and that Docker starts with volumes intact. Do not move while Docker is running.
- **Keep the repo on D:** (`D:\Hackathons\CloudWaste-and-OptimizationSystems`); do not re-clone to E:. Repo is
  ~0.57 MiB, D: has 45.24 GB free and holds `results/`; only the Docker VHDX (11.06 GB) and host pip cache
  (0.75 GB) are on C:.
- **Safe prune after explicit confirmation only:** `docker builder prune` (build cache only) and
  `docker image prune` (dangling images only, never `-a`, no volumes, no `docker system prune`). At snapshot:
  build cache 466.6 MB (44.99 MB reclaimable per `docker system df`, 154.5 MB per `docker buildx du`), dangling
  images none. Unused tagged images total ~2.64 GB (mongo:7, postgres:15, rabbitmq, nginx:latest, redis:7,
  ubuntu) are not dangling and need separate explicit approval. Host pip cache purge (0.75 GB) is separate.
- **Exports:** browser downloads default to `C:\Users\rubai\Downloads` (on C:); move the browser download
  location to D:/E: before Stage 3/4 exports. Backend bulk loads stream to Postgres; no intermediate file.
- **Stage 1 remains paused** until the disk move and free-space check are confirmed.

**Evidence (`docs/evidence/machine_spec.txt`, new disk-layout section):**
- Host free space: C: 1.03 GB initially (fluctuated 0.80-1.82 GB during checks) of 155 GB; D: 45.24 GB;
  E: 149.32 GB.
- Docker VHDX: `C:\Users\rubai\AppData\Local\Docker\wsl\disk\docker_data.vhdx` 10.953 GiB +
  `wsl\main\ext4.vhdx` 0.102 GiB = 11.055 GiB on C:.
- `docker system df`: Images 14 active 8, 4.504 GB (1.851 GB reclaimable); volumes 2.346 GB total
  (`cloudwaste_pgdata` 2.388 GB is the largest, `synapselm_postgres_data` 75.59 MB); build cache 466.6 MB;
  containers 2.986 MB.
- Postgres inside pgdata: DB 1.29 GB, metrics 7,943,520 rows / 1.274 GB at 160.4 B/row, WAL 0.99 GB,
  PGDATA 2.22 GiB. BuildKit pip-related layers total ~244 MB within the 466.6 MB cache; host pip cache 0.75 GB.
- Repo 0.57 MiB; `results/` on D:; `seed_db.py` streams COPY to Postgres and writes only a JSON summary to
  `results/`. Stage estimates: Stage 1 5,000-VM x 14-day ~3.23 GB metrics+indexes (4.5-5 GB PGDATA+WAL;
  350-VM ~0.23 GB, 1,500-VM ~0.97 GB); Stage 5 monitoring 2-5 GB (15-day retention); Stage 7 raw output 2-5 GB;
  plan Docker VHDX at ~20-23 GB (30 GB allocation on E: is ample).
- **Guard added:** `python tasks.py disk` prints free space for all fixed drives and flags <10 GB;
  `seed` and `seed-db` call the guard and refuse to start when any local drive is below 10 GB unless
  `ALLOW_LOW_DISK=1` is explicitly set. Verified: `python tasks.py disk` flagged C: at 1.82 GB and 0.80 GB;
  guard blocked the bulk-load target with return code 1. `pytest -q tests`: 12 passed.

## Stage 1 - Data layer hardening and bulk loading (2026-12-20)

**Done**
- Migrations: `db/migrations/0001_init.sql`, `0002_metrics_partitioned.sql`, `0003_metrics_hourly.sql` + `db/migrate.py`
  (advisory lock, `schema_migrations`, one transaction per migration, idempotent). API + worker run migrations at startup;
  `services/api/schema.sql` removed. `0002` upgrades a legacy non-partitioned `metrics` table in place (rename/copy/drop).
- Partitioning: `metrics` RANGE-partitioned by day on `ts` (UTC) + `metrics_default`; `db/maintenance.py` creates
  `metrics_YYYYMMDD` partitions for today-30 .. today+3.
- Roll-ups/retention: `metrics_hourly` (n, min/avg/p95/max cpu+mem per VM-hour) + `metrics_rollup_days`; worker
  `maybe_maintenance` (Redis lock `maint:lock`, once per UTC day via `maint:last_day`, at startup + each loop) rolls up
  finished UTC days then drops raw partitions older than `RAW_RETENTION_DAYS` (30) only after roll-up.
- Bulk loader: `tools/seed_db.py` (COPY, ProcessPoolExecutor, `tasks.py seed-db`). 1,500 VMs x 14 days = 6,048,000 rows
  in **77.08 s** (< 2 min target; 78,464 rows/s). 350 VMs x 14 days: 13.81 s. 100 VMs x 1 day smoke: 0.52 s.
- Compose: api/worker build context = repo root (dockerfile path), `db/` copied into images; `.dockerignore` keeps `.env`
  out; Postgres/Redis published on 127.0.0.1 only (POSTGRES_PORT/REDIS_PORT); `RAW_RETENTION_DAYS` env.
- Evidence: `docs/evidence/explain_worker_stats_1500vm.txt`, `explain_dashboard_1500vm.txt`, `storage_sizing.md`;
  `results/seed_db_*.json`; `tests/fixtures/analysis_snapshot.json`.
- Tests: 12 pass (7 unit + 5 integration, `pytest.ini` marker; integration uses throwaway DB `cloudwaste_test`,
  auto-skips without Postgres).
- Note: another session added `tasks.py disk` + the 10 GB disk guard in the same working tree; those edits were swept
  into commit 68061d1 (the whole `tasks.py` was staged with the loader) - keep them, they are useful.

**Verified**
- Fresh DB (`down -v` -> `up -d --build`): api log `migrations_applied=['0001_init','0002_metrics_partitioned','0003_metrics_hourly']`;
  worker log `maintenance done created_partitions=34 rolled_days=0`; `schema_migrations` 3 rows; partitions
  `metrics_20261120`..`metrics_20261223` + default.
- Upgrade path (scratch DB with old schema + 1 row): 0002 copied the row, dropped `metrics_legacy`, relkind `p`.
- Stage 0 seed re-run on the partitioned schema: rows routed to day partitions (Dec 6-20), 0 in default; after the
  throttle-expiry tick the analysis numbers are **identical to Stage 0**: 16 idle / 40 over / 12 under / 52 right-sized;
  S1 18/$2,102.40, S2 31/$3,924.48, S3 20/$1,937.21.
- Roll-up/retention: cleared `maint:last_day` -> worker log `maintenance done created_partitions=0 rolled_days=14 dropped_partitions=[]`;
  `metrics_hourly` 38,880 rows (Dec 6-19, today excluded); `metrics_rollup_days` 14 days.
- EXPLAIN at 1,500 VMs / 6,048,000 rows (tenant 17): STATS_SQL 14.7 s (nested loop, PK index per VM; post-ANALYZE 19.8 s;
  26.2 s with nestloop off); design-shaped tenant (40 VMs, 161k rows) 562 ms; dashboard queries <= 0.11 ms; `count(*)`
  over 6M rows 720 ms (parallel seq scan). No extra index added (existing PK + (tenant_id, ts) index are used; a covering
  index would cost ~0.6 GB with ~3 GB free).
- Storage: measured 160.4 B/row (heap 68.3 + indexes 92.0) -> 1.39 MB per VM-month; month projections 0.485 / 2.08 /
  6.93 GB for 350 / 1,500 / 5,000 VMs vs design 0.2 / 0.8 / 2.8 GB (rows match: 3.02M / 12.96M / 43.2M).
- 5,000 VMs x 14 days NOT loaded (needs ~3.2 GB; C: had 2.07 GB free; vhdx 10.92 GB) -> reduced history for Peak in
  Stage 7 (documented in `docs/evidence/storage_sizing.md`).

**Known problems / notes**
- First ingest still triggers analysis mid-backfill (60 s throttle) - unchanged from Stage 0.
- Planner stats need `ANALYZE` after a bulk load (ran manually before the second EXPLAIN; autovacuum normally does it).
- Windows: `localhost` adds ~2 s per Postgres connection (IPv6 fallback) -> tools/tests use 127.0.0.1.
- Host Python packages needed for tests/tools: `pytest pandas redis psycopg[binary] psycopg-pool` (README updated).
- Bulk-measurement tenants were deleted after measurements to keep disk usage low (demo tenants 1-3 remain).

**Next**: Stage 2 - deterministic demand model + real what-if + strategy evaluation.

**git log --oneline --graph -n 22** (as of this entry; the STATUS commit itself follows):
```
* 962c66e docs(stage1): EXPLAIN plans, storage sizing, seed_db results, README and design-vs-implementation updates
* 81409d2 test(stage1): integration tests for migrations, partitions, roll-up/retention and fixed-seed regression
* 68061d1 feat(stage1): tools/seed_db.py bulk loader (parallel COPY) and tasks.py seed-db target
* 8eba345 fix(security): treat {var} interpolations as placeholders in the secret guard
* 6f4cfce feat(stage1): numbered SQL migrations, daily-partitioned metrics, hourly roll-ups and worker maintenance
* c1a8932 docs(security): record audit, guard and crash-recovery notes in STATUS and EVIDENCE_INDEX
* 01a8b71 docs(ops): fix crash-recovery recipe (docker kill is a manual stop; use in-container SIGTERM)
* 956d440 chore(security): add secret audit and pre-commit secret guard
* 572349e merge: stage 0 docker verify
* a80b51f docs(stage0): complete STATUS, EXPLAINED, EVIDENCE_INDEX and design-vs-implementation entries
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

## Docker disk image moved from C: to E: (2026-12-20)

**Done**
- Stopped the stack cleanly with `docker compose stop` (no `down -v`), then used Docker Desktop >
  Settings > Resources > Advanced > Disk image location -> `E:\Docker\wsl`. Docker Desktop normalized the
  target to `E:\Docker\wsl\DockerDesktopWSL` and confirmed "Move disk image?" with "Yes, move it".
  `settings-store.json` now has `"CustomWslDistroDir": "E:\\Docker\\wsl\\DockerDesktopWSL"`.
- New VHDX files: `E:\Docker\wsl\DockerDesktopWSL\disk\docker_data.vhdx` 11,760,828,416 B (10.953 GiB)
  and `...\main\ext4.vhdx` 100,663,296 B (0.094 GiB). No VHDX remains under
  `C:\Users\rubai\AppData\Local\Docker\wsl`.
- Free space after move (`python tasks.py disk`): C: **19.28 GB** (was ~1.0-1.9 GB during the investigation),
  D: 45.24 GB, E: **138.28 GB**. No prune/deletion was run; build cache and unused tagged images remain untouched.

**Verified**
- Docker Desktop running; all six compose containers running, api + postgres healthy; API health returns HTTP 200
  (`http://localhost:8081/health`).
- Volume `cloudwaste_pgdata` intact (1.873 GB per `docker system df -v`; PGDATA du 1,703,856 KiB); Postgres
  shut down cleanly at 13:57:03 UTC and restarted 14:07:02 UTC. DB size 909,884,439 B; metrics 484,320 rows
  (3 simulator tenants x 161,440); metrics_hourly 38,880; findings 120; WAL 939,524,096 B.
- The earlier 7,943,520-row measurement included the `seed_db.py` benchmark tenants; Stage 1 note records those were
  deleted after measurements (demo tenants 1-3 remain), leaving ~893 MB partition bloat. That cleanup predates the
  move; the move preserved the live state with no data loss.
- `python tasks.py disk` now shows no LOW flags; the 5,000-VM x 14-day load (~3.2 GB) is unblocked for Stage 7.
  Stage 2 has not been started yet.



## Stages 2-8 and 10 - completed 2026-12-20/21 (continuation session)

The owner asked to continue through all remaining stages without stopping (Stage 9 deferred). Branches
`stage-2-5-implementation`, `stage-6-autoscaling`, `stage-10-handover`, merged to `main` with tags
`stage-2-done` ... `stage-8-done`, `v1.0`. Full test suite: **40 passed** (`python -m pytest -q tests`, stack running).

**Fixed during verification (found only by running the real app)**
- Dashboard and simulator images crashed at import (`Path(__file__).parents[2]` inside `/app`).
- Dashboard Strategy tab crashed (`Decimal / float`); every later tab was blank. NUMERIC columns now converted.
- Hourly roll-ups silently skipped back-filled days (global per-day marker) -> `metrics_rollup_dirty` (migration 0006).
- Orphan reaper not atomic (LREM then RPUSH) -> Lua script; worker now requeues before ack; job ids in `job_log`.
- API key cache never expired on other replicas -> 30 s TTL.
- `results/summary.csv` mixed column sets -> rebuilt from per-run JSON files.

**Verified (commands in `docs/EVIDENCE_INDEX.md`)**
- Stage 2: 10-seed strategy evaluation in-sample + hold-out; S1+S3 25.50 % / S2+S3 30.90 % meet the goal, single
  strategies do not; no tuning.
- Stage 3: role gating with 3 users; page load measured (form p95 2.97 s, after sign-in p95 2.80 s, total p95 5.63 s).
- Stage 4: worker kill 12/12 jobs, 0 lost; API cross-tenant leak test; pip-audit.
- Stage 5: Prometheus targets up incl. docker-stats fallback; Grafana provisioned; ramp-window export.
- Stage 6: autoscaler decisions logged; worker 1 -> 10, api 2 -> 4 -> 2 (stress); 0 failed probes during scale-in.
- Stage 7: 12 scenario runs + ramp + ops scenarios + 40 browser sessions; table, charts, `docs/EXPERIMENT_RESULTS.md`.
- Stage 8: `docs/ECONOMICS_VALIDATION.md` (estimate vs measured, unit costs, sensitivity, customer view).
- Stage 10: README rewritten; clean clone -> `docker compose config`, image build and 29 unit tests OK; `tasks.py demo`
  path verified (demo tenant: 40 findings, S1 9 / S2 11 / S3 10, what-if re-simulated).

**Definition of Done audit**
- [x] `docker compose up -d --build` from a clean clone (config + build + unit tests verified in a scratch clone; full
  `up` not repeated there because the live stack holds the ports) - **partial**
- [x] Complete workflow collector -> API -> queue -> workers -> DB -> dashboard incl. exports, alerts, usage
- [x] Tool results multi-seed vs the 20 % / 2 % goal
- [x] Multi-tenancy (RLS + automated leak tests), hashed keys, rotation
- [x] Reliable queue proven (worker killed mid-job, 0 lost)
- [x] Monitoring: Prometheus/Grafana + docker-stats fallback (cAdvisor cannot see containers on this Docker Desktop)
- [x] Automatic scaling with decision log; scale-out time and scale-in safety measured
- [x] 3.3 table from real runs (3 reps, median + range), charts, raw files, discussion
- [x] >= 2 operational scenarios incl. rolling update, with probe evidence
- [x] Economics validated: estimate vs measured, provider, customer, sensitivity - **gaps**: actual operating hours
  (set `OPS_HOURS_ACTUAL`), Table 15 plan mix and launch cost are not in the repo, AWS prices not re-checked online
- [x] `docs/DESIGN_VS_IMPLEMENTATION.md` updated
- [x] Tests pass; stage tags; `v1.0`
- [x] Demo script, report draft, slides outline, screenshot checklist, evidence index

**Known problems / honest gaps**
- Targets missed and reported: dashboard full cold load 5.6 s (target 3 s); (corrected 2026-12-21 with Table 12 definitions: ramp under-provisioned 1.9 %, met) - previously 23.6 %
  (target < 2 %); autoscaling saving 28.1 % (design >= 50 %).
- Table 12 definitions now taken from the Assignment 2 report (`docs/reference/`).
- Screenshots and visual review not done (owner deferred them) - `docs/evidence/SCREENSHOT_CHECKLIST.md`.
- starlette / pillow / tornado advisories left at pinned versions (framework upgrades) - `docs/evidence/security_scan.txt`.
- The live DB holds many experiment tenants (kill-*, dash-*, ramp-*, scen-*); nothing was deleted.
- Host tools run on Python 3.10.11 (containers are 3.12).
- Stage 9 (cloud deployment) not started - needs owner approval and credentials.

```
* aa73dd8 docs(stage10): README rewrite, requirements-dev, report draft, slides outline
*   840b365 merge: stages 6-8 (autoscaling, experiments, economics validation)
|\  
| * 76272ca docs(stage7-8): EXPERIMENT_RESULTS, EXPLAINED, design-vs-implementation and evidence index
| * 376ec38 exp(stage7-8): Low/Normal/Peak static + 3x autoscaled runs, elasticity ramp, ops scenarios, dashboard sessions, charts, 3.3 table, economics validation
| * 776b8fd feat(stage10): demo tenant script, tasks.py demo/monitoring/autoscale/evidence targets, screenshot checklist
| * fb648df docs(stage6): EXPLAINED, design-vs-implementation, evidence index
| * e0e8ae9 feat(stage7-8): run_all driver, ops scenarios, charts, table filler, sysinfo, economics validator; S2 headroom via env
| * 8f1ab62 exp(stage6): autoscaled ramp (worker 1->4->1, 0/1491 failed probes) and 150x stress ramp (api 2->4->2, worker 1->10)
| * 92fb420 feat(stage6): policy.yaml, pure decision function with tests, host-run autoscaler with decision log and serving-time measurement
|/  
*   6b6d2c4 merge: stages 2-5 (what-if, dashboard, reliability, observability)
|\  
| * 58c4e5a docs(stage2-5): EXPLAINED, design-vs-implementation and evidence index entries
| * 497e099 fix(stage5): quieter docker-stats exporter, probe uses API_PORT
| * b0609d2 test(stage4): API cross-tenant leak test, worker-kill no-lost-jobs evidence, pip-audit scan
| * 7b796d0 fix(stage3): container import path, Decimal crash in strategy tab, lazy PDF, capped tables; Playwright load + role-gating evidence
| * 9972ce0 fix(stage4): atomic Lua orphan reaper, job ids, requeue-before-ack, key-cache TTL, back-fill roll-up via dirty tenant-days
```

## Web app, verified prices and final report (2026-12-21)

- Prices: every Assignment 2 Appendix C price re-checked against AWS price data (unchanged); public IPv4 charge added
  (`results/prices/aws_price_check_2026-12-21.csv`). Economics now uses Tables 12/15/16/18 from the Assignment 2 report
  (`docs/reference/`): ramp under-provisioned 1.9 % and over-provisioning 1.26 (both targets met).
- Web app (`web/`, React, served by nginx at `/`): sign-up with generated fleet, overview, VMs, live savings sandbox,
  what-if, price analytics, billing, settings, live architecture, load control room (`control/control.py`), project tour.
  Back end: `services/api/webapi.py`, migration 0007, worker fleet generation and custom what-if. 44 tests pass;
  `scripts/smoke_webapi.py` exercises the full sign-up flow. Screenshots: `docs/evidence/web/`.
- Final report: `docs/report/CloudWaste_Deliverable3_Report.docx` and `.pdf` (19 pages), generated by
  `node docs/report/build_report.js`; diagrams by `python experiments/make_diagrams.py`.
- Open: fill in group names/IDs, instructor, date and repository URL on the title page.
