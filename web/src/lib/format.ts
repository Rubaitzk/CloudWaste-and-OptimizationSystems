const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const int = new Intl.NumberFormat("en-US");

export const money = (v: number | null | undefined, cents = false) => (v == null ? "-" : (cents ? usd2 : usd0).format(v));
export const signedMoney = (v: number) => `${v < 0 ? "−" : v > 0 ? "+" : ""}${usd0.format(Math.abs(v))}`;
export const pct = (v: number | null | undefined, digits = 1) => (v == null ? "-" : `${v.toFixed(digits)} %`);
export const count = (v: number | null | undefined) => (v == null ? "-" : int.format(v));
export const bytes = (b: number) => (b > 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${(b / 1e6).toFixed(0)} MB`);

export function ago(iso: string | null | undefined): string {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

export const CLASS_LABEL: Record<string, string> = {
  idle: "Idle", "over-provisioned": "Oversized", "under-provisioned": "Too small", "right-sized": "Right-sized",
};
export const CLASS_ORDER = ["idle", "over-provisioned", "under-provisioned", "right-sized"];
