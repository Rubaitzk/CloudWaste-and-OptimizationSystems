import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { X } from "lucide-react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, type VmDetail, type VmRow } from "../lib/api";
import { CLASS_LABEL, CLASS_ORDER, money, pct } from "../lib/format";
import { ClassTag, Empty, ErrorNote, RiskTag, Sheet, Skeleton, useTokens } from "../components/ui";

type SortKey = "vm_id" | "monthly_cost" | "avg_cpu" | "p95_cpu" | "best_saving";

export default function Vms() {
  const { vmId } = useParams();
  const [sp, setSp] = useSearchParams();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["vms"], queryFn: () => api.get<VmRow[]>("/v1/vms"), refetchInterval: 30000 });
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "monthly_cost", dir: -1 });
  const cls = sp.get("class") ?? "all";
  const env = sp.get("env") ?? "all";

  const rows = useMemo(() => {
    const list = (q.data ?? []).filter((r) => (cls === "all" || r.classification === cls) && (env === "all" || r.env === env)
      && (!search || r.vm_id.toLowerCase().includes(search.toLowerCase()) || (r.owner ?? "").toLowerCase().includes(search.toLowerCase())));
    return [...list].sort((a, b) => {
      const x = a[sort.key] ?? -Infinity, y = b[sort.key] ?? -Infinity;
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
  }, [q.data, cls, env, search, sort]);
  const total = rows.reduce((s, r) => s + (r.monthly_cost ?? 0), 0);
  const saving = rows.reduce((s, r) => s + (r.best_saving ?? 0), 0);
  const setFilter = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v === "all") n.delete(k); else n.set(k, v); setSp(n); };
  const th = (key: SortKey, label: string, num = true) => (
    <th className={`sortable ${num ? "num" : ""}`} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}
      onClick={() => setSort((s) => ({ key, dir: s.key === key ? ((-s.dir) as 1 | -1) : -1 }))}>
      {label}{sort.key === key ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
    </th>
  );

  if (q.error) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  return (
    <div className={vmId ? "grid-2" : ""} style={vmId ? { gridTemplateColumns: "minmax(0,1.1fr) minmax(0,1fr)", alignItems: "start" } : undefined}>
      <Sheet title={<span style={{ whiteSpace: "nowrap" }}>{`${rows.length} of ${q.data?.length ?? 0} VMs`}</span>} pad={false}
        aside={
          <div className="filters">
            <input className="input" placeholder="Search VM or team" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search VMs" style={{ width: 180 }} />
            <select className="select" value={cls} onChange={(e) => setFilter("class", e.target.value)} aria-label="Filter by classification">
              <option value="all">All classes</option>
              {CLASS_ORDER.map((c) => <option key={c} value={c}>{CLASS_LABEL[c]}</option>)}
            </select>
            <select className="select" value={env} onChange={(e) => setFilter("env", e.target.value)} aria-label="Filter by environment">
              <option value="all">All environments</option><option value="production">Production</option><option value="dev/test">Dev/test</option>
            </select>
          </div>
        }>
        {!q.data ? <div className="sheet-body"><Skeleton h={320} /></div> : rows.length === 0 ? <Empty title="No VMs match these filters" /> : (
          <div className="table-scroll">
            <table className="ledger">
              <thead><tr>{th("vm_id", "VM", false)}<th>Size</th>{!vmId && <th>Env</th>}<th>Class</th>{th("avg_cpu", "Avg CPU")}{!vmId && th("p95_cpu", "p95 CPU")}{th("monthly_cost", "$ / month")}{th("best_saving", "Best saving")}</tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.vm_id} className={`clickable ${r.vm_id === vmId ? "selected" : ""}`} onClick={() => nav(`/vms/${encodeURIComponent(r.vm_id)}?${sp}`)}>
                    <td><span className="vm-id">{r.vm_id}</span></td>
                    <td className="muted">{r.instance_type}</td>
                    {!vmId && <td className="muted">{r.env === "dev/test" ? "dev/test" : "prod"}</td>}
                    <td><ClassTag value={r.classification} /></td>
                    <td className="num">{pct(r.avg_cpu)}</td>
                    {!vmId && <td className="num">{pct(r.p95_cpu)}</td>}
                    <td className="num">{money(r.monthly_cost, true)}</td>
                    <td className="num saving-text">{r.best_saving ? money(r.best_saving) : <span className="muted">-</span>}</td>
                  </tr>
                ))}
                <tr className="total"><td colSpan={vmId ? 4 : 6}>Total shown</td><td className="num">{money(total, true)}</td><td className="num saving-text">{money(saving)}</td></tr>
              </tbody>
            </table>
          </div>
        )}
        <div className="sheet-body" style={{ paddingTop: 8 }}><p className="note">Best saving = the largest of S1, S2 or S3 for that VM; strategies are not added up here (they overlap).</p></div>
      </Sheet>
      {vmId && <VmPanel id={vmId} onClose={() => nav(`/vms?${sp}`)} />}
    </div>
  );
}

function VmPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["vm", id], queryFn: () => api.get<VmDetail>(`/v1/vms/${encodeURIComponent(id)}`) });
  const t = useTokens(["s1", "s2", "s3", "rule", "ink-3", "sheet", "critical"]);
  const d = q.data;
  const data = (d?.hourly ?? []).map((h) => ({ ...h, t: new Date(h.hour).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit" }) }));
  const cost = d?.finding ? Number(d.finding.monthly_cost) : null;
  return (
    <Sheet title={<span className="vm-id" style={{ fontSize: 15 }}>{id}</span>} aside={<button className="icon-btn" onClick={onClose} aria-label="Close VM details"><X size={15} /></button>} className="vm-panel">
      {q.error ? <ErrorNote error={q.error} /> : !d ? <Skeleton h={420} /> : (
        <div style={{ display: "grid", gap: 16 }}>
          <div className="filters" style={{ gap: 14 }}>
            <ClassTag value={d.finding ? String(d.finding.classification) : null} />
            <span className="muted">{d.vm.instance_type} · {d.price ? `${d.price.vcpu} vCPU, ${d.price.mem_gb} GB` : ""} · {d.vm.env} · {d.vm.owner}</span>
            <span style={{ marginLeft: "auto", fontWeight: 600 }} className="num">{money(cost, true)} / month</span>
          </div>
          <div>
            <h3 style={{ marginBottom: 6 }}>Why this label</h3>
            <ul style={{ margin: 0, paddingLeft: 18, color: "var(--ink-2)" }}>{d.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          </div>
          <div>
            <h3 style={{ marginBottom: 6 }}>CPU, hourly (last 14 days)</h3>
            <div style={{ height: 190 }}>
              <ResponsiveContainer>
                <LineChart data={data} margin={{ top: 6, right: 6, left: -14, bottom: 0 }}>
                  <CartesianGrid stroke={t.rule} vertical={false} />
                  <XAxis dataKey="t" tick={{ fill: t["ink-3"], fontSize: 11 }} axisLine={false} tickLine={false} minTickGap={40} />
                  <YAxis domain={[0, 100]} tick={{ fill: t["ink-3"], fontSize: 11 }} axisLine={false} tickLine={false} unit="%" width={52} />
                  <ReferenceLine y={85} stroke={t.critical} strokeDasharray="4 4" label={{ value: "85 % saturation line", fill: t.critical, fontSize: 11, position: "insideTopRight" }} />
                  <Tooltip contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }} formatter={(v) => `${Number(v).toFixed(1)} %`} />
                  <Legend iconType="plainline" wrapperStyle={{ fontSize: 12 }} />
                  <Line dataKey="max_cpu" name="max" stroke={t.s3} dot={false} strokeWidth={1.5} />
                  <Line dataKey="p95_cpu" name="p95" stroke={t.s2} dot={false} strokeWidth={1.5} />
                  <Line dataKey="avg_cpu" name="average" stroke={t.s1} dot={false} strokeWidth={2} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div>
            <h3 style={{ marginBottom: 6 }}>What each strategy would do</h3>
            <table className="ledger">
              <thead><tr><th>Strategy</th><th>Change</th><th className="num">Saving / mo</th><th className="num">Risk</th></tr></thead>
              <tbody>
                {(["S1", "S2", "S3"] as const).map((s) => {
                  const r = d.recommendations.find((x) => x.strategy === s);
                  return (
                    <tr key={s}><td>{s}</td>
                      <td className="muted">{!r ? "No change" : s === "S3" ? "Stop nights and weekends" : `${r.current_type} → ${r.recommended}`}</td>
                      <td className="num saving-text">{r ? money(r.saving, true) : "-"}</td>
                      <td className="num">{r ? <RiskTag value={r.risk} /> : "-"}</td></tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Sheet>
  );
}
