import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity, BookOpen, Boxes, Calculator, CreditCard, FlaskConical, Gauge, LayoutDashboard, LogOut, Moon, Network, Server, Settings, Sun, Tags,
} from "lucide-react";
import { useAuth, useTheme, can } from "../lib/auth";
import { Simulated } from "./ui";

const WORKSPACE = [
  { to: "/overview", label: "Overview", icon: LayoutDashboard },
  { to: "/vms", label: "VMs", icon: Server },
  { to: "/sandbox", label: "Savings sandbox", icon: Calculator },
  { to: "/whatif", label: "What-if runs", icon: FlaskConical },
  { to: "/prices", label: "Price analytics", icon: Tags },
  { to: "/billing", label: "Usage & billing", icon: CreditCard, need: "billing" },
  { to: "/settings", label: "Settings", icon: Settings },
];
const HOOD = [
  { to: "/architecture", label: "Architecture", icon: Network },
  { to: "/control-room", label: "Load control room", icon: Gauge },
  { to: "/tour", label: "Project tour", icon: BookOpen },
];
const TITLES: Record<string, string> = Object.fromEntries([...WORKSPACE, ...HOOD].map((n) => [n.to, n.label]));

export default function Shell() {
  const { me, signOut } = useAuth();
  const [theme, toggle] = useTheme();
  const loc = useLocation();
  const title = TITLES["/" + loc.pathname.split("/")[1]] ?? "CloudWaste";
  return (
    <div className="app">
      <a href="#main" className="skip">Skip to content</a>
      <nav className="rail" aria-label="Main">
        <div className="brand">
          <Boxes size={20} aria-hidden />
          <span>CloudWaste</span>
        </div>
        <div className="rail-group">Your workspace</div>
        {WORKSPACE.filter((n) => !n.need || can(me?.role, n.need)).map((n) => (
          <NavLink key={n.to} to={n.to} className="rail-link">
            <n.icon size={16} aria-hidden />
            {n.label}
          </NavLink>
        ))}
        <div className="rail-group">Under the hood</div>
        {HOOD.map((n) => (
          <NavLink key={n.to} to={n.to} className="rail-link">
            <n.icon size={16} aria-hidden />
            {n.label}
          </NavLink>
        ))}
        <div className="rail-foot">
          <div className="tenant-card">
            <div className="tenant-name">{me?.tenant}</div>
            <div className="tenant-meta">{me?.username} · {me?.role} · {me?.plan} plan</div>
          </div>
          <button className="rail-link as-button" onClick={signOut}>
            <LogOut size={16} aria-hidden />
            Sign out
          </button>
        </div>
      </nav>
      <div className="main-col">
        <header className="topbar">
          <h1>{title}</h1>
          <div className="topbar-right">
            <Simulated />
            <span className="live" title="Data refreshes automatically"><Activity size={14} aria-hidden /> live</span>
            <button className="icon-btn" onClick={toggle} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>
              {theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
            </button>
          </div>
        </header>
        <main id="main" className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
