# Experiment results (Stage 7) - brief sections 3.2, 3.3 and 3.4

Every number below is copied from a file in `results/` (named next to it). Regenerate the table with
`python experiments/fill_table.py`, the charts with `python experiments/make_charts.py`.

## 1. Method

- **Machine** (`results/machine_spec.json`): Windows 11, Intel 8 logical CPUs, Docker Desktop (WSL2) with 8 CPUs and
  7.63 GiB, Docker 29.8.2, Compose 5.5.1. One host runs the whole stack **and** the load generator, so they compete
  for the same 8 vCPUs.
- **Container limits** (docker-compose.yml = design): api 0.5 vCPU / 0.5 GB, worker 0.5 vCPU / 2 GB, dashboard
  0.25 vCPU / 2 GB, Postgres 2 vCPU / 2 GB, Redis 0.5 vCPU.
- **Load generator** `experiments/ramp.py`: each tenant = one collector with 50 VMs that posts one batch per tick;
  simulated dashboard users call `/v1/summary` every 3-6 s and post a what-if with probability 0.2. Every ingest
  queues an analysis job (max one per tenant per 60 s). Tenants are created and back-filled with 6 h of history first.
- **Time compression**: one 5-minute collector tick = 5 s (60x). Autoscaler "experiment mode" divides policy times by
  10 (scale-out persistence 2 min -> 12 s, cool-down 3 min -> 18 s, API scale-in 15 min -> 90 s, worker scale-in
  10 min -> 60 s). The two factors differ, so policy reaction is ~6x *slower* relative to the load than the design.
- **Scenario sizes** (design, not reduced): Low 350 VMs / 8 users, Normal 1,500 / 32, Peak 5,000 / 120.
- **Runs** (`python experiments/run_all.py --reps 3 --ramp`): each scenario = 150 s at the scenario load (measured)
  + 150 s idle (scale-in observation, not in the table). Autoscaled runs start at api=2, worker=1, three repetitions;
  one static run per scenario with a deliberately mismatched layout: Low under the Peak layout (api 6, worker 10),
  Normal under the Normal layout (api 2, worker 3), Peak under the Low layout (api 2, worker 1).
- **Dashboard users** in the table are API users. Real browser sessions were measured separately
  (`experiments/dashboard_load.py`, `experiments/dashboard_sessions.py`).
- **Over-/under-provisioning** exactly as Assignment 2 Table 12 (`docs/reference/`), computed by
  `experiments/table12_metrics.py` -> `results/table12_metrics.csv`: *under-provisioned time* = share of samples where
  ingest p95 > 500 ms (Table 3 target) or queue wait > 5 minutes; queue wait = waiting jobs x mean job time / workers,
  in real seconds (compression speeds up job arrivals 60x, not job processing). *Over-provisioning ratio* = node-hours
  supplied / node-hours needed, nodes by the Appendix B memory rule (minimum 2); needed = fewest api/workers keeping
  api CPU <= 60 % of limit and queue wait <= 5 min. The earlier replica-threshold values are kept in each summary JSON
  as `*_replica_rule`.

## 2. Results table (brief 3.3)

Full table with all 29 metrics: `docs/evidence/table_3_3.md` (`results/table_3_3.csv`). Core rows, autoscaled
median (min-max) of 3 runs:

| Performance metric | Low | Normal | Peak |
|---|---|---|---|
| Number of users / jobs | 350 VMs, 8 users; 60 jobs | 1,500 VMs, 32 users; 269 jobs | 5,000 VMs, 120 users; 975 jobs |
| Requests or jobs processed | 213 ingest requests, 10,650 samples | 911 requests, 45,550 samples | 3,018 requests, 150,900 samples |
| CPU utilisation | 0.14 cores mean (0.32 peak); API 3.5 % of limit | 0.41 cores (0.74); API 7.5 % | 3.35 cores (6.13); API 37.4 % |
| Memory utilisation | 1,305 MB | 1,346 MB | 1,794 MB |
| Containers | api 2, worker 1 | api 2, worker 1 | api 2, worker mean 4.8 / max 8 |
| Response / job time | ingest p95 71.6 ms; job avg 274 ms | 65.6 ms; 285 ms | 143.4 ms (p99 317 ms); 753 ms (p95 1,502 ms) |
| Throughput | 96.8 samples/s, 10.9 jobs/min | 414.1 samples/s, 48.8 jobs/min | 1,497.5 samples/s, 176.9 jobs/min |
| Estimated operating cost | $610/month ($1.74 per VM) | $1,283 ($0.86) | $2,461 ($0.49) |

