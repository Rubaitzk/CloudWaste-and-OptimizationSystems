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
