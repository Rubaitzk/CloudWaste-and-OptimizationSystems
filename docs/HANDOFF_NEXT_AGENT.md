# Handoff for the next agent

Date: 2026-12-20  
Repo: `D:\Hackathons\CloudWaste-and-OptimizationSystems`  
Branch: `main`  
Last committed project stage: Stage 1 (`f696981`, tag `stage-1-done`).  
**Nothing from this work has been committed or pushed.** There is a pre-existing `AGENTS.md` edit; do not discard it. The owner asked to continue implementing the remaining phases and explicitly deferred visual confirmation until implementation is ready for final reports.

## Immediate UI/process note

The visible PowerShell terminal window was started by this session running:

```powershell
python monitoring/docker_stats_exporter.py --port 9101 --interval 4
```

It repeatedly printed `collected 9 containers`. I stopped only that exporter process (PID 25528); Docker and the monitoring containers remain running. This means Prometheus `cloudwaste-docker-stats` target will go DOWN until the host exporter is restarted. To run it in the foreground, use the command above; to avoid a visible terminal, start it with `Start-Process -WindowStyle Hidden` or a tracked background command and verify the process lifecycle carefully. The current exporter is host-run by design because cAdvisor on this Docker Desktop/containerd snapshotter can scrape but cannot expose CloudWaste workload containers (overlayfs layer lookup warnings; query `count(container_memory_working_set_bytes{name=~".*cloudwaste.*"})` was empty).

## Work completed in the interrupted session

### Stage 2 — implemented; partial acceptance/evidence still missing

- Added `libs/simcore/model.py`, a deterministic absolute-demand model keyed by `(seed, vm_id, UTC timestamp)`, using stable hashing and no numpy. It provides capacity-independent CPU/memory demand, utilization observation with saturation, fleet generation, and an explicitly retained RNG-backed legacy sample path for the Stage 1 golden fixture.
- Simulator now imports shared `libs/simcore`; back-fill/live samples are deterministic and VM models are sent with VM inventory. Bulk loader now uses deterministic sampling and copies `vm_model` entries.
- Added `db/migrations/0004_stage2_model_whatif.sql`: tenant timezone, hidden `vm_model`, expanded `whatif_runs` measurement/replay fields.
- Worker uses tenant timezone in off-hours aggregation and re-simulates what-if using generated demand and proposed sizes/schedules, storing cost, average/p95 CPU utilization, >85% risk, demand saturation, changed VMs, simulation mode, plus stored-sample replay cross-check. Legacy non-modelled tenants visibly take `replay_fallback`.
- Added `experiments/strategy_eval.py` and `tests/test_stage2.py`.
- Seed-1 evaluation smoke (14 days at 5-min intervals) observed S1 11.96% savings / 0.42% risk; S2 22.83% / 0.62%; S3 13.28% / 0%; S1+S3 23.84% / 0.49%; S2+S3 31.91% / 0.74%. **This is only seed 1, not the required >=10-seed final evidence. Do not claim final Stage 2 accepted.** Goal on S2 and S2+S3 passes in this one seed; other standalone strategies do not reach 20% saving. Tuning protocol still needs seeds 1–5 / held-out 6–10 if tuning is needed and an honest report.
- New Stage 2 tests + existing analysis tests passed: 14 passed. Full suite later passed: 25 passed (one pre-existing pytest deprecation warning).

### Stages 3–5 — substantial implementation in working tree, but needs fixes/review and final verification