Errors: 0 in every one of the 12 runs. Probe (`results/probe_scen_*.csv`, ~630 requests each): 0 failed in all 12 runs,
including every scale-in.

**Static vs autoscaled** (`docs/figures/scenario_*.png`):
- Low under the Peak layout: same latency (p95 70.8 ms) but 6 api + 10 workers -> over-provisioning ratio 1.84 and
  $734/month instead of $610 (+20 %).
- Peak under the Low layout (1 worker): queue reached 493 jobs (autoscaled: 119), drain 12.1 s after the load,
  yet by Table 12 not under-provisioned (estimated queue wait <= 163 s < 5 min; ingest p95 64 ms) because the
  API was not the bottleneck - the backlog was.
- The cost estimate for Peak is the same ($2,461) for static and autoscaled: by the memory rule both layouts fit the
  2-node minimum (2 AZs). Elastic savings only appear above two nodes.

## 3. Elasticity ramp (low -> normal -> peak -> normal -> low)

`results/ramp_20261220T191301Z_*`, `results/elasticity_20261220T191301Z.json`, `docs/figures/ramp_timeline.png`,
Prometheus export `results/prometheus_ramp_20261220T191301Z.csv`.

- Workers 1 -> 2 at Normal, -> 10 (upper bound) during Peak, then down 1 step every ~70 s (6 at the end of the run);
  API stayed at 2 (CPU <= 60 %). Max queue 172 jobs; ingest p95 over the run 165.1 ms; 12,731 requests, 0 errors.
- **Scale-out time**: threshold breach -> decision -> new worker registered: median 16.0 s (decision -> serving
  3.1-8.4 s; the rest is the 10 s sampling interval and the compressed persistence). In the 150x stress ramp
  (`results/stress_*`) new API replicas answered through nginx 11.7 s and 12.4 s after the decision.
  Design: new capacity within 5 minutes - met for containers. **Not proven:** EC2 node provisioning (minutes);
  the 15-minute lag of the cost model is not tested by this setup.
- **Scale-in safety**: 0 of 1,480 probe requests failed overall and 0 in the 30 s after each of the scale-in actions.
- **Under-provisioned time 1.9 %** (target < 2 %: **met**); **over-provisioning ratio 1.26** (target <= 1.3: **met**)
  (`results/table12_metrics.csv`). The autoscaler's backlog rule (> 5 jobs per worker) is much stricter than Table 12's
  5-minute wait target, so it adds workers well before customers would notice; the cost of that is the ratio above 1.
- **Cost vs static Peak layout**: compute cost of the autoscaled run $0.0584 vs $0.0812 for a layout fixed at the run's
  maximum replicas = **28.1 % saving** (design claims >= 50 %: **not confirmed** for this ramp). Reasons: the ramp is
  short and the Peak phase is a large share of it; the 2-node floor; scale-in is deliberately slow (one worker per
  60 s empty queue + cool-down), so workers were still at 6 when the run ended.
- Worker CPU per provisioned core during load: median 12.8 %, p90 99.1 % - workers are either busy draining a backlog or
  idle (jobs are short, ~0.3-0.8 s).

## 4. Real dashboard sessions

- `results/dashboard_load.csv` (20 fresh sessions, 1,500-VM tenant): login form p95 2.97 s, sign-in -> rendered
  dashboard p95 2.80 s, total p95 5.63 s.
- `results/dashboard_sessions_20261220T194628Z.csv`: 1 -> 40 concurrent signed-in sessions, all succeeded. Container
  memory 127.9 MB -> 139.4 MB: **0.27 MB per additional idle session** (first session 95 MB incl. app and shared cache)
  vs the design's 0.4 GB/session. Page load p50 4.35 s at 5 sessions, 4.65 s at 40 (max 6.45 s). With 0.25 vCPU the
  dashboard is **CPU-bound, not memory-bound**; ~5 sessions per task (design) is far more than needed for memory.

