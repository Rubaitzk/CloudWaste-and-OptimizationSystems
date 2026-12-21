"""Stage 6: unit tests for the pure scaling decision function (bounds, cooldown, persistence, hysteresis, pre-warm)."""
from __future__ import annotations

from datetime import datetime, timezone

from host.autoscaler.policy import SvcState, decide, load_policy, prewarm_due, dashboard_signal, established

API = dict(min=2, max=6, signal="cpu", scale_out_above=60, scale_out_for_s=120, scale_in_below=30,
           scale_in_for_s=900, step=1, cooldown_s=180)
WORKER = dict(min=1, max=10, signal="backlog", scale_out_above=5, scale_out_for_s=0, scale_in_below=0.0001,
              scale_in_for_s=600, step=1, cooldown_s=120)


def test_policy_file_matches_design_values():
    p = load_policy("host/autoscaler/policy.yaml")
    assert (p["services"]["api"]["min"], p["services"]["api"]["max"]) == (2, 6)
    assert (p["services"]["worker"]["min"], p["services"]["worker"]["max"]) == (1, 10)
    assert p["services"]["api"]["scale_out_above"] == 60 and p["services"]["api"]["scale_in_below"] == 30
    assert p["services"]["worker"]["scale_out_above"] == 5


def test_bounds_are_enforced_first():
    st = SvcState()
    assert decide(1, 10.0, API, st, 0).action == "out" and decide(1, 10.0, API, SvcState(), 0).new == 2
    d = decide(9, 99.0, API, SvcState(), 0)
    assert d.action == "in" and d.new == 6


def test_scale_out_needs_persistent_breach():
    st = SvcState()
    assert decide(2, 80, API, st, 0).action == "none"          # breach starts
    assert decide(2, 80, API, st, 119).action == "none"        # not yet 2 minutes
    d = decide(2, 80, API, st, 120)
    assert d.action == "out" and d.new == 3 and d.breach_started == 0


def test_breach_interrupted_resets_timer():
    st = SvcState()
    decide(2, 80, API, st, 0)
    decide(2, 50, API, st, 60)                                 # back inside the band
    assert decide(2, 80, API, st, 130).action == "none"        # timer restarted at 130
    assert decide(2, 80, API, st, 250).action == "out"


def test_cooldown_blocks_second_action():
    st = SvcState()
    decide(2, 80, API, st, 0)
    assert decide(2, 80, API, st, 120).action == "out"
    assert decide(3, 80, API, st, 250).reason == "cooldown"    # 130 s after the action < 180 s
    assert decide(3, 80, API, st, 300).action == "none"        # cooldown over, new breach timer started at 300
    assert decide(3, 80, API, st, 420).action == "out"


def test_never_exceeds_max_and_never_below_min():
    st = SvcState()
    decide(6, 99, API, st, 0)
    assert decide(6, 99, API, st, 1000).action == "none"
    st = SvcState()
    decide(2, 1, API, st, 0)
    assert decide(2, 1, API, st, 5000).action == "none"


def test_hysteresis_band_prevents_flapping():
    st = SvcState()
    for t in range(0, 5000, 10):                               # oscillating inside 30..60 never triggers
        assert decide(3, 45 + (10 if t % 20 else -10), API, st, t).action == "none"


def test_worker_scale_out_immediately_and_scale_in_after_empty_period():
    st = SvcState()
    assert decide(1, 12, WORKER, st, 0).new == 2               # backlog 12/worker > 5: immediate
    assert decide(2, 0, WORKER, st, 130).action == "none"      # empty queue starts the 10-minute timer
    assert decide(2, 0, WORKER, st, 729).action == "none"
    d = decide(2, 0, WORKER, st, 730)
    assert d.action == "in" and d.new == 1


def test_compression_divides_all_durations():
    st = SvcState()
    decide(2, 80, API, st, 0, compression=10)
    assert decide(2, 80, API, st, 12, compression=10).action == "out"
    assert decide(3, 80, API, st, 20, compression=10).reason == "cooldown"


def test_prewarm_hold_blocks_scale_in():
    st = SvcState(hold_until=2000)
    decide(3, 1, API, st, 0)
    assert decide(3, 1, API, st, 1000).reason == "pre-warm hold"
    assert decide(3, 1, API, st, 2001).action == "in"


def test_prewarm_due_once_per_weekday():
    pol = {"prewarm": [{"cron_weekdays": [0, 1, 2, 3, 4], "at_utc": "07:30", "set": {"api": 3}}]}
    fired: set[str] = set()
    monday = datetime(2026, 12, 21, 7, 31, tzinfo=timezone.utc)
    assert prewarm_due(monday.replace(minute=29), pol, fired) is None
    assert prewarm_due(monday, pol, fired)["set"] == {"api": 3}
    assert prewarm_due(monday, pol, fired) is None             # only once
    assert prewarm_due(datetime(2026, 12, 26, 7, 31, tzinfo=timezone.utc), pol, fired) is None   # Saturday


def test_node_rule_follows_reserved_memory():
    from host.autoscaler.nodes import nodes_needed
    assert nodes_needed(2, 1, 2) == 2                 # 7 GB -> design minimum of 2 nodes
    assert nodes_needed(6, 10, 4) == 5                # 31 GB / 6.8
    assert nodes_needed(6, 40, 30) == 10              # capped at the design maximum


def test_scale_in_can_remove_several_idle_workers_at_once():
    from host.autoscaler.policy import SvcState, decide
    cfg = {"signal": "backlog", "min": 1, "max": 10, "scale_out_above": 5, "scale_out_for_s": 0, "scale_in_below": 0.0001,
           "scale_in_for_s": 600, "step": 1, "scale_in_step": 3, "cooldown_s": 120}
    st = SvcState()
    assert decide(8, 0, cfg, st, 0).action == "none"
    d = decide(8, 0, cfg, st, 600)
    assert (d.action, d.new) == ("in", 5)


def test_dashboard_signal_counts_sessions_when_memory_is_low():
    proc = ("  sl  local_address rem_address   st\n"
            "   0: 0300140A:2135 0200140A:9C40 01 0\n"
            "   1: 00000000:2135 00000000:0000 0A 0\n"
            "   2: 0300140A:D000 0400140A:1538 01 0\n")
    assert established(proc, 8501) == 1
    cfg = {"sessions_per_copy": 20, "scale_out_above": 65}
    assert dashboard_signal(7.0, 120, 2, cfg) > 65      # 60 per copy: scale out
    assert dashboard_signal(7.0, 120, 6, cfg) == 65     # 20 per copy: enough
    assert dashboard_signal(80.0, 0, 2, cfg) == 80.0    # memory still counts


def test_autoscaler_program_loads():
    import host.autoscaler.autoscaler  # noqa: F401
