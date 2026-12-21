"""PDF report (reportlab), used by the dashboard download and the monthly e-mailed report."""
from __future__ import annotations

import io
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _table(rows, col_widths=None):
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3b57")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#b0b8c0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f8")]),
    ]))
    return tbl


def build_pdf(tenant_name: str, findings: list[dict], recommendations: list[dict], alerts: list[dict] | None = None) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("CloudWaste - Waste &amp; Optimisation Report", styles["Title"]),
        Paragraph(f"Tenant: {tenant_name} &nbsp; | &nbsp; generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}", styles["Normal"]),
        Spacer(1, 6 * mm),
    ]
    total_cost = sum(float(r.get("monthly_cost") or 0) for r in findings)
    waste = [r for r in findings if r.get("classification") in ("idle", "over-provisioned")]
    waste_cost = sum(float(r.get("monthly_cost") or 0) for r in waste)
    summary = [
        ["Metric", "Value"],
        ["VMs monitored", str(len(findings))],
        ["Monthly compute cost", f"${total_cost:,.2f}"],
        ["Idle + over-provisioned VMs", str(len(waste))],
        ["Monthly waste", f"${waste_cost:,.2f}"],
    ]
    story += [Paragraph("Fleet summary", styles["Heading2"]), _table(summary, [85 * mm, 70 * mm]), Spacer(1, 5 * mm)]

    story.append(Paragraph("Top waste VMs", styles["Heading2"]))
    top = sorted(waste, key=lambda r: float(r.get("monthly_cost") or 0), reverse=True)[:15]
    if top:
        rows = [["VM", "Instance", "Classification", "Avg CPU %", "Monthly cost"]]
        for r in top:
            rows.append([str(r.get("vm_id")), str(r.get("instance_type", "")), str(r.get("classification")),
                         f"{float(r.get('avg_cpu') or 0):.1f}", f"${float(r.get('monthly_cost') or 0):,.2f}"])
        story += [_table(rows, [38 * mm, 26 * mm, 38 * mm, 24 * mm, 30 * mm]), Spacer(1, 5 * mm)]
    else:
        story += [Paragraph("No waste VMs found.", styles["Normal"]), Spacer(1, 4 * mm)]

    story.append(Paragraph("Strategies", styles["Heading2"]))
    grouped = {}
    for r in recommendations:
        s = r.get("strategy", "?")
        g = grouped.setdefault(s, {"vms": 0, "saving": 0.0, "risk": []})
        g["vms"] += 1
        g["saving"] += float(r.get("monthly_saving") or 0)
        g["risk"].append(float(r.get("perf_risk_pct") or 0))
    if grouped:
        rows = [["Strategy", "VMs", "Monthly saving", "Avg risk %"]]
        for s in sorted(grouped):
            g = grouped[s]
            avg_risk = sum(g["risk"]) / len(g["risk"]) if g["risk"] else 0.0
            rows.append([s, str(g["vms"]), f"${g['saving']:,.2f}", f"{avg_risk:.2f}%"])
        story += [_table(rows, [30 * mm, 25 * mm, 50 * mm, 50 * mm]), Spacer(1, 5 * mm)]
    else:
        story += [Paragraph("No recommendations yet.", styles["Normal"]), Spacer(1, 4 * mm)]

    if alerts:
        story.append(Paragraph("Recent alerts", styles["Heading2"]))
        rows = [["Kind", "Severity", "Message"]]
        for a in alerts[:15]:
            rows.append([str(a.get("kind")), str(a.get("severity")), str(a.get("message"))[:110]])
        story.append(_table(rows, [28 * mm, 20 * mm, 110 * mm]))

    doc.build(story)
    return buf.getvalue()
