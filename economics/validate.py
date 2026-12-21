"""Stage 8: validate the Assignment 2 economic model with measured data (brief section 3.5).

    python economics/validate.py

Inputs (all measured, all in results/): summary.csv (scenario runs: mean replicas, samples/s, VMs), strategy_eval.csv
(customer saving %), seed_db_*.json (bytes per stored row), the live DB size (pg_database_size, if reachable).
Prices: economics/cost_model.py PRICE (AWS us-east-1 list prices from Assignment 2 Appendix C - to be re-verified by
the human against the current AWS pricing pages; this script has no web access).
Outputs: results/economics_validation.csv, <DOCS_DIR>/ECONOMICS_VALIDATION.md, <DOCS_DIR>/figures/econ_*.png.
"""
from __future__ import annotations

import csv
import glob
import json
import math
import os
import statistics
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "economics"))
sys.path.insert(0, str(ROOT))
from libs.paths import DOCS_DIR  # noqa: E402
import cost_model as cm  # noqa: E402
from economics import billing  # noqa: E402

NAMES = ["low", "normal", "peak"]
TABLE16_PER_VM = {"low": 1.75, "normal": 0.88, "peak": 0.54}             # Assignment 2 Table 16 (design)
TABLE16_PER_1000_SAMPLES = {"low": 0.202, "normal": 0.102, "peak": 0.062}
MEM_LIMIT_GB = {"api": 0.5, "worker": 2.0, "dashboard": 2.0}             # keep in sync with docker-compose.yml
NODE_MEM_GB = 6.8                                                        # Assignment 2 sec. 2.1 memory-based node rule
SAMPLES_PER_VM_MONTH = 12 * 24 * 30                                      # one 5-minute sample per VM
OPS_RATE = 10.0                                                          # imputed $/h (design)
LAUNCH_COST = 4415.0                                                     # Assignment 2 sec. 5.1 A
TABLE15_MIX = {"low": (5, 160, 130, 100), "normal": (12, 620, 710, 600), "peak": (25, 1750, 2900, 2400)}  # starter tenants, growth VMs, enterprise VMs, extra runs
TABLE16_BREAKEVEN = {"low": 226, "normal": 467, "peak": 894}
TABLE16_PAYBACK = {"low": 11.2, "normal": 1.7, "peak": 0.4}
IPV4_MONTHLY = 4 * 0.005 * 730                                           # ALB in 2 AZs + 2 NAT gateways, verified 2026-12 price
A1_BASELINE = 6447.36                                                    # Assignment 1 40-VM fleet $/month
EXAMPLE_VMS, EXAMPLE_PER_VM = 50, 161.0                                  # 50-VM example customer, $161/VM/month


def aws_bill(lines: dict, monitoring: float) -> float:
    """What AWS would charge: servers and database, storage, network, monitoring, public IPv4.

    Assignment 2 Table 12 defines cost per monitored VM as "AWS cost divided by average monitored VMs", so support
    hours and payment fees are not part of it (they are part of the total cost and the profit).
    """
    return lines["compute"] + lines["storage"] + lines["network"] + monitoring + IPV4_MONTHLY


def read_csv(p: Path) -> list[dict]:
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def measured_db_bytes() -> int | None:
    try:
        out = subprocess.run(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", os.getenv("POSTGRES_USER", "cloudwaste"),
                              "-d", os.getenv("POSTGRES_DB", "cloudwaste"), "-t", "-A", "-c", "select pg_database_size(current_database())"],
                             cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.strip()
        return int(out)
    except Exception:
        return None


def bytes_per_row() -> float | None:
    vals = []
    for f in glob.glob(str(ROOT / "results" / "seed_db_*.json")):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        if d.get("rows_loaded", 0) >= 1_000_000 and d.get("metrics_total_bytes") and d.get("metrics_rows_total"):
            vals.append(d["metrics_total_bytes"] / d["metrics_rows_total"])
    return statistics.median(vals) if vals else None


