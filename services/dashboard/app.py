"""Streamlit dashboard (FR8): tenant login, role-gated views, RLS-scoped queries, exports and usage preview."""
from __future__ import annotations

import hashlib
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import psycopg
import redis
import streamlit as st
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if (ROOT / ".env").exists():
    for _line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

from economics import billing  # noqa: E402
from libs import queue as Q  # noqa: E402
from libs.roles import can  # noqa: E402
from libs.security import verify_password  # noqa: E402
from report import build_pdf  # noqa: E402

ADMIN_DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
APP_DB_URL = os.getenv("APP_DATABASE_URL", ADMIN_DB_URL)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

st.set_page_config(page_title="CloudWaste Detector", layout="wide")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _admin_conn():
    return psycopg.connect(ADMIN_DB_URL, row_factory=dict_row)


@st.cache_data(ttl=10, show_spinner=False)
def q(tenant_id: int, sql: str, params: tuple = ()) -> pd.DataFrame:
    with psycopg.connect(APP_DB_URL, row_factory=dict_row) as c:
        with c.transaction():
            c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            cur = c.execute(sql, params)
            rows = cur.fetchall()
            cols = [d.name for d in cur.description] if cur.description else []
    return pd.DataFrame(rows, columns=cols)


def q_exec(tenant_id: int, sql: str, params: tuple = ()) -> None:
    with psycopg.connect(APP_DB_URL, row_factory=dict_row) as c:
        with c.transaction():
            c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            c.execute(sql, params)
    q.clear()


def authenticate(identifier: str, password: str) -> dict | None:
    identifier = identifier.strip()
    if not identifier:
        return None
    with _admin_conn() as c:
        if identifier.startswith("cw_"):
            row = c.execute("SELECT id, name, plan, timezone FROM tenants WHERE api_key_hash=%s", (_hash(identifier),)).fetchone()
            if row:
                return {"tenant_id": row["id"], "tenant_name": row["name"], "username": row["name"], "role": "admin", "api_key": identifier}
            return None
        if not password:
            return None
        row = c.execute(
            "SELECT u.tenant_id, u.username, u.role, u.password_hash, t.name AS tenant_name "
            "FROM users u JOIN tenants t ON t.id = u.tenant_id WHERE u.username=%s", (identifier,)
        ).fetchone()
    if row and verify_password(password, row["password_hash"]):
        return {"tenant_id": row["tenant_id"], "tenant_name": row["tenant_name"], "username": row["username"], "role": row["role"]}
    return None


