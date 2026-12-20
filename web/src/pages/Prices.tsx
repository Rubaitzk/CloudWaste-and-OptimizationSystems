import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { count, money, pct } from "../lib/format";
import { Empty, ErrorNote, Sheet, Skeleton, useTokens } from "../components/ui";

type Row = { vms: number; cost: number };
type Aws = { instance_type: string; family: string; vcpu: number; mem_gb: number; hourly_usd: number };
type PricesData = {
  catalog: { instance_type: string; vcpu: number; mem_gb: number; hourly_usd: number }[];
  aws: { region?: string; os?: string; pricing?: string; source?: string; published?: string; retrieved?: string; instances: Aws[] };
  by_type: (Row & { instance_type: string })[]; by_env: (Row & { env: string })[]; by_owner: (Row & { owner: string })[];
  monitored_vms: number; plan: string; hours_per_month: number;
  plans: { plan: string; label: string; flat_usd: number; per_vm_usd: number; included_runs: number; min_vms: number; max_vms: number | null; fits: boolean; invoice: { total_usd: number } | null }[];
};
type SortKey = "instance_type" | "vcpu" | "mem_gb" | "hourly" | "month" | "perVcpu";

function Breakdown({ title, rows, label, total }: { title: string; rows: { key: string; vms: number; cost: number }[]; label: string; total: number }) {
  return (
    <Sheet title={title} pad={false}>
      <table className="ledger">
        <thead><tr><th>{label}</th><th className="num">VMs</th><th className="num">$ / month</th><th className="num">Share</th></tr></thead>
        <tbody>
          {rows.map((r) => <tr key={r.key}><td>{r.key}</td><td className="num">{count(r.vms)}</td><td className="num">{money(r.cost)}</td><td className="num muted">{total ? pct((100 * r.cost) / total) : "-"}</td></tr>)}
          <tr className="total"><td>Total</td><td className="num">{count(rows.reduce((a, r) => a + r.vms, 0))}</td><td className="num">{money(total)}</td><td className="num">100.0 %</td></tr>
        </tbody>
      </table>
    </Sheet>
  );
}

