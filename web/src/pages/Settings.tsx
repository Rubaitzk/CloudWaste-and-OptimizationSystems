import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { can, useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import { Button, Empty, ErrorNote, Sheet, Skeleton } from "../components/ui";

type User = { id: number; username: string; role: string; created_at: string };
type Alert = { id: number; kind: string; severity: string; message: string; created_at: string };

export default function Settings() {
  const { me, signOut } = useAuth();
  const manage = can(me?.role, "manage") && !!me?.mfa_enabled;   // managing needs two-step sign-in
  return (
    <>
      <div className="grid-2-even">
        <Sheet title="Your company">
          <table className="ledger"><tbody>
            <tr><td className="muted">Company</td><td>{me?.tenant}</td></tr>
            <tr><td className="muted">Signed in as</td><td>{me?.username} ({me?.role})</td></tr>
            <tr><td className="muted">Plan</td><td>{me?.plan}</td></tr>
            <tr><td className="muted">Time zone (for S3 nights and weekends)</td><td>{me?.timezone}</td></tr>
            <tr><td className="muted">Data</td><td>Simulated fleet, isolated from other companies by row-level security</td></tr>
          </tbody></table>
        </Sheet>
        <Alerts />
      </div>
      <TwoStep />
      {manage ? <Users /> : <Sheet title="Users"><p className="note">{can(me?.role, "manage")
        ? "Turn on two-step sign-in above to manage users, keys and the company."
        : "Only admins manage users, keys and the company."}</p></Sheet>}
      <div className="grid-2-even">
        {can(me?.role, "export") && <Export />}
        {manage && <Keys />}
      </div>
      {manage && <Delete onDone={signOut} />}
    </>
  );
}

function TwoStep() {
  const { me, refresh } = useAuth();
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const run = async (step: () => Promise<void>) => {
    setBusy(true); setErr(null);
    try { await step(); } catch (x) { setErr(x); } finally { setBusy(false); }
  };
  const start = () => run(async () => setSetup(await api.post("/v1/auth/mfa/setup")));
  const confirm = (e: FormEvent) => {
    e.preventDefault();
    run(async () => { await api.post("/v1/auth/mfa/enable", { code }); setSetup(null); refresh(); });
  };
  return (
    <Sheet title="Two-step sign-in">
      {me?.mfa_enabled ? <p className="lead">On. Signing in asks for a code from your authenticator app.</p> : (
        <>
          <p className="lead">Required for admins. Use any authenticator app (Google Authenticator, Microsoft Authenticator).</p>
          {!setup ? <div style={{ marginTop: 12 }}><Button onClick={start} busy={busy}>Set up</Button></div> : (
            <form onSubmit={confirm} style={{ marginTop: 12, display: "grid", gap: 10 }}>
              <p>Add this key to the app (shown once): <code style={{ wordBreak: "break-all" }}>{setup.secret}</code></p>
              <p><a href={setup.otpauth_uri}>Open in an authenticator app</a></p>
              <div className="field"><label htmlFor="mfa">Six-digit code</label>
                <input id="mfa" className="input" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required minLength={6} /></div>
              <Button type="submit" variant="primary" busy={busy}>Turn on</Button>
            </form>
          )}
        </>
      )}
      {err != null && <div style={{ marginTop: 10 }}><ErrorNote error={err} /></div>}
    </Sheet>
  );
}

function Alerts() {
  const q = useQuery({ queryKey: ["alerts"], queryFn: () => api.get<Alert[]>("/v1/alerts?limit=20"), refetchInterval: 30000 });
  return (
    <Sheet title="Alerts" aside={<span>new waste found, collector silent over 15 min</span>} pad={false}>
      {q.error ? <ErrorNote error={q.error} /> : !q.data ? <div className="sheet-body"><Skeleton h={120} /></div> : q.data.length === 0
        ? <Empty title="No alerts">You are told here (and by e-mail when SMTP is configured) when new waste appears or a collector stops reporting.</Empty>
        : (
          <table className="ledger"><tbody>
            {q.data.map((a) => (
              <tr key={a.id}><td><span className={`tag ${a.severity === "critical" ? "tag-under-provisioned" : "tag-over-provisioned"}`}>{a.kind.replace("_", " ")}</span></td>
                <td>{a.message}</td><td className="num muted">{ago(a.created_at)}</td></tr>
            ))}
          </tbody></table>
        )}
    </Sheet>
  );
}

function Users() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["users"], queryFn: () => api.get<User[]>("/v1/users") });
  const [f, setF] = useState({ username: "", password: "", role: "viewer" });
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const add = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await api.post("/v1/users", f); setF({ username: "", password: "", role: "viewer" }); qc.invalidateQueries({ queryKey: ["users"] }); }
    catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return (
    <Sheet title="Users and roles" aside={<span>viewer reads · analyst runs what-ifs and exports · billing sees invoices · admin manages</span>}>
      {q.error ? <ErrorNote error={q.error} /> : (
        <table className="ledger">
          <thead><tr><th>Username</th><th>Role</th><th className="num">Added</th></tr></thead>
          <tbody>{(q.data ?? []).map((u) => <tr key={u.id}><td>{u.username}</td><td>{u.role}</td><td className="num muted">{ago(u.created_at)}</td></tr>)}</tbody>
        </table>
      )}
      <form onSubmit={add} className="filters" style={{ marginTop: 14, alignItems: "end" }}>
        <div className="field"><label htmlFor="nu">Username</label><input id="nu" className="input" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} required minLength={3} /></div>
        <div className="field"><label htmlFor="np">Password</label><input id="np" type="password" className="input" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required minLength={6} /></div>
        <div className="field"><label htmlFor="nr">Role</label>
          <select id="nr" className="select" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
            <option value="viewer">viewer</option><option value="analyst">analyst</option><option value="billing">billing</option><option value="admin">admin</option>
          </select></div>
        <Button type="submit" variant="primary" busy={busy}>Add user</Button>
      </form>
      {err != null && <div style={{ marginTop: 10 }}><ErrorNote error={err} /></div>}
    </Sheet>
  );
}

