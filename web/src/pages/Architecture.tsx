import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { bytes, count, money } from "../lib/format";
import { ErrorNote, Sheet, Skeleton } from "../components/ui";
import "../hood.css";

type Comp = { id: string; name: string; role: string; aws: string; runs_as: string; limits: string };
type Status = {
  version: string; answered_by: string; api_replicas: string[]; workers: string[];
  queue: { queue_length: number; processing: number; dead: number };
  requests_per_min: number[]; samples_per_min: number[]; db_bytes: number; tenants: number; vms_total: number;
  this_tenant: { vms: number; samples_rolled_up: number; jobs: number; jobs_last_hour: number }; isolation: string;
};

// box positions on a 1000 x 420 canvas
const POS: Record<string, [number, number]> = {
  collector: [0, 150], nginx: [185, 150], api: [370, 150], redis: [575, 40], worker: [780, 40],
  postgres: [575, 270], web: [780, 270], monitoring: [370, 330],
};
const W = 190, H = 92;
const EDGES: [string, string][] = [["collector", "nginx"], ["nginx", "api"], ["api", "redis"], ["redis", "worker"], ["api", "postgres"],
  ["worker", "postgres"], ["postgres", "web"], ["monitoring", "api"]];

// AWS list prices (us-east-1, verified against AWS price data on 21 Dec 2026), monthly = hourly x 730
const H730 = 730;
const NODE = 0.096 * H730;                       // m5.large, 6.8 GB usable per node (Assignment 2 sec. 2.1)

const short = (t: string) => (t.length > 24 ? t.slice(0, 22).trimEnd() + "..." : t);

