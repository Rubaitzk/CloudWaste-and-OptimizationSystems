import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, keepPreviousData } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { api, type SandboxResult } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { count, money, pct } from "../lib/format";
import { Button, Empty, ErrorNote, Figure, RiskTag, Sheet, Skeleton, useTokens } from "../components/ui";

type Sizing = "S1" | "S2" | "none";
const ENVS = [{ id: "production", label: "Production" }, { id: "dev/test", label: "Dev/test" }];
const SLIDERS: { key: string; label: string; min: number; max: number; step: number; unit: string; hint: string }[] = [
  { key: "s2_headroom", label: "S2 headroom", min: 1, max: 2, step: 0.05, unit: "x", hint: "Size to p95 load times this factor. Higher is safer and saves less." },
  { key: "s1_guard", label: "S1 guard", min: 60, max: 95, step: 1, unit: " %", hint: "S1 steps down one size only if the projected peak stays under this." },
  { key: "idle_avg", label: "Idle: average CPU under", min: 1, max: 20, step: 0.5, unit: " %", hint: "Below this average a VM counts as idle." },
  { key: "over_avg", label: "Oversized: average CPU under", min: 10, max: 60, step: 1, unit: " %", hint: "Below this average (and low memory) a VM counts as oversized." },
  { key: "s3_off_peak", label: "S3: off-hours peak under", min: 5, max: 40, step: 1, unit: " %", hint: "Schedule dev/test off only if nights and weekends stay under this peak." },
];

function useDebounced<T>(v: T, ms: number): T {
  const [d, setD] = useState(v);
  useEffect(() => { const h = setTimeout(() => setD(v), ms); return () => clearTimeout(h); }, [v, ms]);
  return d;
}

