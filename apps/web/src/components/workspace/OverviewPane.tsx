"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { checkStaleness, getRepoSummary, getUpstreamDiff, syncRepo } from "../../lib/api";
import type { EntityChange, OpStatus, RepoHistory, RepoOverview, SummarySource, UpstreamDiff } from "../../lib/contracts";
import type { OverviewHighlight } from "./types";
import { buildStructuralSummary, formatHistoryAge, graphFilterIcons, languageColors } from "./utils";
import { RepoHealthPanel } from "./RepoHealthPanel";

function LanguageColourStrip({ languages }: { languages: import("../../lib/contracts").LanguageStat[] }) {
  const [open, setOpen] = useState(false);
  const visible = languages.filter((l) => l.percentage > 0);
  if (!visible.length) return null;
  return (
    <div
      className="lang-colour-strip-wrap"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <div className="lang-colour-strip" aria-label="Language breakdown">
        {visible.map((l) => (
          <span
            key={l.language}
            className="lang-colour-segment"
            style={{ background: languageColors[l.language] ?? "#8b8b8b", width: `${l.percentage}%` }}
          />
        ))}
      </div>
      {open && (
        <div className="lang-colour-popover" role="tooltip">
          {visible.map((l) => (
            <div key={l.language} className="lang-colour-popover-row">
              <span className="lang-colour-swatch" style={{ background: languageColors[l.language] ?? "#8b8b8b" }} />
              <span className="lang-colour-name">{l.language}</span>
              <span className="lang-colour-pct">{l.percentage.toFixed(1)}%</span>
              <span className="lang-colour-files">{l.fileCount} file{l.fileCount === 1 ? "" : "s"}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function OverviewPane({
  overview,
  repoId,
  source,
  highlight,
  onHighlight,
  pullingHistory,
  historyPulled,
  historyError,
  onPullHistory,
  onResynced,
  repoHistory,
  historyCapability,
  onFocusNode,
}: {
  overview: RepoOverview;
  repoId: string;
  source: "api" | "error";
  highlight: OverviewHighlight | null;
  onHighlight: (h: OverviewHighlight | null) => void;
  pullingHistory?: boolean;
  historyPulled?: boolean;
  historyError?: string | null;
  onPullHistory?: () => void;
  onResynced?: () => Promise<void>;
  repoHistory?: RepoHistory | null;
  historyCapability?: OpStatus | null;
  onFocusNode?: (nodeId: string) => void;
}) {
  const initial = overview.summary;
  const hasInitial = typeof initial === "string";

  const [displaySummary, setDisplaySummary] = useState<string | null>(hasInitial ? initial : null);
  const [displaySource, setDisplaySource] = useState<SummarySource | null>(
    hasInitial ? (overview.summarySource ?? null) : null,
  );
  const [displayModel, setDisplayModel] = useState<string | null>(
    hasInitial ? (overview.summaryModel ?? null) : null,
  );
  const [panelState, setPanelState] = useState<"immediate" | "skeleton" | "reveal">(
    hasInitial ? "immediate" : "skeleton",
  );

  const [upstreamStatus, setUpstreamStatus] = useState<"current" | "stale" | "unknown" | null>(
    overview.upstreamStatus ?? null,
  );
  const [lastCheckAt, setLastCheckAt] = useState<string | null>(overview.lastUpstreamCheckAt ?? null);
  const [lastKnownHead, setLastKnownHead] = useState<string | null>(overview.lastKnownUpstreamHead ?? null);
  const [checkingNow, setCheckingNow] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const [upstreamDiff, setUpstreamDiff] = useState<UpstreamDiff | null>(null);
  const [upstreamDiffStatus, setUpstreamDiffStatus] = useState<"idle" | "loading" | "error">("idle");
  const [diffShowAll, setDiffShowAll] = useState(false);
  const pillRowRef = useRef<HTMLDivElement>(null);
  const summarySrcRef = useRef<HTMLDivElement>(null);
  const [openPill, setOpenPill] = useState<"nodes" | "currency" | "depth" | "activity" | "summarysource" | "health" | null>(null);

  useEffect(() => {
    if (!openPill) return;
    function handleOutsideClick(e: MouseEvent) {
      const t = e.target as Element;
      if (
        (pillRowRef.current && pillRowRef.current.contains(t)) ||
        (summarySrcRef.current && summarySrcRef.current.contains(t))
      ) return;
      setOpenPill(null);
    }
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setOpenPill(null);
    }
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [openPill]);

  useEffect(() => {
    if (hasInitial) return;

    let cancelled = false;

    const fallbackId = setTimeout(() => {
      if (!cancelled) {
        setDisplaySummary(buildStructuralSummary(overview));
        setDisplaySource(null);
        setPanelState("reveal");
      }
    }, 35000);

    void (async () => {
      try {
        const result = await getRepoSummary(repoId);
        if (!cancelled && result.summary) {
          clearTimeout(fallbackId);
          setDisplaySummary(result.summary);
          setDisplaySource(result.summarySource);
          setDisplayModel(result.summaryModel ?? null);
          setPanelState("reveal");
        }
      } catch {
        // fallbackId handles the structural fallback
      }
    })();

    return () => {
      cancelled = true;
      clearTimeout(fallbackId);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (openPill !== "currency") return;
    if (upstreamStatus !== "stale") return;
    if (upstreamDiff !== null || upstreamDiffStatus === "loading") return;
    setUpstreamDiffStatus("loading");
    getUpstreamDiff(repoId).then((diff) => {
      setUpstreamDiff(diff);
      setUpstreamDiffStatus("idle");
    }).catch(() => {
      setUpstreamDiffStatus("error");
    });
  }, [openPill, upstreamStatus]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleCheckNow() {
    setCheckingNow(true);
    try {
      const result = await checkStaleness(repoId);
      setUpstreamStatus(result.upstreamStatus);
      setLastCheckAt(result.lastUpstreamCheckAt);
      setLastKnownHead(result.lastKnownUpstreamHead);
    } catch {
      // keep existing state on failure
    } finally {
      setCheckingNow(false);
    }
  }

  async function handleSync() {
    setSyncing(true);
    setSyncMessage(null);
    try {
      const status = await syncRepo(repoId);
      if (status === "synced" && onResynced) {
        await onResynced();
      } else if (status === "no_change") {
        setSyncMessage("Already up to date");
        setTimeout(() => setSyncMessage(null), 3000);
      }
    } catch (err) {
      setSyncMessage(err instanceof Error ? err.message : "Sync failed");
    } finally {
      setSyncing(false);
    }
  }

  function togglePill(pill: typeof openPill) {
    setOpenPill((p) => (p === pill ? null : pill));
  }

  const isRemote = overview.ingestKind === "remote";

  const activityData = useMemo(() => {
    if (!repoHistory) return null;
    const sorted = [...repoHistory.activityBuckets].sort((a, b) => b.period.localeCompare(a.period));
    const last4 = sorted.slice(0, 4).reduce((s, b) => s + b.count, 0);
    const last13 = sorted.slice(0, 13).reduce((s, b) => s + b.count, 0);
    const signal = last4 > 0 ? "active" as const : last13 > 0 ? "quiet" as const : "dormant" as const;
    return { signal, last4, last13 };
  }, [repoHistory]);

  const currencyLabel = isRemote
    ? upstreamStatus === "current" ? "fresh"
      : upstreamStatus === "stale" ? "stale"
      : "·"
    : "local";

  return (
    <section className="overview-pane" aria-label="Repository overview">
      <LanguageColourStrip languages={overview.languages} />
      <div className="overview-pane-body">
        <div className="overview-summary-col">
          <div ref={pillRowRef} className="overview-stat-pills">

            {/* Nodes pill */}
            <div className={`overview-pill${openPill === "nodes" ? " overview-pill--active" : ""}`}>
              <button type="button" onClick={() => togglePill("nodes")} title="Node breakdown">
                {overview.graph.nodes.length} nodes
              </button>
              {openPill === "nodes" && (
                <div className="nodes-pill-flyout pill-flyout">
                  {(["module", "file", "route", "test", "config"] as const).map((kind) => {
                    const count = overview.graph.nodes.filter((n) => n.kind === kind).length;
                    if (!count) return null;
                    return (
                      <div key={kind} className="pill-flyout-row">
                        <span className="pill-flyout-icon">{graphFilterIcons[kind]}</span>
                        <span className="pill-flyout-count">{count}</span>
                        <span className="pill-flyout-label">{kind}s</span>
                      </div>
                    );
                  })}
                  {overview.entryPoints.length > 0 && (<>
                    <div className="pill-flyout-divider" />
                    <p className="pill-flyout-eyebrow">Entry points</p>
                    {overview.entryPoints.slice(0, 4).map((ep) => {
                      const nodeId = overview.graph.nodes.find((n) => n.path === ep.path)?.id;
                      return (
                        <div key={ep.path} className="pill-flyout-row">
                          {nodeId && onFocusNode ? (
                            <button type="button" className="pill-flyout-path-btn" onClick={() => { onFocusNode(nodeId); setOpenPill(null); }}>
                              {ep.path}
                            </button>
                          ) : (
                            <span className="pill-flyout-label pill-flyout-label--path">{ep.path}</span>
                          )}
                        </div>
                      );
                    })}
                  </>)}
                </div>
              )}
            </div>

            {/* Currency pill */}
            <div className={`overview-pill${openPill === "currency" ? " overview-pill--active" : ""}${currencyLabel === "fresh" ? " overview-pill--fresh" : currencyLabel === "stale" ? " overview-pill--stale" : ""}`}>
              <button type="button" onClick={() => togglePill("currency")} title="Repository currency">
                {currencyLabel}
              </button>
              {openPill === "currency" && (
                <div className="currency-pill-flyout pill-flyout">
                  {overview.indexedAt && (
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-label">Indexed {formatHistoryAge(overview.indexedAt)}</span>
                    </div>
                  )}
                  {isRemote && (
                    <div className="pill-flyout-row">
                      <span className={`provenance-verdict provenance-verdict-${upstreamStatus ?? "unknown"}`}>
                        {upstreamStatus ?? "unknown"}
                      </span>
                    </div>
                  )}
                  {isRemote && (overview.commitSha ?? lastKnownHead) && (
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-muted">
                        Pinned at {(overview.commitSha ?? lastKnownHead ?? "").slice(0, 7)}
                        {overview.commitDate ? ` · ${formatHistoryAge(overview.commitDate)}` : ""}
                      </span>
                    </div>
                  )}
                  {isRemote && lastCheckAt && (
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-muted">Last checked {formatHistoryAge(lastCheckAt)}</span>
                    </div>
                  )}
                  {isRemote && upstreamStatus === "stale" && (
                    <div className="pill-flyout-row">
                      <button
                        type="button"
                        className="provenance-resync-btn"
                        onClick={() => { void handleSync(); }}
                        disabled={syncing}
                      >
                        {syncing ? "Syncing…" : syncMessage ?? "Re-sync"}
                      </button>
                    </div>
                  )}
                  {isRemote && upstreamStatus === "stale" && (
                    <div className="upstream-diff-section">
                      <p className="upstream-diff-heading">What changed since this snapshot</p>
                      {upstreamDiffStatus === "loading" && (
                        <div className="upstream-diff-skeleton-wrap">
                          <div className="upstream-diff-skeleton" />
                          <div className="upstream-diff-skeleton upstream-diff-skeleton--short" />
                        </div>
                      )}
                      {upstreamDiffStatus === "error" && (
                        <p className="upstream-diff-unavail">Could not load diff — try re-syncing.</p>
                      )}
                      {upstreamDiff && !upstreamDiff.available && (
                        <p className="upstream-diff-unavail">Structural diff unavailable — re-sync to update.</p>
                      )}
                      {upstreamDiff?.available && upstreamDiff.entities.length === 0 && (
                        <p className="upstream-diff-empty">No structural changes detected.</p>
                      )}
                      {upstreamDiff?.available && upstreamDiff.entities.length > 0 && (() => {
                        const grouped: EntityChange[] = [
                          ...upstreamDiff.entities.filter(e => e.changeType === "added"),
                          ...upstreamDiff.entities.filter(e => e.changeType === "modified"),
                          ...upstreamDiff.entities.filter(e => e.changeType === "deleted"),
                        ];
                        const visible = diffShowAll ? grouped : grouped.slice(0, 8);
                        const hidden = grouped.length - 8;
                        return (<>
                          {visible.map((e, i) => (
                            <div key={`${e.filePath}:${e.entityName}:${i}`} className="upstream-diff-row">
                              <span className={`upstream-diff-glyph upstream-diff-glyph--${e.changeType}`}>
                                {e.changeType === "added" ? "+" : e.changeType === "modified" ? "~" : "−"}
                              </span>
                              <span className="upstream-diff-name">{e.entityName}</span>
                              <span className="upstream-diff-type">{e.entityType}</span>
                            </div>
                          ))}
                          {!diffShowAll && hidden > 0 && (
                            <button
                              type="button"
                              className="upstream-diff-more"
                              onClick={() => setDiffShowAll(true)}
                            >
                              and {hidden} more ↓
                            </button>
                          )}
                        </>);
                      })()}
                    </div>
                  )}
                  {isRemote && (
                    <div className="pill-flyout-row">
                      <button
                        type="button"
                        className="provenance-check-btn"
                        onClick={() => { void handleCheckNow(); }}
                        disabled={checkingNow}
                      >
                        {checkingNow ? "Checking…" : "Check now"}
                      </button>
                    </div>
                  )}
                  {!isRemote && (
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-muted">Local repository — no upstream to track.</span>
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Depth pill (conditional: remote repos only) */}
            {isRemote && overview.isShallow != null && (() => {
              const isShallow = overview.isShallow === true && !historyPulled;
              const depthLabel = historyPulled
                ? "✓ pulled"
                : overview.isShallow === true
                  ? `depth ${overview.cloneDepth ?? 1}`
                  : "full history";
              const colorMod = isShallow ? " overview-pill--shallow" : " overview-pill--full";
              const canPull = historyCapability === "available_on_demand" && !historyPulled && overview.isShallow === true;
              return (
                <div className={`overview-pill${colorMod}${openPill === "depth" ? " overview-pill--active" : ""}`}>
                  <button type="button" onClick={() => togglePill("depth")} title="Clone depth">
                    {depthLabel}
                  </button>
                  {openPill === "depth" && (
                    <div className="depth-pill-flyout pill-flyout">
                      {isShallow ? (
                        <>
                          <div className="pill-flyout-row">
                            <span className="pill-flyout-label">Clone depth: {overview.cloneDepth ?? 1}</span>
                          </div>
                          <div className="pill-flyout-row">
                            <span className="pill-flyout-muted">Shallow clones index faster but miss full commit history.</span>
                          </div>
                          {canPull && onPullHistory && (
                            <>
                              <div className="pill-flyout-divider" />
                              <div className="pill-flyout-row">
                                <button
                                  type="button"
                                  className="pill-flyout-action-btn"
                                  onClick={() => { onPullHistory(); setOpenPill(null); }}
                                  disabled={pullingHistory}
                                >
                                  {pullingHistory ? "Pulling…" : "Pull full history"}
                                </button>
                              </div>
                            </>
                          )}
                        </>
                      ) : (
                        <div className="pill-flyout-row">
                          <span className="pill-flyout-label">Full git history cloned.</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })()}

            {/* Activity pill (conditional: repoHistory non-null) */}
            {activityData && (
              <div className={`overview-pill overview-pill--${activityData.signal}${openPill === "activity" ? " overview-pill--active" : ""}`}>
                <button type="button" onClick={() => togglePill("activity")} title="Repository activity">
                  {activityData.signal}
                </button>
                {openPill === "activity" && (
                  <div className="activity-pill-flyout pill-flyout">
                    <p className="pill-flyout-heading">
                      {activityData.signal.charAt(0).toUpperCase() + activityData.signal.slice(1)}
                    </p>
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-label">{activityData.last4} commits in the last 30 days</span>
                    </div>
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-label">{activityData.last13} commits in the last 90 days</span>
                    </div>
                    <div className="pill-flyout-row">
                      <span className="pill-flyout-label">{repoHistory!.totalCommits} total commits</span>
                    </div>
                    {repoHistory!.topContributors.length > 0 && (<>
                      <div className="pill-flyout-divider" />
                      <div className="pill-flyout-row">
                        <span className="pill-flyout-muted">Top contributor: {repoHistory!.topContributors[0].name}</span>
                      </div>
                    </>)}
                  </div>
                )}
              </div>
            )}

            {/* Health pill */}
            <div className={`overview-pill${openPill === "health" ? " overview-pill--active" : ""}`}>
              <button
                type="button"
                onClick={() => togglePill("health")}
                aria-label="Repository health"
                title="Repository health"
              >
                Health
              </button>
              {openPill === "health" && (
                <div className="health-flyout">
                  <RepoHealthPanel
                    overview={overview}
                    repoHistory={repoHistory ?? null}
                    historyCapability={historyCapability ?? null}
                    pullingHistory={pullingHistory}
                    historyPulled={historyPulled}
                    onPullHistory={onPullHistory}
                    onFocusNode={onFocusNode}
                  />
                </div>
              )}
            </div>
          </div>

          {panelState === "skeleton" ? (
            <>
              <div className="summary-skeleton" />
              <div className="summary-skeleton summary-skeleton-short" />
            </>
          ) : displaySummary ? (
            <div ref={summarySrcRef} className={panelState === "reveal" ? "summary-reveal" : ""}>
              <p className="summary-text">
                {displaySummary}
                {displaySource && (
                  <button
                    type="button"
                    className={`summary-source-icon${openPill === "summarysource" ? " summary-source-icon--active" : ""}`}
                    onClick={() => { setOpenPill((p) => p === "summarysource" ? null : "summarysource"); }}
                    aria-label="Summary source info"
                    title="Summary source"
                  >ⓘ</button>
                )}
              </p>
              {openPill === "summarysource" && (
                <div className="summary-source-flyout">
                  {displayModel ? (
                    <p className="pill-flyout-label">AI summary · {displayModel}</p>
                  ) : (
                    <p className="pill-flyout-label">Auto-generated from repo structure — no AI</p>
                  )}
                </div>
              )}
            </div>
          ) : (
            <p className="overview-no-summary">No summary yet</p>
          )}
          {highlight && (
            <div className="overview-active-filter">
              <span>{highlight.value}</span>
              <button type="button" className="overview-clear-btn" onClick={() => onHighlight(null)}>
                clear
              </button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
