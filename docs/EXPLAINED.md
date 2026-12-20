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

## Stage 2 - A deterministic "simulated cloud" and a real what-if

**What was built.** `libs/simcore/` is a small pure-Python package that computes each VM's *demand* (vCPU and GB in
use) from `(seed, vm_id, timestamp)` with a hash function - no random-number state - so the same fleet and time window
can be regenerated exactly. Monitoring only ever sees *utilisation* = demand / capacity, capped at 100 %. The hidden
truth (seed, profile, base need) is stored per VM in `vm_model`. A what-if job now takes a strategy's new sizes, re-runs
the demand model against the new capacities and measures cost, average/p95 CPU, risk (> 85 %) and saturation
(demand > capacity). `experiments/strategy_eval.py` does this for the Assignment 1 40-VM fleet over 10 seeds.

**Why.** Replaying stored samples on a smaller VM is dishonest: a sample capped at 100 % hides how much more the VM
wanted. Re-simulating demand shows the real saturation after down-sizing.

**Data flow.** Simulator/seed loader -> `vms` + `vm_model` + `metrics` -> worker analysis (findings, S1/S2/S3 plans)
-> what-if job reads `vm_model`, re-simulates the analysis window with new sizes -> `whatif_runs` (plus the old replay
numbers as a cross-check).

**Result.** 10 seeds: S1+S3 saves 25.5 +/- 3.6 % at 0.48 % risk, S2+S3 30.9 +/- 4.9 % at 0.61 % risk - both meet
the >= 20 % / <= 2 % goal on every seed. Single strategies do not (S2 20.0 % mean, S1 13.5 %, S3 14.2 %).
A hold-out run (measured on the *next* 14 days) gives the same savings and risk within 0.02 points.

**Three viva questions.**
1. Q: Why not just compute "after" utilisation as old % x old size / new size?
   A: Because stored samples are capped at 100 %. If a VM was already saturated, the formula underestimates demand.
   The simulator knows the uncapped demand, so re-running it measures saturation honestly.
2. Q: Did you tune thresholds until you hit 20 %?
   A: No. The protocol allowed tuning on seeds 1-5 and reporting on 6-10, but the combined strategies already met the
   goal with the design thresholds, so nothing was tuned; the failing single strategies are reported as failing.
3. Q: Why is S3's risk exactly 0 %?
   A: S3 only schedules dev/test VMs that were quiet (< 10 % peak) at night in the planning window, and the model keeps
   them quiet. It is a property of the synthetic data; a VM with nightly batch jobs would be rejected by the guard.

## Stage 3 - Dashboard to specification

**What was built.** A Streamlit dashboard with a login (tenant API key, or username + password stored as a salted
PBKDF2 hash - a deliberately slow hash so stolen hashes are hard to crack). Roles: viewer (read), analyst (+ what-if,
exports), billing (+ usage/invoice), admin (all). Tabs: fleet overview, VM detail (hourly roll-ups), strategy
comparison, what-if with before/after charts and history, cost by type/environment/owner, service health, alerts,
usage & invoice. CSV and PDF (reportlab) exports.

**Why.** FR8 asks for a dashboard; logging in and roles stop one tenant seeing another's data and gate costly actions.

**Data flow.** Browser -> Streamlit -> PostgreSQL as role `cw_app` with `app.tenant_id` set, so row-level security
filters every query to the signed-in tenant. What-if buttons push a job onto the Redis queue.

**Measured.** `experiments/dashboard_load.py` (headless Edge, 20 fresh sessions, 1,500-VM tenant): login form p95
2.97 s; sign-in -> fully rendered dashboard p95 2.80 s; both together p95 5.63 s (dashboard container limited to
0.25 vCPU as in the design). Role gating checked with three users (`results/dashboard_roles_*.json`).

**Three viva questions.**
1. Q: How does the dashboard make sure tenant A never sees tenant B's VMs?
   A: It connects as a non-superuser role and sets `app.tenant_id` per transaction; PostgreSQL row-level security
   policies only return rows whose `tenant_id` matches. Even a bug in a WHERE clause cannot leak other rows.
2. Q: Is your 3-second page-load target met?
   A: Each half is (form 2.97 s, dashboard after sign-in 2.80 s p95) but the full cold path is 5.6 s. Most of it is
   Streamlit's own start-up on a quarter of a CPU; the database queries take about 0.1 s.
3. Q: Why do tables show only 200 rows?
   A: Rendering 1,500-row tables on every rerun cost seconds; the full data is in the CSV/PDF exports.

## Stage 4 - Reliability, billing, export/delete and tenant isolation

**What was built.** A reliable queue: a worker atomically moves a job from `jobs` to its own `processing:<id>` list
(`BLMOVE`), keeps a heartbeat key alive, and removes the job only when done. If a worker dies its heartbeat expires and
an elected reaper moves the job back (an atomic Lua script, so the move cannot be half-done); after 3 failures the job
goes to `jobs:dead`. Alerts (collector silent > 15 min, new waste found) are stored and e-mailed via SMTP or logged.
Usage metering + `economics/billing.py` implement the Table 14 plans. `GET /v1/export` returns a zip of CSVs;
`DELETE /v1/tenant` needs a one-time confirmation token. Row-level security on every tenant table, API key rotation,
rate limit (HTTP 429), request size limit, audit log.

