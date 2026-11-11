import path from "path";
import type { NextConfig } from "next";

// No usage data leaves the build or the dev server. Set here as well as in the
// install scripts and the image so that a bare `npm run build` is covered on
// every platform.
process.env.NEXT_TELEMETRY_DISABLED = "1";

// Mirrors backend/app/api/security.py — Next.js serves the HTML/JS bundle
// from its own process, so those responses need the same headers as the
// FastAPI backend. Caddy (setup.sh --prod) adds them at the edge too;
// belt-and-braces so `./dev.sh` (no proxy) still ships them.

// Where this Next.js server reaches the API. The browser never sees it: it
// calls /api/* on its own origin and the rewrite below forwards the request.
// That keeps one origin for every install mode (./dev.sh, docker compose,
// --prod behind Caddy), so there is no API URL to bake into the bundle, no
// CORS, and `connect-src 'self'` holds. Read when the server is built
// (docker: build arg, defaults to the compose service name) or started (dev).
const BACKEND_INTERNAL_URL = (process.env.BACKEND_INTERNAL_URL || "http://localhost:8000").replace(/\/+$/, "");

// Optional escape hatch: point the browser straight at an API on another
// origin. Unset in every supported install mode. When set, that origin has
// to be allowed by the CSP or every request is blocked.
function publicApiOrigin(): string {
  const raw = process.env.NEXT_PUBLIC_API_URL;
  if (!raw) return "";
  try {
    return new URL(raw).origin;
  } catch {
    return "";
  }
}

const CSP_POLICY = [
  "default-src 'self'",
  "img-src 'self' data: https:",
  // ws:/wss: — Next.js dev mode uses websockets for HMR.
  ["connect-src 'self' ws: wss:", publicApiOrigin()].filter(Boolean).join(" "),
  // Next.js needs 'unsafe-inline' for style hydration today; nonce-based
  // CSP is deferred to a follow-up ticket.
  "style-src 'self' 'unsafe-inline'",
  // 'unsafe-eval' is required for Next.js dev mode's Fast Refresh. In
  // production it can be dropped, but same-config-across-envs is simpler
  // than diverging build-time policies.
  "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
  "font-src 'self' data:",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

const PERMISSIONS_POLICY = [
  "geolocation=()",
  "camera=()",
  "microphone=()",
  "payment=()",
  "usb=()",
  "accelerometer=()",
  "gyroscope=()",
  "magnetometer=()",
].join(", ");

const SECURITY_HEADERS = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Content-Security-Policy", value: CSP_POLICY },
  { key: "Permissions-Policy", value: PERMISSIONS_POLICY },
  // HSTS is intentionally NOT set here — the reverse proxy (Caddy in
  // setup.sh --prod) owns it and only emits it under HTTPS. Emitting it
  // from Next.js would pin browsers on plaintext-only dev boxes too.
];

const nextConfig: NextConfig = {
  output: "standalone",
  // Pin the workspace root to this folder; otherwise a stray lockfile higher
  // up (e.g. in the user's home directory) is picked as the root.
  outputFileTracingRoot: path.join(__dirname),
  // Lets a second dev server run from the same checkout without sharing a build folder.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  experimental: {
    // The /api rewrite gives up on the backend after 30 s of silence by
    // default. A large upload, or a slow local model thinking before its
    // first word, is silent for longer than that.
    proxyTimeout: 10 * 60 * 1000,
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${BACKEND_INTERNAL_URL}/api/:path*` },
    ];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: SECURITY_HEADERS,
      },
    ];
  },
};

export default nextConfig;
