import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { fileURLToPath } from "node:url";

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

// Production-only CSP (Plan 66): build-only so dev/HMR (which needs
// websocket + eval) is unaffected. A meta CSP is defense-in-depth only:
// it cannot do frame-ancestors, HSTS, or reporting, and it is absent if
// the served HTML is replaced. The real header policy belongs to a
// response-headers policy when a distribution fronts the bucket.
const PRODUCTION_CSP =
  "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'self'; connect-src 'self' https://cognito-idp.us-east-1.amazonaws.com https://*.execute-api.us-east-1.amazonaws.com wss://*.execute-api.us-east-1.amazonaws.com; img-src 'self' data:; style-src 'self' 'unsafe-inline'";

function productionCsp(): Plugin {
  return {
    name: "production-csp",
    apply: "build",
    transformIndexHtml: {
      order: "pre",
      handler(html: string) {
        const meta = `<meta http-equiv="Content-Security-Policy" content="${PRODUCTION_CSP}">`;
        return html.replace("</head>", `${meta}</head>`);
      },
    },
  };
}

// @tailwindcss/vite is ESM-only; Vite 5 bundles this .ts config as CJS,
// so the plugin is loaded via dynamic import inside an async config
// (Plan 72 P0 — same plugin list/order, filename unchanged).
export default defineConfig(async () => {
  const { default: tailwindcss } = await import("@tailwindcss/vite");
  return {
    plugins: [react(), tailwindcss(), productionCsp()],
    resolve: {
      alias: {
        "@": path.resolve(fileURLToPath(new URL(".", import.meta.url)), "src"),
      },
    },
    server: { proxy: buyerProxy },
    preview: { proxy: buyerProxy },
  };
});
