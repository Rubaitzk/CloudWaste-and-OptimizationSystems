import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { count, money, pct } from "../lib/format";
import { Button, Empty, ErrorNote, Figure, RiskTag, Sheet, Skeleton, useTokens } from "../components/ui";

type Run = {
  id: number; strategy: string; cost_before: number | string | null; cost_after: number | string | null;
  avg_cpu_before: number | null; avg_cpu_after: number | null; avg_cpu_p95_before: number | null; avg_cpu_p95_after: number | null;
  perf_risk_before_pct: number | null; perf_risk_after_pct: number | null; saturated_before_pct: number | null; saturated_after_pct: number | null;
  vms_changed: number | null; duration_ms: number | null; simulation_mode: string; notes: string | null;
  config: { sizing?: string; schedule?: boolean; envs?: string[] | null; exclude?: string[]; thresholds?: Record<string, number> } | null;
  created_at: string;
};
const n = (v: unknown) => (v == null ? null : Number(v));
const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
const STRATS = [["S1", "S1 one size down"], ["S2", "S2 fit p95"], ["S3", "S3 stop off-hours"]] as const;

function Mode({ mode }: { mode: string }) {
  const sim = mode === "resimulated" || mode === "re-simulated" || mode === "resimulation";
  return <span className={`badge ${sim ? "badge-good" : "badge-warn"}`} title={sim ? "Same demand replayed on the new sizes" : "The simulation could not run; numbers are replayed from stored statistics"}>{sim ? "re-simulated" : "replay fallback"}</span>;
}

function describe(r: Run): string {
  if (r.strategy !== "custom") return r.strategy;
  const c = r.config ?? {};
  const parts = [`sizing ${c.sizing ?? "S2"}`, c.schedule === false ? "no schedule" : "S3 schedule"];
  if (c.envs?.length) parts.push(c.envs.join(" + "));
  if (c.exclude?.length) parts.push(`${c.exclude.length} excluded`);
  const th = Object.entries(c.thresholds ?? {});
  if (th.length) parts.push(th.map(([k, v]) => `${k} ${v}`).join(", "));
  return `custom: ${parts.join(", ")}`;
}

