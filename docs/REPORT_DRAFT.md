# Deliverable 3 - Cloud Resource Waste Detection and Optimization System (draft)

> Draft for the team to rewrite in their own words. Every number comes from a file in `results/` or a generated doc
> (cited in brackets). `[SCREENSHOT: name]` marks where to insert an image from `docs/evidence/SCREENSHOT_CHECKLIST.md`.

## 1. Overview
Organisations pay for cloud VMs that sit idle or are larger than needed. Our Track A system is a hosted, multi-tenant
service: a collector sends CPU/memory samples every 5 minutes, the service classifies each VM (idle, over-provisioned,
under-provisioned, right-sized), prices the waste and compares three right-sizing strategies - S1 threshold (one size
down, guarded), S2 percentile (p95 + 20 % headroom) and S3 schedule (stop dev/test VMs at night and weekends). A what-if
re-simulates the fleet with the recommended sizes. The service is advisory only. Repository: `<GitHub URL>`.

## 2. System demonstration (3.1)
**As built** [SCREENSHOT: sys_compose_ps.png]: nginx (load balancer, stands in for the ALB) -> FastAPI ingestion API
(N replicas) -> PostgreSQL 16 (stands in for RDS; daily partitions, hourly roll-ups, row-level security) and Redis
(stands in for SQS; reliable queue with processing lists, heartbeats and dead-letter list) -> analysis workers
(N replicas) -> PostgreSQL -> Streamlit dashboard. A host-run autoscaler scales api/worker; Prometheus + Grafana monitor.

**Workflow** [SCREENSHOT: dash_overview.png, dash_vm_detail.png, dash_strategies.png, dash_whatif.png]:
1. Collector `POST /v1/ingest` (API key, hashed in the DB) -> samples into the tenant's partition, an analysis job into Redis.
2. A worker claims the job atomically (`BLMOVE`), aggregates 14 days in SQL, classifies VMs, plans S1/S2/S3.
3. The dashboard (login with roles viewer/analyst/billing/admin) shows findings, strategies, cost views, what-if
   before/after, alerts, usage/invoice; CSV and PDF export.
4. A what-if re-runs the deterministic demand model with the new sizes (`simulation_mode=resimulated`); for the demo
   tenant the S2 run went from $6,657.60 to $5,396.16 per month.

**Design vs implementation**: see `docs/DESIGN_VS_IMPLEMENTATION.md` (Compose instead of ECS/EC2, Redis instead of
SQS, one Postgres instead of Multi-AZ RDS, host autoscaler instead of ECS service scaling, docker-stats exporter
instead of CloudWatch, dashboard fixed at one replica).

## 3. Deployment and resources (3.2)
| Component | Image | Replicas | CPU / memory limit | AWS equivalent |
|---|---|---|---|---|
| nginx | nginx (compose) | 1 | - | Application Load Balancer |
| api | python:3.12-slim + FastAPI | 2-6 (autoscaled) | 0.5 vCPU / 0.5 GB | ECS task on m5.large nodes |
| worker | python:3.12-slim | 1-10 (autoscaled) | 0.5 vCPU / 2 GB | ECS task |
| dashboard | python:3.12-slim + Streamlit | 1 | 0.25 vCPU / 2 GB | ECS task |
| postgres | postgres:16 | 1 | 2 vCPU / 2 GB | RDS PostgreSQL (db.m5.large) |
| redis | redis:7-alpine | 1 | 0.5 vCPU | SQS |
| monitoring | Prometheus 2.55, Grafana 11.4, cAdvisor | 1 each | - | CloudWatch |

Deployed with `python tasks.py demo` (= `docker compose up -d --build` + demo tenant). Host: 8 vCPU / 7.63 GiB for
Docker [`results/machine_spec.json`]. Monthly cost estimates per scenario: section 6.

## 4. Workload and elasticity experiment (3.3)
**Method** (`docs/EXPERIMENT_RESULTS.md` section 1): full design sizes (350 / 1,500 / 5,000 VMs; 8 / 32 / 120 users),
one 5-minute tick = 5 s (60x), autoscaler times / 10, 150 s per scenario + 150 s idle, 3 autoscaled repetitions and one
static run per scenario, availability probe throughout. Dashboard users are API clients; browser sessions measured
separately.

| Performance metric | Low | Normal | Peak |
|---|---|---|---|
| Number of users/jobs | 350 VMs, 8 users, 60 jobs | 1,500 VMs, 32 users, 269 jobs | 5,000 VMs, 120 users, 975 jobs |
| Requests or jobs processed | 213 requests / 10,650 samples | 911 / 45,550 | 3,018 / 150,900 |
| CPU utilization | 0.14 cores (API 3.5 % of limit) | 0.41 cores (7.5 %) | 3.35 cores (37.4 %) |
| Memory utilization | 1,305 MB | 1,346 MB | 1,794 MB |
| Number of containers | api 2, worker 1 | api 2, worker 1 | api 2, worker 4.8 mean / 8 max |
| Response time or job completion time | ingest p95 71.6 ms, job 274 ms | 65.6 ms, 285 ms | 143.4 ms, 753 ms |
| Throughput | 96.8 samples/s | 414.1 samples/s | 1,497.5 samples/s |
| Estimated operating cost | $610 / month | $1,283 / month | $2,461 / month |
[`docs/evidence/table_3_3.md`, medians of 3 runs; ranges there]

