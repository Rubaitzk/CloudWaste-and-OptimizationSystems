// Thin client for the CloudWaste API (/v1) and the host control service (/control). Same origin via nginx.
const TOKEN_KEY = "cw.session";
const ADMIN_KEY = "cw.admin";

function read(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}
function write(key: string, value: string | null) {
  try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch { /* storage blocked */ }
}

export const session = {
  get: () => read(TOKEN_KEY),
  set: (t: string | null) => write(TOKEN_KEY, t),
  admin: () => read(ADMIN_KEY),
  setAdmin: (t: string | null) => write(ADMIN_KEY, t),
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

async function request<T>(path: string, init: RequestInit = {}, admin = false): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const tok = session.get();
  if (tok && !admin) headers.set("Authorization", `Bearer ${tok}`);
  if (admin) headers.set("X-Admin-Token", session.admin() ?? "");
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j); } catch { /* not json */ }
    if (res.status === 401 && !admin && !path.startsWith("/v1/auth")) { session.set(null); window.dispatchEvent(new Event("cw:signedout")); }
    throw new ApiError(res.status, msg);
  }
  const ct = res.headers.get("content-type") ?? "";
  return (ct.includes("json") ? res.json() : res.blob()) as Promise<T>;
}

export const api = {
  get: <T>(p: string) => request<T>(p),
  post: <T>(p: string, body?: unknown) => request<T>(p, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  del: <T>(p: string) => request<T>(p, { method: "DELETE" }),
  control: <T>(p: string, body?: unknown) =>
    request<T>(p, body === undefined ? {} : { method: "POST", body: JSON.stringify(body) }, true),
};

// ---------- types (subset of the API responses the app reads) ----------
export type Me = { tenant_id: number; tenant: string; tenant_slug: string; plan: string; timezone: string; username: string; role: string; token?: string; api_key?: string; mfa_enabled?: boolean };
export type PlanSummary = { cost_before: number; cost_after: number; saving: number; saving_pct: number; risk_pct: number; vms_changed: number; vms_scheduled: number; vms: number };
export type Overview = {
  monthly_spend: number; waste_cost: number; open_alerts: number; last_ingest_at: string | null; last_analysis_at: string | null;
  classification: { classification: string; vms: number; cost: number }[];
  strategies: { strategy: string; vms: number; saving: number; risk: number }[];
  best_combined: PlanSummary | null;
  trend: { day: string; avg_cpu: number; p95_cpu: number }[];
  top: { vm_id: string; strategy: string; current_type: string; recommended: string; saving: number; risk: number; classification: string }[];
};
export type VmRow = { vm_id: string; instance_type: string; env: string; owner: string; classification: string | null; avg_cpu: number | null; p95_cpu: number | null; peak_cpu: number | null; avg_mem: number | null; peak_mem: number | null; monthly_cost: number | null; best_saving: number | null };
export type VmDetail = {
  vm: { vm_id: string; instance_type: string; env: string; owner: string };
  finding: Record<string, number | string> | null;
  stats: Record<string, number | string | number[]> | null;
  recommendations: { strategy: string; current_type: string; recommended: string; saving: number; risk: number }[];
  hourly: { hour: string; avg_cpu: number; p95_cpu: number; max_cpu: number; avg_mem: number; p95_mem: number; max_mem: number }[];
  price: { instance_type: string; vcpu: number; mem_gb: number; hourly_usd: string } | null;
  reasons: string[];
};
export type SandboxVm = { vm_id: string; current_type: string; new_type: string; scheduled: boolean; env: string; classification: string; cost_before: number; cost_after: number; risk_pct: number; changed: boolean; excluded: boolean };
export type SandboxResult = { summary: PlanSummary; config: Record<string, number>; by_env: (PlanSummary & { env: string })[]; vms: SandboxVm[]; frontier?: { param: string; value: number; saving_pct: number; risk_pct: number }[]; ms: number; note: string };
