import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies the API and control service through the running nginx (API_PORT, default 8081 on this laptop).
const target = `http://localhost:${process.env.API_PORT ?? "8081"}`;
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/v1": target, "/control": target, "/health": target } },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 900 },
});
