"use client";

import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import type { CurrentUser } from "../lib/contracts";
import { detectInputType, isCompleteRepoUrl } from "./workspace/utils";

type LandingPageProps = {
  currentUser?: CurrentUser | null;
  children?: ReactNode;
};

export function LandingPage({ currentUser, children }: LandingPageProps) {
  const router = useRouter();
  const [value, setValue] = useState("");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [demoStatus, setDemoStatus] = useState<"setting-up" | null>(null);
  const inputType = detectInputType(value);
  const incompleteGithub = inputType === "github" && !isCompleteRepoUrl(value);

  useEffect(() => {
    const saved = document.documentElement.getAttribute("data-theme");
    if (saved === "dark") setTheme("dark");
  }, []);

  useEffect(() => {
    let intervalId: ReturnType<typeof setInterval> | null = null;

    function startPolling() {
      intervalId = setInterval(() => {
        fetch("/api/repos/list")
          .then((r) => r.ok ? r.json() : null)
          .then((repos: Array<{ repoId: string; status: string }> | null) => {
            if (!repos) return;
            const gitto = repos.find((r) => r.repoId === "gitto");
            if (gitto?.status === "ready") {
              if (intervalId) clearInterval(intervalId);
              router.replace("/?path=gitto");
            }
          })
          .catch(() => {});
      }, 3000);
    }

    fetch("/api/repos/list")
      .then((r) => r.ok ? r.json() : null)
      .then((repos: Array<{ repoId: string; status: string }> | null) => {
        if (!repos) return;
        const gitto = repos.find((r) => r.repoId === "gitto");
        if (!gitto) return;
        if (gitto.status === "ready") {
          router.replace("/?path=gitto");
        } else {
          setDemoStatus("setting-up");
          startPolling();
        }
      })
      .catch(() => {});

    return () => {
      if (intervalId) clearInterval(intervalId);
    };
  }, [router]);

  function toggleTheme() {
    const next = theme === "light" ? "dark" : "light";
    setTheme(next);
    if (next === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    try { localStorage.setItem("gitto-theme", next); } catch (_) {}
  }

  async function handleSignOut() {
    await fetch("/auth/logout", { method: "POST" }).catch(() => {});
    window.location.href = "/login";
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || inputType === "gitlab" || incompleteGithub) return;
    if (inputType === "github") {
      window.location.href = `/?github_url=${encodeURIComponent(trimmed)}`;
    } else {
      window.location.href = `/?path=${encodeURIComponent(trimmed)}`;
    }
  }

  return (
    <main className="workspace-shell workspace-landing">
      <nav className="app-nav" aria-label="Gitto navigation">
        <a className="nav-brand" href="/">
          <strong>gitto_</strong>
        </a>
        <div className="nav-links">
          <a href="/how-it-works">How it works</a>
        </div>
        <button
          type="button"
          className="theme-toggle"
          onClick={toggleTheme}
          aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          title={theme === "dark" ? "Light mode" : "Dark mode"}
        >
          {theme === "dark" ? "☀" : "◑"}
        </button>
        {currentUser?.authEnabled && (
          <div className="nav-user">
            {currentUser.avatarUrl && (
              <img
                src={currentUser.avatarUrl}
                alt={currentUser.githubLogin ?? currentUser.username}
                className="nav-avatar"
              />
            )}
            <span className="nav-username">
              {currentUser.githubLogin ?? currentUser.username}
            </span>
            <button type="button" className="nav-signout" onClick={handleSignOut}>
              Sign out
            </button>
          </div>
        )}
      </nav>

      <header className="address-bar" id="ask" aria-label="Repository">
        <form className="address-form" onSubmit={handleSubmit}>
          <div className="command-input-wrap">
            <div className="command-input-shell">
              <input
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder="Paste a GitHub URL or local path..."
                spellCheck={false}
                autoComplete="off"
                autoFocus
              />
              {inputType === "github" && (
                <span className="source-detect-pill source-detect-github">GitHub</span>
              )}
              {inputType === "local" && (
                <span className="source-detect-pill source-detect-local">local</span>
              )}
              {inputType === "gitlab" && (
                <span className="source-detect-pill source-detect-gitlab">GitLab</span>
              )}
              <button type="submit" disabled={inputType === "gitlab" || incompleteGithub}>Explore →</button>
            </div>
          </div>
          {inputType === "gitlab" && (
            <p className="landing-gitlab-notice">GitLab isn&apos;t supported yet — GitHub only for now.</p>
          )}
          {incompleteGithub && (
            <p className="landing-gitlab-notice">Paste a full repo URL — e.g. github.com/owner/repo.</p>
          )}
        </form>
      </header>

      {demoStatus === "setting-up" && (
        <p className="landing-demo-status">Setting up default repository…</p>
      )}

      {children}
    </main>
  );
}
