"use client";
import { useState } from "react";
import { submitPasswordLogin } from "@/lib/password-login";

type Props = { inviteOnly: boolean };
type MagicState = "idle" | "sending" | "sent" | "error";
type PwState = "idle" | "sending" | "error";

export function LoginClient({ inviteOnly }: Props) {
  const [loginMode, setLoginMode] = useState<"magic" | "password">("magic");
  const [email, setEmail] = useState("");
  const [magicState, setMagicState] = useState<MagicState>("idle");
  const [magicError, setMagicError] = useState("");
  const [password, setPassword] = useState("");
  const [pwState, setPwState] = useState<PwState>("idle");
  const [pwError, setPwError] = useState("");

  function switchMode(mode: "magic" | "password") {
    setLoginMode(mode);
    setPassword("");
    setPwState("idle");
    setPwError("");
    setMagicState("idle");
    setMagicError("");
  }

  async function handleMagicLink(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setMagicState("sending");
    setMagicError("");
    try {
      const resp = await fetch("/auth/magic-link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
      });
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail ?? `Request failed (${resp.status})`);
      }
      setMagicState("sent");
    } catch (err) {
      setMagicState("error");
      setMagicError(err instanceof Error ? err.message : "Something went wrong. Try again.");
    }
  }

  async function handlePasswordLogin(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim() || !password) return;
    setPwState("sending");
    setPwError("");
    const outcome = await submitPasswordLogin(email, password);
    if (outcome.ok) {
      window.location.href = "/";
      return;
    }
    setPwState("error");
    setPwError(outcome.message);
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="login-brand">gitto_</div>
        <p className="login-tagline">Explore and understand your codebases.</p>

        <a href="/auth/github" className="login-btn login-btn-github">
          <svg className="login-github-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.531 1.032 1.531 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844a9.59 9.59 0 012.504.337c1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z" />
          </svg>
          Sign in with GitHub
        </a>

        <div className="login-divider">
          <span>or</span>
        </div>

        {loginMode === "magic" ? (
          magicState === "sent" ? (
            <div className="login-check-email">
              <p>Check your inbox — a sign-in link is on its way.</p>
              <button
                type="button"
                className="login-try-again"
                onClick={() => {
                  setMagicState("idle");
                  setEmail("");
                  setMagicError("");
                }}
              >
                Use a different email
              </button>
            </div>
          ) : (
            <form onSubmit={handleMagicLink} className="login-magic-form">
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="your@email.com"
                required
                autoComplete="email"
                className="login-email-input"
                disabled={magicState === "sending"}
              />
              <button
                type="submit"
                className="login-btn login-btn-magic"
                disabled={magicState === "sending"}
              >
                {magicState === "sending" ? "Sending…" : "Email me a sign-in link"}
              </button>
              {magicState === "error" && <p className="login-error">{magicError}</p>}
              <button
                type="button"
                className="login-mode-toggle"
                onClick={() => switchMode("password")}
              >
                Sign in with password instead
              </button>
            </form>
          )
        ) : (
          <form onSubmit={handlePasswordLogin} className="login-magic-form">
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="your@email.com"
              required
              autoComplete="email"
              className="login-email-input"
              disabled={pwState === "sending"}
            />
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password"
              required
              autoComplete="current-password"
              className="login-email-input"
              disabled={pwState === "sending"}
            />
            <button
              type="submit"
              className="login-btn login-btn-magic"
              disabled={pwState === "sending"}
            >
              {pwState === "sending" ? "Signing in…" : "Sign in"}
            </button>
            {pwState === "error" && <p className="login-error">{pwError}</p>}
            <button
              type="button"
              className="login-mode-toggle"
              onClick={() => switchMode("magic")}
            >
              Use a magic link instead
            </button>
          </form>
        )}

        {inviteOnly && (
          <p className="login-invite-note">
            This is a private instance — sign-ins require an existing account.
          </p>
        )}
      </div>
    </div>
  );
}
