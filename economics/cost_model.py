"""Re-computes the Assignment 2 cost model (Appendix A/C) from a scenario's measured resources.
Usage:  python economics/cost_model.py            -> prints the 3 design scenarios
        import cost_model; cost_model.monthly_cost(Scenario(...))  -> use measured container counts"""
from dataclasses import dataclass

H = 730  # hours per month
PRICE = dict(ec2_m5_large=0.096, rds_t3_medium=0.072, rds_m5_large_maz=0.356, rds_m5_large=0.178, rds_m5_xlarge_maz=0.712,
             gp3_single=0.115, gp3_multi=0.23, s3=0.023, alb=0.0225, alb_unit=0.008, nat=0.045, nat_gb=0.045, out_gb=0.09, out_free=100)


@dataclass
class Scenario:
    name: str
    vms: int
    nodes: float                 # average m5.large app nodes (measured: containers / containers-per-node)
    db_hourly: float             # total RDS instance $/h (incl. standby / replica)
    db_gb: float; replica_gb: float
    s3_gb: float
    alb_units: float; nat_gateways: int; nat_gb: float; out_gb: float
    ops_hours: float
    monitoring_allowance: float  # monitoring + secrets + DNS
    revenue: float
    storage_allowance: float = 2.0
    db_multi_az: bool = True


def monthly_cost(s: Scenario) -> dict:
    compute = s.nodes * PRICE["ec2_m5_large"] * H + s.db_hourly * H
    db_rate = PRICE["gp3_multi"] if s.db_multi_az else PRICE["gp3_single"]
    storage = s.db_gb * db_rate + s.replica_gb * PRICE["gp3_single"] + s.s3_gb * PRICE["s3"] + s.storage_allowance
    network = (PRICE["alb"] * H + s.alb_units * PRICE["alb_unit"] * H + s.nat_gateways * PRICE["nat"] * H
               + s.nat_gb * PRICE["nat_gb"] + max(0, s.out_gb - PRICE["out_free"]) * PRICE["out_gb"])
    ops = s.ops_hours * 10
    other = s.monitoring_allowance + 0.03 * s.revenue + 0.05 * (compute + storage + network)
    total = compute + storage + network + ops + other
    return dict(compute=compute, storage=storage, network=network, operations=ops, other=other, total=total,
                profit=s.revenue - total, per_vm=total / s.vms)


DESIGN = [
    Scenario("Low", 350, 2.0, 0.072, 20, 0, 2, 1, 1, 10, 10, 30, 15, 1005, db_multi_az=False),
    Scenario("Normal", 1500, 2.5, 0.356, 20, 0, 10, 2, 2, 100, 100, 60, 33, 3978),
    Scenario("Peak", 5000, 5.0, 0.712 + 0.178, 50, 50, 25, 6, 2, 300, 300, 100, 69, 12850),
]

if __name__ == "__main__":
    for sc in DESIGN:
        r = monthly_cost(sc)
        print(f"{sc.name:7s} " + "  ".join(f"{k}={v:,.2f}" for k, v in r.items()))
