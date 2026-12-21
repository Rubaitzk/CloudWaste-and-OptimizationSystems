"""Streamlit dashboard (FR8): tenant login, role-gated views, RLS-scoped queries, exports and usage preview."""
from __future__ import annotations

import hashlib
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd
import psycopg
import redis
import streamlit as st
from psycopg.rows import dict_row

_HERE = Path(__file__).resolve().parent
ROOT = _HERE if (_HERE / "libs").is_dir() else _HERE.parents[1]   # container: /app has libs/; repo: services/<svc>/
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
from libs.security import hash_api_key, verify_password, verify_totp  # noqa: E402
from libs.report import build_pdf  # noqa: E402

ADMIN_DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
APP_DB_URL = os.getenv("APP_DATABASE_URL", ADMIN_DB_URL)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
READ_DB_URL = os.getenv("READ_DATABASE_URL", APP_DB_URL)   # standby copy

st.set_page_config(page_title="CloudWaste Detector", layout="wide")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _admin_conn():
    return psycopg.connect(ADMIN_DB_URL, row_factory=dict_row)


@st.cache_resource
def _standby() -> dict:
    return {"down_until": 0.0}


def _read_conn():
    """The standby copy; the primary while the standby is unreachable. A failure is remembered for 30 s,
    because a stopped standby can take seconds to fail and one page runs several queries."""
    if time.time() >= _standby()["down_until"]:
        try:
            return psycopg.connect(READ_DB_URL, row_factory=dict_row, connect_timeout=2)
        except psycopg.OperationalError:
            _standby()["down_until"] = time.time() + 30
    return psycopg.connect(APP_DB_URL, row_factory=dict_row)


@st.cache_data(ttl=10, show_spinner=False)
def q(tenant_id: int, sql: str, params: tuple = ()) -> pd.DataFrame:
    with _read_conn() as c:
        with c.transaction():
            c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            cur = c.execute(sql, params)
            rows = cur.fetchall()
            cols = [d.name for d in cur.description] if cur.description else []
    df = pd.DataFrame(rows, columns=cols)
    for col in df.columns:                        # NUMERIC columns arrive as Decimal; pandas arithmetic needs float
        first = df[col].dropna()
        if len(first) and isinstance(first.iloc[0], Decimal):
            df[col] = df[col].astype(float)
    return df


def q_exec(tenant_id: int, sql: str, params: tuple = ()) -> None:
    with psycopg.connect(APP_DB_URL, row_factory=dict_row) as c:
        with c.transaction():
            c.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
            c.execute(sql, params)
    q.clear()


MAX_ROWS = 200   # rows rendered per table; full data is in the CSV/PDF exports (keeps page load < 3 s at 1,500 VMs)


def show_table(df: pd.DataFrame, what: str) -> None:
    if len(df) > MAX_ROWS:
        st.caption(f"Showing the first {MAX_ROWS} of {len(df)} {what} - use the CSV export for all rows.")
    st.dataframe(df.head(MAX_ROWS), hide_index=True)


def authenticate(identifier: str, password: str, code: str = "") -> dict | None:
    identifier = identifier.strip()
    if not identifier:
        return None
    with _admin_conn() as c:
        if identifier.startswith("cw_"):
            row = c.execute("SELECT id, name, plan, timezone FROM tenants WHERE api_key_hash=%s", (hash_api_key(identifier),)).fetchone()
            if row:
                return {"tenant_id": row["id"], "tenant_name": row["name"], "username": row["name"], "role": "admin", "api_key": identifier}
            return None
        if not password:
            return None
        row = c.execute(
            "SELECT u.tenant_id, u.username, u.role, u.password_hash, u.totp_secret, u.totp_enabled, t.name AS tenant_name "
            "FROM users u JOIN tenants t ON t.id = u.tenant_id WHERE u.username=%s", (identifier,)
        ).fetchone()
    if row and verify_password(password, row["password_hash"]) and (not row["totp_enabled"] or verify_totp(row["totp_secret"], code)):
        return {"tenant_id": row["tenant_id"], "tenant_name": row["tenant_name"], "username": row["username"], "role": row["role"]}
    return None


