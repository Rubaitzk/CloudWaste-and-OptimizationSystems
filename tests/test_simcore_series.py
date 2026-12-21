"""The fast per-VM series used by the what-if must give exactly the numbers of the one-sample functions."""
from datetime import datetime, timedelta, timezone

from libs import simcore
from libs.simcore.model import demand, demand_series, time_grid


def test_demand_series_matches_demand_for_every_profile_and_env():
    start = datetime(2026, 12, 4, 17, tzinfo=timezone.utc)          # Friday evening into the weekend
    stamps = [start + timedelta(minutes=35 * i) for i in range(200)]
    grid = time_grid(stamps)
    fleet = simcore.make_fleet(60, 3)
    assert {(v["profile"], v["env"]) for v in fleet} >= {("bursty", "dev/test"), ("idle", "production")}
    for vm in fleet:
        assert demand_series(vm, grid) == [demand(vm, t) for t in stamps]
