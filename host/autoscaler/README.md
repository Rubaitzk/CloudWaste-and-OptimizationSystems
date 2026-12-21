# Autoscaler (Stage 6)

A host-run Python loop that implements the Assignment 2 Table 11 policies in simplified form and scales containers
with `docker compose up -d --no-recreate --no-deps --scale <service>=N <service>`. It runs on the host (not in a
container) because Docker Desktop on Windows makes mounting the Docker socket into a container awkward; the host
already has `docker compose`.

```
python host/autoscaler/autoscaler.py --experiment               # durations / 10 (state this in the report)
python host/autoscaler/autoscaler.py                            # design timings (2 min / 15 min / 10 min)
python host/autoscaler/autoscaler.py --experiment --prewarm-now # fire the 07:30 pre-warm entry now (demo)
python host/autoscaler/autoscaler.py --dry-run                  # decide + log only
New-Item host/autoscaler/STOP                                    # kill switch: decisions are logged as "blocked"
```

| Service | Signal (read every 10 s) | Scale out | Scale in | Bounds | Cool-down |
|---|---|---|---|---|---|
| api | mean CPU of api replicas, % of the 0.5 vCPU limit (`docker stats`) | > 60 % for 2 min | < 30 % for 15 min | 2-6 | 3 min |
| worker | waiting jobs in Redis `jobs` / running workers | > 5 per worker (immediately) | queue empty for 10 min | 1-10 | 2 min |
| dashboard | max memory % of limit | > 65 % for 2 min | < 35 % for 15 min | 1-1 (logged only) | 3 min |

- Policy file: `host/autoscaler/policy.yaml`. Pure decision function: `host/autoscaler/policy.py` (tests: `tests/test_autoscaler.py`).
- Flapping prevention: hysteresis band between the two thresholds, persistence timers, cool-down after every action,
  timers reset after an action. Upper bounds protect against cost runaway (risk R8).
- Pre-warming: weekdays 07:30 UTC set api=3, worker=3 and suppress scale-in for 30 min (design time).
- Decision log: `results/scaling_events.csv` (`event` = start / scale_out / scale_in / serving / prewarm / blocked /
  error / stop). A `serving` row follows each scale-out with `seconds_to_serving` = decision -> first `/health`
  answer from the new api container through nginx, or -> new worker heartbeat in Redis; `seconds_breach_to_decision`
  is the persistence time the policy waited.
- Dashboard: one Streamlit container is published on the fixed host port 8501, so a second replica cannot bind it.
  The dashboard policy is evaluated but bounded to 1 replica; this is a documented deviation.

## Manual fallback

If the autoscaler cannot run (e.g. no `docker compose` on the host), scale by hand:

```
python tasks.py scale-low      # api=1 worker=1
python tasks.py scale-normal   # api=2 worker=3
python tasks.py scale-peak     # api=4 worker=6
```
(the same targets exist in the `Makefile` for Linux/macOS).

## What this does not prove

Container scale-out takes seconds because the image is already on the host. On AWS the design scales ECS tasks on
an EC2 Auto Scaling group; a new EC2 node takes minutes (the design assumes capacity within 5 minutes and the cost model
a 15-minute lag). This experiment measures the container layer only.
