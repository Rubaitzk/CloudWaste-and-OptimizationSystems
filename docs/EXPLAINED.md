# Plain-English explanations (agent appends one section per stage)

## Stage 0 - The scaffold runs in Docker

**What was built / changed.**
- We got the starter system running on this laptop with Docker Compose: nginx (front door) -> api (xN) -> postgres,
  plus a Redis queue -> worker (xN) -> postgres, a Streamlit dashboard, and a simulator that acts as the collector agent.
- Fixes needed to run it here: (a) `pip install` downloads were timing out through Docker Desktop's slow proxy, so the
  Dockerfiles now use a 300-second timeout and a persistent BuildKit pip cache mount so retries don't re-download;
  (b) TCP port 8080 on this laptop is already held by MiniTool ShadowMaker's backup agent, so the host port for nginx is
  now configurable (`API_PORT` in `.env`; 8081 here, default stays 8080); (c) Windows has no `make`, so `tasks.py` offers
  the same commands; (d) `.gitattributes` forces LF line endings so files mounted into containers don't get Windows CRLF.
- `README.md` quick start rewritten to exactly the commands that worked (plus notes about the port override and the
  first-analysis timing).

**How data flows (one sentence).** The simulator POSTs batches of 5-minute CPU/memory samples to `/v1/ingest` through
nginx; the API stores them in Postgres (idempotent by tenant, VM, timestamp) and pushes an `analyze` job onto a Redis list;
a worker pops the job, computes per-VM statistics in SQL, applies the classification/strategy rules and writes findings and
recommendations; the dashboard reads those tables.

**Why it matters.** This is the evidence that the "cloud architecture" from Assignment 2 actually works locally: a
load-balanced stateless API tier that scales horizontally (`--scale api=3`) and workers that scale independently.

**Three viva questions.**
1. Q: How do you know nginx really load-balances across replicas?
   A: We scaled to 3 API replicas and called `/health` 30 times; the `host` field (container hostname) split 17/12/1 across
   three hosts. We then killed one replica (`docker kill cloudwaste-api-2`); 30 further requests all succeeded and were
   answered by the remaining two hosts.
2. Q: Why did port 8081 appear in your demo?
   A: On this laptop TCP 8080 is already bound by MiniTool ShadowMaker's AgentService, so `docker-compose.yml` makes the
   host port configurable (`API_PORT`, default 8080) and our local `.env` sets 8081. A local-environment difference only.
3. Q: What happened to the first analysis job after seeding 14 days of history?
   A: The very first POST triggered an `analyze` job while the back-fill was still arriving (<7 days present), and a
   60-second throttle (`ANALYSIS_MIN_INTERVAL`) held further jobs. A tick after the throttle expired queued a fresh job
   that saw the full 14 days: 16 idle, 40 over-provisioned, 12 under-provisioned, 52 right-sized; S1/S2/S3 monthly
   savings $2,102.40 / $3,924.48 / $1,937.21.

## Stage 1 - Data layer hardening and bulk loading

**What was built.**
- **Migrations.** "Run `schema.sql` at API start" is replaced by numbered SQL files in `db/migrations/`
  (`0001_init` base schema, `0002_metrics_partitioned`, `0003_metrics_hourly`) and a small runner `db/migrate.py`.
  The runner takes a Postgres advisory lock (so several API/worker replicas can start at once), records applied
  versions in `schema_migrations`, runs each migration in one transaction, and is idempotent (a second call applies
  nothing). Both API and worker run it at startup. `0002` also upgrades an old non-partitioned `metrics` table
  (rename -> create partitioned table -> copy rows -> drop legacy).
- **Partitioning.** `metrics` is RANGE-partitioned by day on `ts` (UTC): one table per day `metrics_YYYYMMDD`, plus a
  `metrics_default` safety-net partition. The primary key includes `ts` as required. One worker (Redis lock) runs
  maintenance at startup and daily: creates partitions for today-30 .. today+3.
- **Roll-ups & retention.** `metrics_hourly(tenant_id, vm_id, hour, n, min/avg/p95/max for cpu and mem)`; finished UTC
  days are aggregated once (bookkeeping in `metrics_rollup_days`) and only then are raw day partitions older than 30
  days detached and dropped (`RAW_RETENTION_DAYS`). The design's S3/Parquet archive is replaced by these roll-ups
  (+ tenant export in Stage 4) - recorded in `DESIGN_VS_IMPLEMENTATION.md`.
- **Bulk loader** `tools/seed_db.py`: generates fleets with the simulator's generator and COPYs samples straight into
  Postgres using 4 worker processes (own connection each, one transaction per batch, rotated insertion order per VM).
  1,500 VMs x 14 days = 6,048,000 rows in **77.08 s** (target < 2 min). 350 VMs x 14 days: 13.81 s. A full 5,000-VM x
  14-day Peak load did not fit on this machine's disk (~3.2 GB needed vs 2.07 GB free on C:) - report it and use reduced
  history for Peak in Stage 7.
- **Sizing evidence** (`docs/evidence/storage_sizing.md`): measured ~160 B/row (heap 68.3, indexes 92.0) -> 3.02M /
  12.96M / 43.2M rows per month for 350 / 1,500 / 5,000 VMs match the design's row counts; measured size 0.49 / 2.08 /
  6.93 GB vs design 0.2 / 0.8 / 2.8 GB (~2.4-2.6x).
- **EXPLAIN** (`docs/evidence/explain_*.txt`): dashboard queries < 0.2 ms; `count(*)` over 6M rows 720 ms (parallel seq
  scan); worker `STATS_SQL` uses the PK index per VM + the `(tenant_id, ts)` index for the `max(ts)` InitPlan: 562 ms
  for a 40-VM tenant (design Normal = 50 VMs/tenant), 14.7 s worst-case when one tenant holds all 1,500 VMs (6M rows).
  No additional index was added (the plans already use the existing indexes).
- **Tests**: 12 pass (7 unit + 5 integration): migrations recorded/idempotent, partition routing + default partition,
  roll-up math (p95 38.5 of 10/20/30/40) + retention only after roll-up, fixed-seed 40-VM snapshot.

**How data flows.** Ingest inserts into the parent `metrics` table; Postgres routes each row to the day partition for
its UTC `ts` (or `metrics_default` when that day has no partition yet). The worker's daily maintenance rolls finished
days into `metrics_hourly` (one row per VM per hour with min/avg/p95/max) and then drops raw partitions older than 30
days. Only roll-ups remain for older history.

**Three viva questions.**
1. Q: Why partition by day instead of deleting old rows?
   A: Dropping a whole partition is O(1) (no dead tuples or vacuum), and queries filtering on `ts` prune to only the
   needed days. A default partition means a row for an unexpected day can never fail the insert.
2. Q: Why is the migration runner safe when three API replicas start together?
   A: It takes one Postgres advisory lock (`pg_advisory_lock`), so only one process applies pending migrations; the
   others wait on the lock and then find `schema_migrations` up to date. Each migration runs in a transaction.
3. Q: How fast can you load realistic history, and how did storage compare with the design's estimate?
   A: 1,500 VMs x 14 days (6,048,000 rows) loads in 77 s via parallel COPY. Measured 160 B/row (68 heap + 92 indexes)
   gives ~2.08 GB/month at the Normal scale vs the design's 0.8 GB (~2.6x). Row counts match the design; the gap is
   heap/index overhead, reported honestly.