def login_screen():
    st.title("Cloud Resource Waste Detection & Optimization")
    st.caption("Sign in with your tenant API key, or a dashboard username/password.")
    with st.form("login"):
        ident = st.text_input("API key or username")
        pw = st.text_input("Password (leave blank when using an API key)", type="password")
        code = st.text_input("Six-digit code (only if two-step sign-in is on)")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        auth = authenticate(ident, pw, code)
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
# on_change="rerun": only the open tab is built, so one page run stays cheap with many users signed in
tabs = st.tabs(tab_names, key="tab", on_change="rerun")
T = {name: tab for name, tab in zip(tab_names, tabs)}

with T["Fleet overview"]:
    if T["Fleet overview"].open:
        if not findings.empty:
            st.subheader("Classification counts and cost")
            cls = findings.groupby("classification").agg(vms=("vm_id", "count"), monthly_cost=("monthly_cost", "sum")).reset_index()
            st.dataframe(cls, hide_index=True)
            st.bar_chart(cls.set_index("classification")[["vms"]])
            st.subheader("Findings (most expensive first)")
            show_table(findings, "findings")
        if can(role, "export"):
            st.download_button("Export findings (CSV)", lambda: findings.to_csv(index=False), "findings.csv")
            st.download_button("Export recommendations (CSV)", lambda: recs.to_csv(index=False), "recommendations.csv")
            # PDF is built on request (reportlab on 1,500 VMs is too slow to do on every page load), then offered for download
            if st.button("Prepare PDF report"):
                merged = findings.merge(inventory[["vm_id", "instance_type"]], on="vm_id", how="left") if not findings.empty else findings
                st.session_state.pdf = build_pdf(tenant_name, merged.to_dict("records"), recs.to_dict("records"), alerts.to_dict("records"))
            if st.session_state.get("pdf"):
                st.download_button("Export PDF report", st.session_state.pdf, f"cloudwaste_{tenant_name}_report.pdf", mime="application/pdf")
        else:
            st.info("Exports require the analyst or admin role.")

with T["VM detail"]:
    if T["VM detail"].open:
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
                show_table(hourly, "hourly rows")

with T["Strategy comparison"]:
    if T["Strategy comparison"].open:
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
            show_table(recs[recs.strategy == strategy], "recommendations")

with T["What-if"]:
    if T["What-if"].open:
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
            last = hist.iloc[0]
            st.subheader(f"Latest run #{int(last['id'])}: {last['strategy']} ({last.get('simulation_mode', '')})")
            ba = pd.DataFrame({
                "before": [last.cost_before, last.avg_cpu_before, last.avg_cpu_p95_before, last.perf_risk_before_pct, last.saturated_before_pct],
                "after": [last.cost_after, last.avg_cpu_after, last.avg_cpu_p95_after, last.perf_risk_after_pct, last.saturated_after_pct],
            }, index=["monthly cost $", "avg CPU %", "p95 CPU %", "risk % (>85%)", "saturated %"]).astype(float)
            m1, m2, m3 = st.columns(3)
            m1.metric("Monthly cost", f"${ba.loc['monthly cost $', 'after']:,.0f}",
                      f"{ba.loc['monthly cost $', 'after'] - ba.loc['monthly cost $', 'before']:,.0f}", delta_color="inverse")
            m2.metric("Avg CPU", f"{ba.loc['avg CPU %', 'after']:.1f}%", f"{ba.loc['avg CPU %', 'after'] - ba.loc['avg CPU %', 'before']:.1f}")
            m3.metric("Risk", f"{ba.loc['risk % (>85%)', 'after']:.2f}%", f"{ba.loc['risk % (>85%)', 'after'] - ba.loc['risk % (>85%)', 'before']:.2f}",
                      delta_color="inverse")
            st.bar_chart(ba.drop(index="monthly cost $"), stack=False)
            st.bar_chart(ba.loc[["monthly cost $"]], stack=False)
            st.dataframe(ba)
            st.subheader("History of runs")
            st.dataframe(hist, hide_index=True)

with T["Cost view"]:
    if T["Cost view"].open:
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
    if T["Service health"].open:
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
    if T["Alerts"].open:
        if alerts.empty:
            st.info("No alerts.")
        else:
            show_table(alerts, "alerts")

if can(role, "billing"):
    with T["Usage & invoice"]:
        if T["Usage & invoice"].open:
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
