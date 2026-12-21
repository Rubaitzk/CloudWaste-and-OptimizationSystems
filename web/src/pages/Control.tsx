import { useEffect, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, ApiError, session } from "../lib/api";
import { Button, Empty, ErrorNote, Sheet, Skeleton, useTokens } from "../components/ui";
import "../hood.css";

type Container = { name: string; cpu_pct: number; mem: string; mem_pct: number };
type Status = {
  containers: Record<string, Container[]>; load: { running: boolean; level: string | null; started: string | null };
  autoscaler: { running: boolean }; update: { status: string; version?: string; steps?: { service: string; step: number; seconds: number }[]; seconds?: number; error?: string };
};
type Row = Record<string, string>;
type Ev = { timestamp: string; event: string; service: string; value: string; old: string; new: string; reason: string; seconds_to_serving: string };

export default function Control() {
  const [hasToken, setHasToken] = useState(!!session.admin());
  if (!hasToken) return <TokenForm onDone={() => setHasToken(true)} />;
  return <Room onBadToken={() => { session.setAdmin(null); setHasToken(false); }} />;
}

function TokenForm({ onDone }: { onDone: () => void }) {
  const [tok, setTok] = useState("");
  const submit = (e: FormEvent) => { e.preventDefault(); session.setAdmin(tok.trim()); onDone(); };
  return (
    <Sheet title="Operator access">
      <form onSubmit={submit} style={{ display: "grid", gap: 12, maxWidth: 520 }}>
        <p className="lead">The control room starts real load and scales real containers on this laptop, so it needs the operator token
          (<code>ADMIN_TOKEN</code> in the project's <code>.env</code>). It also needs the control service running: <code>python host/control/control.py</code>.</p>
        <div className="field"><label htmlFor="tok">Operator token</label><input id="tok" type="password" className="input" value={tok} onChange={(e) => setTok(e.target.value)} required /></div>
        <Button type="submit" variant="primary">Open the control room</Button>
      </form>
    </Sheet>
  );
}

function Room({ onBadToken }: { onBadToken: () => void }) {
  const qc = useQueryClient();
  const t = useTokens(["s1", "s2", "s3", "s4", "rule", "ink-3", "sheet", "critical"]);
  const st = useQuery({ queryKey: ["ctl-status"], queryFn: () => api.control<Status>("/control/status"), refetchInterval: 3000 });
  const ts = useQuery({ queryKey: ["ctl-ts"], queryFn: () => api.control<{ rows: Row[] }>("/control/timeseries?rows=150"), refetchInterval: 3000 });
  const ev = useQuery({ queryKey: ["ctl-ev"], queryFn: () => api.control<{ rows: Ev[] }>("/control/events?rows=25"), refetchInterval: 3000 });
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [confirmKill, setConfirmKill] = useState<string | null>(null);

  const rejected = st.error instanceof ApiError && st.error.status === 403;
  useEffect(() => { if (rejected) onBadToken(); }, [rejected, onBadToken]);
  const act = async (key: string, path: string, body: unknown) => {
    setBusy(key); setErr(null);
    try { await api.control(path, body); qc.invalidateQueries(); } catch (x) { setErr(x); } finally { setBusy(null); }
  };
  const s = st.data;
  const n = (svc: string) => s?.containers[svc]?.length ?? 0;
  const rows = (ts.data?.rows ?? []).map((r) => ({ t: Number(r.t_s), api: +r.api, worker: +r.worker, queue: +r.queue_length,
    p95: r.ingest_p95_ms ? +r.ingest_p95_ms : null, cost: +r.est_cost_usd_per_hour, phase: r.phase }));
  const chart = (key: "queue" | "p95" | "cost", color: string, unit: string) => (
    <div style={{ height: 150 }}>
      <ResponsiveContainer>
        <LineChart data={rows} margin={{ top: 4, right: 6, left: -10, bottom: 0 }}>
          <CartesianGrid stroke={t.rule} vertical={false} />
          <XAxis dataKey="t" tick={{ fill: t["ink-3"], fontSize: 11 }} axisLine={false} tickLine={false} unit="s" minTickGap={40} />
          <YAxis tick={{ fill: t["ink-3"], fontSize: 11 }} axisLine={false} tickLine={false} width={68} unit={unit} />
          <Tooltip contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }} />
          <Line dataKey={key} stroke={color} dot={false} strokeWidth={2} isAnimationActive={false} connectNulls />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );

  return (
    <>
      <Sheet title="Drive the system" aside={<span>runs on this laptop only · every action is real</span>}>
        {st.error ? <ErrorNote error={st.error instanceof ApiError && st.error.status >= 500 ? "Control service not reachable - start it with: python host/control/control.py" : st.error} retry={() => st.refetch()} /> : !s ? <Skeleton h={90} /> : (
          <div style={{ display: "grid", gap: 14 }}>
            <div className="control-status">
              <span className={`pill ${s.load.running ? "on" : ""}`}>Load: {s.load.running ? s.load.level : "off"}</span>
              <span className={`pill ${s.autoscaler.running ? "on" : ""}`}>Autoscaler: {s.autoscaler.running ? "on (experiment mode, times / 10)" : "off"}</span>
              <span className="pill on">API copies: {n("api")}</span>
              <span className="pill on">Workers: {n("worker")}</span>
              <span className={`pill ${s.update.status === "running" ? "on" : ""}`}>Update: {s.update.status}{s.update.version ? ` (v${s.update.version})` : ""}</span>
            </div>
            <div className="control-bar">
              <span className="muted">Load</span>
              {(["low", "normal", "peak", "ramp"] as const).map((l) => (
                <Button key={l} busy={busy === l} variant={s.load.level === l && s.load.running ? "primary" : "secondary"}
                  onClick={() => act(l, "/control/load", { level: l, minutes: 10 })}>
                  {{ low: "Low (350 VMs)", normal: "Normal (1,500)", peak: "Peak (5,000)", ramp: "Full ramp" }[l]}
                </Button>
              ))}
              <Button busy={busy === "stop"} onClick={() => act("stop", "/control/load", { level: "stop" })} disabled={!s.load.running}>Stop load</Button>
              <span className="muted" style={{ marginLeft: 12 }}>Autoscaler</span>
              <Button busy={busy === "as"} variant={s.autoscaler.running ? "primary" : "secondary"} onClick={() => act("as", "/control/autoscaler", { on: !s.autoscaler.running })}>
                {s.autoscaler.running ? "Turn off" : "Turn on"}
              </Button>
            </div>
            <div className="control-bar">
              {(["api", "worker"] as const).map((svc) => (
                <span key={svc} className="stepper">
                  <span className="muted">{svc === "api" ? "API copies" : "Workers"}</span>
                  <Button aria-label={`Fewer ${svc}`} onClick={() => act(svc + "-", "/control/scale", { service: svc, replicas: n(svc) - 1 })} disabled={n(svc) <= 1}>-</Button>
                  <b>{n(svc)}</b>
                  <Button aria-label={`More ${svc}`} onClick={() => act(svc + "+", "/control/scale", { service: svc, replicas: n(svc) + 1 })} disabled={n(svc) >= (svc === "api" ? 6 : 10)}>+</Button>
                </span>
              ))}
              {(["api", "worker"] as const).map((svc) => confirmKill === svc ? (
                <span key={svc} className="control-bar">
                  <span>Kill one {svc} container?</span>
                  <Button variant="danger" busy={busy === "kill"} onClick={() => { setConfirmKill(null); act("kill", "/control/kill", { service: svc }); }}>Yes, kill it</Button>
                  <Button variant="ghost" onClick={() => setConfirmKill(null)}>Cancel</Button>
                </span>
              ) : (
                <Button key={svc} variant="danger" onClick={() => setConfirmKill(svc)} disabled={n(svc) < 2}>Kill one {svc === "api" ? "API copy" : "worker"}</Button>
              ))}
            </div>
            <div className="control-bar">
              <span className="muted">Software update</span>
              <Button busy={busy === "up"} disabled={s.update.status === "running"} onClick={() => act("up", "/control/rolling-update", { version: "1.1", s2_headroom: 1.25 })}>Rolling update to v1.1 (S2 headroom 1.25)</Button>
              <Button busy={busy === "rb"} disabled={s.update.status === "running"} onClick={() => act("rb", "/control/rolling-update", { version: "1.0", s2_headroom: 1.2 })}>Roll back to v1.0</Button>
              {s.update.steps && s.update.steps.length > 0 && <span className="note">{s.update.steps.length} containers replaced one at a time{s.update.seconds ? ` in ${s.update.seconds} s` : ""}{s.update.error ? ` - ${s.update.error}` : ""}</span>}
            </div>
            {err != null && <ErrorNote error={err} />}
          </div>
        )}
      </Sheet>

      <Sheet title="What the system is doing" aside={<span>{rows.length ? `${ts.data?.rows.length} samples, every 5 s · load generator time compression 60x` : "start a load level to see live charts"}</span>}>
        {rows.length === 0 ? <Empty title="No load running yet">Press Low, Normal, Peak or Full ramp. Tenants are created and their collectors start within about a minute.</Empty> : (
          <div className="multiples">
            <div className="multiple"><h3>Containers (API, workers)</h3>
              <div style={{ height: 150 }}>
                <ResponsiveContainer>
                  <LineChart data={rows} margin={{ top: 4, right: 6, left: -10, bottom: 0 }}>
                    <CartesianGrid stroke={t.rule} vertical={false} />
                    <XAxis dataKey="t" tick={{ fill: t["ink-3"], fontSize: 11 }} axisLine={false} tickLine={false} unit="s" minTickGap={40} />
                    <YAxis allowDecimals={false} tick={{ fill: t["ink-3"], fontSize: 11 }} axisLine={false} tickLine={false} width={68} />
                    <Tooltip contentStyle={{ background: t.sheet, border: `1px solid ${t.rule}`, borderRadius: 8, fontSize: 12 }} />
                    <Line type="stepAfter" dataKey="api" name="API" stroke={t.s1} dot={false} strokeWidth={2} isAnimationActive={false} />
                    <Line type="stepAfter" dataKey="worker" name="workers" stroke={t.s3} dot={false} strokeWidth={2} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div className="multiple"><h3>Waiting jobs in the queue</h3>{chart("queue", t.s2, "")}</div>
            <div className="multiple"><h3>Ingest latency p95</h3>{chart("p95", t.s4, " ms")}</div>
            <div className="multiple"><h3>Compute cost-rate if this ran on AWS</h3>{chart("cost", t.s1, " $/h")}</div>
          </div>
        )}
      </Sheet>

      <div className="grid-2">
        <Sheet title="Autoscaler decisions" aside={<span>newest first · results/scaling_events.csv</span>} pad={false}>
          {!ev.data ? <div className="sheet-body"><Skeleton h={160} /></div> : ev.data.rows.length === 0 ? <Empty title="No decisions yet" /> : (
            <div className="table-scroll" style={{ maxHeight: 360 }}>
              <table className="ledger">
                <thead><tr><th>Time (UTC)</th><th>Event</th><th>Service</th><th className="num">Change</th><th>Reason</th></tr></thead>
                <tbody>
                  {ev.data.rows.map((e, i) => (
                    <tr key={e.timestamp + e.event + i}>
                      <td className="mono">{e.timestamp.slice(11, 19)}</td><td>{e.event.replace("_", " ")}</td><td>{e.service}</td>
                      <td className="num">{e.old && e.new ? `${e.old} → ${e.new}` : e.seconds_to_serving ? `${e.seconds_to_serving} s` : ""}</td>
                      <td className="muted">{e.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Sheet>
        <Sheet title="Containers right now" aside={<span>docker stats</span>}>
          {!s ? <Skeleton h={160} /> : (
            <div className="containers">
              {Object.entries(s.containers).flatMap(([svc, cs]) => cs.map((c) => (
                <div className="container-card" key={c.name}>
                  <b title={c.name}>{c.name.replace("cloudwaste-", "")}</b>
                  <span className="muted">{svc} · CPU {c.cpu_pct.toFixed(1)} % · {c.mem}</span>
                  <div className="meter" aria-hidden><span style={{ width: `${Math.min(100, c.mem_pct)}%` }} /></div>
                </div>
              )))}
            </div>
          )}
        </Sheet>
      </div>
    </>
  );
}
