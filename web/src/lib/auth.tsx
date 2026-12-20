import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, session, type Me } from "./api";

type Auth = { me: Me | null; loading: boolean; signIn: (m: Me & { token: string }) => void; signOut: () => void; refresh: () => void };
const Ctx = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(!!session.get());

  const refresh = useCallback(() => {
    if (!session.get()) { setMe(null); setLoading(false); return; }
    api.get<Me>("/v1/me").then(setMe).catch(() => setMe(null)).finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    refresh();
    const out = () => setMe(null);
    window.addEventListener("cw:signedout", out);
    return () => window.removeEventListener("cw:signedout", out);
  }, [refresh]);

  const signIn = (m: Me & { token: string }) => { session.set(m.token); setMe(m); };
  const signOut = () => { api.post("/v1/auth/logout").catch(() => {}); session.set(null); setMe(null); };
  return <Ctx.Provider value={{ me, loading, signIn, signOut, refresh }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}

const CAN: Record<string, string[]> = {
  viewer: ["view"], analyst: ["view", "whatif", "export"], billing: ["view", "billing"],
  admin: ["view", "whatif", "export", "billing", "manage"],
};
export const can = (role: string | undefined, action: string) => !!role && (CAN[role] ?? []).includes(action);

// theme: light by default (projector), dark on request; remembered per browser
export function useTheme(): [string, () => void] {
  const [theme, setTheme] = useState(() => { try { return localStorage.getItem("cw.theme") ?? "light"; } catch { return "light"; } });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("cw.theme", theme); } catch { /* ignore */ }
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "light" ? "dark" : "light"))];
}