def operating_window() -> tuple[float, str, str, str]:
    """Hands-on operating time = first to last timestamp of the Stage 4-7 run result files (UTC)."""
    from datetime import datetime, timezone
    stamps = []
    for pat in ("scen_*_summary.json", "ramp_*_summary.json", "stress_*_summary.json", "ops_*.json", "worker_kill_*.json"):
        for f in (ROOT / "results").glob(pat):
            t = f.stem.split("_")[-2] if f.stem.endswith("summary") else f.stem.split("_")[-1]
            try:
                stamps.append(datetime.strptime(t.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc))
            except ValueError:
                continue
    if not stamps:
        return 0.0, "-", "-", "-"
    a, b = min(stamps), max(stamps)
    return (b - a).total_seconds() / 3600, a.date().isoformat(), a.strftime("%H:%M"), b.strftime("%H:%M")


def main() -> int:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
    summ = read_csv(ROOT / "results" / "summary.csv")
    strat = read_csv(ROOT / "results" / "strategy_eval.csv")
    bpr = bytes_per_row()
    db_now = measured_db_bytes()
    ops_hours_actual = os.getenv("OPS_HOURS_ACTUAL")                     # optional team-reported hours
    ops_h, ops_day, ops_first, ops_last = operating_window()

    rows_csv: list[dict] = []
    md: list[str] = ["# Economics validation (Stage 8)", "",
                     "Generated by `python economics/validate.py`. Every measured number comes from a file in `results/`; "
                     "design numbers are the Assignment 2 model (`economics/cost_model.py`, Appendix C prices). Local "
                     "infrastructure was used for all measurements; commercial costs are **estimated from published AWS "
                     "list prices** (allowed by the brief). Unit prices must be re-verified by the human against the current "
                     "AWS pricing pages (no web access during generation).", "",
                     "## Measured resource -> AWS mapping", "",
                     f"- Compute: mean measured replicas x container memory limits (api {MEM_LIMIT_GB['api']} GB, worker "
                     f"{MEM_LIMIT_GB['worker']} GB, dashboard {MEM_LIMIT_GB['dashboard']} GB) / {NODE_MEM_GB} GB usable per "
                     "m5.large node (Assignment 2 sec. 2.1 memory rule), minimum 2 nodes (2 AZs).",
                     f"- Storage: measured {bpr:.1f} bytes per stored 5-minute sample (scripts/seed_db.py runs) x "
                     f"{SAMPLES_PER_VM_MONTH:,} samples per VM-month x scenario VMs." if bpr else "- Storage: not measured.",
                     "- DB instance, ALB, NAT, network transfer, monitoring allowance: design values (not measurable locally; "
                     "no real network egress, single DB container).",
                     f"- Operations: design hours x ${OPS_RATE:.0f}/h imputed (30 / 60 / 100 h per month). Measured hands-on "
                     f"operating time for the whole Stage 4-7 experiment programme: {ops_h:.1f} h on {ops_day} "
                     f"({ops_first}-{ops_last} UTC, from the timestamps of every run's result file), almost all of it "
                     "scripted (`run_all.py`, `ops_scenarios.py`, autoscaler). One day of experiments cannot be "
                     "extrapolated to a month of production support, so the design hours are kept for costing"
                     + (f"; team-reported hours: {ops_hours_actual} h/month." if ops_hours_actual else "."), ""]

    md += ["## Provider view: estimate vs measured (monthly, USD)", ""]
    header = "| Scenario | Line | Design estimate | Measured / derived | Delta | Explanation |"
    md += [header, "|---|---|---:|---:|---:|---|"]
    prov_summary = {}
    for i, name in enumerate(NAMES):
        d = cm.DESIGN[i]
        runs = [r for r in summ if r["label"].startswith(f"scen_{name}_auto")]
        if not runs:
            md.append(f"| {d.name} | all | - | not measured | - | no autoscaled run in results/summary.csv |")
            continue
        mean_rep = {k: med([json.loads(r["mean_replicas"])[k] for r in runs]) for k in ("api", "worker", "dashboard")}
        nodes = max(2.0, sum(MEM_LIMIT_GB[k] * v for k, v in mean_rep.items()) / NODE_MEM_GB)
        vms = d.vms
        db_gb = (bpr * SAMPLES_PER_VM_MONTH * vms / 1e9) if bpr else d.db_gb
        meas = replace(d, nodes=nodes, db_gb=max(d.db_gb, db_gb))
        e, m = cm.monthly_cost(d), cm.monthly_cost(meas)
        samples_s = med([float(r["throughput_samples_per_s"]) for r in runs])
        tick = med([float(r["tick_seconds"]) for r in runs])
        prov_summary[name] = dict(design=e, measured=m, nodes=nodes, db_gb=db_gb, mean_rep=mean_rep, runs=len(runs),
                                  samples_s=samples_s, tick=tick)
        expl = {
            "compute": f"measured median mean replicas {mean_rep} -> {nodes:.2f} nodes (design {d.nodes}); DB instance unchanged",
            "storage": f"measured {db_gb:.2f} GB/month of samples at {bpr:.0f} B/row vs design {d.db_gb} GB allocated" if bpr else "design",
            "network": "design value (no real egress measured locally)",
            "operations": f"design {d.ops_hours} h x $10" + (f"; actual {ops_hours_actual} h -> ${float(ops_hours_actual) * OPS_RATE:.0f}" if ops_hours_actual else ""),
            "other": "3 % of revenue + 5 % of infra + monitoring allowance (follows the other lines)",
            "total": "sum", "profit": f"design revenue ${d.revenue:,.0f} minus total",
        }
        for line in ("compute", "storage", "network", "operations", "other", "total", "profit"):
            md.append(f"| {d.name} | {line} | {e[line]:,.2f} | {m[line]:,.2f} | {m[line] - e[line]:+,.2f} | {expl[line]} |")
            rows_csv.append({"view": "provider", "scenario": name, "line": line, "design": round(e[line], 2),
                             "measured": round(m[line], 2), "delta": round(m[line] - e[line], 2), "explanation": expl[line]})
        margin_e, margin_m = 100 * e["profit"] / d.revenue, 100 * m["profit"] / d.revenue
        md.append(f"| {d.name} | margin % | {margin_e:.1f} | {margin_m:.1f} | {margin_m - margin_e:+.1f} | profit / revenue |")
        rows_csv.append({"view": "provider", "scenario": name, "line": "margin_pct", "design": round(margin_e, 1),
                         "measured": round(margin_m, 1), "delta": round(margin_m - margin_e, 1), "explanation": "profit / revenue"})
    md += ["", "Known design-report inconsistencies (not caused by the measurements): Table 13 network lines for Low/Peak "
           "differ from the Appendix C formula by $0.45 / $4.50 (the formula gives 55.57 / 148.67, the table 56.02 / 153.17); "
           "Appendix B says \"8 weekdays / 22 weekend days\" - should be 22 weekdays / 8 weekend days.", ""]

    md += ["Public IPv4 addresses: since February 2024 AWS charges $0.005 per in-use public IPv4 address-hour "
           "(verified, `results/prices/aws_price_check_2026-12-21.csv`). The design omits this line. An internet-facing ALB in "
           f"two AZs plus two NAT gateways use about 4 addresses = **+${IPV4_MONTHLY:.2f}/month** in every scenario; it is "
           "added to the measured totals below and to the unit economics.", ""]

    md += ["## Provider view: revenue at each usage level (Table 15 mix, computed with `economics/billing.py`)", "",
           "| Scenario | Starter tenants | Growth VMs | Enterprise VMs | Extra runs | Revenue (computed) | Table 15 | Match |",
           "|---|---:|---:|---:|---:|---:|---:|---|"]
    for name, (st, gv, ev, xr) in TABLE15_MIX.items():
        rev = (st * billing.PLANS["starter"]["flat_usd"] + gv * billing.PLANS["growth"]["per_vm_usd"]
               + ev * billing.PLANS["enterprise"]["per_vm_usd"] + xr * billing.EXTRA_RUN_USD)
        design_rev = cm.DESIGN[NAMES.index(name)].revenue
        md.append(f"| {name.title()} | {st} | {gv:,} | {ev:,} | {xr:,} | {rev:,.2f} | {design_rev:,.2f} | {'yes' if abs(rev - design_rev) < 0.01 else 'NO'} |")
        rows_csv.append({"view": "provider", "scenario": name, "line": "revenue", "design": design_rev, "measured": round(rev, 2),
                         "delta": round(rev - design_rev, 2), "explanation": "Table 15 plan mix priced with billing.py (Table 14)"})
    md.append("")

    md_jobs: list[str] = []
    md += ["## Provider view: unit economics (Table 16 method, Appendix A.3)", "",
           "Break-even = (C_monthly - payment fees) / ($2.652 Normal-mix revenue per VM x 0.97), as Table 16 does for every layout; payback = launch cost $4,415 / monthly profit.", "",
           "| Scenario | AWS cost/VM design | AWS cost/VM measured | Table 12 target | Full cost/VM design (Table 16) | measured | Cost/1,000 samples design | measured | Break-even VMs design | measured | Payback design | measured |",
           "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, p in prov_summary.items():
        d = cm.DESIGN[NAMES.index(name)]
        total = p["measured"]["total"] + IPV4_MONTHLY
        per_vm = total / d.vms
        aws_design = (aws_bill(p["design"], d.monitoring_allowance) - IPV4_MONTHLY) / d.vms
        aws_per_vm = aws_bill(p["measured"], d.monitoring_allowance) / d.vms
        p["aws_per_vm"] = aws_per_vm
        per_k = total / (d.vms * SAMPLES_PER_VM_MONTH / 1000)
        fee = 0.03 * d.revenue
        rev_vm_net = cm.DESIGN[1].revenue / cm.DESIGN[1].vms * 0.97      # Table 16 uses the Normal mix ($2.65/VM) for every layout
        be_design = math.ceil((p["design"]["total"] - fee) / rev_vm_net)
        be_meas = math.ceil((total - fee) / rev_vm_net)
        pb_meas = LAUNCH_COST / (d.revenue - total)
        target = "<= $0.50 (Normal)" if name == "normal" else "-"
        md.append(f"| {d.name} | {aws_design:.2f} | {aws_per_vm:.2f} | {target} | {TABLE16_PER_VM[name]:.2f} | {per_vm:.2f} | {TABLE16_PER_1000_SAMPLES[name]:.3f} | {per_k:.3f} | "
                  f"{TABLE16_BREAKEVEN[name]} (recomputed {be_design}) | {be_meas} | {TABLE16_PAYBACK[name]} mo | {pb_meas:.1f} mo |")
        rows_csv += [{"view": "provider", "scenario": name, "line": "aws_cost_per_vm", "design": round(aws_design, 3),
                      "measured": round(aws_per_vm, 3), "delta": round(aws_per_vm - aws_design, 3), "explanation": "AWS bill / VMs (Table 12)"},
                     {"view": "provider", "scenario": name, "line": "cost_per_vm", "design": TABLE16_PER_VM[name],
                      "measured": round(per_vm, 3), "delta": round(per_vm - TABLE16_PER_VM[name], 3), "explanation": "total incl. IPv4 / VMs"},
                     {"view": "provider", "scenario": name, "line": "cost_per_1000_samples", "design": TABLE16_PER_1000_SAMPLES[name],
                      "measured": round(per_k, 4), "delta": round(per_k - TABLE16_PER_1000_SAMPLES[name], 4),
                      "explanation": "total / (VMs x 8,640 samples / 1,000)"},
                     {"view": "provider", "scenario": name, "line": "break_even_vms", "design": TABLE16_BREAKEVEN[name], "measured": be_meas,
                      "delta": be_meas - TABLE16_BREAKEVEN[name], "explanation": "Appendix A.3 method"},
                     {"view": "provider", "scenario": name, "line": "payback_months", "design": TABLE16_PAYBACK[name],
                      "measured": round(pb_meas, 2), "delta": round(pb_meas - TABLE16_PAYBACK[name], 2), "explanation": "$4,415 / monthly profit"}]
        # cost per processed job: measured jobs/min at 60x compression = jobs per simulated hour
        runs = [r for r in summ if r["label"].startswith(f"scen_{name}_auto")]
        jpm = med([float(r["jobs_per_min"]) for r in runs])
        if jpm:
            jobs_month = jpm * cm.H
            md_jobs.append(f"| {d.name} | {jpm:.1f} | {jobs_month:,.0f} | {total / jobs_month:.4f} |")
    normal_aws = prov_summary["normal"]["aws_per_vm"] if "normal" in prov_summary else None
    verdict = ("not measured" if normal_aws is None else
               f"${normal_aws:.2f} per monitored VM, which {'meets' if normal_aws <= 0.50 else 'does not meet'} the target")
    md += ["", "Table 12 sets the AWS cost per monitored VM at Normal to at most $0.50 and defines it as \"AWS cost divided by "
           f"average monitored VMs\". The measured layout gives {verdict}. The full cost per VM of Table 16 is a different "
           "figure: it adds support hours and payment fees, and it is what the break-even and payback columns use.", "",
           "**Cost per processed job** (measured jobs per minute at 60x compression = jobs per simulated hour):", "",
           "| Scenario | Jobs/min measured | Jobs per month | Provider cost per job ($) |", "|---|---:|---:|---:|"] + md_jobs + [""]

    # sensitivity on measured Normal
    if "normal" in prov_summary:
        p = prov_summary["normal"]
        d = cm.DESIGN[1]
        base = replace(d, nodes=p["nodes"], db_gb=max(d.db_gb, p["db_gb"]))
        md += ["## Sensitivity (Normal, measured resources)", "", "| Case | Total cost | Revenue | Profit | Margin % |", "|---|---:|---:|---:|---:|"]
        cases = [("measured base", base, 1.0, 1.0)]
        cases += [("VMs +20 %", replace(base, vms=int(d.vms * 1.2), revenue=d.revenue * 1.2), 1.0, 1.0),
                  ("VMs -20 %", replace(base, vms=int(d.vms * 0.8), revenue=d.revenue * 0.8), 1.0, 1.0),
                  ("price +15 %", replace(base, revenue=d.revenue * 1.15), 1.0, 1.0),
                  ("price -15 %", replace(base, revenue=d.revenue * 0.85), 1.0, 1.0),
                  ("AWS prices +15 %", base, 1.15, 1.0), ("AWS prices -15 %", base, 0.85, 1.0)]
        for label, sc, aws, _ in cases:
            r = cm.monthly_cost(sc)
            infra = r["compute"] + r["storage"] + r["network"]
            total = r["total"] + (aws - 1) * infra * 1.05
            md.append(f"| {label} | {total:,.2f} | {sc.revenue:,.2f} | {sc.revenue - total:,.2f} | {100 * (sc.revenue - total) / sc.revenue:.1f} |")
            rows_csv.append({"view": "sensitivity", "scenario": "normal", "line": label, "design": "", "measured": round(total, 2),
                             "delta": round(sc.revenue - total, 2), "explanation": "total cost; delta column = profit"})
        md.append("")

    # customer view
    by = {}
    for r in strat:
        by.setdefault(r["strategy"], []).append(float(r["saving_pct"]))
    md += ["## Customer view (measured saving % from Stage 2, 10 seeds)", "",
           f"Service price: Growth plan ${billing.PLANS['growth']['per_vm_usd']:.2f} per monitored VM, 30 what-if runs included "
           f"(`economics/billing.py`, Table 14).", "",
           "| Fleet | Strategy | Saving % (mean +/- sd) | Gross saving $/month | Service cost $/month | Net benefit $/month | ROI x |",
           "|---|---|---:|---:|---:|---:|---:|"]
    fleets = [("Assignment 1 40-VM fleet", 40, A1_BASELINE), (f"{EXAMPLE_VMS}-VM example customer", EXAMPLE_VMS, EXAMPLE_VMS * EXAMPLE_PER_VM)]
    for fleet, n, bill in fleets:
        fee = billing.invoice("growth", n, 0).total_usd
        for strat_name in ("S1", "S2", "S3", "S1+S3", "S2+S3"):
            vals = by.get(strat_name, [])
            if not vals:
                continue
            m, sd = statistics.fmean(vals), statistics.stdev(vals) if len(vals) > 1 else 0.0
            gross = bill * m / 100
            md.append(f"| {fleet} | {strat_name} | {m:.2f} +/- {sd:.2f} | {gross:,.2f} | {fee:,.2f} | {gross - fee:,.2f} | {gross / fee:.1f} |")
            rows_csv.append({"view": "customer", "scenario": fleet, "line": strat_name, "design": "", "measured": round(gross - fee, 2),
                             "delta": "", "explanation": f"net benefit at measured saving {m:.2f} %"})
        cautious = bill * 0.10
        md.append(f"| {fleet} | cautious 10 % | 10.00 | {cautious:,.2f} | {fee:,.2f} | {cautious - fee:,.2f} | {cautious / fee:.1f} |")
        md.append(f"| {fleet} | break-even saving | {100 * fee / bill:.2f} | {fee:,.2f} | {fee:,.2f} | 0.00 | 1.0 |")
    md += ["", "Elastic billing: the invoice follows the monthly maximum of distinct VMs reporting (daily snapshots), so a "
           "customer whose fleet shrinks at low demand pays less the same month; what-if runs above the allowance cost $0.50.",
           ""]
    # Table 18 alternatives for the 50-VM customer, with the measured saving of our service
    bill = EXAMPLE_VMS * EXAMPLE_PER_VM
    best = statistics.fmean(by["S1+S3"]) if by.get("S1+S3") else 0.0
    s2 = statistics.fmean(by["S2"]) if by.get("S2") else 0.0
    s2s3 = statistics.fmean(by["S2+S3"]) if by.get("S2+S3") else 0.0
    fee = billing.invoice("growth", EXAMPLE_VMS, 0).total_usd
    md += ["## Customer view: alternatives for the 50-VM customer (Table 18, recalculated)", "",
           f"Bill ${bill:,.0f}/month. Our saving uses the measured S1+S3 mean ({best:.2f} %, 10 seeds); costs of the other "
           "options are the Assignment 2 assumptions, AWS Compute Optimizer pricing re-checked online (2026-12-21).", "",
           "| Option | Monthly cost to customer | One-off | Saving it can deliver | Net monthly effect |", "|---|---:|---:|---|---:|",
           f"| Do nothing | 0 | 0 | none (waste of about ${bill * 0.29:,.0f}/month at the 29 % survey rate) | 0 |",
           f"| Engineer reviews spreadsheets monthly | 400 | 0 | same rules done by hand, no what-if; assume the measured {best:.1f} % | {bill * best / 100 - 400:,.0f} |",
           f"| Build an in-house tool | 222 | 3,750 | similar once built | {bill * best / 100 - 222:,.0f} (after 3,750 up front) |",
           f"| AWS Compute Optimizer (provider-native) | 0 basic / {0.25 * EXAMPLE_VMS:.2f} enhanced metrics | 0 | rightsizing only (assumed equal to our S2 alone, {s2:.2f} %); no schedules, no what-if | {bill * s2 / 100:,.0f} |",
           f"| CloudWaste (Growth plan) | {fee:,.0f} | 200 | measured {best:.2f} % (S1+S3), risk 0.48 % | {bill * best / 100 - fee:,.0f} |",
           "", f"Compute Optimizer is the strongest alternative on price (free). If it matched our rightsizing-only S2 "
           f"({s2:.2f} %), CloudWaste's S2+S3 ({s2s3:.2f} %) would still save {s2s3 - s2:.2f} points more "
           f"(${bill * (s2s3 - s2) / 100:,.0f}/month on this bill) for the ${fee:,.0f} fee - the schedule (S3) and the "
           "what-if with risk are the difference. Compute Optimizer's real recommendations were not measured here.", ""]

    sess = sorted((ROOT / "results").glob("dashboard_sessions_*.csv"))
    if sess:
        lines = sess[-1].read_text(encoding="utf-8").splitlines()
        foot = {x.split(",")[0][2:]: float(x.split(",")[1]) for x in lines if x.startswith("# ")}
        top = list(csv.DictReader(x for x in lines if not x.startswith("#")))[-1]
        md += ["## Dashboard sessions (design assumption check)", "",
               f"`{sess[-1].name}`: with {top['sessions']} signed-in Streamlit sessions open, one dashboard container held "
               f"{top['dashboard_mem_mb']} MB; {foot.get('fitted_mb_per_session', 0):.1f} MB per added session (design: 0.4 GB "
               f"per session). Page load p95 over all sessions: {top['load_p95_all_s']} s.", ""]

    if db_now is not None:
        md += [f"Live database size at generation time: {db_now / 1e9:.2f} GB (`pg_database_size`), includes all test/experiment tenants.", ""]

    out_csv = ROOT / "results" / "economics_validation.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["view", "scenario", "line", "design", "measured", "delta", "explanation"])
        w.writeheader()
        w.writerows(rows_csv)
    charts(prov_summary, by)
    md += ["## Figures", "", "- `figures/econ_cost_stack.png` - cost stack per scenario, design vs measured",
           "- `figures/econ_customer_benefit.png` - customer net benefit vs saving % (40-VM fleet)", ""]
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "ECONOMICS_VALIDATION.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"wrote {out_csv} and {DOCS_DIR / 'ECONOMICS_VALIDATION.md'}")
    return 0


def charts(prov: dict, by: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    sys.path.insert(0, str(ROOT / "experiments"))
    import make_charts as mc  # noqa: F401  (applies the shared style)
    fig_dir = DOCS_DIR / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    if prov:
        lines = ["compute", "storage", "network", "operations", "other"]
        fig, ax = plt.subplots(figsize=(8, 3.6))
        labels, x = [], 0
        for name, p in prov.items():
            for kind in ("design", "measured"):
                bottom = 0.0
                for j, line in enumerate(lines):
                    v = p[kind][line]
                    ax.bar(x, v, bottom=bottom, color=mc.C[j], width=0.7, edgecolor=mc.SURFACE, linewidth=2,
                           label=line if x == 0 else None)
                    bottom += v
                labels.append(f"{name}\n{kind}")
                x += 1
        ax.set_xticks(range(len(labels)), labels)
        ax.set_ylabel("$/month")
        ax.set_title("Monthly cost stack: design estimate vs measured-resource estimate")
        ax.legend(loc="upper left", ncol=5)
        ax.grid(axis="x", visible=False)
        fig.tight_layout(); fig.savefig(fig_dir / "econ_cost_stack.png", dpi=150); plt.close(fig)
    fee = billing.invoice("growth", 40, 0).total_usd
    xs = [i / 2 for i in range(0, 81)]
    fig, ax = plt.subplots(figsize=(7, 3.4))
    ax.plot(xs, [A1_BASELINE * s / 100 - fee for s in xs], color=mc.C[0])
    ax.axhline(0, color=mc.MUTED, linewidth=1)
    for j, name in enumerate(("S1", "S2", "S3", "S2+S3")):
        if by.get(name):
            m = statistics.fmean(by[name])
            ax.plot([m], [A1_BASELINE * m / 100 - fee], "o", color=mc.C[j + 1], markersize=8, label=f"{name} measured {m:.1f} %")
    ax.set_xlabel("saving % of the $6,447/month bill")
    ax.set_ylabel("net benefit $/month")
    ax.set_title("Customer net benefit vs saving (40-VM fleet, Growth plan)")
    ax.legend(loc="upper left")
    fig.tight_layout(); fig.savefig(fig_dir / "econ_customer_benefit.png", dpi=150); plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
