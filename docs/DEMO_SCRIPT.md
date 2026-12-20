# 10-minute demo script (Deliverable 3)

Prepare 15 minutes before: Docker Desktop running, then

```powershell
python tasks.py demo --no-browser          # build + start + demo tenant (credentials: results/demo_credentials.txt)
python tasks.py monitoring                 # Prometheus :9090, Grafana :3000
python monitoring/docker_stats_exporter.py --port 9101    # second terminal, leave running
```
Open tabs: dashboard http://localhost:8501, Grafana http://localhost:3000, API docs http://localhost:8081/docs,
`docs/figures/ramp_timeline.png`, `docs/evidence/table_3_3.md`, `docs/ECONOMICS_VALIDATION.md`.
(This laptop uses API_PORT 8081 because 8080 is taken; on a normal machine use 8080.)

| Min | Brief | Do / say | Point at | If it fails |
|---|---|---|---|---|
| 0:00-1:00 | 3.1 | Problem: VMs paid for but idle/oversized. We built a multi-tenant SaaS that finds waste and proposes S1/S2/S3. Advisory only. | README architecture line | - |
| 1:00-2:30 | 3.1 | `docker compose ps`; `curl.exe -s localhost:8081/health` x4 -> host changes (nginx spreads over 2 api replicas). Explain each box: nginx = ALB, api = ingestion, Redis = SQS, worker = analysis, Postgres = RDS, Streamlit = dashboard. | terminal | `docker compose up -d` then retry |
| 2:30-4:30 | 3.1 | Sign in as `demo-analyst`. Fleet overview (waste $), VM detail (hourly roll-ups), Strategy comparison, What-if (S2 before/after, `resimulated`). Sign in as `demo-viewer` to show role gating. | dashboard tabs | use screenshots `dash_*.png` |
| 4:30-5:00 | 3.1 | Differences from design: Compose not ECS, Redis not SQS, single Postgres, host autoscaler. | `docs/DESIGN_VS_IMPLEMENTATION.md` | - |
| 5:00-7:00 | 3.2/3.3 | Show the elasticity ramp chart and the 3.3 table; explain time compression (5-min tick = 5 s), static vs autoscaled, scale-out seconds, 0 failed probes during scale-in. Live (optional): `python experiments/ramp.py --phases low:30,peak:90,idle:90 --label live` + `python tasks.py autoscale` and watch Grafana. | `ramp_timeline.png`, `table_3_3.md`, Grafana | show the PNGs only |
| 7:00-8:30 | 3.4 | Reliability: worker killed mid-job -> job finished elsewhere (`results/worker_kill_*.json`, lost 0). Rolling update 1.0 -> 1.1 -> rollback with the probe (`results/ops_rolling_update_*.json`). Backup/restore timing. | JSON results | read the numbers from the files |
| 8:30-9:30 | 3.5 | Estimate vs measured cost table; cost per VM; customer saving with measured S2+S3 %. | `docs/ECONOMICS_VALIDATION.md` | - |
| 9:30-10:00 | 7 | Tool result: combined strategies meet >= 20 % / <= 2 % on 10 seeds; single strategies do not. Limitations. | `docs/RESULTS_STRATEGIES.md` | - |

## Viva questions (our implementation)
1. **How is tenant data isolated?** PostgreSQL row-level security with FORCE on every tenant table; the app connects as
   non-superuser `cw_app` and sets `app.tenant_id` per transaction. Tested through the API (`tests/test_tenant_isolation.py`)
   and in SQL (`tests/test_stage4.py`).
2. **What happens when a worker dies mid-job?** The job sits in `processing:<worker>`; its heartbeat expires (30 s) and
   the reaper (every 60 s, Lua script = atomic) moves it back; another worker finishes it; after 3 failures it goes to
   `jobs:dead`. Measured: 12/12 jobs completed, 0 lost.
3. **Why is the what-if "after" trustworthy?** It re-runs the deterministic demand model with the new sizes, so demand
   above the old capacity (hidden by capped samples) is visible as saturation.
4. **Did you meet the 20 % / 2 % goal?** Yes for S1+S3 and S2+S3 on all 10 seeds, no for single strategies; no
   thresholds were tuned.
5. **How does the autoscaler avoid flapping?** Hysteresis band, persistence timers, cool-down, timer reset; unit-tested.
6. **What does your scale-out time prove?** Container scale-out in seconds; not EC2 node provisioning (minutes).
7. **Where do the cost numbers come from?** Measured mean replicas -> memory rule -> m5.large nodes, measured bytes per
   sample -> storage, AWS list prices from Appendix C (`economics/validate.py`); DB/network/ops are design inputs.
8. **What is the biggest bottleneck you found?** See `docs/EXPERIMENT_RESULTS.md` (worker backlog at Peak; API CPU only
   under the 150x stress ramp; one host shares 8 vCPUs between load generator and stack).
