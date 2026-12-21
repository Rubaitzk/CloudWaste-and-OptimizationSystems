import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { Boxes } from "lucide-react";
import { api, ApiError, type Me } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Button, ErrorNote } from "../components/ui";

type Mode = "signin" | "signup";
const SIZES = [10, 40, 120, 300];

export default function Welcome() {
  const [mode, setMode] = useState<Mode>("signup");
  const [onboarding, setOnboarding] = useState(false);
  const { me } = useAuth();
  if (me && !onboarding) return <Navigate to="/overview" replace />;   // already signed in (not mid sign-up)
  return (
    <div className="auth">
      <aside className="auth-side">
        <div className="brand" style={{ padding: 0 }}><Boxes size={22} aria-hidden /> CloudWaste</div>
        <h1>Find the cloud spend that buys nothing.</h1>
        <p>
          CloudWaste reads CPU and memory from every VM every five minutes, shows which machines are idle, oversized or too
          small, and tests three ways to cut the bill - each saving shown next to the risk it carries. It only advises; it
          never changes your servers.
        </p>
        <p>
          There are no real customers here: create a demo company and the simulator gives it a fleet with two weeks of
          history in a few seconds.
        </p>
        <div className="auth-ledger" aria-label="Measured result on the Assignment 1 fleet">
          <div><span>Assignment 1 fleet, 40 VMs, monthly bill</span><span>$6,447</span></div>
          <div><span>Saving with S2 + S3 (10 simulated seeds)</span><span className="saving">30.9 %</span></div>
          <div><span>Performance risk after the change</span><span>0.61 %</span></div>
          <div className="total"><span>Net benefit after the $100 subscription</span><span className="saving">$1,892 / mo</span></div>
        </div>
      </aside>
      <section className="auth-form">
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={mode === "signup"} onClick={() => setMode("signup")}>Create a demo company</button>
          <button role="tab" aria-selected={mode === "signin"} onClick={() => setMode("signin")}>Sign in</button>
        </div>
        {mode === "signin" ? <SignIn /> : <SignUp onStart={() => setOnboarding(true)} />}
      </section>
    </div>
  );
}

function SignIn() {
  const { signIn } = useAuth();
  const nav = useNavigate();
  const [ident, setIdent] = useState("");
  const [pw, setPw] = useState("");
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const me = await api.post<Me & { token: string; mfa_required?: boolean }>("/v1/auth/login", { identifier: ident, password: pw, code });
      if (me.mfa_required) { setNeedCode(true); return; }
      signIn(me); nav("/overview");
    } catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit}>
      <h2>Sign in to your workspace</h2>
      <div className="field"><label htmlFor="ident">Username or API key</label>
        <input id="ident" className="input" autoComplete="username" value={ident} onChange={(e) => setIdent(e.target.value)} required /></div>
      <div className="field"><label htmlFor="pw">Password</label>
        <input id="pw" type="password" className="input" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <span className="hint">Leave empty when you sign in with an API key (cw_...).</span></div>
      {needCode && (
        <div className="field"><label htmlFor="code">Six-digit code from your authenticator app</label>
          <input id="code" className="input" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required autoFocus /></div>
      )}
      {err != null && <ErrorNote error={err instanceof ApiError && err.status === 401 && !needCode ? "That username and password do not match." : err} />}
      <Button variant="primary" type="submit" busy={busy}>Sign in</Button>
    </form>
  );
}

function SignUp({ onStart }: { onStart: () => void }) {
  const { signIn } = useAuth();
  const nav = useNavigate();
  const [f, setF] = useState({ company: "", username: "", password: "", vms: 40, devtest: 30 });
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{ stage: string; pct: number } | null>(null);
  const [apiKey, setApiKey] = useState<string | null>(null);

  useEffect(() => {
    if (!progress || progress.stage === "ready") return;
    const t = setInterval(async () => {
      try {
        const s = await api.get<{ stage: string; pct: number }>("/v1/signup/status");
        setProgress(s);
        if (s.stage === "ready") { clearInterval(t); setTimeout(() => nav("/overview"), 600); }
      } catch { /* keep polling */ }
    }, 1500);
    return () => clearInterval(t);
  }, [progress, nav]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const r = await api.post<Me & { token: string; api_key: string }>("/v1/signup", {
        company: f.company, username: f.username, password: f.password, vms: f.vms, devtest_share: f.devtest / 100,
      });
      onStart(); signIn(r); setApiKey(r.api_key); setProgress({ stage: "queued", pct: 1 });
    } catch (x) { setErr(x); setBusy(false); }
  };

  if (progress) {
    const label: Record<string, string> = { queued: "Waiting for a worker", inventory: "Creating the VM inventory",
      history: "Back-filling 14 days of 5-minute samples", rollups: "Building hourly roll-ups", analysis: "Classifying VMs and planning savings", ready: "Ready" };
    return (
      <div style={{ display: "grid", gap: 14 }} aria-live="polite">
        <h2>Setting up {f.company}</h2>
        <div className="progress" role="progressbar" aria-valuenow={progress.pct} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${progress.pct}%` }} /></div>
        <p className="muted">{label[progress.stage] ?? progress.stage} - {progress.pct} %</p>
        {apiKey && (
          <div className="sheet" style={{ padding: 14 }}>
            <p style={{ fontWeight: 600 }}>Your API key (shown once)</p>
            <code style={{ wordBreak: "break-all" }}>{apiKey}</code>
            <p className="note" style={{ marginTop: 6 }}>A collector would send samples with it. The simulator is doing that for you now.</p>
          </div>
        )}
      </div>
    );
  }

  return (
    <form onSubmit={submit}>
      <h2>Create a demo company</h2>
      <div className="field"><label htmlFor="company">Company name</label>
        <input id="company" className="input" value={f.company} onChange={(e) => setF({ ...f, company: e.target.value })} placeholder="Acme Retail" required minLength={2} /></div>
      <div className="grid-2-even" style={{ gap: 12 }}>
        <div className="field"><label htmlFor="user">Username</label>
          <input id="user" className="input" autoComplete="username" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} required minLength={3} pattern="[A-Za-z0-9._\-]+" /></div>
        <div className="field"><label htmlFor="pass">Password</label>
          <input id="pass" type="password" className="input" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required minLength={8} /></div>
      </div>
      <div className="field">
        <label id="size-l">Fleet size</label>
        <div className="segmented" role="group" aria-labelledby="size-l">
          {SIZES.map((n) => <button type="button" key={n} aria-pressed={f.vms === n} onClick={() => setF({ ...f, vms: n })}>{n} VMs</button>)}
        </div>
        <span className="hint">40 VMs matches the Assignment 1 fleet. Larger fleets take a little longer to generate.</span>
      </div>
      <div className="field">
        <label htmlFor="devtest">Dev/test share: {f.devtest} %</label>
        <input id="devtest" type="range" min={0} max={80} step={5} value={f.devtest} onChange={(e) => setF({ ...f, devtest: +e.target.value })} />
        <span className="hint">Dev/test machines can be switched off at night and at weekends (strategy S3).</span>
      </div>
      {err != null && <ErrorNote error={err} />}
      <Button variant="primary" type="submit" busy={busy}>Create company and generate fleet</Button>
    </form>
  );
}