## 5. Operational scenarios (brief 3.4)

| Scenario | Evidence | Result | Availability | Reliability | Security | Cost |
|---|---|---|---|---|---|---|
| Kill one of 2 API replicas (`docker kill`) | `results/ops_kill_api_*.json` | 0/206 probes failed; replica reconciled 20 s later | nginx retries the other replica (`proxy_next_upstream`) | no state in API | none | a 2nd replica costs ~0.5 GB of node memory |
| Kill a worker mid-job | `results/worker_kill_20261220T164442.json` | 12/12 jobs done, 0 lost; killed job finished on attempt 2 by the other worker 110.8 s after the kill | analysis delayed, not lost | at-least-once queue | none | none |
| Rolling update v1.0 -> v1.1 (S2 headroom 1.20 -> 1.25) + rollback | `results/ops_rolling_update_20261220T194126Z.json` | update 30.4 s, rollback 31.2 s; 0/853 probes failed; both versions served during the roll; S2 for tenant 1: 12 VMs / $1,752 -> 10 VMs / $1,471.68 -> back to 12 / $1,752 | zero downtime (one replica at a time, SIGTERM drain) | behaviour change verified and reverted | new image = same secrets via env; no secret in image | +1 container during each step |
| Backup + restore | `results/ops_backup_restore_*.json` | `pg_dump -Fc` 28.1 s (125 MB), `pg_restore` into a scratch DB 58.0 s, all 5 row counts match | 0/112 probes failed | RPO = time since last dump (design 5 min needs WAL archiving/RDS PITR); RTO measured ~1.5 min (design 60 min) | dump holds all tenants' data - must be encrypted at rest | S3 storage of dumps |
| Postgres restart | `results/ops_postgres_restart_*.json` | DB path back 1.4 s after the restart command; 1/214 probes failed | single point of failure (design: Multi-AZ RDS) | committed data safe (volume) | none | Multi-AZ doubles DB cost |
| Add/remove compute under load | ramp + `results/scaling_events.csv` | 47 scale-out and 18 scale-in actions over all runs, 0 failed probes during scale-in | as section 3 | workers drain in-flight jobs on SIGTERM | none | see section 3 |

## 6. Discussion (questions from the brief)

- **How did resources respond to demand?** The worker tier carries the load: jobs per minute grow 16x from Low to
  Peak, and the autoscaler added workers within ~16 s of a breach. API CPU reached only 37 % of its limit at the
  design Peak (60x compression), so the API stayed at its 2-replica minimum; it scaled only under the 150x stress.
- **Automatic vs manual.** The static runs show both failure modes: a Peak layout under Low load wastes 5x the needed
  containers; a Low layout under Peak load builds a 493-job backlog. The autoscaler avoided both but lagged at the
  sudden Peak step (queue up to 172 jobs) while staying within Table 12's targets (1.9 % under-provisioned).
- **Release on scale-in.** Capacity was released after the empty-queue/low-CPU periods, one replica per step, with no
  failed request. Slow scale-in is intended (avoid flapping) but costs money (28 % instead of >= 50 % saving).
- **Bottlenecks.** (1) Analysis/what-if workers (queue) at Peak; (2) the host CPU - the stress run saturated the
  8 vCPUs shared with the load generator (one failed probe before API scale-out); (3) the dashboard's 0.25 vCPU
  (page loads 4-6 s); (4) Postgres is a single node (restart = brief outage).
- **Workload vs performance and cost.** Latency stayed flat (p95 66-72 ms) from Low to Normal and rose to 143 ms at
  Peak; cost per monitored VM falls from $1.74 to $0.49 because fixed costs (2-node floor, DB, ALB, operations) are
  spread over more VMs.
- **Improvements suggested by the data:** step size proportional to backlog (e.g. +ceil(backlog/5/2)) to cut
  under-provisioned time; scale dashboard on CPU, not memory.

## 7. Limitations

Time compression (60x load, 10x policy); single host shared with the load generator; no real network latency or
egress; one Postgres container (no Multi-AZ, no replica); synthetic deterministic workload; dashboard load as API calls
in the scenario table (browser sessions measured separately); queue wait estimated from queue length and mean job time; costs are AWS list-price estimates from measured container counts, not an AWS bill.
