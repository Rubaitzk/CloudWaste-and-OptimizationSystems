"""Stage 2 tests: rule boundaries, deterministic demand model, and what-if consistency."""
from __future__ import annotations

import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "services" / "worker", ROOT / "experiments"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import analysis as A  # noqa: E402
from libs import simcore  # noqa: E402
from libs.simcore.whatif import percentile, simulate_whatif  # noqa: E402

CAT = pd.DataFrame(
    {"vcpu": [2, 4, 8, 16], "mem_gb": [8, 16, 32, 64], "hourly_usd": [0.096, 0.192, 0.384, 0.768], "size_rank": [1, 2, 3, 4]},
    index=["m5.large", "m5.xlarge", "m5.2xlarge", "m5.4xlarge"],
)
CFG = A.default_cfg()


def row(**kw):
    base = dict(vm_id="v", instance_type="m5.xlarge", env="production", n=4000, days=14.0, avg_cpu=20, p95_cpu=40,
                p99_cpu=50, peak_cpu=60, avg_mem=30, p95_mem=35, p99_mem=40, peak_mem=45, pct_sat=0.0, off_avg=10,
                off_peak=20, off_busy_pct=50)
    base.update(kw)
    return base


def frame(*rows):
    df = pd.DataFrame(rows)
    df["classification"] = A.classify(df, CFG)
    return df


def test_classification_exact_boundaries():
    df = frame(
        row(vm_id="idle-below", avg_cpu=4.99, peak_cpu=9.99, days=7.0),
        row(vm_id="idle-avg-eq", avg_cpu=5.0, peak_cpu=5.0, days=14.0),
        row(vm_id="idle-peak-eq", avg_cpu=1.0, peak_cpu=10.0, days=14.0),
        row(vm_id="idle-short", avg_cpu=1.0, peak_cpu=5.0, days=6.99),
        row(vm_id="over-below", avg_cpu=29.99, peak_mem=49.99, days=14.0),
        row(vm_id="over-avg-eq", avg_cpu=30.0, peak_mem=40.0, days=14.0),
        row(vm_id="over-mem-eq", avg_cpu=20.0, peak_mem=50.0, days=14.0),
        row(vm_id="over-short", avg_cpu=20.0, peak_mem=40.0, days=13.99),
        row(vm_id="under-boundary", pct_sat=2.0, avg_cpu=50, peak_mem=80),
        row(vm_id="under-above", pct_sat=2.01, avg_cpu=50, peak_mem=80),
    ).set_index("vm_id")["classification"]
    assert df["idle-below"] == "idle"
    assert df["idle-avg-eq"] != "idle" and df["idle-peak-eq"] != "idle" and df["idle-short"] != "idle"
    assert df["over-below"] == "over-provisioned"
    assert df["over-avg-eq"] == "right-sized" and df["over-mem-eq"] == "right-sized" and df["over-short"] == "right-sized"
    assert df["under-boundary"] == "right-sized" and df["under-above"] == "under-provisioned"


def test_s1_guard_boundary_exact_85():
    allowed = frame(row(vm_id="ok", p99_cpu=42.5, p99_mem=40))      # xlarge -> large: ratio 2 -> 85% exactly
    blocked_cpu = frame(row(vm_id="cpu", p99_cpu=42.51, p99_mem=40))
    blocked_mem = frame(row(vm_id="mem", p99_cpu=10, p99_mem=42.51))  # xlarge -> large mem ratio 2
    assert list(A.plan_s1(allowed, CAT, CFG).vm_id) == ["ok"]
    assert A.plan_s1(blocked_cpu, CAT, CFG).empty
    assert A.plan_s1(blocked_mem, CAT, CFG).empty


def test_s2_headroom_and_history_boundary():
    # m5.2xlarge: p95_cpu=25% -> 25% * 8 = 2 vCPU, * 1.2 = 2.4 > m5.large 2 -> must pick m5.xlarge
    df = frame(row(instance_type="m5.2xlarge", p95_cpu=25, p95_mem=10, days=14.0))
    assert A.plan_s2(df, CAT, CFG).recommended[0] == "m5.xlarge"
    # 20.83% * 8 * 1.2 = 1.9997 <= 2 -> m5.large fits
    df_fit = frame(row(instance_type="m5.2xlarge", p95_cpu=20.83, p95_mem=10, days=14.0))
    assert A.plan_s2(df_fit, CAT, CFG).recommended[0] == "m5.large"
    assert A.plan_s2(frame(row(instance_type="m5.2xlarge", p95_cpu=10, p95_mem=10, days=13.99)), CAT, CFG).empty
    assert not A.plan_s2(frame(row(instance_type="m5.2xlarge", p95_cpu=10, p95_mem=10, days=14.0)), CAT, CFG).empty


