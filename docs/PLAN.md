# Plan: what the brief needs and where it lives in this repo

| Brief section | What the marker wants to see | Where in repo / how to produce it |
|---|---|---|
| 3.1 Working system | Complete workflow live, components interacting, data stored/processed, design-vs-implementation differences | `docker compose up`, `make seed`, dashboard :8501, `docs/DESIGN_VS_IMPLEMENTATION.md` |
| 3.2 Deployment & resources | Resources used, config, cost | `docker-compose.yml` limits, `docker stats`, `economics/cost_model.py` (AWS-equivalent cost) |
| 3.3 Workload & elasticity | 3 scenarios, filled table, real measurements, scaling explained | `experiments/run_scenario.py`, `results/summary.csv`, Grafana/docker-stats screenshots, autoscaler log |
| 3.4 Operational feasibility | >=2 scenarios, one is an update/change; implications for availability, reliability, security, cost | `docs/OPS_RUNBOOK.md`, `experiments/availability_probe.py` CSVs |
| 3.5 Economics validation | Provider + customer view, estimate vs actual | `economics/validate.py` -> `docs/ECONOMICS_VALIDATION.md` |
| 4 Evidence | Prototype, source, config, deployment instructions | this repo + README + report |

## Suggested order and rough time (with an agent doing the typing)
1. Stage 0 (verify Docker run): 1-2 h incl. fixing surprises - **you** run it and watch it work.
2. Stages 1-3 (data, what-if, dashboard): 1 day.  Stage 4-5 (reliability, metrics): 1 day.
3. Stage 6 (autoscaler): half a day.  Stage 7 (experiments): half to 1 day of *machine time + screenshots*, mostly waiting.
4. Stage 8 (economics) + report writing: 1 day.  Stage 9 optional cloud deployment: half a day.
Realistic total: ~4-6 focused days for the whole thing, 2-3 days for a solid minimum (Stages 0, 2, 3, 6/manual scaling, 7, 8).

## Team split (3 people, matches Assignment 1 roles)
- Member 1 (you / infra): Docker, compose, nginx, autoscaler, experiments, ops scenarios.
- Member 2: database, queue, workers, analysis strategies, what-if, reliability.
- Member 3: dashboard, monitoring screenshots, cost/economics, report and slides.
Everybody must be able to explain the whole system at the viva.

## Definition of done (tick before submitting)
- [ ] `docker compose up -d --build` works from a clean clone using only the README
- [ ] Simulator -> dashboard shows findings, S1-S3 comparison and a what-if before/after
- [ ] Table in 3.3 filled with real numbers for Low / Normal / Peak + screenshots + raw files
- [ ] Scaling out AND in demonstrated, with an explanation of bottlenecks
- [ ] Two operational scenarios (kill/recover + update) with probe CSV and screenshots
- [ ] Economics: estimate vs measured table, provider view, customer view
- [ ] Design-vs-implementation section written honestly
- [ ] Repo clean, README tested by a teammate, demo rehearsed (10 minutes)
