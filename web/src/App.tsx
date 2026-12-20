import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./lib/auth";
import Shell from "./components/Shell";
import Welcome from "./pages/Welcome";
import Overview from "./pages/Overview";
import Vms from "./pages/Vms";
import { Skeleton } from "./components/ui";

const Sandbox = lazy(() => import("./pages/Sandbox"));
const WhatIf = lazy(() => import("./pages/WhatIf"));
const Prices = lazy(() => import("./pages/Prices"));
const Billing = lazy(() => import("./pages/Billing"));
const Settings = lazy(() => import("./pages/Settings"));
const Architecture = lazy(() => import("./pages/Architecture"));
const Control = lazy(() => import("./pages/Control"));
const Tour = lazy(() => import("./pages/Tour"));

function Protected({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth();
  if (loading) return <div style={{ padding: 40 }}><Skeleton h={24} w={240} /></div>;
  return me ? <>{children}</> : <Navigate to="/welcome" replace />;
}

export default function App() {
  const { me } = useAuth();
  return (
    <Suspense fallback={<div style={{ padding: 40 }}><Skeleton h={24} w={240} /></div>}>
      <Routes>
        <Route path="/welcome" element={<Welcome />} />
        <Route element={<Protected><Shell /></Protected>}>
          <Route path="/overview" element={<Overview />} />
          <Route path="/vms" element={<Vms />} />
          <Route path="/vms/:vmId" element={<Vms />} />
          <Route path="/sandbox" element={<Sandbox />} />
          <Route path="/whatif" element={<WhatIf />} />
          <Route path="/prices" element={<Prices />} />
          <Route path="/billing" element={<Billing />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/architecture" element={<Architecture />} />
          <Route path="/control-room" element={<Control />} />
          <Route path="/tour" element={<Tour />} />
        </Route>
        <Route path="*" element={<Navigate to={me ? "/overview" : "/welcome"} replace />} />
      </Routes>
    </Suspense>
  );
}