def test_s3_boundaries_and_production_never_scheduled():
    df = frame(
        row(vm_id="ok", env="dev/test", off_avg=4.99, off_peak=9.99, days=2.0),
        row(vm_id="avg-eq", env="dev/test", off_avg=5.0, off_peak=1.0, days=2.0),
        row(vm_id="peak-eq", env="dev/test", off_avg=1.0, off_peak=10.0, days=2.0),
        row(vm_id="prod", env="production", off_avg=0.0, off_peak=0.0, days=14.0),
        row(vm_id="short", env="dev/test", off_avg=0.0, off_peak=0.0, days=1.99),
    )
    assert list(A.plan_s3(df, CAT, CFG).vm_id) == ["ok"]


def test_deterministic_demand_and_capacity_independence():
    f = simcore.make_fleet(4, 42)
    t = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    vm = f[0]
    assert simcore.sample(vm, t) == simcore.sample(vm, t)
    assert simcore.demand(vm, t) == simcore.demand(vm, t)
    assert simcore.demand(vm, t + timedelta(minutes=5)) != simcore.demand(vm, t)
    d1 = simcore.demand(vm, t)
    c1, m1, sat1, _, _ = simcore.observe(vm, t, vm["vcpu"], vm["mem"])
    c2, m2, sat2, _, _ = simcore.observe(vm, t, vm["vcpu"] / 100.0 or 1e-9, vm["mem"] / 100.0)
    assert (c2, m2) == (100.0, 100.0) and sat2 is True
    assert d1 == simcore.demand(vm, t)                        # capacity change does not change hidden demand


def test_simulate_whatif_before_equals_stored_observations():
    fleet = [v for v in simcore.make_fleet(3, 7) if v["profile"] != "idle"]
    start = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
    timestamps = [start + timedelta(minutes=5 * i) for i in range(288)]
    catalogue = {k: v for k, v in {
        "m5.large": {"vcpu": 2, "mem_gb": 8, "hourly_usd": 0.096},
        "m5.xlarge": {"vcpu": 4, "mem_gb": 16, "hourly_usd": 0.192},
        "m5.2xlarge": {"vcpu": 8, "mem_gb": 32, "hourly_usd": 0.384},
        "m5.4xlarge": {"vcpu": 16, "mem_gb": 64, "hourly_usd": 0.768},
    }.items()}
    stored_avg = statistics.fmean(
        simcore.observe(vm, ts, vm["vcpu"], vm["mem"])[0] for vm in fleet for ts in timestamps
    )
    stored_p95 = percentile(
        [simcore.observe(vm, ts, vm["vcpu"], vm["mem"])[0] for vm in fleet for ts in timestamps], 0.95
    )
    before_cost = sum(vm["vcpu"] and catalogue[vm["instance_type"]]["hourly_usd"] * 730 for vm in fleet)
    res = simulate_whatif(fleet, timestamps, catalogue, new_types={}, scheduled_off=set())
    assert res["cost_before"] == pytest.approx(before_cost, abs=0.02)
    assert res["avg_cpu_before"] == pytest.approx(round(stored_avg, 2), abs=0.02)
    assert res["p95_cpu_before"] == pytest.approx(round(stored_p95, 2), abs=0.02)
    assert res["vms_changed"] == 0


def test_assignment1_fleet_mix_and_eval_goal_smoke():
    import strategy_eval as E
    fleet = E.assignment1_fleet(1)
    counts = {}
    for vm in fleet:
        counts[vm["instance_type"]] = counts.get(vm["instance_type"], 0) + 1
    assert counts == {"m5.large": 16, "m5.xlarge": 14, "m5.2xlarge": 8, "m5.4xlarge": 2}
    assert {vm["profile"] for vm in fleet} == set(simcore.PROFILES)
    timestamps = [E.FIXED_NOW - timedelta(minutes=30 * i) for i in range(14 * 48, -1, -1)]
    rows = E.evaluate_seed(1, timestamps, CFG)
    by = {r["strategy"]: r for r in rows}
    assert set(by) == {"S1", "S2", "S3", "S1+S3", "S2+S3"}
    assert 0 <= by["S2"]["risk_pct"] <= 2.0
