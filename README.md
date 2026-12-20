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
curl localhost:8080/health
docker compose --profile sim run --rm simulator --tenants 3 --vms-per-tenant 40 --backfill-days 14 --tick-seconds 30 --ticks 10
# dashboard: http://localhost:8501   API docs: http://localhost:8080/docs
docker compose up -d --scale api=3 --scale worker=4      # manual scaling
python -m pytest -q tests                               # unit tests (pip install pandas pytest)
```
Experiments: `python experiments/run_scenario.py --scenario low|normal|peak --note "api=2 worker=3"` (needs `pip install requests`).
Cost model: `python economics/cost_model.py`.

## Layout
`services/{api,worker,simulator,dashboard}` - containers | `nginx/` - load balancer | `experiments/` - load tests + availability probe |
`economics/` - cost model | `tests/` | `docs/` - plan, runbook, report outline, viva checklist | `AGENTS.md` - instructions for the coding agent.

## Status
See `docs/STATUS.md`. Verified so far (outside Docker, real Postgres 16 + Redis): ingestion, analysis, S1-S3, what-if, job log, unit tests, experiment runner (docker calls mocked).
**Not yet verified:** Docker build/compose, nginx scaling, real `docker stats` parsing (the dashboard renders correctly in Streamlit's AppTest against the live DB, but was not run inside its container) -> that is Stage 0 in `AGENTS.md`.