Charts: [`docs/figures/ramp_timeline.png`], [`docs/figures/scenario_latency.png`], [`docs/figures/scenario_queue.png`],
[`docs/figures/service_cpu_mem.png`]. [SCREENSHOT: exp_grafana_overview.png]

**Discussion.** Resources followed demand in the worker tier (jobs/min x16 from Low to Peak; workers 1 -> 8). The API
was not a bottleneck at design Peak (37 % CPU of limit); it scaled 2 -> 4 only in a 150x stress run. Static layouts show
the two failure modes: Peak layout under Low load = 5.33x over-provisioned ($734 vs $610/month); Low layout under Peak
load = 493 waiting jobs. Elasticity ramp: scale-out median 16.0 s from breach to a serving worker, 0 failed requests
during scale-in, over-provisioning ratio 1.17 (target <= 1.3, met), under-provisioned time 23.6 % (target < 2 %, not
met - step scaling of +1 worker per cool-down is too slow for a sudden step), and 28.1 % lower compute cost than a fixed
Peak layout (design claimed >= 50 %). Bottlenecks: worker backlog at Peak, the shared host CPU, the dashboard's
0.25 vCPU, the single Postgres node.

## 5. Operational feasibility (3.4)
| Scenario | Result | Evidence |
|---|---|---|
| Kill 1 of 2 API replicas | 0 of 206 probes failed | `results/ops_kill_api_*.json` [SCREENSHOT: ops_kill_api.png] |
| Kill a worker mid-job | 12/12 jobs completed, 0 lost (retried by the other worker) | `results/worker_kill_*.json` |
| Rolling update 1.0 -> 1.1 (S2 headroom 1.20 -> 1.25) + rollback | 0 of 853 probes failed; update 30.4 s, rollback 31.2 s; S2 for tenant 1: 12 VMs/$1,752 -> 10 VMs/$1,471.68 -> 12/$1,752 | `results/ops_rolling_update_20261220T194126Z.json` |
| Backup + restore | dump 28.1 s (125 MB), restore 58.0 s, row counts match | `results/ops_backup_restore_*.json` |
| Postgres restart | DB path back after 1.4 s, 1 of 214 probes failed | `results/ops_postgres_restart_*.json` |

Implications: availability is protected by replicas + nginx retry for the stateless tiers, but Postgres is a single
point of failure (design: Multi-AZ RDS); the reliable queue makes worker loss a delay, not data loss; updates use
graceful SIGTERM and one replica at a time; backups contain every tenant's data and must be encrypted; extra replicas
during updates cost one container for ~8 s per step.

## 6. Economics validation (3.5)
(`docs/ECONOMICS_VALIDATION.md`, `results/economics_validation.csv`, [`docs/figures/econ_cost_stack.png`])

| Scenario | Design total $/month | Measured-resource total | Delta | Cost per VM design -> measured |
|---|---:|---:|---:|---:|
| Low | 610.41 | 610.41 | 0.00 | 1.75 -> 1.74 |
| Normal | 1,319.57 | 1,282.77 | -36.79 | 0.88 -> 0.86 |
| Peak | 2,681.52 | 2,460.77 | -220.75 | 0.54 -> 0.49 |

Deltas come from compute: measured replicas fit 2 nodes at Normal/Peak (design 2.5 / 5). The design sized Peak largely
for dashboard memory (0.4 GB per session); measured 0.27 MB per extra session. Storage: measured 162.4 bytes per sample
-> 0.49 / 2.10 / 7.02 GB per month, below the allocated 20 / 20 / 50 GB. Network, DB instance and operations hours are
design inputs (not measurable locally; actual operating hours to be supplied by the team). Provider margin at measured
cost: 39.3 % / 67.8 % / 80.9 %. Sensitivity (Normal): margin 60.4-72.6 % for +-20 % VMs, 62.6-71.6 % for +-15 % price,
65.8-69.8 % for +-15 % AWS prices.

**Customer view** (Growth plan $2.50/VM): the 40-VM Assignment 1 fleet ($6,447.36/month) pays $100/month; measured
saving S1+S3 25.50 % -> net $1,544/month, S2+S3 30.90 % -> net $1,892/month; cautious 10 % -> $545/month; break-even
saving 1.55 %. A customer's bill follows the number of monitored VMs, so low-demand months cost less.

## 7. Results of the tool itself
10 seeds, 40-VM fleet (`docs/RESULTS_STRATEGIES.md`): S1 13.48 +/- 3.67 % saving / 0.41 % risk; S2 20.00 +/- 4.47 % /
0.51 %; S3 14.19 +/- 5.18 % / 0 %; **S1+S3 25.50 +/- 3.62 % / 0.48 %; S2+S3 30.90 +/- 4.92 % / 0.61 %**. Goal
(>= 20 %, <= 2 % on every seed) met by both combinations, not by single strategies; no thresholds tuned; hold-out window
gives the same result within 0.02 points.

## 8. Limitations, lessons, future work
Single laptop (load generator shares CPU); time compression; synthetic deterministic workload; no real AWS bill;
single Postgres; Table 12 definitions re-stated; dashboard page load 4-6 s (CPU-bound). Lessons: verify in the real
app (two dashboard crashes and a roll-up gap were found only by end-to-end runs); measure before sizing (dashboard
memory). Future: backlog-proportional scaling, CPU-based dashboard scaling, WAL archiving for a 5-minute RPO, a real
cloud deployment (Stage 9, optional).

## 9. Appendix
How to run: `README.md`. Evidence: `docs/EVIDENCE_INDEX.md`. Demo: `docs/DEMO_SCRIPT.md`.