export default function Prices() {
  const q = useQuery({ queryKey: ["prices"], queryFn: () => api.get<PricesData>("/v1/prices") });
  const t = useTokens(["primary", "rule", "ink-3", "sheet"]);
  const [family, setFamily] = useState("all");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "hourly", dir: 1 });
  const d = q.data;
  const hpm = d?.hours_per_month ?? 730;

  const aws = d?.aws.instances ?? [];
  const families = useMemo(() => [...new Set(aws.map((a) => a.family))].sort(), [aws]);
  const explorer = useMemo(() => {
    const list = aws.filter((a) => family === "all" || a.family === family).map((a) => ({ ...a, month: a.hourly_usd * hpm, perVcpu: (a.hourly_usd * hpm) / a.vcpu }));
    const key = sort.key === "hourly" ? "hourly_usd" : sort.key;
    return list.sort((a, b) => {
      const x = (a as Record<string, unknown>)[key] as number | string, y = (b as Record<string, unknown>)[key] as number | string;
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
  }, [aws, family, sort, hpm]);

  const alt = useMemo(() => {
    if (!d) return null;
    const rows = d.by_type.map((r) => {
      const cur = d.catalog.find((c) => c.instance_type === r.instance_type);
      if (!cur) return null;
      const same = aws.filter((a) => a.vcpu === cur.vcpu && Math.abs(a.mem_gb - cur.mem_gb) < 0.01);
      const best = same.sort((a, b) => a.hourly_usd - b.hourly_usd)[0];
      const now = r.vms * cur.hourly_usd * hpm;
      const then = best ? r.vms * Math.min(best.hourly_usd, cur.hourly_usd) * hpm : now;
      return { type: r.instance_type, vms: r.vms, now, then, best: best && best.hourly_usd < cur.hourly_usd ? best.instance_type : null };
    }).filter((x): x is NonNullable<typeof x> => !!x);
    return { rows, now: rows.reduce((a, r) => a + r.now, 0), then: rows.reduce((a, r) => a + r.then, 0) };
  }, [d, aws, hpm]);

  if (q.error) return <ErrorNote error={q.error} retry={() => q.refetch()} />;
  if (!d) return <Sheet><Skeleton h={320} /></Sheet>;
  const spend = d.by_type.reduce((a, r) => a + r.cost, 0);
  const cur = d.plans.find((p) => p.plan === d.plan);
  const sub = cur?.invoice?.total_usd ?? null;
  const axis = { fill: t["ink-3"], fontSize: 12 };
  const th = (key: SortKey, label: string, num = true) => (
    <th className={`sortable ${num ? "num" : ""}`} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"} tabIndex={0}
      onClick={() => setSort((s) => ({ key, dir: s.key === key ? ((-s.dir) as 1 | -1) : 1 }))}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSort((s) => ({ key, dir: s.key === key ? ((-s.dir) as 1 | -1) : 1 })); } }}>
      {label}{sort.key === key ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
    </th>
  );

  return (
    <>
      <p className="lead">What the fleet costs today, what AWS charges for each size, and what this service costs against the saving it finds. All prices are on-demand list prices for Linux in {d.aws.region ?? "us-east-1"}; a month is {hpm} hours.</p>

      <div className="grid-2">
        <Sheet title="Spend by instance type" aside={<span>$ per month</span>}>
          {d.by_type.length === 0 ? <Empty title="No VMs yet" /> : (
            <div style={{ height: 250 }}>
              <ResponsiveContainer>
                <BarChart data={d.by_type} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid stroke={t.rule} vertical={false} />
                  <XAxis dataKey="instance_type" tick={axis} axisLine={false} tickLine={false} interval={0} angle={-30} textAnchor="end" height={54} />
                  <YAxis tick={axis} axisLine={false} tickLine={false} width={60} tickFormatter={(v) => money(Number(v))} />
                  <Tooltip contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }} formatter={(v) => money(Number(v), true)} />
                  <Bar dataKey="cost" name="Monthly cost" fill={t.primary} radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Sheet>
        <Breakdown title="By instance type" label="Type" total={spend} rows={d.by_type.map((r) => ({ key: r.instance_type, vms: r.vms, cost: r.cost }))} />
      </div>
      <div className="grid-2-even">
        <Breakdown title="By environment" label="Environment" total={spend} rows={d.by_env.map((r) => ({ key: r.env, vms: r.vms, cost: r.cost }))} />
        <Breakdown title="By owner" label="Owner" total={spend} rows={d.by_owner.map((r) => ({ key: r.owner, vms: r.vms, cost: r.cost }))} />
      </div>

      <Sheet title="AWS price explorer" aside={<span>{d.aws.source ? `${d.aws.source}` : ""}{d.aws.published ? `, published ${new Date(d.aws.published).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })}` : ""}</span>} pad={false}>
        <div className="sheet-body filters" style={{ paddingBottom: 4 }}>
          <label htmlFor="fam" className="note">Family</label>
          <select id="fam" className="select" value={family} onChange={(e) => setFamily(e.target.value)}>
            <option value="all">All families</option>
            {families.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
          <span className="note">{explorer.length} sizes. Click a column to sort.</span>
        </div>
        {explorer.length === 0 ? <Empty title="No price data">The AWS price snapshot is missing.</Empty> : (
          <div className="table-scroll" style={{ maxHeight: 380 }}>
            <table className="ledger">
              <thead><tr>{th("instance_type", "Instance", false)}<th>Family</th>{th("vcpu", "vCPU")}{th("mem_gb", "Memory")}{th("hourly", "$ / hour")}{th("month", "$ / month")}{th("perVcpu", "$ / vCPU-month")}</tr></thead>
              <tbody>
                {explorer.map((a) => (
                  <tr key={a.instance_type}>
                    <td><span className="vm-id">{a.instance_type}</span></td><td className="muted">{a.family}</td>
                    <td className="num">{a.vcpu}</td><td className="num">{a.mem_gb} GB</td>
                    <td className="num">${a.hourly_usd.toFixed(4)}</td><td className="num">{money(a.month, true)}</td><td className="num">{money(a.perVcpu, true)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Sheet>

      <Sheet title="What your fleet would cost on the cheapest same-size family" aside={<span>same vCPU and memory, per month</span>} pad={false}>
        {!alt || alt.rows.length === 0 ? <Empty title="Nothing to compare">No VMs, or their sizes are not in the price list.</Empty> : (
          <>
            <table className="ledger">
              <thead><tr><th>Size</th><th className="num">VMs</th><th className="num">Now</th><th>Cheapest alternative</th><th className="num">Then</th><th className="num">Difference</th></tr></thead>
              <tbody>
                {alt.rows.map((r) => (
                  <tr key={r.type}><td><span className="vm-id">{r.type}</span></td><td className="num">{count(r.vms)}</td><td className="num">{money(r.now)}</td>
                    <td className="muted">{r.best ?? "already cheapest"}</td><td className="num">{money(r.then)}</td>
                    <td className="num saving-text">{r.now - r.then > 0.5 ? money(r.now - r.then) : "-"}</td></tr>
                ))}
                <tr className="total"><td>Total</td><td className="num">{count(alt.rows.reduce((a, r) => a + r.vms, 0))}</td><td className="num">{money(alt.now)}</td><td /><td className="num">{money(alt.then)}</td>
                  <td className="num saving-text">{money(alt.now - alt.then)}</td></tr>
              </tbody>
            </table>
            <div className="sheet-body" style={{ paddingTop: 4 }}><p className="note">A family change also changes CPU generation and may need a migration; treat it as an option to check, not a recommendation. Performance risk for it is not estimated here.</p></div>
          </>
        )}
      </Sheet>

      <Sheet title="Plans and break-even" aside={<span>{count(d.monitored_vms)} monitored VMs</span>} pad={false}>
        <table className="ledger">
          <thead><tr><th>Plan</th><th>Price</th><th className="num">Included what-if runs</th><th>VM range</th><th className="num">Monthly invoice for you</th></tr></thead>
          <tbody>
            {d.plans.map((p) => (
              <tr key={p.plan} className={`${p.plan === d.plan ? "plan-current" : ""} ${p.fits ? "" : "plan-fit-no"}`}>
                <td>{p.label}{p.plan === d.plan && <span className="tag" style={{ marginLeft: 8 }}>current</span>}</td>
                <td>{p.flat_usd ? `${money(p.flat_usd)} flat` : p.per_vm_usd ? `${money(p.per_vm_usd, true)} per VM` : "Free"}</td>
                <td className="num">{p.included_runs}</td>
                <td>{p.max_vms == null ? `${p.min_vms}+` : `${p.min_vms}-${p.max_vms}`}</td>
                <td className="num">{p.invoice ? money(p.invoice.total_usd, true) : <span className="muted">does not fit {d.monitored_vms} VMs</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="sheet-body" style={{ paddingTop: 6 }}>
          {sub != null && spend > 0 ? (
            <p>On the {cur?.label} plan the subscription is {money(sub, true)} a month against a compute bill of {money(spend)}: the tool pays for itself above a <strong>{pct((100 * sub) / spend, 2)}</strong> saving.</p>
          ) : <p className="muted">Break-even needs a plan that fits your fleet and a non-zero monthly spend.</p>}
        </div>
      </Sheet>
    </>
  );
}
