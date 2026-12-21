import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowRight, Check, ExternalLink, Minus, X } from "lucide-react";
import {
  Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, LabelList, Legend, Line, LineChart, ReferenceArea, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { Figure, Sheet, useTokens } from "../components/ui";
import { RAMP, STRATEGIES } from "../lib/tourData";
import "../hood.css";

// Every number on this page is copied from a results file or generated doc (named under each chapter). Do not edit by hand
// without re-checking the source: docs/RESULTS_STRATEGIES.md, docs/EXPERIMENT_RESULTS.md, docs/evidence/table_3_3.md,
// docs/ECONOMICS_VALIDATION.md, results/*.json. The charts read web/src/lib/tourData.ts, generated from results/ by
// web/scripts/make_tour_data.py.

type Verdict = "met" | "partly" | "missed";
const VERDICT_LABEL: Record<Verdict, string> = { met: "Met", partly: "Partly met", missed: "Missed" };

function Chip({ v, children }: { v: Verdict; children?: ReactNode }) {
  const Icon = v === "met" ? Check : v === "partly" ? Minus : X;
  return <span className={`chip chip-${v}`}><Icon size={12} strokeWidth={2.6} aria-hidden />{children ?? VERDICT_LABEL[v]}</span>;
}
const M = () => <span className="kind kind-m">measured</span>;
const E = () => <span className="kind kind-e">estimated</span>;
const S = () => <span className="kind kind-s">simulated</span>;

type Live = { label: string; to?: string; href?: string };
function LiveLinks({ links }: { links: Live[] }) {
  return (
    <div className="live-links">
      <span className="muted">Open live</span>
      {links.map((l) => l.to
        ? <Link key={l.label} to={l.to} className="btn btn-secondary">{l.label}<ArrowRight size={14} aria-hidden /></Link>
        : <a key={l.label} href={l.href} target="_blank" rel="noreferrer" className="btn btn-secondary">{l.label}<ExternalLink size={13} aria-hidden /></a>)}
    </div>
  );
}

function Chapter({ claim, lede, big, bigLabel, bigTone, chips, viz, vizTitle, vizAside, links, source, more }: {
  claim: string; lede: ReactNode; big: string; bigLabel: string; bigTone?: string; chips: ReactNode; viz: ReactNode; vizTitle: string; vizAside?: ReactNode;
  links: Live[]; source: string; more: ReactNode;
}) {
  return (
    <div className="chapter">
      <div className="chapter-copy">
        <h2 className="claim">{claim}</h2>
        <p className="lede">{lede}</p>
        <div className="bignum">
          <b className={bigTone}>{big}</b>
          <span>{bigLabel}</span>
        </div>
        <div className="chips">{chips}</div>
        <LiveLinks links={links} />
      </div>
      <div className="chapter-viz">
        <Sheet title={vizTitle} aside={vizAside}>{viz}</Sheet>
      </div>
      <details className="chapter-more">
        <summary>How it was measured</summary>
        <div className="prose">{more}</div>
        <p className="note">Source: {source}</p>
      </details>
    </div>
  );
}

/* ---------- charts (native, from measured data) ---------- */
type Tk = Record<string, string>;
const tip = (t: Tk) => ({ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 });

function StrategyChart({ t }: { t: Tk }) {
  const data = STRATEGIES.map((s) => ({ ...s, combined: s.name.includes("+") }));
  return (
    <div role="img" aria-label="Average saving per strategy over 10 seeds: S1 13.48 %, S2 20.00 %, S3 14.19 %, S1 plus S3 25.50 %, S2 plus S3 30.90 %. The goal is 20 %.">
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={data} margin={{ top: 22, right: 12, bottom: 0, left: -8 }}>
          <CartesianGrid stroke={t.rule} vertical={false} />
          <XAxis dataKey="name" tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={{ stroke: t.rule }} tickLine={false} />
          <YAxis tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={false} tickLine={false} unit=" %" domain={[0, 35]} ticks={[0, 10, 20, 30]} />
          <Tooltip contentStyle={tip(t)} cursor={{ fill: "transparent" }}
            formatter={(v, _n, p) => [`${Number(v).toFixed(2)} % (seeds ${p.payload.min}-${p.payload.max} %, risk ${p.payload.risk} %)`, "Saving"]} />
          <ReferenceLine y={20} stroke={t.critical} strokeDasharray="5 4" label={{ value: "goal 20 %", fill: t.critical, fontSize: 12, position: "insideTopLeft" }} />
          <Bar dataKey="saving" isAnimationActive={false} radius={[4, 4, 0, 0]} maxBarSize={56}>
            {data.map((d) => <Cell key={d.name} fill={d.combined ? t.primary : t.fit} />)}
            <LabelList dataKey="saving" position="top" formatter={(v: number) => `${v.toFixed(1)}`} style={{ fill: t.ink, fontSize: 12, fontWeight: 600 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="note">Average of 10 seeds on the 40-VM Assignment 1 fleet. Green: combined strategies; grey: single strategies.</p>
    </div>
  );
}

const LOAD = [
  { name: "0.25 vCPU (design)", s: 5.63, fill: "critical" },
  { name: "0.25 vCPU (repeat)", s: 5.33, fill: "critical" },
  { name: "0.5 vCPU (now used)", s: 2.77, fill: "primary" },
  { name: "1.0 vCPU (trial)", s: 2.47, fill: "fit" },
];
function LoadChart({ t }: { t: Tk }) {
  return (
    <div role="img" aria-label="Dashboard page load, total p95: 5.63 s and 5.33 s at 0.25 vCPU, 2.77 s at 0.5 vCPU, 2.47 s at 1.0 vCPU. Target 3 s.">
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={LOAD} layout="vertical" margin={{ top: 22, right: 48, bottom: 0, left: 10 }}>
          <CartesianGrid stroke={t.rule} horizontal={false} />
          <XAxis type="number" domain={[0, 6.5]} tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={{ stroke: t.rule }} tickLine={false} unit=" s" />
          <YAxis type="category" dataKey="name" width={132} tick={{ fill: t.ink, fontSize: 12 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={tip(t)} cursor={{ fill: "transparent" }} formatter={(v) => [`${Number(v).toFixed(2)} s`, "p95, form + dashboard"]} />
          <ReferenceLine x={3} stroke={t.ink} strokeDasharray="5 4" label={{ value: "target 3 s", fill: t.ink, fontSize: 12, position: "top" }} />
          <Bar dataKey="s" isAnimationActive={false} radius={[0, 4, 4, 0]} maxBarSize={34}>
            {LOAD.map((d) => <Cell key={d.name} fill={t[d.fill]} />)}
            <LabelList dataKey="s" position="insideRight" formatter={(v: number) => `${v.toFixed(2)} s`} style={{ fill: t["primary-ink"], fontSize: 12, fontWeight: 650 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="note">20 fresh sign-ins per setting on the 1,500-VM tenant, same machine; only the CPU limit changed.</p>
    </div>
  );
}

function phases() {
  const out: { phase: string; x1: number; x2: number }[] = [];
  let start = 0;
  for (let i = 1; i <= RAMP.length; i++) {
    if (i === RAMP.length || RAMP[i].phase !== RAMP[start].phase) {
      out.push({ phase: RAMP[start].phase, x1: RAMP[start].t, x2: RAMP[i - 1].t });
      start = i;
    }
  }
  return out;
}
const OPACITY: Record<string, number> = { low: 0.03, normal: 0.07, peak: 0.15 };
function RampChart({ t }: { t: Tk }) {
  const ph = phases();
  const bands = (label: boolean) => ph.map((p, i) => (
    <ReferenceArea key={i} x1={p.x1} x2={p.x2} fill={t.s1} fillOpacity={OPACITY[p.phase] ?? 0.05} stroke="none"
      label={label ? { value: p.phase, fill: t["ink-3"], fontSize: 11, position: "insideTop" } : undefined} />
  ));
  const axis = { tick: { fill: t["ink-3"], fontSize: 11 }, axisLine: { stroke: t.rule }, tickLine: false } as const;
  const common = { data: RAMP as unknown as Record<string, number>[], syncId: "ramp", margin: { top: 14, right: 12, bottom: 0, left: -6 } };
  return (
    <div className="ramp" role="img" aria-label="Continuous low, normal, peak, normal, low run. Workers rise from 1 to 8 as the queue peaks near 170 jobs, then are released; API copies stay at 2; ingest p95 latency rises at peak.">
      <h3>Containers</h3>
      <ResponsiveContainer width="100%" height={130}>
        <LineChart {...common}>
          <CartesianGrid stroke={t.rule} vertical={false} />
          {bands(true)}
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} hide />
          <YAxis {...axis} allowDecimals={false} domain={[0, 10]} ticks={[0, 2, 4, 6, 8, 10]} width={34} />
          <Legend verticalAlign="top" align="right" height={20} iconType="plainline" wrapperStyle={{ fontSize: 12, top: -6 }} />
          <Tooltip contentStyle={tip(t)} labelFormatter={(v) => `${v} s`} />
          <Line type="stepAfter" dataKey="worker" name="Workers" stroke={t.s2} strokeWidth={2.2} dot={false} isAnimationActive={false} />
          <Line type="stepAfter" dataKey="api" name="API copies" stroke={t.s1} strokeWidth={2.2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
      <h3>Jobs waiting in the queue</h3>
      <ResponsiveContainer width="100%" height={110}>
        <ComposedChart {...common}>
          <CartesianGrid stroke={t.rule} vertical={false} />
          {bands(false)}
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} hide />
          <YAxis {...axis} width={34} />
          <Tooltip contentStyle={tip(t)} labelFormatter={(v) => `${v} s`} />
          <Area type="monotone" dataKey="queue" name="Waiting jobs" stroke={t.s3} fill={t.s3} fillOpacity={0.18} strokeWidth={2} dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
      <h3>Ingest latency, p95 (ms)</h3>
      <ResponsiveContainer width="100%" height={110}>
        <LineChart {...common} margin={{ ...common.margin, bottom: 4 }}>
          <CartesianGrid stroke={t.rule} vertical={false} />
          {bands(false)}
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} {...axis} unit=" s" />
          <YAxis {...axis} width={34} />
          <Tooltip contentStyle={tip(t)} labelFormatter={(v) => `${v} s`} />
          <Line type="monotone" dataKey="p95" name="p95 ms" stroke={t.s4} strokeWidth={2} dot={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
      <p className="note">One continuous run, five phases (shading: darker = more load). Time is compressed 60x.</p>
    </div>
  );
}

const COST = [
  { name: "Low · 350 VMs", design: 610.41, measured: 610.41 },
  { name: "Normal · 1,500 VMs", design: 1319.57, measured: 1282.77 },
  { name: "Peak · 5,000 VMs", design: 2681.52, measured: 2460.77 },
];
function CostChart({ t }: { t: Tk }) {
  return (
    <div role="img" aria-label="Monthly operating cost, design against measured resources: Low $610 and $610, Normal $1,320 and $1,283, Peak $2,682 and $2,461.">
      <ResponsiveContainer width="100%" height={300}>
        <BarChart data={COST} margin={{ top: 22, right: 12, bottom: 0, left: 4 }} barGap={4}>
          <CartesianGrid stroke={t.rule} vertical={false} />
          <XAxis dataKey="name" tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={{ stroke: t.rule }} tickLine={false} />
          <YAxis tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={false} tickLine={false} tickFormatter={(v) => `$${v}`} />
          <Tooltip contentStyle={tip(t)} cursor={{ fill: "transparent" }} formatter={(v, n) => [`$${Number(v).toLocaleString("en-US", { minimumFractionDigits: 2 })}`, n]} />
          <Bar dataKey="design" isAnimationActive={false} name="Assignment 2 design" fill={t.fit} radius={[4, 4, 0, 0]} maxBarSize={44}>
            <LabelList dataKey="design" position="top" formatter={(v: number) => `$${Math.round(v).toLocaleString("en-US")}`} style={{ fill: t["ink-3"], fontSize: 11 }} />
          </Bar>
          <Bar dataKey="measured" isAnimationActive={false} name="Measured resources" fill={t.primary} radius={[4, 4, 0, 0]} maxBarSize={44}>
            <LabelList dataKey="measured" position="top" formatter={(v: number) => `$${Math.round(v).toLocaleString("en-US")}`} style={{ fill: t.ink, fontSize: 11, fontWeight: 600 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <p className="note">Per month, before the public IPv4 line ($14.60) that the design had missed. Grey: design estimate; green: measured containers priced at AWS list prices.</p>
    </div>
  );
}

/* ---------- static views ---------- */
const SCORE: { target: string; result: string; v: Verdict; where: string }[] = [
  { target: "20 % saving at no more than 2 % risk", result: "S1 + S3 25.50 % at 0.48 % risk; S2 + S3 30.90 % at 0.61 % (single strategies alone: 13.5-20.0 %)", v: "met", where: "saving" },
  { target: "Under-provisioned less than 2 % of the time", result: "1.9 % in the continuous ramp", v: "met", where: "scaling" },
  { target: "Over-provisioning ratio 1.3 or lower", result: "1.26", v: "met", where: "scaling" },
  { target: "No job lost when a worker dies", result: "12 of 12 jobs finished", v: "met", where: "reliable" },
  { target: "Update without failed requests", result: "0 of 853 failed (update and rollback)", v: "met", where: "reliable" },
  { target: "Tenants cannot read each other's data", result: "0 cross-tenant reads in the automated leak tests", v: "met", where: "reliable" },
  { target: "Dashboard loads in under 3 s (p95)", result: "2.77 s at 0.5 vCPU (5.63 s at the design's 0.25). One session only; 40 concurrent sessions not re-measured", v: "partly", where: "dashboard" },
  { target: "Autoscaling at least 50 % cheaper than a fixed peak layout", result: "28.1 % cheaper", v: "missed", where: "scaling" },
  { target: "At most $0.50 per monitored VM at Normal", result: "$0.86 measured ($0.88 in the design)", v: "missed", where: "cost" },
  { target: "Database survives a restart", result: "1 of 214 health checks failed (single node)", v: "missed", where: "reliable" },
];

function Summary({ go }: { go: (id: string) => void }) {
  const count = (v: Verdict) => SCORE.filter((s) => s.v === v).length;
  return (
    <div className="chapter chapter-summary">
      <div className="chapter-copy">
        <h2 className="claim">Six targets met, one partly, three missed</h2>
        <p className="lede">Every target we set in Assignments 1 and 2, with the measured result. The misses are listed on purpose and explained in the chapters.</p>
        <div className="chips">
          <Chip v="met">{count("met")} met</Chip><Chip v="partly">{count("partly")} partly</Chip><Chip v="missed">{count("missed")} missed</Chip>
        </div>
        <p className="note">Labels: <M /> came from a run on the laptop. <E /> is priced from published AWS list prices. <S /> comes from the deterministic fleet simulator, because there are no real customers.</p>
      </div>
      <div className="chapter-viz">
        <Sheet pad={false}>
          <table className="ledger score">
            <thead><tr><th>Target</th><th>Measured result</th><th>Status</th></tr></thead>
            <tbody>
              {SCORE.map((s) => (
                <tr key={s.target} className="clickable" onClick={() => go(s.where)}>
                  <td><button className="linkish" onClick={() => go(s.where)}>{s.target}</button></td>
                  <td className="muted">{s.result}</td>
                  <td><Chip v={s.v} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Sheet>
      </div>
    </div>
  );
}

const OPS: { what: string; result: string; v: Verdict }[] = [
  { what: "Kill one of two API copies", result: "0 of 206 health checks failed", v: "met" },
  { what: "Kill a worker in the middle of a job (12 jobs queued)", result: "12 of 12 finished, 0 lost; the killed job re-ran on another worker", v: "met" },
  { what: "Rolling update to v1.1 and back", result: "0 of 853 failed; 30.4 s update, 31.2 s rollback", v: "met" },
  { what: "Backup and restore of the live database", result: "28.1 s and 58.0 s; all row counts match", v: "met" },
  { what: "Read another tenant's data", result: "0 reads in the automated leak tests (row-level security)", v: "met" },
  { what: "Restart PostgreSQL", result: "1 of 214 health checks failed: the single point of failure", v: "missed" },
];
function OpsTable() {
  return (
    <table className="ledger score">
      <thead><tr><th>Scenario</th><th>Result</th><th>Status</th></tr></thead>
      <tbody>{OPS.map((o) => <tr key={o.what}><td>{o.what}</td><td className="muted">{o.result}</td><td><Chip v={o.v} /></td></tr>)}</tbody>
    </table>
  );
}

/* ---------- page ---------- */
const TABS: [string, string][] = [["summary", "Summary"], ["saving", "Saving"], ["dashboard", "Dashboard"], ["reliable", "Reliability"], ["scaling", "Scaling"], ["cost", "Cost"], ["next", "What's next"]];

export default function Tour() {
  const t = useTokens(["s1", "s2", "s3", "s4", "primary", "rule", "ink", "ink-3", "sheet", "critical", "fit", "primary-ink"]);
  const fromHash = () => { const h = window.location.hash.slice(1); return TABS.some(([id]) => id === h) ? h : "summary"; };
  const [tab, setTab] = useState(fromHash);
  const top = useRef<HTMLDivElement>(null);
  const go = useCallback((id: string) => {
    setTab(id);
    history.replaceState(null, "", `#${id}`);
    top.current?.scrollIntoView({ block: "start" });
  }, []);
  useEffect(() => { const f = () => setTab(fromHash()); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  const idx = TABS.findIndex(([id]) => id === tab);
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "ArrowRight" && idx < TABS.length - 1) go(TABS[idx + 1][0]);
    if (e.key === "ArrowLeft" && idx > 0) go(TABS[idx - 1][0]);
  };

  return (
    <div className="tour2">
      <header className="tour-head">
        <h1>What we built, and what it proved</h1>
        <p>CloudWaste is an advisory service: it finds idle and oversized cloud VMs, prices the waste, and shows the safe saving next to its performance risk. It never changes a customer's machines. Everything below is from runs saved in the repository.</p>
      </header>
      <div className="statement tour-strip">
        <Figure label="Saved on the 40-VM fleet" value="25.5-30.9 %" tone="saving" sub="at 0.48-0.61 % performance risk" />
        <Figure label="Under-provisioned" value="1.9 %" sub="of the time. Target: under 2 %" />
        <Figure label="Jobs lost when a worker died" value="0 of 12" sub="and 0 of 853 requests failed in an update" />
        <Figure label="Dashboard load, p95" value="2.77 s" sub="Target 3 s. It was 5.63 s before the fix" />
      </div>

      <div ref={top} className="tour-scroll" />
      <div className="tabs" role="tablist" aria-label="Tour chapters" onKeyDown={onKey}>
        {TABS.map(([id, label]) => (
          <button key={id} role="tab" id={`tab-${id}`} aria-selected={tab === id} aria-controls="tour-panel" tabIndex={tab === id ? 0 : -1}
            className={`tab ${tab === id ? "on" : ""}`} onClick={() => go(id)}>{label}</button>
        ))}
      </div>

      <div id="tour-panel" role="tabpanel" aria-labelledby={`tab-${tab}`} key={tab} className="tour-panel">
        {tab === "summary" && <Summary go={go} />}

        {tab === "saving" && (
          <Chapter claim="Two strategies together save 25-31 % of the bill at under 1 % risk"
            lede={<>Each VM's demand is generated from a fixed formula, so a what-if replays the same load on the new sizes and measures the risk, instead of doing arithmetic on old percentages. <S /></>}
            big="30.90 %" bigTone="saving" bigLabel="average saving of S2 + S3 over 10 seeds, at 0.61 % risk"
            chips={<><Chip v="met">Goal met by S1 + S3 and S2 + S3</Chip><span className="chip-note">No single strategy meets 20 % on every seed</span></>}
            vizTitle="Average saving per strategy" viz={<StrategyChart t={t} />}
            links={[{ label: "Savings sandbox", to: "/sandbox" }, { label: "What-if runs", to: "/whatif" }]}
            source="docs/RESULTS_STRATEGIES.md, results/strategy_eval.csv"
            more={<><p>Fleet: the 40 VMs from Assignment 1 ($6,447 a month), 10 random seeds, 14 days of 5-minute samples each. S1 is one size down with a p99 guard, S2 fits p95 demand plus 20 % headroom, S3 stops dev and test VMs at nights and weekends.</p>
              <p>No thresholds were tuned to reach the goal. Measuring the same plans on the following 14 days, which the planner never saw, gave the same savings and risk within 0.02 points.</p></>} />
        )}

        {tab === "dashboard" && (
          <Chapter claim={"The dashboard loads in 2.77\u00a0s once it gets half a CPU"}
            lede={<>At the design's quarter of a CPU the same test took 5.63 s. We doubled the limit, measured again and changed the setting. <M /></>}
            big="2.77 s" bigTone="saving" bigLabel="p95 for sign-in plus first dashboard, target 3 s"
            chips={<><Chip v="partly" /><span className="chip-note">One session. 40 concurrent sessions not re-measured at 0.5 vCPU</span></>}
            vizTitle="Page load by CPU limit, p95" viz={<LoadChart t={t} />}
            links={[{ label: "Original dashboard", href: "http://localhost:8501" }, { label: "Architecture", to: "/architecture" }]}
            source="results/dashboard_load.csv, docs/EXPERIMENT_RESULTS.md section 4"
            more={<><p>A real headless browser opens the dashboard, signs in and waits until the fleet figures are drawn, 20 fresh sessions per setting, on the tenant with 1,500 VMs. Roles (viewer, analyst, billing, admin) were checked with three users.</p>
              <p>The same page is reached in the web app and in the original Streamlit dashboard, which stays running on port 8501.</p></>} />
        )}

        {tab === "reliable" && (
          <Chapter claim="No job was lost when a worker was killed in the middle of one"
            lede={<>A worker moves a job into its own processing list and removes it only when done. If the worker dies, its heartbeat expires and the job goes back to the queue. <M /></>}
            big="12 / 12" bigTone="saving" bigLabel="jobs finished, 0 lost, after a worker was killed mid-job"
            chips={<><Chip v="met">5 of 6 scenarios clean</Chip><Chip v="missed">PostgreSQL restart: 1 of 214 failed</Chip></>}
            vizTitle="Failure and operations scenarios" viz={<OpsTable />}
            links={[{ label: "Architecture", to: "/architecture" }, { label: "Control room", to: "/control-room" }, { label: "Grafana", href: "http://localhost:3000" }]}
            source="results/worker_kill_*.json, results/ops_*.json, tests/test_tenant_isolation.py"
            more={<><p>After three failed attempts a job goes to a dead-letter list. Every tenant table uses PostgreSQL row-level security, tested automatically. API keys are stored hashed and can be rotated.</p>
              <p>The database is a single container here; the Assignment 2 design uses Multi-AZ RDS, which would remove that weak point.</p></>} />
        )}

        {tab === "scaling" && (
          <Chapter claim="It adds workers when the queue grows and releases them afterwards"
            lede={<>One continuous run went Low, Normal, Peak, Normal, Low. The autoscaler followed the load with no failed requests while it scaled in. <M /></>}
            big="1.9 %" bigTone="saving" bigLabel="of the time under-provisioned (target under 2 %)"
            chips={<><Chip v="met">Over-provisioning 1.26 (target 1.3)</Chip><Chip v="missed">28.1 % cheaper than fixed peak (hoped 50 %)</Chip></>}
            vizTitle="Low, Normal, Peak, Normal, Low" vizAside="Prometheus data" viz={<RampChart t={t} />}
            links={[{ label: "Control room", to: "/control-room" }, { label: "Grafana", href: "http://localhost:3000" }, { label: "Prometheus", href: "http://localhost:9090" }]}
            source="results/ramp_20261220T191301Z_timeseries.csv, results/scaling_events.csv, results/prometheus_ramp_*.csv"
            more={<><p>The API and workers publish request, latency, queue and job-duration metrics. Prometheus collects them, Grafana draws them. Docker Desktop hides containers from cAdvisor, so a small exporter republishes <code>docker stats</code>. Every autoscaler decision is logged to <code>results/scaling_events.csv</code>.</p>
              <p>Workers rise 1 to 8 at Peak (bound 10); in a separate stress run API copies went 2, 4, 2. Policy times are divided by 10 in experiment mode.</p></>} />
        )}

        {tab === "cost" && (
          <Chapter claim="Each monitored VM costs less to serve as the service grows"
            lede={<>Measured container counts were priced with AWS list prices, re-checked on 21 Dec 2026. One cost was missing from the design: public IPv4 addresses, about $14.60 a month. <E /></>}
            big="$1.79 → $0.50" bigLabel="provider cost per monitored VM, Low to Peak"
            chips={<><Chip v="met">Customer saves $1,644-1,992 for a $100 fee</Chip><Chip v="missed">Normal: $0.86 per VM (target $0.50)</Chip></>}
            vizTitle="Monthly cost: design against measured" viz={<CostChart t={t} />}
            links={[{ label: "Price analytics", to: "/prices" }, { label: "Usage and billing", to: "/billing" }]}
            source="docs/ECONOMICS_VALIDATION.md, results/prices/aws_price_check_2026-12-21.csv"
            more={<p>The subscription pays for itself above a 1.55 % saving. The $4,415 launch cost is paid back in 1.6 months at the Normal layout. Normal misses the $0.50 target because fixed costs dominate; about 2,595 monitored VMs would be needed at that layout.</p>} />
        )}

        {tab === "next" && (
          <div className="chapter chapter-summary">
            <div className="chapter-copy">
              <h2 className="claim">See it running, then read what is still open</h2>
              <p className="lede">The demo company in this app is real data from the running system. Start with the architecture, then push it with the control room.</p>
              <div className="next-links">
                <Link to="/architecture" className="btn btn-primary">Open the live architecture<ArrowRight size={14} aria-hidden /></Link>
                <Link to="/control-room" className="btn btn-secondary">Push the system in the control room<ArrowRight size={14} aria-hidden /></Link>
                <Link to="/overview" className="btn btn-secondary">Back to the customer workspace<ArrowRight size={14} aria-hidden /></Link>
              </div>
              <p className="note">Start everything with <code>python tasks.py demo</code>. The report is in <code>docs/report/</code>; every result file behind these numbers is in <code>results/</code>.</p>
            </div>
            <div className="chapter-viz">
              <Sheet title="Still open">
                <ul className="open-list">
                  <li><Chip v="missed" /><span><b>Single database.</b> A restart failed 1 of 214 health checks. The design uses Multi-AZ RDS.</span></li>
                  <li><Chip v="missed" /><span><b>Autoscaling saving.</b> 28.1 % against a fixed peak layout, not the 50 % hoped for.</span></li>
                  <li><Chip v="missed" /><span><b>Cost at Normal.</b> $0.86 per VM, not $0.50.</span></li>
                  <li><Chip v="partly" /><span><b>Dashboard.</b> Under 3 s for one session; many concurrent sessions not re-measured.</span></li>
                  <li><span className="chip chip-none">Optional</span><span><b>Real cloud deployment.</b> Not done; the demo runs on the team's laptop and cloud costs are estimates from published AWS prices.</span></li>
                </ul>
              </Sheet>
            </div>
          </div>
        )}

        <div className="pager">
          <button className="btn btn-ghost" disabled={idx === 0} onClick={() => go(TABS[idx - 1][0])}><ArrowLeft size={14} aria-hidden />{idx > 0 ? TABS[idx - 1][1] : "Previous"}</button>
          <span className="muted">{idx + 1} of {TABS.length}</span>
          <button className="btn btn-ghost" disabled={idx === TABS.length - 1} onClick={() => go(TABS[idx + 1][0])}>{idx < TABS.length - 1 ? TABS[idx + 1][1] : "Next"}<ArrowRight size={14} aria-hidden /></button>
        </div>
      </div>
    </div>
  );
}
