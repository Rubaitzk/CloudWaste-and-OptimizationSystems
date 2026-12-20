import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { count, money } from "../lib/format";
import { Button, Empty, ErrorNote, Figure, Sheet, Skeleton, useTokens } from "../components/ui";

type Usage = {
  month: string; plan: string; monitored_vms: number; monitored_vms_source: string; whatif_runs: number;
  daily_snapshots: { effective_date: string; qty: number }[];
  invoice: { plan: string; monitored_vms: number; whatif_runs: number; base_usd: number; included_runs: number; extra_runs: number; extra_runs_usd: number; total_usd: number };
};
const PLANS = [["community", "Community"], ["starter", "Starter"], ["growth", "Growth"], ["enterprise", "Enterprise"]] as const;

export default function Billing() {
  const { me, refresh } = useAuth();
  const qc = useQueryClient();
  const t = useTokens(["s1", "rule", "ink-3", "sheet"]);
  const q = useQuery({ queryKey: ["usage"], queryFn: () => api.get<Usage>("/v1/usage"), retry: false });
  const [plan, setPlan] = useState<string | null>(null);
  const change = useMutation({
    mutationFn: (p: string) => api.post("/v1/tenant/plan", { plan: p }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["usage"] }); qc.invalidateQueries({ queryKey: ["prices"] }); refresh(); },
  });

  if (q.error) {
    const forbidden = q.error instanceof ApiError && q.error.status === 403;
    return forbidden ? <Sheet><Empty title="Billing is not available to your role">Ask an admin or a billing user to open this page.</Empty></Sheet> : <ErrorNote error={q.error} retry={() => q.refetch()} />;
  }
  const d = q.data;
  const inv = d?.invoice;
  const snaps = (d?.daily_snapshots ?? []).map((s) => ({ day: new Date(s.effective_date).toLocaleDateString("en-GB", { day: "2-digit", month: "short" }), qty: s.qty }));
  const axis = { fill: t["ink-3"], fontSize: 12 };
  const chosen = plan ?? d?.plan ?? "community";

  return (
    <>
      <section className="statement" aria-label="This month">
        <Figure label="Month" value={d ? d.month : <Skeleton h={30} w={90} />} sub="usage is metered per calendar month" />
        <Figure label="Plan" value={d ? (PLANS.find((p) => p[0] === d.plan)?.[1] ?? d.plan) : <Skeleton h={30} w={100} />} />
        <Figure label="Monitored VMs" value={d ? count(d.monitored_vms) : <Skeleton h={30} w={60} />} sub={d ? (d.monitored_vms_source === "daily_snapshots" ? "highest daily snapshot" : "current inventory (no snapshots yet)") : ""} />
        <Figure label="Invoice so far" value={inv ? money(inv.total_usd, true) : <Skeleton h={30} w={100} />} sub={d ? `${d.whatif_runs} what-if runs` : ""} />
      </section>

      <div className="grid-2">
        <Sheet title="Invoice" aside={<span>{d?.month}</span>} pad={false}>
          {!inv ? <div className="sheet-body"><Skeleton h={180} /></div> : (
            <table className="ledger">
              <thead><tr><th>Line</th><th className="num">Quantity</th><th className="num">Amount</th></tr></thead>
              <tbody>
                <tr><td>Subscription, {inv.plan} plan</td><td className="num">{count(inv.monitored_vms)} VMs</td><td className="num">{money(inv.base_usd, true)}</td></tr>
                <tr><td>What-if runs included in the plan</td><td className="num">{inv.included_runs}</td><td className="num muted">{money(0, true)}</td></tr>
                <tr><td>Extra what-if runs, $0.50 each</td><td className="num">{inv.extra_runs} of {inv.whatif_runs} used</td><td className="num">{money(inv.extra_runs_usd, true)}</td></tr>
                <tr className="total"><td>Total</td><td /><td className="num">{money(inv.total_usd, true)}</td></tr>
              </tbody>
            </table>
          )}
          <div className="sheet-body" style={{ paddingTop: 4 }}><p className="note">Simulated tenant: no money changes hands. Prices follow the Assignment 2 plan table.</p></div>
        </Sheet>

        <Sheet title="Monitored VMs per day" aside={<span>daily snapshots</span>}>
          {!d ? <Skeleton h={200} /> : snaps.length === 0 ? <Empty title="No daily snapshots yet">The meter records the VM count once a day. Until then the invoice uses the current inventory.</Empty> : (
            <div style={{ height: 220 }}>
              <ResponsiveContainer>
                <AreaChart data={snaps} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid stroke={t.rule} vertical={false} />
                  <XAxis dataKey="day" tick={axis} axisLine={false} tickLine={false} minTickGap={24} />
                  <YAxis tick={axis} axisLine={false} tickLine={false} width={40} allowDecimals={false} domain={[0, "auto"]} />
                  <Tooltip contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }} />
                  <Area type="stepAfter" dataKey="qty" name="VMs" stroke={t.s1} fill={t.s1} fillOpacity={0.12} strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Sheet>
      </div>

      {can(me?.role, "manage") && (
        <Sheet title="Change plan">
          <div className="form-grid" style={{ maxWidth: 520 }}>
            <div className="field">
              <label htmlFor="plan-sel">Plan</label>
              <select id="plan-sel" className="select" value={chosen} onChange={(e) => setPlan(e.target.value)}>
                {PLANS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
            <Button variant="primary" busy={change.isPending} disabled={chosen === d?.plan} onClick={() => change.mutate(chosen, { onSuccess: () => setPlan(null) })}>Switch plan</Button>
          </div>
          {change.error && <ErrorNote error={change.error} />}
          {change.isSuccess && <p className="note">Plan updated. The invoice above is recalculated.</p>}
          <p className="note">Each plan has a VM range; see the Prices page for what each would cost for your fleet.</p>
        </Sheet>
      )}
    </>
  );
}
