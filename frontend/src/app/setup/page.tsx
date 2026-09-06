"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

const API_BASE =
  typeof window !== "undefined" && process.env.NEXT_PUBLIC_API_URL
    ? process.env.NEXT_PUBLIC_API_URL
    : "http://localhost:8000";

export default function SetupPage() {
  const router = useRouter();
  const [apiKey, setApiKey] = useState("");
  const [error, setError] = useState("");
  const [validating, setValidating] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const key = apiKey.trim();
    if (!key) {
      setError("Please enter your API key.");
      return;
    }

    setValidating(true);
    setError("");

    try {
      const res = await fetch(`${API_BASE}/api/me`, {
        headers: { "DK-API-Key": key },
      });
      if (!res.ok) {
        setError("Invalid API key. Check the key and try again.");
        setValidating(false);
        return;
      }
      localStorage.setItem("nexus-api-key", key);
      router.push("/");
    } catch {
      setError("Cannot reach the backend. Is the server running?");
      setValidating(false);
    }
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
      <div
        style={{
          width: "100%",
          maxWidth: 440,
          padding: 40,
          background: "var(--bg-card, #fff)",
          borderRadius: 12,
          boxShadow: "0 1px 3px rgba(0,0,0,0.08), 0 8px 24px rgba(0,0,0,0.06)",
        }}
      >
        <div style={{ textAlign: "center", marginBottom: 32 }}>
          <div
            style={{
              width: 48,
              height: 48,
              borderRadius: 10,
              background: "#4F46E5",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              color: "#fff",
              fontWeight: 700,
              fontSize: 22,
              marginBottom: 16,
            }}
          >
            N
          </div>
          <h1
            style={{
              fontSize: 22,
              fontWeight: 700,
              color: "var(--text-primary, #0f172a)",
              margin: "0 0 8px",
            }}
          >
            Welcome to Nexus
          </h1>
          <p
            style={{
              fontSize: 14,
              color: "var(--text-secondary, #64748b)",
              margin: 0,
              lineHeight: 1.5,
            }}
          >
            Enter the API key from your server logs to get started.
            <br />
            It was printed during first boot.
          </p>
        </div>

        <form onSubmit={handleSubmit}>
          <label
            htmlFor="api-key"
            style={{
              display: "block",
              fontSize: 13,
              fontWeight: 500,
              color: "var(--text-secondary, #64748b)",
              marginBottom: 6,
            }}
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
              width: "100%",
              padding: "10px 12px",
              fontSize: 14,
              border: "1px solid var(--border-color, #e2e8f0)",
              borderRadius: 8,
              outline: "none",
              fontFamily: "monospace",
              boxSizing: "border-box",
            }}
          />

          {error && (
            <p
              style={{
                color: "#dc2626",
                fontSize: 13,
                marginTop: 8,
                marginBottom: 0,
              }}
            >
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={validating}
            style={{
              width: "100%",
              marginTop: 20,
              padding: "10px 16px",
              fontSize: 14,
              fontWeight: 600,
              color: "#fff",
              background: validating ? "#818cf8" : "#4F46E5",
              border: "none",
              borderRadius: 8,
              cursor: validating ? "wait" : "pointer",
            }}
          >
            {validating ? "Validating..." : "Connect"}
          </button>
        </form>

        <div
          style={{
            marginTop: 24,
            padding: "14px 16px",
            background: "var(--bg-subtle, #f1f5f9)",
            borderRadius: 8,
            fontSize: 12,
            color: "var(--text-secondary, #64748b)",
            lineHeight: 1.6,
          }}
        >
          <strong style={{ color: "var(--text-primary, #334155)" }}>
            First time?
          </strong>{" "}
          Run{" "}
          <code
            style={{
              background: "var(--bg-code, #e2e8f0)",
              padding: "1px 5px",
              borderRadius: 4,
              fontSize: 11,
            }}
          >
            ./setup.sh
          </code>{" "}
          and look for the API key in the output. You can also create new keys
          later in Profile &rarr; API Keys.
        </div>
      </div>
    </div>
  );
}
