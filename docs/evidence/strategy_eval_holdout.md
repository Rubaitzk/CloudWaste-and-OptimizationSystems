# Strategy evaluation results (Stage 2)

Command: `python experiments/strategy_eval.py --seeds 1-10 --holdout`

Window: plans built on days 1-14, what-if measured on the following 14 days (out-of-sample).

Assignment 1 40-VM fleet (16 m5.large, 14 m5.xlarge, 8 m5.2xlarge, 2 m5.4xlarge; four workload profiles), 14 days at 5-minute samples, deterministic simcore demand model. Values are mean +/- sample sd across seeds; risk = share of samples above 85% utilisation after the change (S3 = dev/test off-hours busy risk), saturation = demand > capacity.

| Strategy | Saving $/month | Saving % | Risk % | Saturation % | Avg CPU before -> after | P95 CPU before -> after | VMs changed | Guard rejections |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| S1 | 868.99 +/- 236.39 | 13.48 +/- 3.67 | 0.39 +/- 0.08 | 0.32 +/- 0.10 | 13.51 +/- 1.17 -> 14.88 +/- 1.10 | 50.96 +/- 4.28 -> 52.57 +/- 3.30 | 8.00 +/- 1.83 | 5.90 +/- 2.02 |
| S2 | 1289.47 +/- 288.38 | 20.00 +/- 4.47 | 0.50 +/- 0.10 | 0.44 +/- 0.11 | 13.51 +/- 1.17 -> 16.10 +/- 1.23 | 50.96 +/- 4.28 -> 53.97 +/- 3.57 | 11.90 +/- 2.33 | 0.00 +/- 0.00 |
| S3 | 914.67 +/- 333.85 | 14.19 +/- 5.18 | 0.00 +/- 0.00 | 0.37 +/- 0.11 | 13.51 +/- 1.17 -> 15.92 +/- 1.84 | 50.96 +/- 4.28 -> 52.09 +/- 4.14 | 9.40 +/- 3.10 | 8.50 +/- 1.72 |
| S1+S3 | 1643.98 +/- 233.32 | 25.50 +/- 3.62 | 0.46 +/- 0.10 | 0.38 +/- 0.11 | 13.51 +/- 1.17 -> 17.52 +/- 1.71 | 50.96 +/- 4.28 -> 53.50 +/- 3.22 | 15.30 +/- 2.11 | 5.90 +/- 2.02 |
| S2+S3 | 1992.37 +/- 316.90 | 30.90 +/- 4.92 | 0.59 +/- 0.12 | 0.52 +/- 0.13 | 13.51 +/- 1.17 -> 18.94 +/- 1.90 | 50.96 +/- 4.28 -> 54.92 +/- 3.49 | 18.10 +/- 3.11 | 0.00 +/- 0.00 |

Thresholds used: idle avg_cpu < 5.0%, peak_cpu < 10.0%, >= 7.0 days; over avg_cpu < 30.0%, peak_mem < 50.0%, >= 14.0 days; under pct_sat > 2.0%; S1 guard p99 <= 85.0%; S2 headroom 1.2x; S3 off avg < 5.0%, peak < 10.0%, dev/test only.

## Tuning log

Goal check per strategy (>=20% saving and <=2% risk on every seed): S1=FAIL, S1+S3=PASS, S2=FAIL, S2+S3=PASS, S3=FAIL
No threshold retuning was applied unless noted in the Stage 2 STATUS entry.
