"""Metering invoice calculation per Assignment 2 Table 14.

Plans:
  community  free for <= 5 monitored VMs, 5 what-if runs included
  starter    $59 flat for <= 25 monitored VMs, 20 runs included
  growth     $2.50 per monitored VM for 26-100 monitored VMs, 30 runs included
  enterprise $2.00 per monitored VM for > 100 monitored VMs, 50 runs included
Extra what-if runs cost $0.50 each on every plan.
"""
from __future__ import annotations

from dataclasses import dataclass

EXTRA_RUN_USD = 0.50
PLANS = {
    "community": {"label": "Community", "flat_usd": 0.0, "per_vm_usd": 0.0, "included_runs": 5, "min_vms": 0, "max_vms": 5},
    "starter": {"label": "Starter", "flat_usd": 59.0, "per_vm_usd": 0.0, "included_runs": 20, "min_vms": 1, "max_vms": 25},
    "growth": {"label": "Growth", "flat_usd": 0.0, "per_vm_usd": 2.50, "included_runs": 30, "min_vms": 26, "max_vms": 100},
    "enterprise": {"label": "Enterprise", "flat_usd": 0.0, "per_vm_usd": 2.00, "included_runs": 50, "min_vms": 101, "max_vms": None},
}


@dataclass(frozen=True)
class Invoice:
    plan: str
    monitored_vms: int
    whatif_runs: int
    base_usd: float
    included_runs: int
    extra_runs: int
    extra_runs_usd: float
    total_usd: float

    def as_dict(self) -> dict:
        return {
            "plan": self.plan, "monitored_vms": self.monitored_vms, "whatif_runs": self.whatif_runs,
            "base_usd": round(self.base_usd, 2), "included_runs": self.included_runs, "extra_runs": self.extra_runs,
            "extra_runs_usd": round(self.extra_runs_usd, 2), "total_usd": round(self.total_usd, 2),
        }


def plan_for_vms(monitored_vms: int) -> str:
    if monitored_vms < 0:
        raise ValueError("monitored_vms must be >= 0")
    if monitored_vms <= 5:
        return "community"
    if monitored_vms <= 25:
        return "starter"
    if monitored_vms <= 100:
        return "growth"
    return "enterprise"


def invoice(plan: str, monitored_vms: int, whatif_runs: int) -> Invoice:
    if plan not in PLANS:
        raise ValueError(f"unknown plan: {plan}")
    if monitored_vms < 0 or whatif_runs < 0:
        raise ValueError("monitored_vms and whatif_runs must be >= 0")
    spec = PLANS[plan]
    included = spec["included_runs"]
    extra = max(0, int(whatif_runs) - included)
    base = spec["flat_usd"] + spec["per_vm_usd"] * monitored_vms
    extra_usd = extra * EXTRA_RUN_USD
    return Invoice(plan=plan, monitored_vms=int(monitored_vms), whatif_runs=int(whatif_runs),
                   base_usd=float(base), included_runs=included, extra_runs=extra,
                   extra_runs_usd=float(extra_usd), total_usd=float(base + extra_usd))


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", choices=list(PLANS), required=True)
    ap.add_argument("--vms", type=int, required=True)
    ap.add_argument("--runs", type=int, default=0)
    a = ap.parse_args()
    print(invoice(a.plan, a.vms, a.runs).as_dict())
