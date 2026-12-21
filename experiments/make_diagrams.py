"""Architecture and data-flow diagrams for the report -> <DOCS_DIR>/figures/diagram_*.png (matplotlib, reproducible).

    python experiments/make_diagrams.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from libs.paths import DOCS_DIR  # noqa: E402
OUT = DOCS_DIR / "figures"
INK, MUTED, RULE, SHEET, SHELL = "#14201c", "#5b6b65", "#b8c3be", "#ffffff", "#10302b"
BLUE, TEAL, AMBER, GREEN = "#1f4e79", "#0f8b8d", "#b7791f", "#0e7a4f"


def box(ax, x, y, w, h, title, lines=(), edge=RULE, fill=SHEET, title_color=INK):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12", linewidth=1.4,
                                edgecolor=edge, facecolor=fill))
    ax.text(x + 0.15, y + h - 0.28, title, fontsize=10.5, fontweight="bold", color=title_color, va="top")
    for i, line in enumerate(lines):
        ax.text(x + 0.15, y + h - 0.68 - i * 0.33, line, fontsize=8.6, color=MUTED, va="top")


def arrow(ax, a, b, label=None, color=RULE, ls="-", rad=0.0, lx=0, ly=0):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=13, linewidth=1.5, color=color,
                                 linestyle=ls, connectionstyle=f"arc3,rad={rad}"))
    if label:
        ax.text((a[0] + b[0]) / 2 + lx, (a[1] + b[1]) / 2 + ly, label, fontsize=8.2, color=MUTED, ha="center",
                bbox=dict(facecolor="white", edgecolor="none", pad=1.2))


def architecture():
    fig, ax = plt.subplots(figsize=(13, 6.6))
    ax.set_xlim(0, 26); ax.set_ylim(0, 13.9); ax.axis("off")
    ax.add_patch(FancyBboxPatch((4.3, 0.4), 21.3, 13.0, boxstyle="round,pad=0.02,rounding_size=0.2", linewidth=1,
                                edgecolor=RULE, facecolor="#f6f8f7", linestyle="--"))
    ax.text(4.6, 13.0, "Docker Compose on one host (AWS design: ECS on EC2 in two Availability Zones)", fontsize=9, color=MUTED)
    box(ax, 0.2, 5.6, 3.6, 2.0, "Customer VMs", ["collector agent", "(simulator / load gen.)"], edge=AMBER)
    box(ax, 5.0, 5.6, 3.2, 2.0, "nginx", ["balancer, TLS", "AWS: ALB"])
    box(ax, 9.0, 5.1, 4.3, 3.0, "Ingestion API x2-6", ["FastAPI, 0.5 vCPU / 0.5 GB", "auth, RLS, ingest,", "web API", "AWS: ECS service"], edge=BLUE)
    box(ax, 14.3, 9.0, 3.6, 2.4, "Redis queue", ["reliable BLMOVE,", "dead-letter list", "AWS: SQS + DLQ"])
    box(ax, 19.6, 9.0, 3.8, 2.4, "Workers x1-10", ["analysis, what-if,", "roll-ups, alerts", "AWS: ECS service"], edge=BLUE)
    box(ax, 14.6, 4.3, 4.4, 3.2, "PostgreSQL 16", ["daily partitions,", "hourly roll-ups,", "row-level security,", "standby copy, AWS: RDS"], edge=TEAL)
    box(ax, 20.0, 3.9, 4.9, 3.3, "Web app + dashboard", ["React (served by nginx)", "Streamlit x2-8,", "reads the standby", "AWS: ECS dashboard"])
    box(ax, 9.0, 9.0, 4.3, 2.4, "Storage and mail", ["SeaweedFS: AWS S3", "Mailpit: AWS SES"])
    arrow(ax, (20.6, 11.45), (12.2, 11.45), color=MUTED, rad=0.12)
    ax.text(16.4, 12.2, "archive, reports, e-mail", fontsize=8.2, color=MUTED, ha="center")
    box(ax, 9.2, 1.0, 3.8, 2.4, "Monitoring", ["Prometheus, Grafana,", "docker-stats exporter", "AWS: CloudWatch"])
    box(ax, 14.6, 1.0, 4.3, 2.4, "Autoscaler (host)", ["Table 11 policies,", "docker compose --scale", "AWS: App Auto Scaling"], edge=GREEN)
    box(ax, 20.0, 1.0, 4.9, 2.4, "Control service (host)", ["load room actions", "laptop demo only"])
    arrow(ax, (3.8, 6.6), (5.0, 6.6))
    ax.text(3.9, 7.9, "HTTPS batches", fontsize=8.2, color=MUTED)
    arrow(ax, (8.2, 6.6), (9.0, 6.6))
    arrow(ax, (13.3, 7.6), (14.3, 10.0), "jobs", rad=-0.15)
    arrow(ax, (17.9, 10.2), (19.6, 10.2))
    arrow(ax, (13.3, 5.5), (14.6, 5.5))
    ax.text(13.38, 5.7, "samples", fontsize=8, color=MUTED)
    arrow(ax, (21.5, 9.0), (17.4, 7.5), "findings, plans", rad=0.1)
    arrow(ax, (19.0, 5.9), (20.0, 5.9))
    arrow(ax, (11.1, 3.4), (11.1, 5.1), "scrape /metrics", color=MUTED, ls="--", lx=1.0)
    arrow(ax, (15.0, 3.4), (13.0, 5.1), color=GREEN, ls="--", rad=-0.2)
    arrow(ax, (18.6, 3.4), (20.4, 9.0), color=GREEN, ls="--", rad=0.25)
    ax.text(15.2, 3.65, "scales API, workers, dashboard", fontsize=8.2, color=GREEN)
    fig.savefig(OUT / "diagram_architecture.png", dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def dataflow():
    fig, ax = plt.subplots(figsize=(13, 3.6))
    ax.set_xlim(0, 26); ax.set_ylim(0, 6.6); ax.axis("off")
    steps = [("1 Collect", "5-min CPU/memory\nsamples per VM"), ("2 Ingest", "API checks key,\nwrites partition"),
             ("3 Queue", "analysis job,\none per tenant/min"), ("4 Analyse", "classify, plan\nS1 / S2 / S3"),
             ("5 What-if", "re-simulate demand\non new sizes"), ("6 Show", "web app: saving\nnext to its risk")]
    w = 3.6
    for i, (t, d) in enumerate(steps):
        x = 0.3 + i * 4.3
        box(ax, x, 1.4, w, 3.6, t, d.split("\n"), edge=[AMBER, BLUE, MUTED, BLUE, TEAL, GREEN][i])
        if i < len(steps) - 1:
            arrow(ax, (x + w, 3.2), (x + 4.3, 3.2))
    ax.text(0.3, 0.6, "Every stored row carries tenant_id; PostgreSQL row-level security limits each query to the signed-in tenant.",
            fontsize=9, color=MUTED)
    fig.savefig(OUT / "diagram_dataflow.png", dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    architecture()
    dataflow()
    print(f"wrote {OUT / 'diagram_architecture.png'} and diagram_dataflow.png")
