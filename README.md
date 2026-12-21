# CloudWaste - Cloud Resource Waste Detection & Optimization System (SE-315, Track A)

A hosted, multi-tenant service that reads CPU/memory from a customer's VMs, finds idle, oversized and too-small machines,
prices the waste, and compares three ways to cut it (S1 threshold, S2 percentile, S3 schedule) with the performance risk
shown next to every saving. It is advisory only - it never changes a customer's VMs. This repository is the working
implementation of the Assignment 2 design, run locally with Docker Compose and priced as if it ran on AWS.

```
collector/simulator -> nginx -> api (x2-6) -> postgres
                                 \-> redis queue -> worker (x1-10) -> postgres -> web app / dashboard
host autoscaler scales api + worker  |  Prometheus + Grafana watch everything
```

## Project layout

| Folder | What it is |
|---|---|
| `services/` | The programs that run **in Docker containers**: `api` (FastAPI), `worker` (analysis jobs), `dashboard` (original Streamlit UI), `simulator` (plays the customers' collectors) |
| `web/` | The **React web app** (customer workspace, live architecture, load control room, project tour). Built into `web/dist`, which nginx serves |
| `infra/` | **Config mounted into containers**: `nginx/` (load balancer + routing), `monitoring/` (Prometheus, Grafana dashboards, docker-stats exporter) |
| `host/` | Programs that run **on your laptop, outside Docker**: `autoscaler/` (scales containers by policy), `control/` (service behind the web app's load control room) |
| `libs/`, `db/`, `economics/` | **Shared code**: `libs` = queue, security, roles, demand model, analysis rules; `db` = migrations and maintenance; `economics` = cost model and billing |
| `experiments/` | Load generators and measurements that produce the evidence (ramp, Low/Normal/Peak runs, ops scenarios, charts) |
| `scripts/` | Helpers: demo tenant, bulk database loader (`seed_db.py`), end-to-end smoke test, screenshots, secret check |
| `tests/` | Automated tests (44): analysis rules, queue, row-level security, tenant isolation, autoscaler policy, web API |
| `results/` | **Data written by the experiments** (summary.csv, probe and scaling logs, per-run timeseries). The numbers in the report trace to these files |
| root files | `docker-compose.yml`, `.env.example`, `tasks.py` / `Makefile` (task runners), `requirements-dev.txt`, `pytest.ini`, `AGENTS.md` + `PRODUCT.md` (instructions and product context that coding tools load automatically) |

**Documentation is not in this repository.** The report is submitted separately; the working documents live in a folder of their own:
the final report, results write-ups, plans, status log and screenshots. Scripts that generate documents write there
through `libs/paths.py` (set `DOCS_DIR` in `.env`).

## Quick start (Windows PowerShell; Linux/macOS: use `cp` and `make`)

```powershell
Copy-Item .env.example .env       # then replace every change-me value
pip install -r requirements-dev.txt
python tasks.py demo              # builds the web app + images, starts everything, creates a demo company, opens the browser
python -m pytest -q tests         # 59 tests; the integration ones need the stack running
```

- **Web app:** http://localhost:8080 - create a demo company, or sign in as `demo-analyst` / `demo-viewer` / `demo-billing`
  (password in `results/demo_credentials.txt`). Dev mode: `cd web && npm ci && npm run dev` (http://localhost:5173).
- **Original Streamlit dashboard** (Stage 3 evidence): http://localhost:8501. **API docs:** http://localhost:8080/docs.
- **Port clashes:** this laptop uses `API_PORT=8081`; another project holds 5432/6379, so `.env` sets
  `POSTGRES_PORT=5433` and `REDIS_PORT=6380`.
- **Load control room** needs the control service: `python host/control/control.py` (`python tasks.py demo` starts it), and
  the operator token (`ADMIN_TOKEN` in `.env`).
- `python tasks.py <target>`: `up`, `down`, `logs`, `demo`, `seed`, `seed-db`, `test`, `scale-low|normal|peak`,
  `monitoring`, `autoscale`, `evidence`, `ps`, `hooks`, `check-secrets`, `disk`. `reset` deletes the database volume.

## Where each feature lives

| Feature | Code | Evidence |
|---|---|---|
| Ingestion API, auth, roles, rate limit, row-level security | `services/api/` | `tests/test_tenant_isolation.py`, `tests/test_stage4.py` |
| Web app back end (sign-up, sandbox, prices, system status) | `services/api/webapi.py` | `scripts/smoke_webapi.py`, `tests/test_webapi.py` |
| Reliable job queue (BLMOVE, heartbeats, dead-letter) | `libs/queue.py`, `services/worker/` | `results/worker_kill_*.json` |
| Analysis rules and S1/S2/S3 | `libs/analysis.py` | `tests/test_analysis.py`, `tests/test_stage2.py` |
| Deterministic demand model, re-simulated what-if | `libs/simcore/` | `results/strategy_eval.csv` |
| Database (partitions, hourly roll-ups, retention) | `db/`, `scripts/seed_db.py` | `tests/test_data_layer.py` |
| Alerts, billing (Table 14 plans) | `services/worker/notifier.py`, `economics/billing.py` | `tests/test_stage4.py` |
| Autoscaling (Table 11 policies) | `host/autoscaler/` | `results/scaling_events.csv` |
| Monitoring | `infra/monitoring/` | Grafana :3000, Prometheus :9090 |
| Experiments and operational scenarios | `experiments/` | `results/summary.csv`, `results/ops_*.json` |
| Economics validation | `economics/validate.py` | `results/economics_validation.csv` |

## Reproduce the evidence

```powershell
python experiments/strategy_eval.py --seeds 1-10                  # tool results (about 5 min)
python infra/monitoring/docker_stats_exporter.py --port 9101       # keep running in a second terminal
python experiments/run_all.py --reps 3 --ramp                      # Low/Normal/Peak + elasticity ramp (about 2 h, needs ~8 vCPU)
python experiments/ops_scenarios.py                                # kill / rolling update / backup / Postgres restart
python scripts/seed_db.py --vms 400 --tenants 4 --prefix kill      # then: python experiments/worker_kill_test.py --jobs 12 --workers 2
python experiments/elasticity_summary.py; python experiments/fill_table.py; python experiments/make_charts.py
python economics/validate.py
python tasks.py evidence                                           # evidence_<date>.zip in the docs folder
```

## Before you commit

`python tasks.py hooks` once per clone (pre-commit secret guard); `python tasks.py check-secrets` for a full scan.
`.env` is gitignored; only `.env.example` (placeholders) is committed.