export default function Architecture() {
  const st = useQuery({ queryKey: ["status"], queryFn: () => api.get<Status>("/v1/system/status"), refetchInterval: 3000 });
  const ar = useQuery({ queryKey: ["arch"], queryFn: () => api.get<{ components: Comp[] }>("/v1/system/architecture") });
  const [view, setView] = useState<"aws" | "local">("local");
  const [sel, setSel] = useState<string>("api");
  if (st.error || ar.error) return <ErrorNote error={st.error ?? ar.error} />;
  const s = st.data, comps = ar.data?.components ?? [];
  const byId = Object.fromEntries(comps.map((c) => [c.id, c]));
  const rpm = s ? s.requests_per_min[s.requests_per_min.length - 1] : 0;
  const spm = s ? s.samples_per_min[s.samples_per_min.length - 1] : 0;
  const live: Record<string, string> = s ? {
    collector: `${count(spm)} samples / min`, nginx: `${count(rpm)} requests / min`,
    api: `${s.api_replicas.length} replica${s.api_replicas.length === 1 ? "" : "s"} · v${s.version}`,
    redis: `${s.queue.queue_length} waiting · ${s.queue.processing} running`, worker: `${s.workers.length} worker${s.workers.length === 1 ? "" : "s"}`,
    postgres: `${bytes(s.db_bytes)} · ${count(s.tenants)} companies`, web: "React + Streamlit", monitoring: "metrics + autoscaler",
  } : {};
  const c = byId[sel];
  const apiN = s?.api_replicas.length ?? 2, wN = s?.workers.length ?? 1;
  const memGb = apiN * 0.5 + wN * 2 + 2;                     // + dashboard task
  const nodes = Math.max(2, memGb / 6.8);
  const rows = [
    { c: "Load balancer", n: 1, lim: "-", aws: "Application Load Balancer", usd: 0.0225 * H730 + 2 * 0.008 * H730 },
    { c: "Ingestion API", n: apiN, lim: "0.5 vCPU / 0.5 GB", aws: "ECS tasks on m5.large", usd: (apiN * 0.5 / 6.8) * NODE },
    { c: "Analysis workers", n: wN, lim: "0.5 vCPU / 2 GB", aws: "ECS tasks on m5.large", usd: (wN * 2 / 6.8) * NODE },
    { c: "Dashboard / web", n: 1, lim: "0.25 vCPU / 2 GB", aws: "ECS task on m5.large", usd: (2 / 6.8) * NODE },
    { c: "Database", n: 1, lim: "2 vCPU / 2 GB", aws: "RDS PostgreSQL db.m5.large Multi-AZ", usd: 0.356 * H730 },
    { c: "Queue", n: 1, lim: "0.5 vCPU / 256 MB", aws: "Amazon SQS (requests, ~free at this volume)", usd: 0 },
  ];
  const compute = Math.max(nodes, 2) * NODE;
  return (
    <>
      <Sheet title="The system, live" aside={
        <div className="segmented" role="group" aria-label="Labels">
          <button aria-pressed={view === "local"} onClick={() => setView("local")}>What runs here</button>
          <button aria-pressed={view === "aws"} onClick={() => setView("aws")}>AWS design</button>
        </div>}>
        {!s ? <Skeleton h={360} /> : (
          <div className="arch-wrap">
            <svg viewBox="-4 30 978 400" className="arch" role="img" aria-label="Architecture diagram with live metrics">
              <defs>
                <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                  <path d="M0,0 L10,5 L0,10 z" className="arch-arrow" />
                </marker>
              </defs>
              {EDGES.map(([a, b]) => {
                const [ax, ay] = POS[a], [bx, by] = POS[b];
                const x1 = ax + W, y1 = ay + H / 2, x2 = bx, y2 = by + H / 2;
                const vertical = a === "monitoring";
                const d = vertical ? `M${ax + W / 2},${ay} L${bx + W / 2},${by + H}` : `M${x1},${y1} C${(x1 + x2) / 2},${y1} ${(x1 + x2) / 2},${y2} ${x2},${y2}`;
                return <path key={a + b} d={d} className={`arch-edge ${rpm > 0 && !vertical ? "flowing" : ""}`} markerEnd="url(#arrow)" />;
              })}
              {Object.entries(POS).map(([id, [x, y]]) => (
                <g key={id} className={`arch-node ${sel === id ? "sel" : ""}`} transform={`translate(${x},${y})`} tabIndex={0} role="button"
                  aria-label={byId[id]?.name} onClick={() => setSel(id)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setSel(id)}>
                  <rect width={W} height={H} rx={8} />
                  <text x={12} y={27} className="arch-title">{byId[id]?.name ?? id}</text>
                  <text x={12} y={50} className="arch-sub">{short((view === "aws" ? byId[id]?.aws : byId[id]?.runs_as) ?? "")}</text>
                  <text x={12} y={74} className="arch-live">{live[id]}</text>
                </g>
              ))}
            </svg>
            {c && (
              <aside className="arch-panel">
                <h3>{c.name}</h3>
                <p>{c.role}</p>
                <dl>
                  <dt>Runs here as</dt><dd>{c.runs_as}</dd>
                  <dt>In the AWS design</dt><dd>{c.aws}</dd>
                  <dt>Limits</dt><dd>{c.limits}</dd>
                  <dt>Live</dt><dd>{live[c.id]}</dd>
                  {c.id === "api" && <><dt>Replicas</dt><dd className="mono">{s.api_replicas.join(", ")}</dd><dt>This page answered by</dt><dd className="mono">{s.answered_by}</dd></>}
                  {c.id === "worker" && <><dt>Workers</dt><dd className="mono">{s.workers.join(", ") || "none"}</dd></>}
                  {c.id === "redis" && <><dt>Dead-letter jobs</dt><dd>{s.queue.dead}</dd></>}
                </dl>
              </aside>
            )}
          </div>
        )}
        <p className="note" style={{ marginTop: 10 }}>Numbers refresh every 3 seconds. Arrows animate while requests are flowing. Click a box for details.</p>
      </Sheet>

      <div className="grid-2">
        <Sheet title="Resources and what they would cost on AWS" aside={<span>AWS list price, us-east-1, verified 21 Dec 2026</span>} pad={false}>
          <table className="ledger">
            <thead><tr><th>Component</th><th className="num">Copies</th><th>Limit each</th><th>AWS equivalent</th><th className="num">$ / month</th></tr></thead>
            <tbody>
              {rows.map((r) => <tr key={r.c}><td>{r.c}</td><td className="num">{r.n}</td><td className="muted">{r.lim}</td><td className="muted">{r.aws}</td><td className="num">{money(r.usd)}</td></tr>)}
              <tr className="total"><td colSpan={4}>Infrastructure (nodes rounded up to the 2-node minimum: {Math.max(2, nodes).toFixed(2)} x m5.large)</td>
                <td className="num">{money(compute + rows[0].usd + rows[4].usd)}</td></tr>
            </tbody>
          </table>
          <div className="sheet-body"><p className="note">Containers are packed onto m5.large nodes by memory (6.8 GB usable each, at least 2 nodes for two zones), as in Assignment 2 section 2.1. Storage, NAT, monitoring and staff time are in Price analytics and the economics report.</p></div>
        </Sheet>
        <Sheet title="Your company inside the system">
          {!s ? <Skeleton h={160} /> : (
            <>
              <table className="ledger"><tbody>
                <tr><td className="muted">Your VMs</td><td className="num">{count(s.this_tenant.vms)}</td></tr>
                <tr><td className="muted">Samples stored (hourly roll-ups)</td><td className="num">{count(s.this_tenant.samples_rolled_up)}</td></tr>
                <tr><td className="muted">Jobs run for you</td><td className="num">{count(s.this_tenant.jobs)}</td></tr>
                <tr><td className="muted">Jobs in the last hour</td><td className="num">{count(s.this_tenant.jobs_last_hour)}</td></tr>
                <tr className="total"><td>Companies sharing this system</td><td className="num">{count(s.tenants)} · {count(s.vms_total)} VMs</td></tr>
              </tbody></table>
              <p className="lead" style={{ marginTop: 12 }}>
                Every company shares the same containers and database, but each database query runs as a restricted role that
                sets your company id first. PostgreSQL's row-level security then hides every row belonging to anyone else - even a
                programming mistake cannot show you another company's VMs. Automated tests try to read across companies and must fail.
              </p>
            </>
          )}
        </Sheet>
      </div>
    </>
  );
}