export default function Sandbox() {
  const { me } = useAuth();
  const t = useTokens(["s1", "s2", "s3", "s4", "primary", "rule", "ink-3", "ink", "sheet"]);
  const [sizing, setSizing] = useState<Sizing>("S2");
  const [schedule, setSchedule] = useState(true);
  const [envs, setEnvs] = useState<string[]>(["production", "dev/test"]);
  const [tv, setTv] = useState<Record<string, number>>({});
  const [exclude, setExclude] = useState<string[]>([]);

  const body = useMemo(() => ({ thresholds: tv, sizing, schedule, envs: envs.length === ENVS.length ? null : envs, exclude, frontier: true }), [tv, sizing, schedule, envs, exclude]);
  const dbody = useDebounced(body, 250);
  const q = useQuery({ queryKey: ["sandbox", dbody], queryFn: () => api.post<SandboxResult>("/v1/sandbox", dbody), placeholderData: keepPreviousData });
  const confirm = useMutation({ mutationFn: () => api.post<{ queued: boolean }>("/v1/whatif/custom", { thresholds: tv, sizing, schedule, envs: body.envs, exclude }) });
  const d = q.data;
  const stale = body !== dbody || q.isFetching;

  const val = (k: string) => tv[k] ?? d?.config[k];
  const toggleEnv = (e: string) => setEnvs((x) => (x.includes(e) ? x.filter((y) => y !== e) : [...x, e]));
  const toggleEx = (id: string) => setExclude((x) => (x.includes(id) ? x.filter((y) => y !== id) : [...x, id]));

  const frontier = useMemo(() => {
    const groups: Record<string, { risk: number; saving: number; value: number }[]> = {};
    (d?.frontier ?? []).forEach((p) => { (groups[p.param] ??= []).push({ risk: p.risk_pct, saving: p.saving_pct, value: p.value }); });
    return groups;
  }, [d?.frontier]);
  const colours = [t.s1, t.s2, t.s3, t.s4];
  const rows = (d?.vms ?? []).filter((v) => v.changed || v.excluded);
  const s = d?.summary;

  if (q.error && !d) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  return (
    <>
      <p className="lead">Move the controls and the plan is recalculated from the stored per-VM percentiles. Every saving is shown next to the performance risk it brings. This is an estimate; confirm it with a full what-if before acting.</p>
      <div className="sandbox">
        <aside className="sheet sandbox-controls" aria-label="Sandbox controls">
          <div className="sheet-body" style={{ display: "grid", gap: 18 }}>
            <div className="field">
              <label id="lbl-sizing">Sizing strategy</label>
              <div className="segmented" role="group" aria-labelledby="lbl-sizing">
                {([["S1", "S1 one size down"], ["S2", "S2 fit p95"], ["none", "None"]] as const).map(([v, l]) => (
                  <button key={v} type="button" aria-pressed={sizing === v} onClick={() => setSizing(v)}>{l}</button>
                ))}
              </div>
            </div>
            <label className="check"><input type="checkbox" checked={schedule} onChange={(e) => setSchedule(e.target.checked)} />
              <span><strong>S3 schedule</strong><span className="hint">Stop dev/test VMs at nights and weekends.</span></span></label>
            <fieldset className="field fieldset">
              <legend>Environments included</legend>
              <div className="filters">
                {ENVS.map((e) => (
                  <label key={e.id} className="check inline"><input type="checkbox" checked={envs.includes(e.id)} onChange={() => toggleEnv(e.id)} />{e.label}</label>
                ))}
              </div>
            </fieldset>
            {SLIDERS.map((sl) => (
              <div className="field" key={sl.key}>
                <label htmlFor={`sl-${sl.key}`} className="slider-label"><span>{sl.label}</span><span className="num slider-val">{val(sl.key) == null ? "-" : `${Number(val(sl.key)).toFixed(sl.step < 1 ? 2 : 0)}${sl.unit}`}</span></label>
                <input id={`sl-${sl.key}`} type="range" min={sl.min} max={sl.max} step={sl.step} disabled={!d}
                  value={val(sl.key) ?? sl.min} onChange={(e) => setTv((x) => ({ ...x, [sl.key]: Number(e.target.value) }))} />
                <span className="hint">{sl.hint}</span>
              </div>
            ))}
            <div className="filters">
              <Button variant="ghost" onClick={() => { setTv({}); setExclude([]); setSizing("S2"); setSchedule(true); setEnvs(ENVS.map((e) => e.id)); }}>Reset to defaults</Button>
            </div>
          </div>
        </aside>

        <div className="sandbox-out" aria-busy={stale}>
          <section className="statement" aria-label="Plan result">
            <Figure label="Cost before" value={s ? money(s.cost_before) : <Skeleton h={30} w={110} />} sub={s ? `${count(s.vms)} VMs, per month` : ""} />
            <Figure label="Cost after" value={s ? money(s.cost_after) : <Skeleton h={30} w={110} />} sub="per month" />
            <Figure label="Saving" tone="saving" value={s ? money(s.saving) : <Skeleton h={30} w={110} />}
              pair={s ? { label: "risk", value: pct(s.risk_pct, 2) } : undefined} sub={s ? `${pct(s.saving_pct)} of spend` : ""} />
            <Figure label="VMs changed" value={s ? count(s.vms_changed) : <Skeleton h={30} w={60} />} sub={s ? `${count(s.vms_scheduled)} scheduled off-hours` : ""} />
          </section>

          <div className="grid-2-even">
            <Sheet title="Saving against risk" aside={<span>each dot is one setting tried</span>}>
              {!d ? <Skeleton h={240} /> : Object.keys(frontier).length === 0 ? <Empty title="No curve available">Run an analysis first.</Empty> : (
                <>
                  <div style={{ height: 250 }}>
                    <ResponsiveContainer>
                      <ScatterChart margin={{ top: 8, right: 14, left: 0, bottom: 18 }}>
                        <CartesianGrid stroke={t.rule} />
                        <XAxis type="number" dataKey="risk" name="Risk" unit=" %" tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={false} tickLine={false}
                          label={{ value: "Performance risk (% of samples above 85 %)", position: "insideBottom", offset: -10, fill: t["ink-3"], fontSize: 12 }} />
                        <YAxis type="number" dataKey="saving" name="Saving" unit=" %" tick={{ fill: t["ink-3"], fontSize: 12 }} axisLine={false} tickLine={false} width={52} />
                        <ZAxis range={[36, 36]} />
                        <Tooltip cursor={{ stroke: t["ink-3"], strokeDasharray: "3 3" }} contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }}
                          formatter={(v, n) => [`${Number(v).toFixed(2)} %`, n]} />
                        {Object.entries(frontier).map(([param, pts], i) => (
                          <Scatter key={param} name={param} data={pts} fill={colours[i % colours.length]} fillOpacity={0.7} />
                        ))}
                        {s && <Scatter name="Current settings" data={[{ risk: s.risk_pct, saving: s.saving_pct }]} fill={t.ink} stroke={t.primary} strokeWidth={3} shape="diamond" />}
                      </ScatterChart>
                    </ResponsiveContainer>
                  </div>
                  <ul className="legend">
                    {Object.keys(frontier).map((p, i) => <li key={p}><span className="dot" style={{ background: colours[i % colours.length] }} />{p}</li>)}
                    <li><span className="dot diamond" style={{ background: t.ink }} />current settings</li>
                  </ul>
                </>
              )}
            </Sheet>
            <Sheet title="By environment" pad={false}>
              {!d ? <div className="sheet-body"><Skeleton h={120} /></div> : (
                <table className="ledger">
                  <thead><tr><th>Environment</th><th className="num">VMs</th><th className="num">Before</th><th className="num">After</th><th className="num">Saving</th><th className="num">Risk</th></tr></thead>
                  <tbody>
                    {d.by_env.map((e) => (
                      <tr key={e.env}><td>{e.env}</td><td className="num">{count(e.vms)}</td><td className="num">{money(e.cost_before)}</td><td className="num">{money(e.cost_after)}</td>
                        <td className="num saving-text">{money(e.saving)}</td><td className="num"><RiskTag value={e.risk_pct} /></td></tr>
                    ))}
                    {s && <tr className="total"><td>Total</td><td className="num">{count(s.vms)}</td><td className="num">{money(s.cost_before)}</td><td className="num">{money(s.cost_after)}</td>
                      <td className="num saving-text">{money(s.saving)}</td><td className="num"><RiskTag value={s.risk_pct} /></td></tr>}
                  </tbody>
                </table>
              )}
            </Sheet>
          </div>

          <Sheet title={`${rows.length} VMs in the plan`} aside={<span>tick Exclude to keep a VM as it is</span>} pad={false}>
            {!d ? <div className="sheet-body"><Skeleton h={200} /></div> : rows.length === 0 ? <Empty title="No VM changes with these settings">Loosen a threshold or switch on a strategy.</Empty> : (
              <div className="table-scroll">
                <table className="ledger">
                  <thead><tr><th>VM</th><th>Change</th><th>Scheduled</th><th className="num">Before</th><th className="num">After</th><th className="num">Risk</th><th>Exclude</th></tr></thead>
                  <tbody>
                    {rows.map((v) => (
                      <tr key={v.vm_id} className={v.excluded ? "excluded" : ""}>
                        <td><Link to={`/vms/${encodeURIComponent(v.vm_id)}`} className="vm-id link-plain">{v.vm_id}</Link></td>
                        <td className="muted nowrap">{v.new_type !== v.current_type ? `${v.current_type} → ${v.new_type}` : v.current_type}</td>
                        <td>{v.scheduled ? "nights + weekends" : <span className="muted">-</span>}</td>
                        <td className="num">{money(v.cost_before, true)}</td>
                        <td className="num">{money(v.cost_after, true)}</td>
                        <td className="num"><RiskTag value={v.risk_pct} /></td>
                        <td><input type="checkbox" checked={v.excluded} onChange={() => toggleEx(v.vm_id)} aria-label={`Exclude ${v.vm_id}`} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Sheet>

          <div className="filters sandbox-foot">
            {can(me?.role, "whatif") && <Button variant="primary" busy={confirm.isPending} onClick={() => confirm.mutate()}>Confirm with a full what-if</Button>}
            {confirm.isSuccess && <span>Queued. <Link to="/whatif" className="link">See the result in What-if</Link></span>}
            {confirm.error && <ErrorNote error={confirm.error} />}
            {d && <span className="note">{d.note} Calculated in {d.ms} ms.</span>}
          </div>
        </div>
      </div>
    </>
  );
}
