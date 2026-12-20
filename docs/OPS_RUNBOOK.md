# Operational scenarios (brief section 3.4) - commands and evidence to capture
Open two terminals. Terminal B runs the probe; terminal A does the action. Keep both visible for the screenshot.
Probe: `python experiments/availability_probe.py --seconds 90 --out results/probe_<name>.csv`

## Scenario 1 - Failed container is replaced (reliability)
1. `docker compose up -d --scale api=2 --scale worker=2`; start the probe.
2. **Process crash -> automatic restart (restart: always):** `docker exec cloudwaste-api-1 sh -c "kill -TERM 1"` (uvicorn handles
   SIGTERM, exits; Docker restarts the container). Check `docker inspect -f "{{.RestartCount}} {{.State.StartedAt}}" cloudwaste-api-1`
   (RestartCount 0 -> 1). Repeat with a worker (`docker exec cloudwaste-worker-1 sh -c "kill -TERM 1"`).
   *Note:* `docker kill` / `docker stop` are treated as an intentional stop, so `restart: always` does **not** bring the
   container back; `kill -9 1` inside a container is also ignored (kernel PID-1 namespace protection; slim images have no
   `kill` binary - use `sh -c`). Use the SIGTERM trick for the crash-restart path.
3. **Unexpected death -> failover / reconcile:** `docker kill cloudwaste-api-1` (it stays stopped - that is expected): the
   probe must keep succeeding via the other replica (nginx `proxy_next_upstream` + DNS re-resolution). Bring the replica back
   with `docker compose up -d --scale api=2` (Stage 6: the autoscaler reconciles actual < desired). For a worker:
   `docker kill` mid-job -> after Stage 4 the job is requeued and completed elsewhere (`job_log`).
4. Evidence: probe CSV (failed requests, which host answered), `docker compose logs api`, queue length during the event,
   `docker inspect` RestartCount / StartedAt.
5. Explain: restart policy, nginx `proxy_next_upstream`, health checks; what is lost if a *worker* dies mid-job (and what Stage 4 changes).
6. Repeat for `postgres` (`docker compose restart postgres`) to show the single-point-of-failure the design addresses with Multi-AZ.

## Scenario 2 - Software update / service modification (REQUIRED type)
1. Note the current version: `curl localhost:8080/health` (field `version`).
2. Change something real, e.g. S2 headroom 1.20 -> 1.25 in `services/worker/analysis.py`, and `APP_VERSION=1.1` in `.env`.
3. Start the probe, then `docker compose up -d --build api worker` (compose recreates changed containers). For zero downtime keep `--scale api=2` and update replicas one at a time.
4. Evidence: probe shows version flip 1.0 -> 1.1, failed requests count, job_log before/after, git diff.
5. Explain: rolling deployment, rollback (`git checkout` + rebuild), schema-change rule from the design (two backward-compatible steps).

## Scenario 3 - Backup and restore
`docker compose exec -T postgres pg_dump -U cloudwaste cloudwaste > results/backup.sql`; delete a table's rows; restore with `psql < backup.sql`;
show row counts before/after and the time it took (design target: RPO 5 min, RTO 60 min - say how your measured time compares).

## Scenario 4 - Adding / removing compute
`make scale-peak` then `make scale-low`; show `docker compose ps`, queue drain time, and that no request failed while scaling in.

## Implications to write about for each scenario
Availability (downtime seen by probe), reliability (data loss?), security (what the update/kill exposes, secrets handling), operating cost (extra replicas -> AWS-equivalent $).
