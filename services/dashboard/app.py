"""Streamlit dashboard (FR8). Reads pre-computed findings/recommendations - never raw samples - to keep page loads fast.
SIMPLIFICATION (stage 6 hardening): connects to the DB directly with a tenant selector instead of Cognito login + API."""
import json, os, time
import pandas as pd
import psycopg
import redis
import streamlit as st

DB_URL = os.getenv("DATABASE_URL", "postgresql://cloudwaste:change-me@localhost:5432/cloudwaste")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
st.set_page_config(page_title="Cloud Waste Detector", layout="wide")


def q(sql, params=None) -> pd.DataFrame:
    with psycopg.connect(DB_URL) as c:
        cur = c.execute(sql, params or ())
        return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])


t0 = time.time()
tenants = q("SELECT id, name FROM tenants ORDER BY id")
st.title("Cloud Resource Waste Detection & Optimization")
if tenants.empty:
    st.info("No tenants yet. Start the simulator: `docker compose --profile sim run --rm simulator`")
    st.stop()
name = st.sidebar.selectbox("Tenant", tenants.name)
tid = int(tenants.loc[tenants.name == name, "id"].iloc[0])
strategy = st.sidebar.selectbox("Strategy", ["S1", "S2", "S3"])

f = q("SELECT * FROM findings WHERE tenant_id=%s", (tid,))
r = q("SELECT * FROM recommendations WHERE tenant_id=%s", (tid,))
if f.empty:
    st.warning("Analysis has not run yet - wait for the worker (or trigger ingestion).")
    st.stop()

total = float(f.monthly_cost.sum())
c1, c2, c3, c4 = st.columns(4)
c1.metric("VMs monitored", len(f))
c2.metric("Monthly compute cost", f"${total:,.0f}")
waste_cls = f[f.classification.isin(["idle", "over-provisioned"])]
c3.metric("Cost of idle + over-provisioned VMs", f"${waste_cls.monthly_cost.sum():,.0f}")
rs = r[r.strategy == strategy]
c4.metric(f"{strategy} potential saving", f"${float(rs.monthly_saving.sum()):,.0f}", f"{100*float(rs.monthly_saving.sum())/total:.1f}% of bill")

tab1, tab2, tab3, tab4 = st.tabs(["Findings", "Strategy comparison", "What-if", "Service health"])
with tab1:
    st.bar_chart(f.classification.value_counts())
    st.dataframe(f.sort_values("monthly_cost", ascending=False), use_container_width=True)
    st.download_button("Export findings (CSV)", f.to_csv(index=False), "findings.csv")
with tab2:
    comp = r.groupby("strategy").agg(vms=("vm_id", "count"), saving=("monthly_saving", "sum"), avg_risk_pct=("perf_risk_pct", "mean")).reset_index()
    comp["saving"] = comp.saving.astype(float)
    comp["saving_pct_of_bill"] = 100 * comp.saving / total
    st.dataframe(comp, use_container_width=True)
    st.bar_chart(comp.set_index("strategy")["saving"])
    st.dataframe(rs.sort_values("monthly_saving", ascending=False), use_container_width=True)
with tab3:
    if st.button(f"Run what-if with {strategy}"):
        redis.Redis.from_url(REDIS_URL).rpush("jobs", json.dumps({"kind": "whatif", "tenant_id": tid, "strategy": strategy, "queued_at": time.time()}))
        st.success("Job queued - refresh in a few seconds.")
    w = q("SELECT * FROM whatif_runs WHERE tenant_id=%s ORDER BY id DESC LIMIT 10", (tid,))
    st.dataframe(w, use_container_width=True)
with tab4:
    jl = q("SELECT kind, status, count(*) n, round(avg(duration_ms)) avg_ms, max(duration_ms) max_ms FROM job_log GROUP BY 1,2")
    st.dataframe(jl, use_container_width=True)
    st.metric("Samples stored (this tenant)", int(q("SELECT count(*) n FROM metrics WHERE tenant_id=%s", (tid,)).n.iloc[0]))
    st.metric("Jobs waiting in queue", redis.Redis.from_url(REDIS_URL).llen("jobs"))
st.caption(f"Page built in {time.time()-t0:.2f}s (target < 3s)")
