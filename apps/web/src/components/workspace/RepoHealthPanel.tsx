"use client";

import { useRef, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import type { ActivityBucket, ContributorSummary, OpStatus, RepoHistory, RepoOverview } from "../../lib/contracts";
import { buildRepoHealth, deriveGitHealth } from "./utils";

function Tip({ label }: { label: string }) {
  const [rect, setRect] = useState<DOMRect | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button
        ref={btnRef}
        type="button"
        className="health-tip"
        onMouseEnter={() => setRect(btnRef.current?.getBoundingClientRect() ?? null)}
        onMouseLeave={() => setRect(null)}
        aria-label={label}
      >
        ⓘ
      </button>
      {rect && typeof document !== "undefined" && createPortal(
        <div
          className="health-tip-popup"
          style={{
            position: "fixed",
            top: rect.bottom + 6,
            left: rect.left + rect.width / 2,
            transform: "translateX(-50%)",
          }}
        >
          {label}
        </div>,
        document.body,
      )}
    </>
  );
}

function ActivitySparkline({ buckets, weeks }: { buckets: ActivityBucket[]; weeks: number }) {
  const recent = buckets.slice(-weeks);
  const max = Math.max(...recent.map((b) => b.count), 1);
  const W = recent.length * 8;
  const H = 24;
  return (
    <div className="health-sparkline">
      <span className="health-metric-label">Activity</span>
      <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="health-sparkline-svg" aria-label="Commit activity">
        {recent.map((b, i) => {
          const h = Math.max(b.count > 0 ? 2 : 0, Math.round((b.count / max) * (H - 2)));
          return (
            <rect key={b.period} x={i * 8} y={H - h} width={6} height={h} fill={b.count > 0 ? "var(--green)" : "var(--border)"} rx={1}>
              <title>{b.period}: {b.count} commit{b.count === 1 ? "" : "s"}</title>
            </rect>
          );
        })}
      </svg>
    </div>
  );
}

