# Screenshot checklist (the human captures these; the agent produced the data)

Save every image under `docs/evidence/` with the exact file name. Before capturing: `python tasks.py demo`
(credentials in `results/demo_credentials.txt`), `python tasks.py monitoring`, and in a second terminal
`python monitoring/docker_stats_exporter.py --port 9101`. API port on this laptop: 8081 (`API_PORT` in `.env`).

## 3.1 Working system
| File | Screen / URL / command | What must be visible |
|---|---|---|
| `sys_compose_ps.png` | terminal: `docker compose --profile monitoring ps` | all services Up/healthy, 2 api replicas |
| `sys_health_hosts.png` | terminal: run `curl.exe -s localhost:8081/health` 4 times | `host` changes between replicas, `version` 1.0 |
| `sys_api_docs.png` | http://localhost:8081/docs | endpoint list (ingest, whatif, usage, export, tenant delete, rotate-key) |
| `dash_login.png` | http://localhost:8501 | login form (API key or username/password) |
| `dash_overview.png` | sign in as `demo-analyst` -> Fleet overview | KPI row, classification counts, findings table, export buttons |
| `dash_vm_detail.png` | VM detail tab, pick an idle VM | hourly avg/p95/max CPU + memory charts (roll-ups) |
| `dash_strategies.png` | Strategy comparison tab | S1/S2/S3 saving and risk table + bar chart |
| `dash_whatif.png` | What-if tab (run S2 first, refresh) | latest run before/after metrics, charts, `simulation_mode=resimulated`, history |
| `dash_cost.png` | Cost view tab | cost by instance type / env / owner |
| `dash_health.png` | Service health tab | queue/processing/dead counters, last collector contact, job_log table |
| `dash_usage.png` | sign in as `demo-billing` -> Usage & invoice | plan, monitored VMs, invoice JSON |
| `dash_viewer_gated.png` | sign in as `demo-viewer` | "Exports require the analyst or admin role", no Usage tab |
| `dash_pdf.png` | analyst -> Prepare PDF report -> open the PDF | page 1 of the PDF report |

## 3.2 / 3.3 Monitoring and experiments (during `python experiments/run_all.py --only peak --reps 1` or `experiments/ramp.py`)
| File | Screen / URL | What must be visible |
|---|---|---|
| `exp_grafana_overview.png` | http://localhost:3000 -> CloudWaste overview (admin / GRAFANA_ADMIN_PASSWORD) | CPU by container, memory, container count, queue, ingest p95, job duration |
| `exp_prometheus_targets.png` | http://localhost:9090/targets | api (N replicas), worker, cloudwaste-docker-stats UP |
| `exp_peak_scaling_terminal.png` | terminal running `python tasks.py autoscale` | scale_out / serving JSON lines |
| `exp_ramp_timeline.png` | `docs/figures/ramp_timeline.png` (generated) | replicas, queue, latency, cost-rate vs time |
| `exp_static_vs_auto.png` | `docs/figures/scenario_latency.png`, `scenario_queue.png` | static vs autoscaled per scenario |

## 3.4 Operations
| File | Command | What must be visible |
|---|---|---|
| `ops_kill_api.png` | `python experiments/ops_scenarios.py --only kill_api` + probe CSV | 0 failed probes, host set changes |
| `ops_kill_worker.png` | `python experiments/worker_kill_test.py --jobs 12 --workers 2` | `"lost": 0`, killed job completed by another worker |
| `ops_rolling_update.png` | `python experiments/ops_scenarios.py --only rolling_update` | versions 1.0 -> 1.1 -> 1.0 in the probe, failed count, S2 change |
| `ops_backup_restore.png` | `python experiments/ops_scenarios.py --only backup_restore` | backup/restore seconds, `counts_match: true` |
| `ops_postgres_restart.png` | `python experiments/ops_scenarios.py --only postgres_restart` | recovery seconds |

## 3.5 Economics
| File | Source | What must be visible |
|---|---|---|
| `econ_table.png` | `docs/ECONOMICS_VALIDATION.md` rendered (VS Code preview) | estimate vs measured table |
| `econ_cost_stack.png` | `docs/figures/econ_cost_stack.png` | design vs measured stacks |
