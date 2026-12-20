# Evidence index

File -> what it proves -> command that produced it. Updated at the end of every stage.

| Stage | File | What it proves | Produced by |
|---|---|---|---|
| 0 | `docs/evidence/machine_spec.txt` | Host and Docker resource limits used for all experiments | `ver`, `docker --version`, `docker compose version`, `python --version`, `git --version`, `docker info` |
| 0 | `docs/evidence/stage0_verification.txt` | The scaffold builds and runs in Docker: health, seeding, dashboard render, scale-out (17/12/1 hosts), replica kill (30/30 ok), experiment runner with real `docker stats`, 7 tests | commands listed inside the file |
| 0 | `results/summary.csv` | First real scenario row (low, 60 VMs, 10 tenants, 3 ticks x 5 s, 0 errors, 30 requests, 180 samples, real container counts/CPU/memory) | `python experiments/run_scenario.py --scenario low --vms 60 --ticks 3 --tick-seconds 5` |
| 0 | `results/raw_low_1797763389.json` (gitignored) | Raw per-sample `docker stats`, queue length, ingest/dashboard latencies for the row above | same command - regenerate to recreate |
| 0 | `docs/stages/*.md` (gitignored) | The master prompt split into one file per stage | split of `docs/AGENT_MASTER_PROMPT.md` on 2026-12-20 |
| pre-1 | `docs/evidence/secret_audit_2026-12-20.md` | History + working tree contain no real secrets; `.env.example` placeholders only | commands tabulated inside the file |
| pre-1 | `docs/evidence/crash_recovery_method.txt` | Which kill paths restart a container: in-container SIGTERM does, `docker kill`/`kill -9 1` do not | commands & inspect output inside the file |
| 1 | `docs/evidence/explain_worker_stats_1500vm.txt` | EXPLAIN (ANALYZE, BUFFERS) of the worker `STATS_SQL` at 1,500 VMs / 6,048,000 rows (single tenant): 14.7 s first pass, PK index per VM + (tenant_id, ts) index for the max(ts) InitPlan | `psql -f - < explain_stats.sql` (SQL inside the file header) |
| 1 | `docs/evidence/explain_dashboard_1500vm.txt` | Dashboard queries at 1,500 VMs (tenant/findings/recommendations/what-if/job_log: <= 0.11 ms; `count(*)` over 6M rows: 720 ms) and design-shaped per-tenant STATS_SQL (40 VMs, 161k rows: 562 ms) | `psql -f - < explain_dashboard.sql` |
| 1 | `docs/evidence/storage_sizing.md` | Loader timing (1,500 VMs x 14 d = 6,048,000 rows in 77.08 s), measured bytes/row (160.4 B: heap 68.3, indexes 92.0), measured-vs-design storage table (2.4-2.6x) | `tools/seed_db.py` runs below the table |
| 1 | `results/seed_db_20261220T180441.json` | 1,500 VMs x 14 days: 6,048,000 rows, 77.08 s (78,464 rows/s), 1,051,402,240 B metrics total, DB 1,067,645,975 B | `python tools/seed_db.py --vms 1500 --tenants 1 --days 14 --seed 1 --prefix seed --workers 4` |
| 1 | `results/seed_db_20261220T181135.json` | 350 VMs x 14 days: 1,411,200 rows, 13.81 s (102,187 rows/s), +222.7 MB (157.8 B/row) | `python tools/seed_db.py --vms 350 --tenants 1 --days 14 --seed 2 --prefix seedlow --workers 4` |
| 1 | `results/seed_db_20261220T180231.json` | 100 VMs x 1 day smoke test: 28,800 rows in 0.52 s single process | `python tools/seed_db.py --vms 100 --tenants 1 --days 1 --seed 98 --prefix bench --workers 1` |
| 1 | `tests/fixtures/analysis_snapshot.json` | Fixed-seed (40 VMs, 14 d) analysis golden snapshot: idle 9 / over 10 / right 15 / under 6; S1 6/$770.88, S2 12/$1752.0, S3 9/$810.92 | `python -m pytest -q tests` (`test_fixed_seed_analysis_regression`) |
| 2 | `results/strategy_eval.csv`, `docs/RESULTS_STRATEGIES.md` | S1/S2/S3/S1+S3/S2+S3 on the 40-VM fleet, 10 seeds, in-sample: S1+S3 25.50 % / 0.48 % risk, S2+S3 30.90 % / 0.61 % | `python experiments/strategy_eval.py --seeds 1-10` |
| 2 | `results/strategy_eval_holdout.csv`, `docs/evidence/strategy_eval_holdout.md` | Same plans measured on the next 14 days (out-of-sample) | `python experiments/strategy_eval.py --seeds 1-10 --holdout --out results/strategy_eval_holdout.csv --markdown docs/evidence/strategy_eval_holdout.md` |
| 3 | `results/dashboard_load.csv` | 20 headless-browser loads at 1,500 VMs: form p95 2.97 s, after sign-in p95 2.80 s, total p95 5.63 s | `python experiments/dashboard_load.py --password <pw> --loads 20` |
| 3 | `results/dashboard_roles_*.json` | Role gating: viewer no exports/what-if/usage; analyst exports + what-if; billing usage tab only | `python experiments/dashboard_load.py --password <pw> --roles dash-viewer,dash-analyst,dash-billing` |
| 4 | `results/worker_kill_*.json` | Worker killed mid-job; 12/12 jobs completed, 0 lost, killed job done on attempt 2 by another worker | `python experiments/worker_kill_test.py --jobs 12 --workers 2` (needs `tools/seed_db.py --prefix kill`) |
| 4 | `tests/test_tenant_isolation.py`, `tests/test_stage4.py` | Cross-tenant isolation via API (findings, recs, alerts, export) and via SQL as `cw_app` (RLS) | `python -m pytest -q tests` |
| 4 | `docs/evidence/security_scan.txt` | pip-audit results per service and the action taken | `pip-audit -r services/<svc>/requirements.txt` |
| 5 | `results/prometheus_export_check.csv` | Prometheus HTTP-API export works (81 rows of app/queue series) | `python experiments/export_prometheus.py --seconds 120 --step 15 --out results/prometheus_export_check.csv` |
| 6 | `results/scaling_events.csv` | Every autoscaler decision (scale_out / scale_in / serving / blocked) with signal value, reason, breach->decision and decision->serving seconds | `python autoscaler/autoscaler.py --experiment` during a ramp |
| 6 | `results/ramp_20261220T173349Z_*`, `results/probe_ramp_20261220T173349Z.csv` | 60x ramp low-normal-peak-normal-low: workers 1->4->1, 0/1,491 failed probes | `python experiments/ramp.py --probe --label ramp` + autoscaler |
| 6 | `results/stress_20261220T174730Z_*`, `results/probe_stress_*.csv` | 150x stress ramp: api 2->4->2, workers 1->10 (bound), 1/1,170 failed probe (during overload, before scale-out) | `python experiments/ramp.py --phases low:60,peak:240,low:330 --tick-seconds 2 --probe --label stress` |
| 6 | `tests/test_autoscaler.py` | Decision function: bounds, persistence, cooldown, hysteresis/flapping, compression, pre-warm | `python -m pytest -q tests/test_autoscaler.py` |
| 7 | `results/machine_spec.json` | Host/Docker resources for the experiments | `python experiments/sysinfo.py` |
| 7 | `results/summary.csv`, `results/scen_*_summary.json`, `results/scen_*_timeseries.csv`, `results/probe_scen_*.csv` | 12 scenario runs (3 static + 9 autoscaled) with all 3.3 metrics; 0 errors, 0 failed probes | `python experiments/run_all.py --reps 3 --ramp` |
| 7 | `docs/evidence/table_3_3.md`, `results/table_3_3.csv` | The brief's 3.3 table, median (range) | `python experiments/fill_table.py` |
| 7 | `results/ramp_20261220T191301Z_*`, `results/elasticity_20261220T191301Z.json`, `results/prometheus_ramp_20261220T191301Z.csv` | Elasticity ramp: scale-out 16.0 s median breach->serving, 0 failed probes in scale-in, under-prov 23.6 %, over-prov 1.17, 28.1 % cheaper than static Peak | `run_all.py --ramp`; `python experiments/elasticity_summary.py`; `python experiments/export_prometheus.py --start ... --end ...` |
| 7 | `docs/figures/*.png` | Ramp timeline, per-service CPU/memory, static vs autoscaled latency/queue/replicas/cost, scaling decisions | `python experiments/make_charts.py` |
| 7 | `results/ops_*.json`, `results/probe_ops_*.csv` | Ops: API kill (0/206 failed), rolling update + rollback (0/853 failed, S2 12->10->12 VMs), backup 28.1 s / restore 58.0 s, Postgres restart (1/214 failed) | `python experiments/ops_scenarios.py` (rolling update re-run with `--tenant 1`) |
| 7 | `results/dashboard_sessions_20261220T194628Z.csv` | 1-40 browser sessions: 0.27 MB per extra session, load p50 4.65 s at 40 | `python experiments/dashboard_sessions.py --password <pw>` |
| 7 | `results/logs/*.log` | Load-generator and autoscaler logs per run | written by `run_all.py` / `ops_scenarios.py` |
| 8 | `docs/ECONOMICS_VALIDATION.md`, `results/economics_validation.csv`, `docs/figures/econ_*.png` | Estimate vs measured per Table 13 line, unit economics vs Table 16, sensitivity, customer net benefit at the measured saving | `python economics/validate.py` |
| 10 | `scripts/demo_tenant.py`, `results/demo_credentials.txt` (gitignored) | One-command demo tenant: 40 VMs x 14 days, findings, S1-S3, re-simulated what-if (verified: 40 findings, S1 9 / S2 11 / S3 10, what-if 6,657.60 -> 5,396.16) | `python tasks.py demo` |
