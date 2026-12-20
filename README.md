# Cloud Resource Waste Detection & Optimization System (SE-315, Track A)

Hosted, multi-tenant service that ingests CPU/memory samples from a VM fleet, finds idle / over- / under-provisioned VMs, prices the waste,
compares three right-sizing strategies (S1 threshold, S2 percentile, S3 schedule) and runs what-if simulations. This repo is the
**implementation** of the Assignment 2 design, run locally with Docker Compose and priced as if it ran on AWS.

```
simulator/collector --HTTPS--> nginx (LB) --> api (xN) --> postgres
                                                 \--> redis queue --> worker (xN) --> postgres --> dashboard (streamlit)
```

## Quick start
```bash
cp .env.example .env              # change the passwords/tokens
docker compose up -d --build      # postgres, redis, api, worker, nginx, dashboard
curl localhost:8080/health        # -> {"status":"ok","host":"...","version":"1.0"}  (schema migrations run at api/worker start)
docker compose --profile sim run --rm simulator --tenants 3 --vms-per-tenant 40 --backfill-days 14 --tick-seconds 30 --ticks 10
# dashboard: http://localhost:8501   API docs: http://localhost:8080/docs
docker compose up -d --scale api=3 --scale worker=4      # manual scaling
python -m pytest -q tests                               # unit + integration tests (pip install pytest pandas redis psycopg[binary] psycopg-pool)
```
Notes (verified in Stage 0 on Windows 10 + Docker Desktop):
- The first analysis job may run while the 14-day back-fill is still arriving; the 60 s per-tenant throttle
  (`ANALYSIS_MIN_INTERVAL`) queues the next one on a later tick, after which findings are complete.
- **If port 8080 is already in use** (some Windows machines have it taken, e.g. by a backup agent): put `API_PORT=8081`
  and `API_URL=http://localhost:8081` in `.env`, then use `curl localhost:8081/health` and `http://localhost:8081/docs`.
  The host-run experiment scripts read `API_URL`, `ADMIN_TOKEN`, `POSTGRES_USER`, `POSTGRES_DB` and
  `COMPOSE_PROJECT_NAME` from `.env` when they are not already set in the environment.
- **Windows:** `make` is unavailable - use the cross-platform task runner `python tasks.py <target>`
  (`up`, `down`, `reset`, `logs`, `seed`, `test`, `scale-low`, `scale-normal`, `scale-peak`, `ps`, `demo`).
  Use `Copy-Item .env.example .env` instead of `cp`.

Experiments: `python experiments/run_scenario.py --scenario low|normal|peak --note "api=2 worker=3"` (needs `pip install requests`).
Cost model: `python economics/cost_model.py`.

## Data layer (Stage 1)
- **Migrations**: numbered SQL files in `db/migrations/*.sql`, applied at API and worker startup by `db/migrate.py`
  (Postgres advisory lock so several replicas can start together; applied versions recorded in `schema_migrations`).
- **Partitions**: `metrics` is daily RANGE-partitioned on `ts` (UTC days) with a `metrics_default` safety-net partition;
  partitions are named `metrics_YYYYMMDD`.
- **Roll-ups + retention**: `metrics_hourly` stores per-VM-hour `n, min, avg, p95, max` for cpu and mem. One elected
  worker (Redis lock) runs daily maintenance: creates partitions for today-30 .. today+3, rolls up finished UTC days,
  then detaches/drops raw partitions older than `RAW_RETENTION_DAYS` (default 30) - only after their roll-up is recorded.
- **Bulk loader**: `python tools/seed_db.py --vms 1500 --tenants 1 --days 14 --seed 1` (or `python tasks.py seed-db --vms ...`)
  generates fleets with the simulator generator and COPYs them directly into Postgres through the localhost-only port
  `POSTGRES_PORT` (5432). Needs `pip install "psycopg[binary]"`. Measured: 1,500 VMs x 14 days (6,048,000 rows) in 77 s.
- Integration tests (`tests/test_data_layer.py`) use a throwaway database and skip automatically when Postgres is not
  reachable; the fixed-seed regression snapshot is `tests/fixtures/analysis_snapshot.json`.

## Before you commit (secret guard)
```bash
python tasks.py hooks            # once per clone: git config core.hooksPath .githooks
python tasks.py check-secrets    # full scan of tracked files (add --staged for the index)
```
- The pre-commit hook runs `scripts/check_secrets.py --staged` and blocks commits whose added lines look like real
  credentials (tenant `cw_...` API keys, non-placeholder `*TOKEN/*PASSWORD/*SECRET=...` values, URL passwords, AWS/GitHub
  tokens, private-key blocks). Placeholders from `.env.example` and `${VAR}` interpolations are allowed.
- Deliberate false positive? add `secret-scan-allow` in a comment on that line.
- `.env` is gitignored; only `.env.example` (placeholders only) is committed.

## Layout
`services/{api,worker,simulator,dashboard}` - containers | `db/` - migrations, migration runner, maintenance helpers |
`nginx/` - load balancer | `experiments/` - load tests + availability probe | `tools/` - bulk loader (`seed_db.py`) |
`economics/` - cost model | `tests/` | `tasks.py` - cross-platform task runner | `docs/` - plan, runbook, report outline, viva checklist | `AGENTS.md` - instructions for the coding agent.

## Status
See `docs/STATUS.md`. Verified so far:
- Stage 0: Docker build/compose on Windows 10 + Docker Desktop, nginx scale-out and replica kill, simulator back-fill,
  dashboard findings, `docker stats` parsing in the experiment runner, 7 unit tests.
- Stage 1: migrations on fresh/legacy DBs, daily partitioning + default partition, worker roll-up/retention maintenance,
  bulk loader (1,500 VMs x 14 days in 77 s), EXPLAIN at 1,500 VMs, storage sizing; 12 tests (7 unit + 5 integration).