- Stage 3: replaced dashboard with hashed-key or username/password login, roles (`viewer`, `analyst`, `admin`, `billing`), tenant-scoped RLS queries, findings/strategy/cost/VM-detail/hourly roll-up/what-if/health/alerts/usage pages, CSV/PDF/ZIP download actions. Added `libs/security.py`, `libs/roles.py`, `services/dashboard/report.py`, pinned reportlab. **No GUI/browser screenshot or Playwright page-load measurement was performed, at owner request.** Need code review and API/UI smoke; one Streamlit `st.download_button` call might need refactor into immediate download data generation because current PDF button creates another download button after click.
- Stage 4: added `libs/queue.py`: LPUSH + BLMOVE FIFO queue, per-worker processing lists/heartbeats, orphan reaping, max 3 attempts / dead list. Worker refactored to use it; it logs job attempts and metrics. Added notification SMTP/log fallback (`services/worker/notifier.py`), collector-silent/new-waste alerts, daily metering snapshots, invoice library (`economics/billing.py`), API usage/export/delete-confirmation/user/key-rotation/rate-limit/body-size APIs, and `0005_stage3_4_operations.sql` with `cw_app` non-superuser role and RLS policies.
- `db/migrate.py` syncs `cw_app` login password from environment variable `CW_APP_PASSWORD`. A random 32-character local value was generated in ignored `.env`; its value was not printed. `.env.example` has placeholder only.
- API and worker use `APP_DATABASE_URL` for tenant-scoped queries and set `app.tenant_id` with `set_config(..., true)`. Admin/scheduler/migrations use the admin URL. Compose provides the app URL and role password.
- Stage 4 tests in `tests/test_stage4.py` passed (6 tests), including a throwaway Redis DB, billing boundaries, role matrix, PBKDF2 checks, and PostgreSQL RLS isolation of `cw_app` across `vms`, `findings`, `metrics`, `tenants`, inserts, unset tenant context, and child-partition direct access.
- Live API/worker E2E passed with a disposable tenant (tenant id 19, deleted at end): create Growth tenant/timezone; 2 modeled VMs and 8,064 samples ingested; findings; S2 what-if `simulation_mode=resimulated`; usage invoice; ZIP with inventory/findings/recommendations/hourly-rollup CSVs; viewer user; key rotation (old key returns 401); token-confirmed tenant deletion.
- After Stage 3/4 code edits, rebuild succeeded and API/worker/dashboard/Postgres/Redis/nginx all ran healthy. Live `/health` returned HTTP 200, `/metrics` worked, migrations 0004/0005 applied, `cw_app` exists with `rolcanlogin=true`, `rolsuper=false`; RLS-on+FORCE tables counted 14.
- Stage 5: added `monitoring/prometheus.yml`, Grafana datasource/dashboard provisioning + dashboard JSON, monitoring Compose profile (cAdvisor, Prometheus 15d retention, Grafana, named persistent volumes), `experiments/export_prometheus.py`, `scripts/capture_logs.py`.
- Monitoring profile is running. Prometheus targets for API, worker, cAdvisor and Prometheus itself showed `health=up`. However cAdvisor on Docker Desktop/containerd yielded no per-container CloudWaste series and emits overlayfs layer-ID warnings. Added `monitoring/docker_stats_exporter.py` host-run fallback; Grafana panels and Prometheus config now target its custom metrics. The host exporter ran and Prometheus reported its target UP; it has since been stopped to remove the visible terminal. Need re-launch it for metrics, query fallback series, refresh provisioned Grafana dashboard, and document Docker Desktop fallback.
- `python experiments/export_prometheus.py --seconds 120 --step 15 --out results/prometheus_export_check.csv` produced 81 rows for app/queue metrics; before fallback was connected, cAdvisor container queries yielded zero series. `results/prometheus_export_check.csv` is an untracked smoke artifact; decide whether to keep as evidence or regenerate into a stage-labeled output.

## Current runtime

- Docker Desktop data disk is already moved to `E:\Docker\wsl\DockerDesktopWSL` (previous session). Current drive free space at handoff: C: ~16.07 GB; D: 45.24 GB; E: 138.28 GB. Disk guard is in `tasks.py`.
- `docker compose --profile monitoring ps`: API healthy, Postgres healthy, dashboard/nginx/redis/worker running, cAdvisor healthy, Prometheus running, Grafana running. No host exporter running now.
- Standard stack maps API through local `API_PORT=8081`; use `http://localhost:8081/health`.
- Persistent data volume `cloudwaste_pgdata` is preserved. Do not run `down -v`, reset, prune, or delete tenant/project data without owner confirmation.
- Browser/UI visual inspection was explicitly deferred by the owner; do not open GUI or take screenshots until code/phase work and reports are ready, then do the requested visual confirmations.

## Current uncommitted tree

Modified: `.dockerignore`, `.env.example`, `AGENTS.md` (pre-existing), `db/migrate.py`, `docker-compose.yml`, `docs/STATUS.md`, `docs/evidence/machine_spec.txt`, API/dashboard/simulator/worker Dockerfiles and Python modules/requirements, `tests/test_data_layer.py`, `tools/seed_db.py`.  
Untracked: `db/migrations/0004_stage2_model_whatif.sql`, `0005_stage3_4_operations.sql`, `economics/__init__.py`, `economics/billing.py`, `experiments/export_prometheus.py`, `experiments/strategy_eval.py`, `libs/`, `monitoring/`, `results/prometheus_export_check.csv`, `scripts/capture_logs.py`, dashboard report module, worker notifier, Stage 2/4 tests.

## Immediate next steps