**Why.** FR9-FR11 and risk R3 (cross-tenant leak); a lost job means a customer silently gets no analysis.

**Evidence.** `experiments/worker_kill_test.py`: 12 jobs, a worker `docker kill`-ed mid-job, the job finished on the
other worker on attempt 2, 0 lost (`results/worker_kill_*.json`). `tests/test_tenant_isolation.py` (through the API)
and `tests/test_stage4.py` (SQL as `cw_app`) prove isolation. `docs/evidence/security_scan.txt` (pip-audit).

**Three viva questions.**
1. Q: What happens if a worker crashes halfway through a job?
   A: The job is still in that worker's processing list. Its heartbeat key expires after 30 s; within the next reaper
   run (every 60 s) the job is moved back to the queue with attempts+1 and another worker runs it.
2. Q: Can a job run twice?
   A: Yes - delivery is "at least once", like SQS. Analysis results are overwritten per tenant, so a repeat is harmless.
3. Q: How is the invoice calculated?
   A: The plan comes from `tenants.plan`; monitored VMs = the maximum daily snapshot of distinct reporting VMs in the
   month; what-if runs are counted from `usage_events`; runs above the plan's allowance cost $0.50 each.

## Stage 5 - Observability

**What was built.** The API and worker expose Prometheus metrics (`/metrics`): request counts and latency histograms,
ingested samples, queue/processing/dead lengths, job duration by kind, VMs analysed, DB pool size. The `monitoring`
compose profile runs Prometheus (finds every scaled replica through Docker DNS), Grafana with a provisioned datasource
and dashboard, and cAdvisor. `experiments/export_prometheus.py` dumps the key series to CSV for each experiment.

**Why.** Experiments need machine-readable evidence of CPU, memory, latency and queue length over time.

**Gotcha.** On this Docker Desktop (containerd image store) cAdvisor cannot see the workload containers, so
`monitoring/docker_stats_exporter.py` runs on the host and republishes `docker stats` as Prometheus gauges
(`cloudwaste_container_cpu_cores`, `..._memory_bytes`, `..._count`). Start it with
`python monitoring/docker_stats_exporter.py --port 9101` before an experiment.

**Three viva questions.**
1. Q: How does Prometheus find three API replicas?
   A: `dns_sd_configs` asks Docker's DNS for `api`, which returns one address per replica, every 10 s.
2. Q: Why the custom exporter instead of cAdvisor?
   A: cAdvisor could not map containers on this Docker Desktop storage driver (verified: no CloudWaste series); the
   fallback is allowed by the brief and documented.
3. Q: What is a histogram quantile?
   A: Latencies are counted into buckets; `histogram_quantile(0.95, ...)` estimates the value below which 95 % of
   requests fell, i.e. the p95 latency.

## Stage 6 - Automatic scaling

**What was built.** `autoscaler/autoscaler.py` runs on the host every 10 s. It reads three signals - API CPU as % of
its 0.5 vCPU limit (`docker stats`), waiting jobs per worker (Redis), dashboard memory % - and feeds them to a pure
function `autoscaler/policy.py::decide()` together with the rules in `autoscaler/policy.yaml` (Table 11: api 2-6,
out > 60 % for 2 min, in < 30 % for 15 min; worker 1-10, out > 5 jobs/worker, in after 10 min empty). If the answer is
"scale", it runs `docker compose up -d --no-recreate --scale <svc>=N`. Every action goes to `results/scaling_events.csv`,
followed by a `serving` row that says how long the new container took to answer. Experiment mode divides all policy
times by 10 (stated in every log row). Extras: cool-down, kill-switch file `autoscaler/STOP`, 07:30 weekday pre-warm.

**Why.** The design promises elasticity: capacity follows demand automatically, and upper bounds stop a cost runaway.

**Data flow.** docker stats + Redis -> signals -> decide() (state: breach timers, last action) -> docker compose ->
new container -> nginx (DNS re-resolve every 5 s) / Redis heartbeat -> serving.

**Measured (Stage 6 runs).** Normal-speed ramp (60x time compression): workers 1 -> 4 at Peak, back to 1 after the
queue stayed empty, API stayed at 2 (CPU <= 37 % of limit), 0 of 1,491 probe requests failed. Stress ramp (150x): API
2 -> 3 -> 4 -> 3 -> 2 and workers 1 -> 10 (the upper bound); new workers registered 3.1-17.7 s after the decision
(median 4.6 s), new API replicas answered through nginx 11.7 s and 12.4 s after the decision. The only failed probe
(1 of 1,170) happened while the host CPU was saturated just before the API scale-out, none during scale-in.

**Three viva questions.**
1. Q: How do you stop the autoscaler from flapping up and down?
   A: The scale-out and scale-in thresholds are far apart (hysteresis), a breach must last a minimum time, there is a
   cool-down after every action, and the timers reset after each action. A unit test feeds an oscillating signal for
   5,000 s and checks that nothing happens.
