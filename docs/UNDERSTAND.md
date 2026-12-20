# What you must be able to explain (viva checklist)

## Concepts (one-minute answers)
- Why a queue between ingestion and analysis? (decoupling, burst absorption, independent scaling)
- Horizontal vs vertical scaling; which parts here scale which way and why the database is different.
- What makes the API/worker *stateless*, and why that makes `--scale` possible.
- What a load balancer does here (nginx + Docker DNS) and what a health check is.
- Elasticity metrics: scale-out time, over/under-provisioning, scale-in safety.
- Multi-tenancy: `tenant_id` on every row, hashed API keys, why you never store the key.
- Idempotent ingestion: primary key (tenant, vm, ts) + `ON CONFLICT DO NOTHING` -> safe retries.
- The four rules + S1/S2/S3 (thresholds, p95 + 20% headroom, schedule) and the *performance risk* definition.
- Provider economics (cost lines, fixed vs variable, break-even) vs customer economics (saving - fee).
- Why local Docker + priced-as-AWS is a valid substitute and what it does *not* prove.

## Files to read yourself (in this order, ~2 hours)
1. `services/api/schema.sql` - the data model. 2. `services/api/main.py` - ingest path. 3. `services/worker/analysis.py` - the rules (short!).
4. `services/worker/worker.py` - SQL aggregation + job loop. 5. `docker-compose.yml` + `nginx/nginx.conf`. 6. `services/simulator/simulator.py`.
7. `experiments/run_scenario.py` (what each reported number means). 8. `economics/cost_model.py` against Assignment 2 Appendix A.

## Things you should check personally (do not delegate)
- Every number in the report exists in `results/` and you know how it was produced.
- Screenshots show the terminal/dashboard with timestamps and the scenario visible.
- The cost model inputs match what was actually running during each scenario.
- The agent's changes: skim `git diff` each stage; run the unit tests; read `docs/EXPLAINED.md`.
- You can start the whole thing from a clean clone in under 10 minutes.

## Likely viva questions
1. What happens if a worker dies while processing a job? 2. What is your bottleneck at Peak and how do you know?
3. Is scaling automatic here? How long did scale-out take compared with the design's assumption?
4. How is the "after" utilisation in what-if computed - measured or calculated?
5. Why PostgreSQL instead of SQLite? 6. What would change on real AWS? 7. How did measured cost per VM compare with $0.88 (Normal)?
8. How do you prevent tenant A reading tenant B's data? 9. What did you change from the Assignment 2 design and why?
