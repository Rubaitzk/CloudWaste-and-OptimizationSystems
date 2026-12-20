import type { ReactNode } from "react";
import { Sheet } from "../components/ui";
import "../hood.css";

// Every number on this page is copied from a results file or generated doc (named under each section). Do not edit by hand
// without re-checking the source: docs/RESULTS_STRATEGIES.md, docs/EXPERIMENT_RESULTS.md, docs/evidence/table_3_3.md,
// docs/ECONOMICS_VALIDATION.md, results/*.json.

const M = () => <span className="kind kind-m">measured</span>;
const E = () => <span className="kind kind-e">estimated</span>;
const S = () => <span className="kind kind-s">simulated</span>;

type Stage = { id: string; title: string; body: ReactNode; facts?: [string, string][]; fig?: [string, string]; source: string };

const STAGES: Stage[] = [
  { id: "s0", title: "0 - The system runs in Docker", source: "docs/evidence/stage0_verification.txt",
    body: <p>Seven containers start with one command: a load balancer (nginx), the ingestion API, a Redis job queue, analysis workers, PostgreSQL, the dashboard and a simulator that plays the customers' collectors. Scaling the API to three copies showed nginx spreading requests across all of them.</p> },
  { id: "s1", title: "1 - A database that keeps up", source: "docs/evidence/storage_sizing.md, results/seed_db_*.json",
    body: <p>Samples are stored in one partition per day so old days can be dropped instantly; every finished day is summarised into hourly roll-ups (minimum, average, 95th percentile, maximum), and raw samples older than 30 days are removed. A bulk loader fills realistic history fast. <M /></p>,
    facts: [["6,048,000", "rows: 1,500 VMs x 14 days"], ["77.08 s", "to load them"], ["160.4 B", "stored per sample"]] },
  { id: "s2", title: "2 - Does the tool actually save money?", source: "docs/RESULTS_STRATEGIES.md, results/strategy_eval.csv",
    body: <><p>Each VM's demand is generated from a fixed formula, so the same fleet can be replayed exactly. A what-if re-runs that demand on the recommended sizes and measures cost, utilisation, saturation and risk - it does not just do arithmetic on the old percentages. Tested on the Assignment 1 fleet (40 VMs, $6,447 a month) with 10 different seeds. <S /></p>
      <p>The goal from Assignment 1 was <strong>at least 20 % saving with at most 2 % performance risk</strong>. The two combined strategies meet it on every seed; no single strategy does, and no thresholds were tuned to make them. Measuring on the next 14 days (data the planner never saw) gave the same result within 0.02 points.</p></>,
    facts: [["25.50 %", "S1 + S3 saving, 0.48 % risk"], ["30.90 %", "S2 + S3 saving, 0.61 % risk"], ["20.00 %", "S2 alone (6 of 10 seeds below 20 %)"], ["14.19 %", "S3 alone"]] },
  { id: "s3", title: "3 - A dashboard customers can use", source: "results/dashboard_load.csv, results/dashboard_roles_*.json",
    body: <p>Sign-in with roles (viewer, analyst, billing, admin), findings, strategy comparison, what-if, cost views, alerts, usage, CSV and PDF export. The original Streamlit dashboard is still running on port 8501; this web app is its redesigned successor. Page load measured with a real headless browser at 1,500 VMs: <M /></p>,
    facts: [["2.97 s", "login form, p95"], ["2.80 s", "sign-in to full dashboard, p95"], ["5.63 s", "both together, p95 (target 3 s - missed)"]] },
  { id: "s4", title: "4 - Reliable, secure and billable", source: "results/worker_kill_*.json, tests/test_tenant_isolation.py",
    body: <p>A job is never lost: a worker moves it into its own "processing" list and only removes it when done; if the worker dies, its heartbeat expires and the job goes back to the queue (after three failures, to a dead-letter list). Every tenant table uses PostgreSQL row-level security, tested automatically. Usage is metered and invoiced with the Table 14 plans; data can be exported or deleted on request. <M /></p>,
    facts: [["12 / 12", "jobs finished after a worker was killed mid-job"], ["0", "jobs lost"], ["0", "cross-tenant reads in the leak tests"]] },
  { id: "s5", title: "5 - Watching the system", source: "monitoring/, results/prometheus_ramp_*.csv",
    body: <p>The API and workers publish metrics (requests, latency, queue length, job duration); Prometheus collects them from every copy and Grafana shows them. Docker Desktop hides containers from cAdvisor, so a small exporter republishes <code>docker stats</code> instead. Each experiment's metrics are exported to CSV as evidence.</p> },
  { id: "s6", title: "6 - Scaling by itself", source: "results/scaling_events.csv, results/stress_*",
    body: <p>An autoscaler applies the Table 11 policies: more workers when more than 5 jobs wait per worker, more API copies when their CPU stays above 60 %, and slow, careful scale-in. Every decision is logged. In experiment mode all policy times are divided by 10. <M /></p>,
    facts: [["1 → 10", "workers at peak (upper bound)"], ["2 → 4 → 2", "API copies in the stress run"], ["0", "failed requests during scale-in"]],
    fig: ["scaling_events.png", "Every scale-out and scale-in decision over all runs"] },
  { id: "s7", title: "7 - Low, Normal and Peak, measured", source: "docs/evidence/table_3_3.md, docs/EXPERIMENT_RESULTS.md, results/elasticity_*.json, results/ops_*.json",
    body: <><p>Each scenario ran three times with the autoscaler and once with a deliberately wrong fixed layout, at the design's full sizes, with one 5-minute collector tick replayed every 5 seconds (60x). <M /></p>
      <table className="ledger" style={{ marginTop: 6 }}>
        <thead><tr><th>Metric (median of 3 runs)</th><th className="num">Low</th><th className="num">Normal</th><th className="num">Peak</th></tr></thead>
        <tbody>
          <tr><td>Monitored VMs / dashboard users</td><td className="num">350 / 8</td><td className="num">1,500 / 32</td><td className="num">5,000 / 120</td></tr>
          <tr><td>Samples ingested</td><td className="num">10,650</td><td className="num">45,550</td><td className="num">150,900</td></tr>
          <tr><td>Analysis and what-if jobs</td><td className="num">60</td><td className="num">269</td><td className="num">975</td></tr>
          <tr><td>CPU cores used, mean</td><td className="num">0.14</td><td className="num">0.41</td><td className="num">3.35</td></tr>
          <tr><td>Memory, mean</td><td className="num">1,305 MB</td><td className="num">1,346 MB</td><td className="num">1,794 MB</td></tr>
          <tr><td>Containers (API / workers, mean)</td><td className="num">2 / 1</td><td className="num">2 / 1</td><td className="num">2 / 4.8</td></tr>
          <tr><td>Ingest latency p95</td><td className="num">71.6 ms</td><td className="num">65.6 ms</td><td className="num">143.4 ms</td></tr>
          <tr><td>Throughput</td><td className="num">96.8 samples/s</td><td className="num">414.1 samples/s</td><td className="num">1,497.5 samples/s</td></tr>
          <tr className="total"><td>Estimated monthly AWS cost <E /></td><td className="num">$610</td><td className="num">$1,283</td><td className="num">$2,461</td></tr>
        </tbody>
      </table>
      <p>In one continuous low-normal-peak-normal-low run the system met the Assignment 2 Table 12 targets: under-provisioned 1.9 % of the time (target under 2 %), over-provisioning ratio 1.26 (target 1.3 or lower), and it cost 28.1 % less than a layout fixed at peak size (the design hoped for 50 %).</p>
      <p>Operations: killing one of two API copies - 0 of 206 health checks failed; rolling update to v1.1 and back - 0 of 853 failed, and S2's advice changed from 12 to 10 VMs and back; backup 28.1 s, restore 58.0 s with matching row counts; restarting PostgreSQL - 1 of 214 failed (it is the single point of failure; the design uses Multi-AZ RDS).</p></>,
    fig: ["ramp_timeline.png", "Elasticity ramp: containers, queue, latency and cost-rate over time"] },
  { id: "s8", title: "8 - Does the money work?", source: "docs/ECONOMICS_VALIDATION.md, results/prices/aws_price_check_2026-12-21.csv",
    body: <><p>All AWS prices from Assignment 2 Appendix C were re-checked against AWS's published price data on 21 Dec 2026 and are unchanged; one cost was missing from the design (public IPv4 addresses, about $14.60 a month). Measured container counts were priced with those list prices. <E /></p>
      <p>For a customer, the measured saving pays the subscription many times over: on the 40-VM fleet the service costs $100 a month and saves $1,644 (S1 + S3) to $1,992 (S2 + S3). The tool pays for itself above 1.55 % saving.</p></>,
    facts: [["$1.79 / $0.86 / $0.50", "provider cost per VM, Low / Normal / Peak"], ["$1.75 / $0.88 / $0.54", "Assignment 2 estimate"], ["1.6 months", "payback of the $4,415 launch cost at Normal"]],
    fig: ["econ_cost_stack.png", "Monthly cost: design estimate vs measured resources"] },
  { id: "s9", title: "9 - Real cloud deployment (not done)", source: "docs/WEB_APP_PLAN.md",
    body: <p>Optional stage. The demo runs on the team's laptop; cloud costs are estimates from published AWS prices, which the brief allows.</p> },
  { id: "s10", title: "10 - Hand-over", source: "README.md, docs/DEMO_SCRIPT.md",
    body: <p>One command starts everything and creates a demo company (<code>python tasks.py demo</code>). The repository holds the source, tests, every result file behind the numbers on this page, the demo script and the report.</p> },
];

export default function Tour() {
  return (
    <div className="tour">
      <nav className="toc" aria-label="Stages">
        {STAGES.map((s) => <a key={s.id} href={`#${s.id}`}>{s.title}</a>)}
      </nav>
      <div style={{ display: "grid", gap: 18 }}>
        <Sheet>
          <div className="prose">
            <p><strong>What this project is.</strong> Companies rent virtual machines in the cloud and pay by the hour, and many of those machines sit idle or are far bigger than they need to be. CloudWaste is an advisory service: it collects CPU and memory readings every five minutes, finds the waste, and recommends safe ways to cut it - always with the performance risk next to the saving. This page walks through how it was built and what was measured.</p>
            <p>Labels: <M /> came from a run on the laptop; <E /> is a cost priced from published AWS list prices; <S /> comes from the deterministic fleet simulator (there are no real customers).</p>
          </div>
        </Sheet>
        {STAGES.map((s) => (
          <Sheet key={s.id} title={s.title} className="stage">
            <div id={s.id} className="stage">
              <div className="prose">{s.body}</div>
              {s.facts && <div className="facts">{s.facts.map(([v, l]) => <div key={l}><b>{v}</b><span>{l}</span></div>)}</div>}
              {s.fig && <figure><img src={`/figures/${s.fig[0]}`} alt={s.fig[1]} /><figcaption>{s.fig[1]}</figcaption></figure>}
              <p className="note" style={{ marginTop: 10 }}>Source: {s.source}</p>
            </div>
          </Sheet>
        ))}
      </div>
    </div>
  );
}
