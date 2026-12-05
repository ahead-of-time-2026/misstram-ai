import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The team's FastAPI: give its address with MISSTRAM_API (e.g. MISSTRAM_API=http://192.168.1.20:8000 npm run dev).
// Without it the app talks to nobody and uses web/mocks, the same shapes as docs/contracts.md.
const api = process.env.MISSTRAM_API;
const proxy = api ? { "/api": { target: api, changeOrigin: true } } : undefined;

export default defineConfig({
  plugins: [react()],
  preview: { port: 5182, proxy },
  server: { port: 5181, proxy },
});