function Export() {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const go = async () => {
    setBusy(true); setErr(null);
    try {
      const blob = await api.get<Blob>("/v1/export");
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "cloudwaste-export.zip"; a.click();
      URL.revokeObjectURL(a.href);
    } catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return (
    <Sheet title="Export your data">
      <p className="lead">A ZIP of CSV files: VM inventory, findings, recommendations and hourly roll-ups (FR11).</p>
      <div style={{ marginTop: 12 }}><Button onClick={go} busy={busy}>Download ZIP</Button></div>
      {err != null && <div style={{ marginTop: 10 }}><ErrorNote error={err} /></div>}
    </Sheet>
  );
}

function Keys() {
  const [key, setKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const rotate = async () => {
    setBusy(true); setErr(null);
    try { setKey((await api.post<{ api_key: string }>("/v1/tenant/rotate-key")).api_key); } catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return (
    <Sheet title="Collector API key">
      <p className="lead">Rotating creates a new key and switches the old one off at once (other API copies within 30 s).</p>
      <div style={{ marginTop: 12 }}><Button onClick={rotate} busy={busy}>Rotate key</Button></div>
      {key && <p style={{ marginTop: 10 }}>New key, shown once: <code style={{ wordBreak: "break-all" }}>{key}</code></p>}
      {err != null && <div style={{ marginTop: 10 }}><ErrorNote error={err} /></div>}
    </Sheet>
  );
}

function Delete({ onDone }: { onDone: () => void }) {
  const { me } = useAuth();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const del = async () => {
    setBusy(true); setErr(null);
    try {
      const { confirmation_token } = await api.post<{ confirmation_token: string }>("/v1/tenant/delete-request");
      await api.del(`/v1/tenant?confirm=${encodeURIComponent(confirmation_token)}`);
      onDone();
    } catch (x) { setErr(x); setBusy(false); }
  };
  return (
    <Sheet title="Delete this company">
      <p className="lead">Removes every VM, sample, finding, run, user and alert of {me?.tenant}. An audit record of the deletion is kept. This cannot be undone.</p>
      <div className="filters" style={{ marginTop: 12 }}>
        <input className="input" aria-label="Type the company name to confirm" placeholder={`Type "${me?.tenant}" to confirm`} value={typed} onChange={(e) => setTyped(e.target.value)} style={{ width: 280 }} />
        <Button variant="danger" onClick={del} busy={busy} disabled={typed !== me?.tenant}>Delete company</Button>
      </div>
      {err != null && <div style={{ marginTop: 10 }}><ErrorNote error={err} /></div>}
    </Sheet>
  );
}
