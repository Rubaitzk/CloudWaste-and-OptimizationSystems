# Handoff for the next agent (updated 2026-12-21)

All stages except the optional Stage 9 are implemented, verified and merged to `main` (tag `v1.0`). Read
`docs/STATUS.md` (last section: what was verified, Definition-of-Done audit, honest gaps) before changing anything.

Open items for the owner / next session:
1. Visual confirmation and screenshots - `docs/evidence/SCREENSHOT_CHECKLIST.md` (deferred by the owner until now).
2. Supply actual operating hours: `$env:OPS_HOURS_ACTUAL=<h>; python economics/validate.py`; re-check AWS prices.
3. Check the re-stated Table 12 definitions in `docs/EXPERIMENT_RESULTS.md` against the Assignment 2 report.
4. Stage 9 (optional cloud deployment) only with explicit approval, credentials and a budget alert first.

Runtime notes: API through nginx on `API_PORT=8081` on this laptop. Per-container metrics need the host exporter:
`python monitoring/docker_stats_exporter.py --port 9101`. Do not run `docker compose down -v`/`tasks.py reset`
without the owner's confirmation (the volume holds all experiment data).