2. Q: Your scale-out takes seconds - does that prove the design's 5-minute target?
   A: Only for the container layer. Containers start in seconds because the image is already local. On AWS a new EC2
   node takes minutes; that part of the design is not proven by this experiment.
3. Q: Why can't the dashboard scale?
   A: Locally one Streamlit container owns host port 8501, so a second replica cannot bind it. The policy is still
   evaluated but bounded to one replica; on AWS the ALB would spread sessions across tasks.

## Stage 7 - Experiments and operational evidence

**What was built.** `experiments/ramp.py` is the load generator: tenants with 50 simulated VMs each post one batch per
tick (5 s = one 5-minute tick, i.e. 60x faster than real time) and simulated dashboard users call the API. It samples
replicas, CPU, memory, queue length and latency every 5 s, then writes a timeseries CSV, a summary JSON and a row of
`results/summary.csv`. `experiments/run_all.py` runs Low / Normal / Peak once with a fixed ("static") layout and three
times with the autoscaler, then a continuous low-normal-peak-normal-low ramp. `experiments/ops_scenarios.py` runs the
operations: kill an API replica, rolling update with rollback, backup/restore, Postgres restart; each has an
availability probe (a script that calls `/health` 4 times per second and logs failures). `fill_table.py` and
`make_charts.py` turn the files into the brief's table and figures - no hand-typed numbers.

**Why.** Brief sections 3.3/3.4 ask for measured behaviour under low, normal and peak load, and for operations.

**Key results** (`docs/EXPERIMENT_RESULTS.md`). 12 scenario runs, 0 errors, 0 failed probes. Peak (5,000 VMs):
1,497.5 samples/s, ingest p95 143 ms, up to 8 workers. Static Low layout under Peak load: 493 waiting jobs vs 119
autoscaled. Ramp: 28.1 % cheaper than a fixed Peak layout (design claimed >= 50 %), under-provisioned 1.9 % of the time
(target < 2 %), over-provisioning ratio 1.26 (target <= 1.3), using Table 12's definitions. Rolling update: 0 of 853 probes failed and the S2 result
changed and changed back. Dashboard: 0.27 MB per extra session - CPU, not memory, limits it.

**Three viva questions.**
1. Q: What does "time compression" mean in your experiments?
   A: One 5-minute collector interval is replayed every 5 s, so a 150-s test equals 2.5 hours of real traffic at the
   scenario's VM count. Policy timers are divided by 10, so the autoscaler reacts relatively slower than in the design.
2. Q: Why did you not reach the design's 50 % saving from autoscaling?
   A: The ramp is short with a long Peak share, the 2-node minimum dominates at low load, and scale-in is deliberately
   slow (one worker per minute of empty queue). The measured saving vs a fixed Peak layout was 28.1 %.
3. Q: How did you prove the rolling update had zero downtime?
   A: The probe ran throughout and recorded which version answered: both 1.0 and 1.1 appear, 0 of 853 requests failed,
   and the S2 recommendation count changed from 12 to 10 VMs and back after rollback.

## Stage 8 - Economics validation

**What was built.** `economics/validate.py` reads the measured runs and prices them with the Assignment 2 cost model:
measured mean containers -> memory rule -> number of m5.large nodes; measured bytes per stored sample -> storage;
DB instance, network and operations stay design inputs (they cannot be measured on a laptop). It writes
`docs/ECONOMICS_VALIDATION.md`, `results/economics_validation.csv` and two charts.

**Why.** Brief 3.5 asks whether the estimated costs hold, from the provider's and the customer's side.

**Key results.** Measured-resource cost per VM: $1.74 (Low), $0.86 (Normal), $0.49 (Peak) vs design $1.75 / $0.88 /
$0.54. The Peak difference (-$221/month) comes from compute: the measured layout fits in the 2-node minimum, the design
assumed 5 nodes, largely for dashboard memory that was not needed (0.27 MB per session measured). Customer: a 40-VM
fleet pays $100/month (Growth plan) and saves $1,644 (S1+S3, 25.5 %) to $1,992 (S2+S3, 30.9 %) per month; break-even
saving is 1.55 %.

**Three viva questions.**
1. Q: Did you measure the AWS cost?
   A: No - everything ran locally. We measured resource use and priced it with AWS list prices (allowed by the brief);
   the mapping and every unmeasured input are stated in `docs/ECONOMICS_VALIDATION.md`.
2. Q: Why is your Peak cost lower than the design?
   A: Measured replicas need fewer nodes than the design assumed; mostly because dashboard sessions need far less memory
   than 0.4 GB each. Real customers using the dashboard interactively would use more CPU, so this is optimistic.
3. Q: Is the service worth it for a customer?
   A: At the measured 25-31 % saving on a $6,447/month fleet, net benefit is $1,544-$1,892 per month for $100; even the
   cautious 10 % case gives $545/month. Break-even needs only 1.55 % saving.
