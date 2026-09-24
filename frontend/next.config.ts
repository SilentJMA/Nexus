import path from "path";
import type { NextConfig } from "next";

// Mirrors backend/app/api/security.py — Next.js serves the HTML/JS bundle
// from its own process, so those responses need the same headers as the
// FastAPI backend. Caddy (setup.sh --prod) adds them at the edge too;
// belt-and-braces so `./dev.sh` (no proxy) still ships them.
// The browser calls the API directly (cross-origin in `./dev.sh`), so its
// origin must be allowed in connect-src.
const API_ORIGIN = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const CSP_POLICY = [
  "default-src 'self'",
  "img-src 'self' data: https:",
  // Next.js dev mode uses websockets for HMR; in prod builds these still
  // hit the same-origin backend proxied through the reverse proxy.
  `connect-src 'self' ${API_ORIGIN} ws: wss:`,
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
