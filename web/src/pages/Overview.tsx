import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, type Overview as O } from "../lib/api";
import { ago, CLASS_ORDER, count, money, pct } from "../lib/format";
import { ClassTag, Empty, ErrorNote, Figure, RiskTag, Sheet, Skeleton, useTokens } from "../components/ui";

export default function Overview() {
  const q = useQuery({ queryKey: ["overview"], queryFn: () => api.get<O>("/v1/overview"), refetchInterval: 15000 });
  const t = useTokens(["s1", "s2", "rule", "ink-3", "sheet"]);
  const nav = useNavigate();
  if (q.error) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  const d = q.data;
  const vms = d?.classification.reduce((a, c) => a + c.vms, 0) ?? 0;
  const best = d?.best_combined;
  const rows = CLASS_ORDER.map((k) => d?.classification.find((c) => c.classification === k) ?? { classification: k, vms: 0, cost: 0 });

  return (
    <>
      <section className="statement" aria-label="This month">
        <Figure label="Monthly compute spend" value={d ? money(d.monthly_spend) : <Skeleton h={30} w={120} />} sub={d ? `${count(vms)} VMs, on-demand list prices` : ""} />
        <Figure label="Spent on idle and oversized VMs" value={d ? money(d.waste_cost) : <Skeleton h={30} w={110} />}
          sub={d && d.monthly_spend ? `${pct((100 * d.waste_cost) / d.monthly_spend)} of the bill` : ""} />
        <Figure label="Achievable saving (S2 + S3)" tone="saving"
          value={best ? money(best.saving) : d ? "-" : <Skeleton h={30} w={110} />}
          pair={best ? { label: "risk", value: pct(best.risk_pct, 2) } : undefined}
          sub={best ? `${pct(best.saving_pct)} of spend, ${best.vms_changed} VMs changed` : "Waiting for the first analysis"} />
        <Figure label="Collector and analysis" value={d ? ago(d.last_ingest_at) : <Skeleton h={30} w={90} />}
          sub={d ? `last analysis ${ago(d.last_analysis_at)} · ${d.open_alerts} open alerts` : ""} />
      </section>

      <div className="grid-2">
        <Sheet title="Where the money goes" aside={<span>by classification, per month</span>} pad={false}>
          <table className="ledger">
            <thead><tr><th>Classification</th><th className="num">VMs</th><th className="num">Monthly cost</th><th className="num">Share</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.classification} className="clickable" onClick={() => nav(`/vms?class=${r.classification}`)}>
                  <td><ClassTag value={r.classification} /></td>
                  <td className="num">{count(r.vms)}</td>
                  <td className="num">{money(r.cost)}</td>
                  <td className="num muted">{d && d.monthly_spend ? pct((100 * r.cost) / d.monthly_spend) : "-"}</td>
                </tr>
              ))}
              <tr className="total"><td>Total</td><td className="num">{count(vms)}</td><td className="num">{money(d?.monthly_spend)}</td><td className="num">100.0 %</td></tr>
            </tbody>
          </table>
          <div className="sheet-body" style={{ paddingTop: 4 }}>
            <p className="note">Idle: average CPU under 5 % and never above 10 % for 7 days. Oversized: average under 30 % and memory never above 50 % for 14 days. Too small: more than 2 % of samples above 85 %.</p>
          </div>
        </Sheet>

        <Sheet title="Biggest single savings" aside={<Link to="/sandbox" className="link">Open savings sandbox <ArrowRight size={13} style={{ verticalAlign: -2 }} /></Link>} pad={false}>
          {!d ? <div className="sheet-body"><Skeleton h={160} /></div> : d.top.length === 0 ? <Empty title="No savings found yet">They appear after the first analysis.</Empty> : (
            <table className="ledger">
              <thead><tr><th>VM</th><th>Best change</th><th className="num">Saving / mo</th><th className="num">Risk</th></tr></thead>
              <tbody>
                {d.top.map((r) => (
                  <tr key={r.vm_id} className="clickable" onClick={() => nav(`/vms/${encodeURIComponent(r.vm_id)}`)}>
                    <td><span className="vm-id">{r.vm_id}</span></td>
                    <td className="muted">{r.strategy === "S3" ? "S3 stop nights and weekends" : `${r.strategy} ${r.current_type} → ${r.recommended}`}</td>
                    <td className="num saving-text">{money(r.saving)}</td>
                    <td className="num"><RiskTag value={r.risk} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Sheet>
      </div>

      <div className="grid-2">
        <Sheet title="Fleet utilisation, last 14 days" aside={<span>daily average and p95 CPU across all VMs (hourly roll-ups)</span>}>
          {!d ? <Skeleton h={220} /> : d.trend.length === 0 ? <Empty title="No roll-ups yet">Hourly roll-ups are built for finished days.</Empty> : (
            <div style={{ height: 230 }}>
              <ResponsiveContainer>
                <AreaChart data={d.trend.map((p) => ({ ...p, day: new Date(p.day).toLocaleDateString("en-GB", { day: "2-digit", month: "short" }) }))} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid stroke={t.rule} vertical={false} />
                  <XAxis dataKey="day" tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={false} tickLine={false} minTickGap={24} />
                  <YAxis tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={false} tickLine={false} unit=" %" width={52} />
                  <Tooltip contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }} formatter={(v) => `${Number(v).toFixed(1)} %`} />
                  <Area type="monotone" dataKey="p95_cpu" name="p95 CPU" stroke={t.s2} fill={t.s2} fillOpacity={0.08} strokeWidth={2} />
                  <Area type="monotone" dataKey="avg_cpu" name="Average CPU" stroke={t.s1} fill={t.s1} fillOpacity={0.12} strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Sheet>
        <Sheet title="The three strategies" aside={<span>planned by the last analysis</span>} pad={false}>
          <table className="ledger">
            <thead><tr><th>Strategy</th><th className="num">VMs</th><th className="num">Saving / mo</th><th className="num">Avg risk</th></tr></thead>
            <tbody>
              {(["S1", "S2", "S3"] as const).map((s) => {
                const r = d?.strategies.find((x) => x.strategy === s);
                const name = { S1: "S1 one size down, guarded", S2: "S2 fit p95 + 20 % headroom", S3: "S3 stop dev/test off-hours" }[s];
                return (
                  <tr key={s}><td>{name}</td><td className="num">{count(r?.vms ?? 0)}</td><td className="num saving-text">{money(r?.saving ?? 0)}</td>
                    <td className="num"><RiskTag value={r?.risk ?? 0} /></td></tr>
                );
              })}
            </tbody>
          </table>
          <div className="sheet-body" style={{ paddingTop: 4 }}><p className="note">Combine a sizing strategy with S3 and tune every threshold in the savings sandbox.</p></div>
        </Sheet>
      </div>
      <p className="note">Prices: AWS us-east-1 on-demand list prices, verified against AWS price data on 21 Dec 2026.</p>
    </>
  );
}
