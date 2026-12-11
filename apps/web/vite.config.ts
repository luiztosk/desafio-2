import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Plan 30 §4/G4: the browser calls same-origin /buyer-api/... and Vite
// proxies to the buyer target (default http://localhost:8000, overridable
// via the VITE_BUYER_API_TARGET environment variable), stripping the prefix
// so the buyer app receives /chat and /settings.
const buyerTarget =
  process.env.VITE_BUYER_API_TARGET ?? "http://localhost:8000";

const buyerProxy = {
  "/buyer-api": {
    target: buyerTarget,
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/buyer-api/, ""),
  },
};

export default defineConfig({
  plugins: [react()],
  server: { proxy: buyerProxy },
  preview: { proxy: buyerProxy },
});
