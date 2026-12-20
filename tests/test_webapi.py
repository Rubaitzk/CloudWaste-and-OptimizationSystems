"""Web app back end: sandbox maths (unit) and the full sign-up -> endpoints flow against the running stack (integration)."""
from __future__ import annotations

import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from libs import analysis as A  # noqa: E402
from libs.simcore.fleetgen import make_company_fleet  # noqa: E402

CAT = pd.DataFrame({
    "m5.large": {"vcpu": 2, "mem_gb": 8, "hourly_usd": 0.096, "size_rank": 1},
    "m5.xlarge": {"vcpu": 4, "mem_gb": 16, "hourly_usd": 0.192, "size_rank": 2},
    "m5.2xlarge": {"vcpu": 8, "mem_gb": 32, "hourly_usd": 0.384, "size_rank": 3},
}).T.astype(float)


def _vm(vm_id, itype, env, cpu_q, mem_q, **kw):
    base = dict(vm_id=vm_id, instance_type=itype, env=env, n=4000, days=14.0, avg_cpu=cpu_q[10], p95_cpu=cpu_q[19],
                p99_cpu=cpu_q[20] * 0.99, peak_cpu=cpu_q[20], avg_mem=mem_q[10], p95_mem=mem_q[19], p99_mem=mem_q[20] * 0.99,
                peak_mem=mem_q[20], pct_sat=0.0, off_avg=1.0, off_peak=3.0, off_busy_pct=0.0, cpu_q=cpu_q, mem_q=mem_q)
    base.update(kw)
    return base


def test_exceed_share_interpolates_the_quantile_curve():
    q = list(range(0, 105, 5))                      # uniform 0..100
    assert abs(A.exceed_share(q, 85) - 0.15) < 1e-9
    assert A.exceed_share(q, 200) == 0.0 and A.exceed_share([10] * 21, 5) == 1.0


def test_plan_custom_sizes_schedules_and_respects_exclusions():
    flat = [2.0] * 21
    stats = pd.DataFrame([
        _vm("idle-dev", "m5.2xlarge", "dev/test", flat, [20.0] * 21),
        _vm("busy-prod", "m5.large", "production", [60.0 + i for i in range(21)], [50.0] * 21, pct_sat=3.0),
    ])
    plan = A.plan_custom(stats, CAT, A.default_cfg(), "S2", True)
    idle = plan.set_index("vm_id").loc["idle-dev"]
    assert idle.new_type == "m5.large" and bool(idle.scheduled) and idle.cost_after < idle.cost_before
    assert plan.set_index("vm_id").loc["busy-prod"].new_type == "m5.large"            # never upsized or touched
    s = A.summarize_plan(plan)
    assert s["vms_changed"] == 1 and s["saving"] > 0
    excluded = A.plan_custom(stats, CAT, A.default_cfg(), "S2", True, exclude=["idle-dev"])
    assert A.summarize_plan(excluded)["saving"] == 0
    prod_only = A.plan_custom(stats, CAT, A.default_cfg(), "S2", True, envs=["production"])
    assert A.summarize_plan(prod_only)["vms_changed"] == 0


def test_company_fleet_is_deterministic_and_respects_mix():
    a = make_company_fleet(50, 7, {"m5.large": 1}, 0.0)
    assert a == make_company_fleet(50, 7, {"m5.large": 1}, 0.0)
    assert {v["instance_type"] for v in a} == {"m5.large"} and all(v["env"] == "production" for v in a)
    assert len({v["vm_id"] for v in a}) == 50


@pytest.mark.integration
def test_signup_flow_end_to_end():
    api = os.getenv("API_URL", f"http://localhost:{os.getenv('API_PORT', '8080')}")
    try:
        urllib.request.urlopen(api + "/health", timeout=3)
    except Exception as e:
        pytest.skip(f"API not reachable: {e}")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "smoke_webapi.py"), "--vms", "10"],
                       capture_output=True, text=True, timeout=400)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
