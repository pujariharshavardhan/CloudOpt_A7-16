import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` on :5173 proxies /api and /static to the FastAPI app on :8000
// (start it with `python -m cloudopt demo --fast-forward 3` or `python -m cloudopt serve`).
// Build: `npm run build` -> dist/, served by FastAPI at / (AC-7.4).
const target = process.env.CLOUDOPT_API_PROXY || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target, changeOrigin: true },
      "/static": { target, changeOrigin: true },
    },
  },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 1200 },
});
