# Cloud Resource Waste Detection & Optimization System (SE-315, Track A)

Hosted, multi-tenant service that ingests CPU/memory samples from a VM fleet, finds idle / over- / under-provisioned VMs,
prices the waste, compares three right-sizing strategies (S1 threshold, S2 percentile, S3 schedule) and runs what-if
simulations. Advisory only - it never changes a customer's VMs. This repo is the **implementation** of the Assignment 2
design, run locally with Docker Compose and priced as if it ran on AWS.

```
collector/simulator --> nginx (LB) --> api (xN) --> postgres (RLS, partitions, roll-ups)
                                          \--> redis queue (reliable) --> worker (xN) --> postgres --> dashboard (Streamlit)
autoscaler (host) scales api/worker  |  Prometheus + Grafana (profile "monitoring")
```

## Quick start (Windows PowerShell; on Linux/macOS use `cp` and `make`/`bash scripts/demo.sh`)
```powershell
Copy-Item .env.example .env       # then change every change-me value (ADMIN_TOKEN, POSTGRES_PASSWORD, CW_APP_PASSWORD, ...)
pip install -r requirements-dev.txt
python tasks.py demo              # build + start + demo tenant; credentials -> results/demo_credentials.txt; opens :8501
curl.exe -s localhost:8080/health # {"status":"ok","host":"...","version":"1.0"}
python -m pytest -q tests         # unit + integration tests (integration tests need the stack running)
```
- **Web app** http://localhost:8080 (React, served by nginx): create a demo company on the welcome page, or sign in with
  `demo-analyst` / `demo-viewer` / `demo-billing` (password in `results/demo_credentials.txt`). Customer workspace:
  overview, VMs, live savings sandbox, what-if runs, price analytics, billing, settings. Under the hood: live
  architecture, load control room (needs `python control/control.py` running and the operator token = `ADMIN_TOKEN`),
  project tour. Dev mode: `cd web && npm ci && npm run dev` (http://localhost:5173).
- Original Streamlit dashboard (Stage 3 evidence): http://localhost:8501. API docs: http://localhost:8080/docs.
- **Port 8080 taken?** Set `API_PORT=8081` and `API_URL=http://localhost:8081` in `.env` (this laptop does).
- `python tasks.py <target>`: `up`, `down`, `logs`, `demo`, `seed`, `seed-db`, `test`, `scale-low|normal|peak`,
  `monitoring`, `autoscale`, `evidence`, `ps`, `hooks`, `check-secrets`, `disk`. `reset` deletes the DB volume.

## What is where
| Feature | Code | Evidence / docs |
|---|---|---|
| Ingestion API (FR1-3, FR10, FR11, keys, rate limit, RLS) | `services/api/main.py` | `tests/test_tenant_isolation.py` |
| Reliable queue (BLMOVE, heartbeat, Lua reaper, dead-letter) | `libs/queue.py`, `services/worker/worker.py` | `results/worker_kill_*.json` |
| Analysis rules + S1/S2/S3 | `services/worker/analysis.py` | `tests/test_analysis.py`, `tests/test_stage2.py` |
| Deterministic demand model + re-simulated what-if | `libs/simcore/` | `docs/RESULTS_STRATEGIES.md` |
| Data layer (partitions, hourly roll-ups, retention, bulk loader) | `db/`, `tools/seed_db.py` | `docs/evidence/storage_sizing.md` |
| Web app (React) + web API | `web/`, `services/api/webapi.py`, `control/control.py` | `scripts/smoke_webapi.py`, `tests/test_webapi.py` |
| Dashboard (login, roles, exports, PDF) | `services/dashboard/` | `results/dashboard_load.csv` |
| Alerts (FR9), billing (Table 14) | `services/worker/notifier.py`, `economics/billing.py` | `tests/test_stage4.py` |
| Monitoring | `monitoring/` (Prometheus, Grafana, docker-stats exporter) | `results/prometheus_ramp_*.csv` |
| Autoscaler (Table 11) | `autoscaler/` (see its README) | `results/scaling_events.csv` |
| Experiments, ops scenarios, charts | `experiments/` | `docs/EXPERIMENT_RESULTS.md`, `docs/figures/` |
| Economics validation | `economics/validate.py`, `economics/cost_model.py` | `docs/ECONOMICS_VALIDATION.md` |

## Reproduce the evidence
```powershell
python experiments/strategy_eval.py --seeds 1-10                 # Stage 2 tool result (~5 min)
python monitoring/docker_stats_exporter.py --port 9101            # keep running in a second terminal
python experiments/run_all.py --reps 3 --ramp                     # Stage 7 scenarios + ramp (~2 h, needs ~8 vCPU)
python experiments/ops_scenarios.py                               # kill / rolling update / backup / Postgres restart
python experiments/worker_kill_test.py --jobs 12 --workers 2      # needs: python tools/seed_db.py --vms 400 --tenants 4 --prefix kill
python experiments/elasticity_summary.py; python experiments/fill_table.py; python experiments/make_charts.py
python economics/validate.py
python tasks.py evidence                                          # evidence_<date>.zip
```

## Documentation
`docs/STATUS.md` (stage log + final audit), `docs/EXPLAINED.md` (plain-English explanation + viva Q&A per stage),
`docs/DESIGN_VS_IMPLEMENTATION.md`, `docs/EVIDENCE_INDEX.md`, `docs/EXPERIMENT_RESULTS.md`,
`docs/ECONOMICS_VALIDATION.md`, `docs/RESULTS_STRATEGIES.md`, `docs/DEMO_SCRIPT.md`, `docs/REPORT_DRAFT.md`,
`docs/SLIDES_OUTLINE.md`, `docs/OPS_RUNBOOK.md`, `docs/evidence/SCREENSHOT_CHECKLIST.md`.

## Before you commit
`python tasks.py hooks` once per clone (pre-commit secret guard), `python tasks.py check-secrets` for a full scan.
`.env` is gitignored; only `.env.example` (placeholders) is committed.