def login_screen():
    st.title("Cloud Resource Waste Detection & Optimization")
    st.caption("Sign in with your tenant API key, or a dashboard username/password.")
    with st.form("login"):
        ident = st.text_input("API key or username")
        pw = st.text_input("Password (leave blank when using an API key)", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        auth = authenticate(ident, pw)
        if auth:
            st.session_state.auth = auth
            st.rerun()
        else:
            st.error("Invalid credentials.")
    st.info("The tenant API key returned by `POST /v1/admin/tenants` signs in as tenant admin.")


auth = st.session_state.get("auth")
if not auth:
    login_screen()
    st.stop()

tid = int(auth["tenant_id"])
role = auth["role"]
tenant_name = auth["tenant_name"]

st.title("Cloud Resource Waste Detection & Optimization")
st.caption(f"Tenant: **{tenant_name}** (id {tid}) &nbsp;|&nbsp; signed in as **{auth['username']}** &nbsp;|&nbsp; role: **{role}**")
with st.sidebar:
    st.write(f"Tenant: **{tenant_name}**")
    st.write(f"Role: **{role}**")
    if st.button("Sign out"):
        st.session_state.pop("auth", None)
        st.cache_data.clear()
        st.rerun()

t0 = time.time()
tenant_row = q(tid, "SELECT id, name, plan, timezone, last_ingest_at FROM tenants WHERE id=%s", (tid,))
tenant = tenant_row.iloc[0].to_dict() if not tenant_row.empty else {}
findings = q(tid, "SELECT * FROM findings WHERE tenant_id=%s ORDER BY monthly_cost DESC", (tid,))
recs = q(tid, "SELECT * FROM recommendations WHERE tenant_id=%s ORDER BY strategy, monthly_saving DESC", (tid,))
inventory = q(tid, "SELECT v.*, f.classification, f.avg_cpu, f.p95_cpu, f.monthly_cost "
                   "FROM vms v LEFT JOIN findings f ON f.tenant_id=v.tenant_id AND f.vm_id=v.vm_id "
                   "WHERE v.tenant_id=%s ORDER BY v.vm_id", (tid,))
alerts = q(tid, "SELECT * FROM alerts WHERE tenant_id=%s ORDER BY created_at DESC LIMIT 100", (tid,))

if findings.empty:
    st.warning("Analysis has not run yet - wait for the worker (or trigger ingestion).")

# ---------- fleet overview ----------
total_cost = float(findings.monthly_cost.fillna(0).astype(float).sum()) if not findings.empty else 0.0
waste_cls = findings[findings.classification.isin(["idle", "over-provisioned"])] if not findings.empty else findings
waste_cost = float(waste_cls.monthly_cost.fillna(0).astype(float).sum()) if not waste_cls.empty else 0.0
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("VMs monitored", len(findings))
c2.metric("Monthly compute cost", f"${total_cost:,.0f}")
c3.metric("Idle + over-provisioned cost", f"${waste_cost:,.0f}")
c4.metric("Open alerts", len(alerts))
c5.metric("Plan", str(tenant.get("plan", "-")))

tab_names = ["Fleet overview", "VM detail", "Strategy comparison", "What-if", "Cost view", "Service health", "Alerts"]
if can(role, "billing"):
    tab_names.append("Usage & invoice")
tabs = st.tabs(tab_names)
T = {name: tab for name, tab in zip(tab_names, tabs)}

with T["Fleet overview"]:
    if not findings.empty:
        st.subheader("Classification counts and cost")
        cls = findings.groupby("classification").agg(vms=("vm_id", "count"), monthly_cost=("monthly_cost", "sum")).reset_index()
        st.dataframe(cls, hide_index=True)
        st.bar_chart(cls.set_index("classification")[["vms"]])
        st.subheader("Findings")
        st.dataframe(findings, hide_index=True)
    if can(role, "export"):
        st.download_button("Export findings (CSV)", findings.to_csv(index=False), "findings.csv")
        st.download_button("Export recommendations (CSV)", recs.to_csv(index=False), "recommendations.csv")
        if st.button("Build PDF report"):
            inv_rows = inventory.to_dict("records")
            merged = findings.merge(inventory[["vm_id", "instance_type"]], on="vm_id", how="left")
            pdf = build_pdf(tenant_name, merged.to_dict("records"), recs.to_dict("records"), alerts.to_dict("records"))
            st.download_button("Download PDF report", pdf, f"cloudwaste_{tenant_name}_report.pdf", mime="application/pdf")
    else:
        st.info("Exports require the analyst or admin role.")

with T["VM detail"]:
    if inventory.empty:
        st.info("No VMs yet. Seed the simulator first.")
    else:
        vm_id = st.selectbox("VM", inventory.vm_id.tolist())
        info = inventory[inventory.vm_id == vm_id]
        st.dataframe(info, hide_index=True)
        hourly = q(tid, "SELECT hour, n, avg_cpu, p95_cpu, max_cpu, avg_mem, p95_mem, max_mem "
                        "FROM metrics_hourly WHERE tenant_id=%s AND vm_id=%s ORDER BY hour", (tid, vm_id))
        if hourly.empty:
            st.info("No hourly roll-ups for this VM yet (roll-ups are built for finished UTC days).")
        else:
            hourly["hour"] = pd.to_datetime(hourly["hour"])
            st.line_chart(hourly.set_index("hour")[["avg_cpu", "p95_cpu", "max_cpu"]])
            st.line_chart(hourly.set_index("hour")[["avg_mem", "p95_mem", "max_mem"]])
            st.dataframe(hourly, hide_index=True)

with T["Strategy comparison"]:
    if recs.empty:
        st.info("No recommendations yet.")
    else:
        comp = recs.groupby("strategy").agg(
            vms=("vm_id", "count"), monthly_saving=("monthly_saving", "sum"), avg_risk_pct=("perf_risk_pct", "mean")
        ).reset_index()
        comp["saving_pct_of_bill"] = (100 * comp.monthly_saving / total_cost).round(2) if total_cost else 0.0
        st.dataframe(comp, hide_index=True)
        st.bar_chart(comp.set_index("strategy")[["monthly_saving"]])
        strategy = st.selectbox("Show recommendations for", ["S1", "S2", "S3"])
        st.dataframe(recs[recs.strategy == strategy], hide_index=True)

with T["What-if"]:
    st.caption("A what-if re-runs the deterministic demand model with the recommended capacities (and replay cross-check).")
    strategy = st.selectbox("Strategy", ["S1", "S2", "S3"], key="whatif_strategy")
    if can(role, "whatif"):
        if st.button(f"Run what-if with {strategy}", key="run_whatif"):
            rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
            Q.enqueue(rds, {"kind": "whatif", "tenant_id": tid, "strategy": strategy})
            q_exec(tid, "INSERT INTO usage_events(tenant_id, kind) VALUES (%s, 'whatif')", (tid,))
            st.success("What-if job queued - refresh in a few seconds.")
    else:
        st.info("Running what-if requires the analyst or admin role.")
    hist = q(tid, "SELECT * FROM whatif_runs WHERE tenant_id=%s ORDER BY id DESC LIMIT 20", (tid,))
    if hist.empty:
        st.info("No what-if runs yet.")
    else:
        st.dataframe(hist, hide_index=True)

with T["Cost view"]:
    if inventory.empty:
        st.info("No inventory yet.")
    else:
        base = inventory.copy()
        if "monthly_cost" in base:
            base["monthly_cost"] = base["monthly_cost"].fillna(0).astype(float)
        for col in ("instance_type", "env", "owner"):
            if col in base:
                g = base.groupby(col).agg(vms=("vm_id", "count"), monthly_cost=("monthly_cost", "sum")).reset_index()
                st.subheader(f"By {col}")
                st.dataframe(g, hide_index=True)
                if col == "instance_type":
                    st.bar_chart(g.set_index(col)[["monthly_cost"]])

with T["Service health"]:
    try:
        rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        qs = Q.queue_stats(rds)
        h1, h2, h3 = st.columns(3)
        h1.metric("Jobs waiting", qs["queue_length"])
        h2.metric("Jobs processing", qs["processing"])
        h3.metric("Dead-letter jobs", qs["dead"])
    except Exception as e:
        st.warning(f"Redis unavailable: {e}")
    last_contact = tenant.get("last_ingest_at")
    st.write(f"Last collector contact: **{last_contact or 'never / unknown'}**")
    jobs = q(tid, "SELECT kind, status, count(*) AS n, round(avg(duration_ms)) AS avg_ms, max(duration_ms) AS max_ms "
                  "FROM job_log WHERE tenant_id=%s GROUP BY 1,2 ORDER BY 1,2", (tid,))
    st.dataframe(jobs, hide_index=True)
    st.caption(f"Page built in {time.time() - t0:.2f}s (target < 3s)")

with T["Alerts"]:
    if alerts.empty:
        st.info("No alerts.")
    else:
        st.dataframe(alerts, hide_index=True)

if can(role, "billing"):
    with T["Usage & invoice"]:
        plan = tenant.get("plan", "community")
        now = datetime.now(timezone.utc)
        month = st.text_input("Month (YYYY-MM)", now.strftime("%Y-%m"))
        snaps = q(tid, "SELECT effective_date, qty FROM usage_events WHERE tenant_id=%s AND kind='monitored_vms' "
                       "AND to_char(effective_date, 'YYYY-MM')=%s ORDER BY effective_date", (tid, month))
        monitored = int(snaps.qty.max()) if not snaps.empty else int(len(inventory))
        runs_row = q(tid, "SELECT count(*) AS n FROM usage_events WHERE tenant_id=%s AND kind='whatif' "
                          "AND to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM')=%s", (tid, month))
        runs = int(runs_row["n"].iloc[0]) if not runs_row.empty else 0
        inv = billing.invoice(plan, monitored, runs).as_dict()
        st.write(f"Plan: **{plan}** | monitored VMs: **{monitored}** | what-if runs: **{runs}**")
        st.json(inv)
        st.dataframe(snaps, hide_index=True)