1. **Do not overwrite concurrent work.** Re-run `git status --short`; only one active implementation session if possible. Do not commit or push unless explicitly authorized. Keep the pre-existing `AGENTS.md` diff.
2. Finish/verify Stage 5 fallback:
   - Start `python monitoring/docker_stats_exporter.py --port 9101 --interval 4` as a tracked background process rather than a visible terminal; don’t leave an unmanaged process after final handoff unless the monitoring demo needs it running (user can start manually).
   - Query Prometheus for `cloudwaste_container_memory_bytes`, `cloudwaste_container_cpu_cores`, `cloudwaste_container_count`; verify names/services/values.
   - Reprovision/restart Grafana (non-destructively; preserve Grafana volume); verify datasource and dashboard API endpoints without visual screenshots yet. Add exporter start instructions to monitoring README/stage docs.
   - Correct dashboard queries if string replacements didn’t match; inspect `monitoring/grafana/dashboards/cloudwaste.json` queries.
   - Retest exporter parser functions; ensure exporter child is stopped or clearly tracked at phase boundary.
3. Run full `python -m pytest -q tests`, Python compile checks, `docker compose config`, full `docker compose up -d --build`, confirm app/worker metrics, then rerun smoke E2E after any fixes.
4. **Stage 6:** implement pure policy evaluator + `autoscaler/policy.yaml`, host autoscaler `autoscaler/autoscaler.py`, `results/scaling_events.csv`, bounds/cooldown/kill-switch/prewarm, scale decisions via `docker compose --scale`, tests, and a short reversible ramp experiment; do not delete data.
5. **Stage 7:** create robust experiment/run scripts, real test runs with available machine resource guard, raw evidence under `results/`, charts/tables/report, operational probes/logs/backup-restore (use temporary DB/table or preserved export; never destructive reset without permission), and screenshot checklist. Stage target is 350/1500/5000; state reductions honestly if measured resources don’t allow full runs.
6. **Stage 8:** measured economics validation against results, provider/customer model and CSV/MD/charts; mark unmeasured assumptions explicitly, do not invent figures.
7. Stage 9 is explicitly optional and requires owner approval after Stages 7/8; don’t provision any cloud infrastructure without explicit confirmation.
8. Stage 10 handover: update README, design-vs-implementation, EXPLAINED (plain language + 3 viva Q&As per stage), STATUS/review packets, evidence index, report/slides/demo docs; numbers must trace to `results/`. After implementation, ask/perform the owner-requested visual confirmations, screenshots and final report visual review.
9. Respect the project process: normally stage-by-stage, `make test`/`python -m pytest -q tests`, run stack, update STATUS and EXPLAINED, then review. The owner explicitly requested implementation of remaining phases and deferred only visual confirmation, so continue stages unless a safety/review blocker requires pause.

## Important known code-review risks for the next agent

- Inspect Stage 2 simulation comparison correctness for S3: off-hours are treated as savings and off-hours busy risk is measured; ensure combined S1+S3/S2+S3 use non-overlapping VM schedules/downsizes and reject combinations that conflict. Final 10-seed report still outstanding.
- `experiments/strategy_eval.py` creates a fleet with exact instance type mix and four profiles, but validate that the “four workload profiles” allocation matches the expected fleet spec, all demand/metered percentages use consistent denominators, and the mean/sd/goal calculations are correct.
- `simcore/whatif.py` returns `after_cpu` from active samples only for scheduled VMs; before/after cost scales by sampled active fraction over the observed window. Review the S3 economic assumptions against the design’s 108/168 saved fraction and correct before reporting.
- The queue’s `reap_orphans` currently removes an item from a processing list before requeueing. Consider making reaping atomic via Redis Lua/transaction or ensuring a crash cannot lose a job between `LREM` and `RPUSH`; integration tests should exercise retry and worker death.
- API tenant delete writes an audit row before deleting tenant data, and the current audit row has no tenant FK; confirm data retention/legal intent and tests. In a delete flow, the auth dependency runs before endpoint deletion as intended.
- API tenant key cache only clears within a given process; rotating via admin endpoint across scaled replicas can leave old hashes cached. Add TTL/rotation invalidation or bypass cache for key validation.
- Migration `0005` grants role privileges/policies but `cw_app` password provisioning requires non-placeholder `CW_APP_PASSWORD`; validate clean clone path and ensure no secrets are committed. `CREATE ROLE cw_app NOLOGIN` followed by migration runner `ALTER ROLE ... LOGIN` is expected when env var exists.
- RLS on `metrics` parent and no direct grants to child partitions was tested for direct child denial on the test DB. Recheck dashboard export, retention `DETACH PARTITION`, and all remaining tenant tables.
- `services/worker/worker.py` has alert scheduler, usage snapshots and admin pool alongside RLS `cw_app` workload pool. Ensure no worker code accesses tenant data using admin connection except explicit cross-tenant schedulers.
- The running dashboard/Prometheus containers may be using pre-latest bind-mounted/embedded files; rebuild/restart after final query updates.
- No full browser visual verification yet; the owner specifically said postpone until implementation is complete.
