"""Charts for the Deliverable 3 report (Stage 7) -> <DOCS_DIR>/figures/*.png. Reads only files in results/.

    python experiments/make_charts.py [--ramp results/ramp_<ts>_timeseries.csv]

Figures: ramp_timeline.png (replicas, queue, ingest p95, cost-rate over time - small multiples on one time axis),
scenario_latency.png, scenario_cost.png, scenario_replicas.png (static vs autoscaled per scenario),
service_cpu_mem.png (mean CPU cores / memory per service per ramp phase), scaling_events.png (decision timeline).
Colours: fixed categorical order (validated reference palette), one y-axis per panel, recessive grid.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from libs.paths import DOCS_DIR  # noqa: E402
FIG = DOCS_DIR / "figures"
C = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]   # categorical slots 1..6, fixed order
INK, MUTED, GRID, SURFACE = "#1f1f1e", "#6b6b68", "#e6e6e3", "#fcfcfb"
PHASE_TINT = {"low": "#f1f6fd", "normal": "#e2edfb", "peak": "#cfe1f8"}   # one hue, light -> dark = load level

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "axes.edgecolor": GRID, "axes.labelcolor": INK,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "xtick.color": MUTED, "ytick.color": MUTED,
    "axes.spines.top": False, "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "lines.linewidth": 2, "legend.frameon": False,
})


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def shade_phases(ax, rows):
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i]["phase"] != rows[start]["phase"]:
            t0, t1 = num(rows[start]["t_s"]), num(rows[i - 1]["t_s"])
            ax.axvspan(t0, t1, color=PHASE_TINT.get(rows[start]["phase"], SURFACE), lw=0, zorder=0)
            start = i


def ramp_timeline(path: Path, out: Path):
    rows = read_csv(path)
    t = [num(r["t_s"]) for r in rows]
    fig, axes = plt.subplots(4, 1, figsize=(9, 8.5), sharex=True)
    panels = [
        ("Replicas", [("api", "api", C[0]), ("worker", "worker", C[1])], "containers", True),
        ("Queue length (waiting jobs)", [("queue_length", None, C[0])], "jobs", False),
        ("Ingest latency p95", [("ingest_p95_ms", None, C[0])], "ms", False),
        ("Estimated compute cost-rate (EC2 memory rule)", [("est_cost_usd_per_hour", None, C[0])], "$/hour", True),
    ]
    for ax, (title, series, unit, step) in zip(axes, panels):
        shade_phases(ax, rows)
        for col, label, color in series:
            ys = [num(r[col], float("nan")) for r in rows]
            (ax.step if step else ax.plot)(t, ys, color=color, label=label, **({"where": "post"} if step else {}))
            if label:
                ax.annotate(label, (t[-1], ys[-1]), xytext=(4, 0), textcoords="offset points", color=INK, va="center")
        ax.set_title(title, pad=16 if ax is axes[0] else 6)
        ax.set_ylabel(unit)
        if len(series) > 1:
            ax.legend(loc="upper left", ncol=len(series))
    top = axes[0]
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i]["phase"] != rows[start]["phase"]:
            top.text((num(rows[start]["t_s"]) + num(rows[i - 1]["t_s"])) / 2, 1.02, rows[start]["phase"],
                     transform=top.get_xaxis_transform(), ha="center", color=MUTED)
            start = i
    axes[-1].set_xlabel("seconds since start (shaded: load phase, darker = more load)")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def service_cpu_mem(path: Path, out: Path):
    rows = read_csv(path)
    phases = []
    for r in rows:
        if r["phase"] not in phases:
            phases.append(r["phase"])
    svcs = [("api", C[0]), ("worker", C[1]), ("postgres", C[2])]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    for ax, kind, unit in ((axes[0], "cpu_cores", "CPU cores used (mean)"), (axes[1], "mem_mb", "memory MB (mean)")):
        w = 0.26
        for j, (svc, color) in enumerate(svcs):
            vals = []
            for ph in phases:
                xs = [num(r.get(f"{kind}_{svc}")) for r in rows if r["phase"] == ph]
                vals.append(sum(xs) / len(xs) if xs else 0)
            ax.bar([i + (j - 1) * w for i in range(len(phases))], vals, width=w - 0.03, color=color, label=svc)
        ax.set_xticks(range(len(phases)), phases)
        ax.set_title(unit)
        ax.grid(axis="x", visible=False)
    axes[0].legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def scenario_bars(summary: list[dict], metric: str, title: str, unit: str, out: Path, getter=None):
    getter = getter or (lambda r: num(r.get(metric)))
    order = ["low", "normal", "peak"]
    groups: dict[tuple[str, str], list[float]] = {}
    for r in summary:
        sc = r["label"].split("_")[1] if r["label"].startswith("scen_") else None
        if sc not in order:
            continue
        layout = "autoscaled" if "auto" in r["label"] else "static"
        groups.setdefault((sc, layout), []).append(getter(r))
    if not groups:
        return
    fig, ax = plt.subplots(figsize=(7, 3.4))
    w = 0.38
    for j, (layout, color) in enumerate((("static", C[1]), ("autoscaled", C[0]))):
        xs, med, lo, hi = [], [], [], []
        for i, sc in enumerate(order):
            vals = sorted(groups.get((sc, layout), []))
            if not vals:
                continue
            m = vals[len(vals) // 2]
            xs.append(i + (j - 0.5) * w); med.append(m); lo.append(m - vals[0]); hi.append(vals[-1] - m)
        ax.bar(xs, med, width=w - 0.04, color=color, label=layout + (" (median, range)" if layout == "autoscaled" else ""))
        ax.errorbar(xs, med, yerr=[lo, hi], fmt="none", ecolor=INK, elinewidth=1, capsize=3)
    ax.set_xticks(range(len(order)), order)
    ax.set_title(title)
    ax.set_ylabel(unit)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def scaling_events(path: Path, out: Path):
    rows = [r for r in read_csv(path) if r["event"] in ("scale_out", "scale_in", "prewarm")]
    if not rows:
        return
    from datetime import datetime
    t0 = datetime.fromisoformat(rows[0]["timestamp"])
    fig, ax = plt.subplots(figsize=(9, 2.8))
    for svc, color in (("api", C[0]), ("worker", C[1])):
        pts = [((datetime.fromisoformat(r["timestamp"]) - t0).total_seconds() / 60, num(r["new"])) for r in rows if r["service"] == svc]
        if pts:
            ax.step([p[0] for p in pts], [p[1] for p in pts], where="post", color=color, label=svc, marker="o", markersize=4)
    ax.set_title("Autoscaler decisions (replica target after each action)")
    ax.set_xlabel("minutes since first decision")
    ax.set_ylabel("replicas")
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ramp", help="ramp timeseries CSV (default: newest results/ramp_*_timeseries.csv)")
    a = ap.parse_args()
    FIG.mkdir(parents=True, exist_ok=True)
    made = []
    ramps = sorted((ROOT / "results").glob("ramp_*_timeseries.csv"))
    ramp = Path(a.ramp) if a.ramp else (ramps[-1] if ramps else None)
    if ramp:
        ramp_timeline(ramp, FIG / "ramp_timeline.png"); made.append("ramp_timeline.png")
        service_cpu_mem(ramp, FIG / "service_cpu_mem.png"); made.append("service_cpu_mem.png")
    summ = ROOT / "results" / "summary.csv"
    if summ.exists():
        rows = read_csv(summ)
        scenario_bars(rows, "ingest_p95_ms", "Ingest latency p95 by scenario", "ms", FIG / "scenario_latency.png")
        scenario_bars(rows, "est_aws_cost_usd_month", "Estimated monthly AWS cost from measured replicas", "$/month",
                      FIG / "scenario_cost.png")
        scenario_bars(rows, "max_queue_length", "Maximum queue length by scenario", "waiting jobs", FIG / "scenario_queue.png")
        scenario_bars(rows, "mean_replicas", "Mean api + worker containers", "containers", FIG / "scenario_replicas.png",
                      getter=lambda r: sum(v for k, v in json.loads(r["mean_replicas"]).items() if k in ("api", "worker")))
        made += ["scenario_latency.png", "scenario_cost.png", "scenario_queue.png", "scenario_replicas.png"]
    ev = ROOT / "results" / "scaling_events.csv"
    if ev.exists():
        scaling_events(ev, FIG / "scaling_events.png"); made.append("scaling_events.png")
    for m in made:
        print(f"wrote {FIG / m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
