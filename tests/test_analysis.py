import sys, pathlib
import pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "services" / "worker"))
import analysis as A

CAT = pd.DataFrame({"vcpu": [2, 4, 8, 16], "mem_gb": [8, 16, 32, 64], "hourly_usd": [0.096, 0.192, 0.384, 0.768], "size_rank": [1, 2, 3, 4]},
                   index=["m5.large", "m5.xlarge", "m5.2xlarge", "m5.4xlarge"])
CFG = A.default_cfg()


def row(**kw):
    base = dict(vm_id="v", instance_type="m5.xlarge", env="production", n=4000, days=14.0, avg_cpu=20, p95_cpu=40, p99_cpu=50, peak_cpu=60,
                avg_mem=30, p95_mem=35, p99_mem=40, peak_mem=45, pct_sat=0.0, off_avg=10, off_peak=20, off_busy_pct=50)
    base.update(kw); return base


def stats(*rows):
    df = pd.DataFrame(rows); df["classification"] = A.classify(df, CFG); return df


def test_monthly_cost_matches_assignment1():
    assert A.monthly_cost("m5.large", CAT) == 70.08 and A.monthly_cost("m5.4xlarge", CAT) == 560.64


def test_classification_rules():
    s = stats(row(avg_cpu=2, peak_cpu=6), row(pct_sat=5), row(), row(avg_cpu=50, peak_mem=80), row(avg_cpu=2, peak_cpu=6, days=3))
    assert s.classification[0] == "idle" and s.classification[1] == "under-provisioned"
    assert s.classification[2] == "over-provisioned" and s.classification[3] == "right-sized"
    assert s.classification[4] == "right-sized"            # idle rule needs 7 days of history (design Table 6)


def test_s1_moves_down_one_size_and_guard_blocks_risky_moves():
    s = stats(row(vm_id="ok", p99_cpu=40, p99_mem=30), row(vm_id="risky", p99_cpu=60))   # 60% on half the CPU -> 120% > 85%
    p = A.plan_s1(s, CAT, CFG)
    assert list(p.vm_id) == ["ok"] and p.recommended[0] == "m5.large" and round(p.saving[0], 2) == 70.08


def test_s1_cannot_go_below_smallest_size():
    assert A.plan_s1(stats(row(instance_type="m5.large")), CAT, CFG).empty


def test_s2_picks_smallest_size_with_headroom():
    s = stats(row(instance_type="m5.4xlarge", p95_cpu=10, p95_mem=10))     # needs 1.6*1.2 vCPU, 6.4*1.2 GB -> m5.large
    p = A.plan_s2(s, CAT, CFG)
    assert p.recommended[0] == "m5.large" and round(p.saving[0], 2) == 560.64 - 70.08


def test_s2_requires_history():
    assert A.plan_s2(stats(row(instance_type="m5.4xlarge", p95_cpu=10, p95_mem=10, days=5)), CAT, CFG).empty


def test_s3_only_devtest_with_idle_nights():
    s = stats(row(vm_id="a", env="dev/test", off_avg=1, off_peak=3), row(vm_id="b", env="production", off_avg=1, off_peak=3),
              row(vm_id="c", env="dev/test", off_avg=40, off_peak=90))
    p = A.plan_s3(s, CAT, CFG)
    assert list(p.vm_id) == ["a"] and round(p.saving[0], 2) == round(140.16 * 108 / 168, 2)