function ContributorList({
  contributors,
  total,
  variant,
}: {
  contributors: ContributorSummary[];
  total: number;
  variant: "compact" | "full";
}) {
  const shown = variant === "compact" ? contributors.slice(0, 4) : contributors.slice(0, 10);
  if (shown.length === 0) return null;

  if (variant === "compact") {
    return (
      <div className="health-contributors-inline">
        <span className="health-metric-label">Contributors</span>
        <span className="health-contributors-names">
          {shown.map((c, i) => (
            <span key={c.name}>
              {i > 0 && <span className="health-sep">, </span>}
              {c.profileUrl ? (
                <a href={c.profileUrl} target="_blank" rel="noopener noreferrer" className="health-contributor-link">
                  {c.name}
                </a>
              ) : (
                <span>{c.name}</span>
              )}
            </span>
          ))}
          {contributors.length > 4 && (
            <span className="health-sep"> +{contributors.length - 4}</span>
          )}
        </span>
      </div>
    );
  }

  return (
    <div className="health-contributors">
      <span className="health-metric-label">Contributors</span>
      {shown.map((c) => {
        const pct = total > 0 ? Math.round((c.commitCount / total) * 100) : 0;
        return (
          <div key={c.name} className="health-contributor-row">
            {c.profileUrl ? (
              <a
                href={c.profileUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="health-contributor-name health-contributor-link"
              >
                {c.name}
              </a>
            ) : (
              <span className="health-contributor-name">{c.name}</span>
            )}
            <div className="health-contributor-bar-wrap">
              <div className="health-contributor-bar" style={{ width: `${pct}%` }} />
            </div>
            <span className="health-contributor-count">{c.commitCount}</span>
          </div>
        );
      })}
    </div>
  );
}

export function RepoHealthPanel({
  overview,
  repoHistory,
  historyCapability,
  pullingHistory,
  historyPulled,
  onPullHistory,
  onFocusNode,
  variant = "compact",
}: {
  overview: RepoOverview;
  repoHistory: RepoHistory | null;
  historyCapability: OpStatus | null;
  pullingHistory?: boolean;
  historyPulled?: boolean;
  onPullHistory?: () => void;
  onFocusNode?: (nodeId: string) => void;
  variant?: "compact" | "full";
}) {
  const health = useMemo(() => buildRepoHealth(overview), [overview]);
  const gitHealth = useMemo(() => (repoHistory ? deriveGitHealth(repoHistory) : null), [repoHistory]);
  const topChurnFiles = useMemo(
    () => (repoHistory ? [...repoHistory.files].sort((a, b) => b.churn - a.churn).slice(0, variant === "full" ? 8 : 3) : []),
    [repoHistory, variant],
  );

  const hotspotFile = useMemo(
    () =>
      repoHistory?.files.length
        ? [...repoHistory.files].sort((a, b) => (a.hotspotRank ?? 999) - (b.hotspotRank ?? 999))[0] ?? null
        : null,
    [repoHistory],
  );

  const godModules = useMemo(() => {
    if (!overview.graph?.edges) return [];
    const outDegree = new Map<string, number>();
    for (const e of overview.graph.edges) {
      if (e.kind === "imports") outDegree.set(e.source, (outDegree.get(e.source) ?? 0) + 1);
    }
    const MIN_OUT = 3;
    return overview.graph.nodes
      .map((n) => ({ ...n, fanOut: outDegree.get(n.id) ?? 0 }))
      .filter((n) => n.fanOut > MIN_OUT)
      .sort((a, b) => b.fanOut - a.fanOut)
      .slice(0, variant === "full" ? 3 : 1);
  }, [overview, variant]);

  const weeks = variant === "full" ? 24 : 12;

  return (
    <section className={`health-panel health-panel--${variant}`}>
      <div className="health-metrics">

        {/* ── Structural ── */}
        <div className="health-section-label">Structure</div>

        <div className={`health-insight-badge${health.importCycles === 0 ? " health-insight-badge--ok" : " health-insight-badge--warn"}`}>
          <span className="health-insight-icon">{health.importCycles === 0 ? "✓" : "!"}</span>
          <span>
            {health.importCycles === 0
              ? "No cycles"
              : `${health.importCycles} import cycle${health.importCycles === 1 ? "" : "s"}`}
          </span>
          {health.importCycles > 0 && (
            <Tip label="Circular imports (A→B→A) — can cause runtime errors and tight coupling" />
          )}
        </div>

        {godModules.length > 0 && (
          <div className="health-insight-badge health-insight-badge--warn">
            <span className="health-insight-icon">↗</span>
            {variant === "full" ? (
              <span>
                God module{godModules.length > 1 ? "s" : ""}:{" "}
                {godModules.map((n, i) => {
                  const nodeId = n.id;
                  return (
                    <span key={n.id}>
                      {i > 0 && ", "}
                      {onFocusNode ? (
                        <button
                          type="button"
                          className="health-inline-link"
                          onClick={() => onFocusNode(nodeId)}
                        >
                          {n.label ?? n.path?.split("/").slice(-1)[0] ?? n.id}
                        </button>
                      ) : (
                        <strong>{n.label ?? n.path?.split("/").slice(-1)[0] ?? n.id}</strong>
                      )}
                      <span className="health-metric-note"> ({n.fanOut} imports)</span>
                    </span>
                  );
                })}
              </span>
            ) : (
              <span>
                God module: <strong>{godModules[0]?.label ?? godModules[0]?.path?.split("/").slice(-1)[0]}</strong>
                <span className="health-metric-note"> ({godModules[0]?.fanOut} imports)</span>
              </span>
            )}
            <Tip label="High fan-out — this file imports many others, often a structural smell" />
          </div>
        )}

        <div className={`health-insight-badge${health.isolatedFiles === 0 ? " health-insight-badge--ok" : ""}`}>
          <span className="health-insight-icon">{health.isolatedFiles === 0 ? "✓" : "○"}</span>
          <span>
            {health.isolatedFiles === 0
              ? "All files connected"
              : `${health.isolatedFiles} isolated file${health.isolatedFiles === 1 ? "" : "s"}`}
          </span>
        </div>

        {/* ── Git history ── */}
        {historyCapability !== "unsupported" && (
          <>
            <div className="health-divider">Git history</div>

            {gitHealth ? (
              <>
                {repoHistory && repoHistory.activityBuckets.length > 0 && (
                  <ActivitySparkline buckets={repoHistory.activityBuckets} weeks={weeks} />
                )}

                <div className="health-metric">
                  <span className="health-metric-label">Bus factor</span>
                  <span className="health-metric-value">{gitHealth.busFactor.value}</span>
                  <span className="health-metric-note">{gitHealth.busFactor.note}</span>
                  <Tip label="How many contributors hold 70% of commits — low = key-person risk" />
                </div>

                {variant === "full" && (
                  <>
                    <div className="health-metric">
                      <span className="health-metric-label">Maintenance</span>
                      <span className="health-metric-value">{gitHealth.maintenance.value}</span>
                      <span className="health-metric-note">{gitHealth.maintenance.note}</span>
                    </div>
                    <div className="health-metric">
                      <span className="health-metric-label">Growth velocity</span>
                      <span className="health-metric-value">{gitHealth.growthVelocity.value}</span>
                      <span className="health-metric-note">{gitHealth.growthVelocity.note}</span>
                    </div>
                  </>
                )}

                {hotspotFile && variant === "compact" && (
                  <div className="health-insight-badge health-insight-badge--warn">
                    <span className="health-insight-icon">↑</span>
                    <span>Hotspot: <strong>{hotspotFile.path.split("/").slice(-1)[0]}</strong></span>
                    <Tip label="High churn × high centrality — riskiest file to touch" />
                  </div>
                )}

                {topChurnFiles.length > 0 && (
                  <div className="health-churn-list">
                    <span className="health-metric-label">High churn</span>
                    {variant === "compact" ? (
                      <div className="health-churn-plain">
                        {topChurnFiles.map((f) => (
                          <span key={f.path} className="health-churn-plain-item" title={f.path}>
                            {f.path.split("/").slice(-1)[0]}
                            <span className="health-churn-pill-count"> {f.churn}×</span>
                          </span>
                        ))}
                      </div>
                    ) : (
                      <div className="health-churn-pills">
                        {topChurnFiles.map((f) => {
                          const node = overview.graph.nodes.find((n) => n.path === f.path);
                          return node && onFocusNode ? (
                            <button
                              key={f.path}
                              type="button"
                              className="health-churn-pill health-churn-pill--link"
                              onClick={() => onFocusNode(node.id)}
                              title={f.path}
                            >
                              <span className="health-churn-pill-name">{f.path.split("/").slice(-1)[0]}</span>
                              <span className="health-churn-pill-count">{f.churn}×</span>
                            </button>
                          ) : (
                            <div key={f.path} className="health-churn-pill" title={f.path}>
                              <span className="health-churn-pill-name">{f.path.split("/").slice(-1)[0]}</span>
                              <span className="health-churn-pill-count">{f.churn}×</span>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}

                {repoHistory && repoHistory.topContributors.length > 0 && (
                  <ContributorList
                    contributors={repoHistory.topContributors}
                    total={repoHistory.totalCommits}
                    variant={variant}
                  />
                )}
              </>
            ) : (
              <div className="health-history-cta">
                <p className="health-history-cta-text">
                  Pull git history to unlock contributor breakdown, commit activity, hotspots, and bus factor.
                </p>
                {onPullHistory && (
                  <button
                    type="button"
                    className="health-history-cta-btn"
                    onClick={onPullHistory}
                    disabled={pullingHistory}
                  >
                    {pullingHistory ? "Pulling…" : "Pull history"}
                  </button>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