export default function WhatIf() {
  const { me } = useAuth();
  const qc = useQueryClient();
  const t = useTokens(["ink-3", "primary", "rule", "sheet"]);
  const [pending, setPending] = useState<{ count: number } | null>(null);
  const q = useQuery({
    queryKey: ["whatif"], queryFn: () => api.get<Run[]>("/v1/whatif"),
    refetchInterval: () => (pending ? 3000 : false),
  });
  const run = useMutation({
    mutationFn: (strategy: string) => api.post("/v1/whatif", { strategy }),
    onSuccess: () => { setPending({ count: q.data?.length ?? 0 }); qc.invalidateQueries({ queryKey: ["whatif"] }); },
  });
  // a pending run is finished when a new row appears
  if (pending && q.data && q.data.length > pending.count) setPending(null);

  if (q.error) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  const runs = q.data;
  const latest = runs?.[0];
  const canRun = can(me?.role, "whatif");

  const cost = latest ? [{ name: "Monthly cost", before: n(latest.cost_before), after: n(latest.cost_after) }] : [];
  const perf = latest ? [
    { name: "Avg CPU", before: n(latest.avg_cpu_before), after: n(latest.avg_cpu_after) },
    { name: "p95 CPU", before: n(latest.avg_cpu_p95_before), after: n(latest.avg_cpu_p95_after) },
    { name: "Risk", before: n(latest.perf_risk_before_pct), after: n(latest.perf_risk_after_pct) },
    { name: "Saturated", before: n(latest.saturated_before_pct), after: n(latest.saturated_after_pct) },
  ] : [];
  const cb = n(latest?.cost_before), ca = n(latest?.cost_after);
  const saving = cb != null && ca != null ? cb - ca : null;
  const axis = { fill: t["ink-3"], fontSize: 12 };
  const tip = { background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 };

  return (
    <>
      <p className="lead">A what-if re-runs the simulation with the recommended sizes: the same demand on new capacity, then measures utilisation, saturation and risk. Before and after use the same scale.</p>
      <Sheet title="Run a what-if" aside={pending ? <span className="live">Running, checking every 3 s</span> : undefined}>
        {canRun ? (
          <div className="filters">
            {STRATS.map(([s, l]) => <Button key={s} busy={run.isPending || !!pending} onClick={() => run.mutate(s)}>{l}</Button>)}
            <Link to="/sandbox" className="link">Or design a custom plan in the sandbox</Link>
          </div>
        ) : <p className="muted">Your role can view results but not start runs. Ask an admin or analyst.</p>}
        {run.error && <ErrorNote error={run.error} />}
      </Sheet>

      {!runs ? <Sheet><Skeleton h={260} /></Sheet> : !latest ? (
        <Sheet><Empty title="No what-if has been run yet">Run S1, S2 or S3 above, or confirm a plan from the savings sandbox. Results show up here within a minute.</Empty></Sheet>
      ) : (
        <>
          <section className="statement" aria-label="Latest run">
            <Figure label="Cost before" value={money(cb)} sub={`${describe(latest)}, ${when(latest.created_at)}`} />
            <Figure label="Cost after" value={money(ca)} sub={`${count(latest.vms_changed)} VMs changed`} />
            <Figure label="Saving" tone="saving" value={saving == null ? "-" : money(saving)}
              pair={latest.perf_risk_after_pct != null ? { label: "risk after", value: pct(latest.perf_risk_after_pct, 2) } : undefined}
              sub={cb ? `${pct(saving == null ? null : (100 * saving) / cb)} of spend` : ""} />
            <Figure label="Method" value={<Mode mode={latest.simulation_mode} />} sub={latest.duration_ms != null ? `took ${(latest.duration_ms / 1000).toFixed(1)} s` : ""} />
          </section>

          <div className="grid-2-even">
            <Sheet title="Cost, before and after" aside={<span>US dollars per month</span>}>
              <div style={{ height: 240 }}>
                <ResponsiveContainer>
                  <BarChart data={cost} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke={t.rule} vertical={false} />
                    <XAxis dataKey="name" tick={axis} axisLine={false} tickLine={false} />
                    <YAxis tick={axis} axisLine={false} tickLine={false} width={64} tickFormatter={(v) => money(Number(v))} domain={[0, "auto"]} />
                    <Tooltip contentStyle={tip} formatter={(v) => money(Number(v), true)} />
                    <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="before" name="Before" fill={t["ink-3"]} radius={[3, 3, 0, 0]} />
                    <Bar dataKey="after" name="After" fill={t.primary} radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Sheet>
            <Sheet title="Load and risk, before and after" aside={<span>percent</span>}>
              <div style={{ height: 240 }}>
                <ResponsiveContainer>
                  <BarChart data={perf} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid stroke={t.rule} vertical={false} />
                    <XAxis dataKey="name" tick={axis} axisLine={false} tickLine={false} />
                    <YAxis tick={axis} axisLine={false} tickLine={false} width={52} unit=" %" domain={[0, "auto"]} />
                    <Tooltip contentStyle={tip} formatter={(v) => `${Number(v).toFixed(2)} %`} />
                    <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="before" name="Before" fill={t["ink-3"]} radius={[3, 3, 0, 0]} />
                    <Bar dataKey="after" name="After" fill={t.primary} radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Sheet>
          </div>
          {latest.notes && <p className="note">{latest.notes}</p>}

          <Sheet title="History" aside={<span>{runs.length} runs, newest first</span>} pad={false}>
            <div className="table-scroll">
              <table className="ledger">
                <thead><tr><th>When</th><th>Plan</th><th>Method</th><th className="num">VMs changed</th><th className="num">Before</th><th className="num">After</th><th className="num">Saving</th><th className="num">Risk after</th></tr></thead>
                <tbody>
                  {runs.map((r) => {
                    const s = n(r.cost_before) != null && n(r.cost_after) != null ? Number(r.cost_before) - Number(r.cost_after) : null;
                    return (
                      <tr key={r.id}>
                        <td className="nowrap">{when(r.created_at)}</td>
                        <td className="muted" style={{ maxWidth: 320 }}>{describe(r)}</td>
                        <td><Mode mode={r.simulation_mode} /></td>
                        <td className="num">{count(r.vms_changed)}</td>
                        <td className="num">{money(n(r.cost_before))}</td>
                        <td className="num">{money(n(r.cost_after))}</td>
                        <td className="num saving-text">{s == null ? "-" : money(s)}</td>
                        <td className="num">{r.perf_risk_after_pct == null ? "-" : <RiskTag value={r.perf_risk_after_pct} />}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Sheet>
        </>
      )}
    </>
  );
}
