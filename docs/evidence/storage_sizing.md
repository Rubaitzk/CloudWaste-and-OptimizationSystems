# Storage sizing: estimate (Assignment 2 sec. 2.2) vs measured (Stage 1)

Machine: 8 vCPU / 7.63 GiB RAM Docker Desktop (WSL2), Postgres 16, `metrics` daily RANGE-partitioned, PK
`(tenant_id, vm_id, ts)` + secondary index `(tenant_id, ts)` on every partition. Free space on C: before the loads:
5.67 GB (Docker data disk lives on C:, vhdx grew from 8.3 GB to 10.9 GB after the loads).

## Bulk-load runs (tools/seed_db.py, COPY, 4 worker processes)

| Run | VMs | Days | Rows loaded | Time | Throughput | Raw record |
|---|---|---|---|---|---|---|
| Low-shaped | 350 | 14 | 1,411,200 | 13.81 s | 102,187 rows/s | `results/seed_db_20261220T181135.json` |
| Normal-shaped | 1,500 | 14 | 6,048,000 | **77.08 s** | 78,464 rows/s | `results/seed_db_20261220T180441.json` |

Target: 14 days x 1,500 VMs in < 2 minutes -> **77.08 s, met**. (Note the 100-VM smoke test in
`results/seed_db_20261220T180231.json`: 28,800 rows in 0.52 s single process.)

## Measured bytes per row

State after the 1,500-VM load: 6,532,320 rows (incl. 484,320 older rows), `pg_total_relation_size` summed over the
partitions = 1,051,402,240 B -> **160.95 B/row** (heap 446,177,280 = 68.3 B/row; indexes 604,446,720 = 92.5 B/row).
The 350-VM load then added 222,715,904 B for 1,411,200 rows -> **157.82 B/row** (heap 68.2, indexes 89.5).
Combined (7,943,520 rows, 1,274,118,144 B): **160.4 B/row** (heap 68.3, indexes 92.0). DB total 1,290,566,679 B (1.29 GB).

Samples per VM-month: 288/day x 30 d = 8,640 -> **8,640 x 160.4 B = 1.39 MB per VM-month** (1.32 MiB).

## Scenario comparison with Assignment 2 sec. 2.2

| Scenario | VMs | Rows / month (measured formula) | Design rows/month | Measured size/month | Design estimate | Measured / estimate |
|---|---|---|---|---|---|---|
| Low | 350 | 3,024,000 | 3.0 M | 0.485 GB | 0.2 GB | 2.4x |
| Normal | 1,500 | 12,960,000 | 13 M | 2.08 GB | 0.8 GB | 2.6x |
| Peak | 5,000 | 43,200,000 | 43 M | 6.93 GB | 2.8 GB | 2.5x |

- **Row counts match the design**: 288 samples per VM-day x 30 days gives 3.02 M / 12.96 M / 43.2 M rows per month
  for 350 / 1,500 / 5,000 VMs (same 5-minute sampling as the design).
- **Measured bytes are ~2.4-2.6x the design estimate** (~160 B/row vs the ~62 B/row implied by 0.8 GB / 13 M rows).
  The extra comes mostly from the two indexes on every partition (~92 B/row: PK 36 MB + ts index 4.9 MB per 432k-row day
  partition; heap ~68 B/row + ~6% overhead). The design estimate appears to have assumed a leaner row without both
  indexes (or with compression). It is an honest miss to report in the economics validation.
- Peak size is a **projection** from the measured 160.4 B/row (not measured - see next section).

## Why 5,000 VMs x 14 days was not loaded on this machine

5,000 VMs x 14 days = 20.16 M rows -> ~3.2 GB of table+indexes plus WAL (and the 1.5k / 350 VM loads already used
1.27 GB of the Postgres volume). The Docker data disk sits on C: which had 2.07 GB free after the two loads above
(vhdx = 10.92 GB). So the full Peak load was not attempted; **report the largest size that fit: 1,500 VMs x 14 days**
and use a reduced history for Peak in Stage 7 (e.g. 5,000 VMs x 2 days = 2.88 M rows ~ 0.46 GB, or 2,500 VMs x 14 days
~ 1.6 GB) - state the reduction in the report.

## What this means for retention

`db/maintenance.py` rolls finished UTC days into `metrics_hourly` (1 row per VM-hour: ~720 rows per VM-month instead of
8,640 raw rows) and only then detaches/drops raw partitions older than `RAW_RETENTION_DAYS` (default 30). At the
measured sizes the 30-day raw window is what the table above shows; older history lives only in roll-ups.

## Reproduce

```powershell
python tools/seed_db.py --vms 1500 --tenants 1 --days 14 --seed 1 --prefix seed --workers 4
python tools/seed_db.py --vms 350  --tenants 1 --days 14 --seed 2 --prefix seedlow --workers 4
```
Each run prints a JSON summary and writes `results/seed_db_<timestamp>.json`; re-running the same seed/prefix replaces
that tenant's rows first (so the numbers are comparable).
