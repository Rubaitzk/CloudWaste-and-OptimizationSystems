# Strategy evaluation results (Stage 2)

Command: `python experiments/strategy_eval.py --seeds 1-10`

Window: plans built and measured on the same 14 days (in-sample).

Assignment 1 40-VM fleet (16 m5.large, 14 m5.xlarge, 8 m5.2xlarge, 2 m5.4xlarge; four workload profiles), 14 days at 5-minute samples, deterministic simcore demand model. Values are mean +/- sample sd across seeds; risk = share of samples above 85% utilisation after the change (S3 = dev/test off-hours busy risk), saturation = demand > capacity.

| Strategy | Saving $/month | Saving % | Risk % | Saturation % | Avg CPU before -> after | P95 CPU before -> after | VMs changed | Guard rejections |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| S1 | 868.99 +/- 236.39 | 13.48 +/- 3.67 | 0.41 +/- 0.09 | 0.33 +/- 0.10 | 13.52 +/- 1.17 -> 14.89 +/- 1.09 | 51.01 +/- 4.30 -> 52.59 +/- 3.32 | 8.00 +/- 1.83 | 5.90 +/- 2.02 |
| S2 | 1289.47 +/- 288.38 | 20.00 +/- 4.47 | 0.51 +/- 0.09 | 0.45 +/- 0.11 | 13.52 +/- 1.17 -> 16.11 +/- 1.22 | 51.01 +/- 4.30 -> 53.98 +/- 3.56 | 11.90 +/- 2.33 | 0.00 +/- 0.00 |
| S3 | 914.67 +/- 333.85 | 14.19 +/- 5.18 | 0.00 +/- 0.00 | 0.38 +/- 0.12 | 13.52 +/- 1.17 -> 15.93 +/- 1.85 | 51.01 +/- 4.30 -> 52.11 +/- 4.18 | 9.40 +/- 3.10 | 8.50 +/- 1.72 |
| S1+S3 | 1643.98 +/- 233.32 | 25.50 +/- 3.62 | 0.48 +/- 0.10 | 0.38 +/- 0.12 | 13.52 +/- 1.17 -> 17.53 +/- 1.71 | 51.01 +/- 4.30 -> 53.51 +/- 3.24 | 15.30 +/- 2.11 | 5.90 +/- 2.02 |
| S2+S3 | 1992.37 +/- 316.90 | 30.90 +/- 4.92 | 0.61 +/- 0.12 | 0.53 +/- 0.14 | 13.52 +/- 1.17 -> 18.95 +/- 1.91 | 51.01 +/- 4.30 -> 54.93 +/- 3.50 | 18.10 +/- 3.11 | 0.00 +/- 0.00 |

Thresholds used: idle avg_cpu < 5.0%, peak_cpu < 10.0%, >= 7.0 days; over avg_cpu < 30.0%, peak_mem < 50.0%, >= 14.0 days; under pct_sat > 2.0%; S1 guard p99 <= 85.0%; S2 headroom 1.2x; S3 off avg < 5.0%, peak < 10.0%, dev/test only.

## Tuning log

Goal check per strategy (>=20% saving and <=2% risk on every seed): S1=FAIL, S1+S3=PASS, S2=FAIL, S2+S3=PASS, S3=FAIL
No threshold retuning was applied unless noted in the Stage 2 STATUS entry.

## Out-of-sample check (hold-out window)

`python experiments/strategy_eval.py --seeds 1-10 --holdout --out results/strategy_eval_holdout.csv --markdown docs/evidence/strategy_eval_holdout.md`
builds the plans on the same 14 days but measures the what-if on the **following** 14 days (demand the planner never
saw). Savings are identical (same plans); risk changes by at most 0.02 percentage points (S2+S3: 0.61 % in-sample,
0.59 % hold-out). Full table: `docs/evidence/strategy_eval_holdout.md`, raw rows: `results/strategy_eval_holdout.csv`.

## Interpretation (written by hand from the tables above; regenerate the tables, then re-check this text)

- **Goal (>= 20 % saving with <= 2 % risk, on every seed):** met by the combined strategies **S1+S3** (25.50 +/- 3.62 %
  saving, 0.48 % risk) and **S2+S3** (30.90 +/- 4.92 %, 0.61 %). It is **not** met by any strategy on its own:
  S2 reaches 20.00 % on average but falls below 20 % on 6 of 10 seeds; S1 (one size down, guarded) 13.48 %;
  S3 (dev/test schedule only) 14.19 %.
- **No threshold tuning was done.** The tuning protocol (tune on seeds 1-5, report on 6-10) was not needed because
  the combined strategies already meet the goal with the Assignment 2 Table 6 thresholds; changing thresholds to make
  a single strategy pass would be fitting to the simulator.
- **Risk is low for every strategy** (max 0.74 % on any seed) because the guards work: S1's p99 guard rejected 5.9 VMs
  per seed on average, S2 sizes for p95 + 20 % headroom. Saturation before the change is already ~0.4 % (the fleet
  generator creates some under-provisioned bursty VMs) and rises by at most 0.15 points.
- **S3 risk is 0 % by construction:** S3 only schedules dev/test VMs whose off-hours peak was < 10 %, and the
  deterministic model keeps those VMs quiet at night; the hold-out window confirms it. Real dev/test VMs that run
  nightly jobs would show non-zero risk - the guard would then reject them.
- **S3 economics:** the after-cost uses the measured share of on-hours samples in the window (weekdays 08:00-20:00 UTC),
  i.e. the stopped fraction is measured, not the design's fixed 108/168 = 64.3 %. Over the 14-day window it is close to
  that value; combined strategies apply the new size *and* the schedule to a VM (cost = new hourly price x on-hours).
