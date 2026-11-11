"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useI18n } from "@/lib/i18n";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "";

export default function SetupPage() {
  const router = useRouter();
  const { t } = useI18n();
  // Single sign-on: the page offers the provider's button and never asks for,
  // shows or stores an API key.
  const [sso, setSso] = useState<{ label: string; loginUrl: string; firstAdminByHand: boolean } | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [canCreateAdmin, setCanCreateAdmin] = useState(false);
  const [generatedKey, setGeneratedKey] = useState("");
  const [copied, setCopied] = useState(false);
  const [checking, setChecking] = useState(true);
  const [backendDown, setBackendDown] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let attempts = 0;

    function checkStatus() {
      fetch(`${API_BASE}/api/setup/status`)
        .then((r) => r.json())
        .then((data) => {
          if (cancelled) return;
          setBackendDown(false);
          fetch(`${API_BASE}/api/auth/config`)
            .then((r) => (r.ok ? r.json() : null))
            .catch(() => null)
            .then((cfg) => {
              if (cancelled) return;
              if (cfg?.sso_enabled) {
                // Already signed in (returning from the provider, or a live session)?
                fetch(`${API_BASE}/api/me`, { credentials: "include" })
                  .then((r) => { if (r.ok && !cancelled) router.replace("/"); })
                  .catch(() => undefined);
                const firstAdminByHand = !cfg.bootstrap_admin_configured && !data.has_users;
                setSso({ label: cfg.provider_label || "SSO", loginUrl: `${API_BASE}${cfg.login_url}`, firstAdminByHand });
                setCanCreateAdmin(firstAdminByHand && !data.has_api_keys);
              } else {
                setCanCreateAdmin(!data.has_api_keys);
              }
              setChecking(false);
            });
        })
        .catch(() => {
          if (cancelled) return;
          attempts++;
          if (attempts <= 30) {
            setBackendDown(true);
            setChecking(true);
            setTimeout(checkStatus, 2000);
          } else {
            setBackendDown(true);
            setChecking(false);
          }
        });
    }

    checkStatus();
    return () => { cancelled = true; };
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const key = apiKey.trim();
    if (!key) {
      setError("Please enter your API key.");
      return;
    }
    await validateAndStore(key);
  }

  async function handleCreateAdmin() {
    setLoading(true);
    setError("");
    try {
      const res = await fetch(`${API_BASE}/api/setup/create-admin`, {
        method: "POST",
      });
      if (!res.ok) {
        const data = await res.json().catch(() => null);
        setError(data?.detail || "Failed to create admin. Keys may already exist.");
        setLoading(false);
        setCanCreateAdmin(false);
        return;
      }
      const data = await res.json();
      setGeneratedKey(data.key);
      localStorage.setItem("nexus-api-key", data.key);
      setCanCreateAdmin(false);
      setLoading(false);
    } catch {
      setError("Cannot reach the backend. Is the server running?");
      setLoading(false);
    }
  }

  async function validateAndStore(key: string) {
    setLoading(true);
    setError("");
    try {
      const res = await fetch(`${API_BASE}/api/me`, {
        headers: { "DK-API-Key": key },
      });
      if (!res.ok) {
        setError("Invalid API key. Check the key and try again.");
        setLoading(false);
        return;
      }
      localStorage.setItem("nexus-api-key", key);
      router.push("/");
    } catch {
      setError("Cannot reach the backend. Is the server running?");
      setLoading(false);
    }
  }

  const cardStyle: React.CSSProperties = {
    width: "100%",
    maxWidth: 440,
    padding: 40,
    background: "var(--bg-card, #fff)",
    borderRadius: 12,
    boxShadow: "0 1px 3px rgba(0,0,0,0.08), 0 8px 24px rgba(0,0,0,0.06)",
  };

  const btnStyle = (disabled: boolean): React.CSSProperties => ({
    width: "100%",
    marginTop: 20,
    padding: "10px 16px",
    fontSize: 14,
    fontWeight: 600,
    color: "#fff",
    background: disabled ? "#818cf8" : "#4F46E5",
    border: "none",
    borderRadius: 8,
    cursor: disabled ? "wait" : "pointer",
  });

  if (checking) {
    return (
      <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 8 }}>
        <p style={{ color: "var(--text-secondary, #64748b)" }}>
          {backendDown ? "Waiting for backend to start..." : "Connecting to backend..."}
        </p>
        {backendDown && (
          <p style={{ color: "var(--text-secondary, #94a3b8)", fontSize: 13 }}>
            The backend is still starting up. This usually takes 10–30 seconds.
          </p>
        )}
      </div>
    );
  }

  if (backendDown) {
    return (
      <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 12 }}>
        <p style={{ color: "var(--text-primary, #0f172a)", fontWeight: 600 }}>Cannot reach the backend</p>
        <p style={{ color: "var(--text-secondary, #64748b)", fontSize: 13 }}>
          Make sure the backend is running on {API_BASE}
        </p>
        <button
          onClick={() => { setChecking(true); setBackendDown(false); window.location.reload(); }}
          style={{ marginTop: 8, padding: "8px 20px", fontSize: 14, fontWeight: 600, color: "#fff", background: "#4F46E5", border: "none", borderRadius: 8, cursor: "pointer" }}
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "var(--bg-base, #f8fafc)",
        fontFamily: "var(--font-inter, system-ui, sans-serif)",
      }}
    >
      <div style={cardStyle}>
        <div style={{ textAlign: "center", marginBottom: 32 }}>
          <div
            style={{
              width: 48, height: 48, borderRadius: 10, background: "#4F46E5",
              display: "inline-flex", alignItems: "center", justifyContent: "center",
              color: "#fff", fontWeight: 700, fontSize: 22, marginBottom: 16,
            }}
          >
            N
          </div>
          <h1 style={{ fontSize: 22, fontWeight: 700, color: "var(--text-primary, #0f172a)", margin: "0 0 8px" }}>
            Welcome to Nexus
          </h1>
          <p style={{ fontSize: 14, color: "var(--text-secondary, #64748b)", margin: 0, lineHeight: 1.5 }}>
            {generatedKey
              ? "Your admin account has been created."
              : canCreateAdmin
                ? "No admin account exists yet. Create one to get started."
                : sso
                  ? t("signin.ssoIntro")
                  : "Enter your API key to connect."}
          </p>
        </div>

        {generatedKey ? (
          <div>
            <label style={{ display: "block", fontSize: 13, fontWeight: 500, color: "var(--text-secondary, #64748b)", marginBottom: 6 }}>
              Your API Key
            </label>
            <div
              style={{
                display: "flex", alignItems: "stretch", gap: 0,
                borderRadius: 8, border: "1px solid var(--border-color, #e2e8f0)",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  flex: 1, padding: "10px 12px", fontSize: 13, fontFamily: "monospace",
                  background: "var(--bg-subtle, #f1f5f9)",
                  wordBreak: "break-all", lineHeight: 1.6,
                }}
              >
                {generatedKey}
              </div>
              <button
                onClick={() => {
                  navigator.clipboard.writeText(generatedKey);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 2000);
                }}
                style={{
                  padding: "8px 14px", fontSize: 12, fontWeight: 600,
                  background: copied ? "#059669" : "#4F46E5", color: "#fff",
                  border: "none", cursor: "pointer", whiteSpace: "nowrap",
                }}
              >
                {copied ? "Copied!" : "Copy"}
              </button>
            </div>
            <div
              style={{
                marginTop: 12, padding: "10px 14px",
                background: "#fef2f2", borderRadius: 8,
                border: "1px solid #fecaca",
                fontSize: 12, color: "#991b1b", lineHeight: 1.5,
              }}
            >
              <strong>Save this key now.</strong> Store it in a password manager or a safe place.
              This is the only time it will be displayed — you cannot retrieve it later.
            </div>
            <button onClick={() => router.push("/")} style={btnStyle(false)}>
              Continue to Dashboard
            </button>
          </div>
        ) : canCreateAdmin ? (
          <div>
            {error && (
              <p style={{ color: "#dc2626", fontSize: 13, marginBottom: 12 }}>{error}</p>
            )}
            <button onClick={handleCreateAdmin} disabled={loading} style={btnStyle(loading)}>
              {loading ? "Creating..." : "Create Admin Account"}
            </button>
            <div style={{ marginTop: 16, textAlign: "center" }}>
              <button
                onClick={() => setCanCreateAdmin(false)}
                style={{ background: "none", border: "none", color: "#4F46E5", fontSize: 13, cursor: "pointer", textDecoration: "underline" }}
              >
                I already have a key
              </button>
            </div>
          </div>
        ) : sso ? (
          <div>
            <a
              href={sso.loginUrl}
              style={{ ...btnStyle(false), display: "block", textAlign: "center", textDecoration: "none", boxSizing: "border-box", cursor: "pointer" }}
            >
              {t("signin.with", { provider: sso.label })}
            </a>
            <p style={{ marginTop: 12, fontSize: 12, textAlign: "center", color: "var(--text-secondary, #64748b)" }}>
              {t("signin.ssoNote")}
            </p>
          </div>
        ) : (
          <form onSubmit={handleSubmit}>
            <label
              htmlFor="api-key"
              style={{ display: "block", fontSize: 13, fontWeight: 500, color: "var(--text-secondary, #64748b)", marginBottom: 6 }}
            >
              API Key
            </label>
            <input
              id="api-key"
              type="text"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="dk_..."
              autoFocus
              autoComplete="off"
              style={{
                width: "100%", padding: "10px 12px", fontSize: 14,
                border: "1px solid var(--border-color, #e2e8f0)", borderRadius: 8,
                outline: "none", fontFamily: "monospace", boxSizing: "border-box",
              }}
            />
            {error && (
              <p style={{ color: "#dc2626", fontSize: 13, marginTop: 8, marginBottom: 0 }}>{error}</p>
            )}
            <button type="submit" disabled={loading} style={btnStyle(loading)}>
              {loading ? "Validating..." : "Connect"}
            </button>
          </form>
        )}

        {!generatedKey && !sso && (
          <div
            style={{
              marginTop: 24, padding: "14px 16px",
              background: "var(--bg-subtle, #f1f5f9)", borderRadius: 8,
              fontSize: 12, color: "var(--text-secondary, #64748b)", lineHeight: 1.6,
            }}
          >
            <strong style={{ color: "var(--text-primary, #334155)" }}>First time?</strong>{" "}
            Run{" "}
            <code style={{ background: "var(--bg-code, #e2e8f0)", padding: "1px 5px", borderRadius: 4, fontSize: 11 }}>
              ./setup.sh
            </code>{" "}
            to start the stack. The setup page will create your admin account automatically.
          </div>
        )}
      </div>
    </div>
  );
}
