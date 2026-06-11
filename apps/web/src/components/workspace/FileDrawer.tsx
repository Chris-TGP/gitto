"use client";

import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { getFileExplanation, getFileHistoryDetail } from "../../lib/api";
import type { FileHistoryDetail, GraphNodeKind, OpStatus, RepoFile, RepoOverview } from "../../lib/contracts";
import type { Eli5Status, HighlightedLine, LineRange } from "./types";
import { formatBytes, formatHistoryAge, kindColors, splitLines, toShikiLanguage } from "./utils";

function renderShikiLine(tokens: HighlightedLine | undefined, fallbackLine: string): ReactNode[] {
  if (!tokens?.length) {
    return [<span key="fallback">{fallbackLine}</span>];
  }

  return tokens.map((token, index) => (
    <span
      key={`${index}:${token.content}`}
      style={{
        color: token.color,
        fontStyle: token.fontStyle === 1 ? "italic" : undefined,
        fontWeight: token.fontStyle === 2 ? 700 : undefined,
      }}
    >
      {token.content}
    </span>
  ));
}

function CodeListing({ file, highlight, isDark }: { file: RepoFile; highlight: LineRange | null; isDark: boolean }) {
  const lines = useMemo(() => splitLines(file.content), [file.content]);
  const [highlightedLines, setHighlightedLines] = useState<HighlightedLine[] | null>(null);

  useEffect(() => {
    let cancelled = false;
    setHighlightedLines(null);

    async function highlightCode() {
      try {
        const { codeToTokens } = await import("shiki");
        const result = await codeToTokens(file.content || " ", {
          lang: toShikiLanguage(file),
          theme: isDark ? "github-dark" : "github-light",
        });
        if (!cancelled) {
          setHighlightedLines(result.tokens);
        }
      } catch {
        if (!cancelled) {
          setHighlightedLines(null);
        }
      }
    }

    void highlightCode();

    return () => {
      cancelled = true;
    };
  }, [file, isDark]);

  return (
    <pre className="code-listing">
      {lines.map((line, index) => {
        const lineNumber = index + 1;
        const highlighted = highlight
          ? lineNumber >= highlight.startLine && lineNumber <= highlight.endLine
          : false;

        return (
          <code key={lineNumber} className={highlighted ? "code-line code-line-highlighted" : "code-line"}>
            <span>{lineNumber}</span>
            <b>{renderShikiLine(highlightedLines?.[index], line || " ")}</b>
          </code>
        );
      })}
    </pre>
  );
}

type SparklineStatus = "idle" | "fetching" | "done" | "no-history" | "no-commits" | "error";

function CommitSparkline({ historyDetail }: { historyDetail: FileHistoryDetail }) {
  const sorted = [...historyDetail.activityBuckets].sort((a, b) => a.period.localeCompare(b.period));
  const bars = sorted.slice(-24);
  const maxCount = Math.max(...bars.map((b) => b.count), 1);
  const BAR_H = 32;

  return (
    <svg
      className="file-stats-sparkline"
      viewBox={`0 0 ${bars.length * 7} ${BAR_H}`}
      preserveAspectRatio="none"
      aria-label="Commit activity"
      role="img"
    >
      {bars.map((b, i) => {
        const h = b.count > 0 ? Math.max(2, Math.round((b.count / maxCount) * BAR_H)) : 0;
        return (
          <rect
            key={b.period}
            x={i * 7}
            y={BAR_H - h}
            width={5}
            height={h}
            rx={1}
            className={b.count > 0 ? "file-stats-spark-bar" : "file-stats-spark-bar-zero"}
          />
        );
      })}
    </svg>
  );
}

export function FileDrawer({
  file,
  status,
  error,
  highlight,
  repoId,
  isDark,
  importCount,
  usedByCount,
  moduleName,
  nodeKind,
  overview,
  fileHotspotRank,
  historyPulled,
  pullingHistory,
  onPullHistory,
  historyCapability,
  canExplain,
  onResync,
  onClose,
}: {
  file: RepoFile | null;
  status: "idle" | "loading" | "error";
  error: string | null;
  highlight: LineRange | null;
  repoId: string;
  isDark: boolean;
  importCount?: number;
  usedByCount?: number;
  moduleName?: string | null;
  nodeKind?: GraphNodeKind;
  overview?: RepoOverview | null;
  fileHotspotRank?: number | null;
  historyPulled?: boolean;
  pullingHistory?: boolean;
  onPullHistory?: () => void;
  historyCapability?: OpStatus | null;
  canExplain?: boolean;
  onResync?: () => void;
  onClose: () => void;
}) {
  const [eli5Status, setEli5Status] = useState<Eli5Status>("idle");
  const [eli5Text, setEli5Text] = useState<string | null>(null);
  const [eli5Model, setEli5Model] = useState<string | null>(null);
  const [eli5Error, setEli5Error] = useState<string | null>(null);
  const [sparkStatus, setSparkStatus] = useState<SparklineStatus>("idle");
  const [fileHistDetail, setFileHistDetail] = useState<FileHistoryDetail | null>(null);
  const [workbenchHeight, setWorkbenchHeight] = useState<number | null>(null);
  const dragStartY = useRef<number | null>(null);
  const dragStartH = useRef<number>(0);
  const workbenchRef = useRef<HTMLElement | null>(null);

  function onDragHandlePointerDown(e: React.PointerEvent<HTMLDivElement>) {
    e.preventDefault();
    const el = workbenchRef.current;
    if (!el) return;
    dragStartY.current = e.clientY;
    dragStartH.current = el.getBoundingClientRect().height;
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  }

  function onDragHandlePointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (dragStartY.current === null) return;
    const delta = dragStartY.current - e.clientY;
    const MIN = 320;
    const MAX = Math.round(window.innerHeight * 0.78);
    setWorkbenchHeight(Math.min(MAX, Math.max(MIN, dragStartH.current + delta)));
  }

  function onDragHandlePointerUp() {
    dragStartY.current = null;
  }

  useEffect(() => {
    setEli5Status("idle");
    setEli5Text(null);
    setEli5Model(null);
    setEli5Error(null);
  }, [file?.path]);

  useEffect(() => {
    if (!file?.path) return;
    setSparkStatus("fetching");
    setFileHistDetail(null);
    let cancelled = false;
    getFileHistoryDetail(repoId, file.path)
      .then((detail) => {
        if (cancelled) return;
        if (!detail || detail.totalCommits === 0) {
          setSparkStatus("no-commits");
        } else {
          setFileHistDetail(detail);
          setSparkStatus("done");
        }
      })
      .catch(() => {
        if (!cancelled) setSparkStatus("error");
      });
    return () => { cancelled = true; };
  }, [repoId, file?.path]);

  async function handleExplain() {
    if (eli5Status !== "idle" || !file) return;
    setEli5Status("loading");
    try {
      const result = await getFileExplanation(repoId, file.path);
      setEli5Text(result.explanation);
      setEli5Model(result.explanationModel ?? null);
      setEli5Status("done");
    } catch (err) {
      setEli5Error(err instanceof Error ? err.message : "Explanation failed");
      setEli5Status("error");
    }
  }

  const hasConnectivity = (importCount ?? 0) > 0 || (usedByCount ?? 0) > 0;

  if (!file && status === "idle" && !error) {
    return null;
  }

  return (
    <aside
      className="file-workbench"
      aria-label="Raw file reader"
      ref={workbenchRef}
      style={workbenchHeight != null ? { height: `${workbenchHeight}px` } : undefined}
    >
      <div
        className="file-workbench-drag-handle"
        onPointerDown={onDragHandlePointerDown}
        onPointerMove={onDragHandlePointerMove}
        onPointerUp={onDragHandlePointerUp}
        role="separator"
        aria-label="Drag to resize file workbench"
      />
      <div className="file-workbench-header">
        <div className="file-title-block">
          <p className="eyebrow">File Workbench</p>
          <h2>{file?.path ?? "Opening file..."}</h2>
        </div>
        {file ? (
          <p className="file-meta">
            <span>{file.language ?? "Plain text"}</span>
            <span>{file.lineCount} lines</span>
            <span>{formatBytes(file.sizeBytes)}</span>
          </p>
        ) : null}
        <button className="file-close-button" type="button" onClick={onClose} aria-label="Close file reader">
          Close
        </button>
      </div>

      <div className="file-workbench-split">
        <div className="file-workbench-source-pane">
          {status === "loading" ? (
            <div className="file-loading">Reading file from repository...</div>
          ) : null}
          {status === "error" && error ? <p className="file-error">{error}</p> : null}
          {file ? <CodeListing file={file} highlight={highlight} isDark={isDark} /> : null}
        </div>

        <div className="file-workbench-eli5-pane">
          <div className="file-eli5-zone">
            {eli5Status === "idle" ? (
              canExplain === false ? (
                <p className="eli5-nudge">Configure a model provider to get plain-English file explanations.</p>
              ) : (
                <button
                  type="button"
                  className="eli5-trigger-btn"
                  onClick={() => { void handleExplain(); }}
                  disabled={!file}
                >
                  Explain this file
                </button>
              )
            ) : eli5Status === "loading" ? (
              <div className="eli5-skeleton-wrap">
                <div className="eli5-skeleton" />
                <div className="eli5-skeleton eli5-skeleton-mid" />
                <div className="eli5-skeleton eli5-skeleton-short" />
              </div>
            ) : eli5Status === "error" ? (
              <p className="file-error">{eli5Error}</p>
            ) : eli5Text ? (
              <div className="eli5-panel">
                <p className="eli5-text">{eli5Text}</p>
                {eli5Model && <span className="eli5-model-cue">explained by {eli5Model}</span>}
              </div>
            ) : null}
          </div>

          {file && (
            <div className="file-stats-block">
              {(moduleName || nodeKind) && (
                <div className="file-stats-row file-stats-identity">
                  {moduleName && (
                    <span className="file-stats-module">module · {moduleName}</span>
                  )}
                  {nodeKind && (
                    <span
                      className="file-stats-kind-badge"
                      style={{ background: kindColors[nodeKind] ?? "#737373" }}
                    >
                      {nodeKind}
                    </span>
                  )}
                </div>
              )}

              {hasConnectivity && (
                <div className="file-stats-row file-stats-connectivity">
                  <span>↗ imports {importCount ?? 0}</span>
                  <span className="file-stats-sep">·</span>
                  <span>← used by {usedByCount ?? 0}</span>
                </div>
              )}

              {sparkStatus === "done" && fileHistDetail && fileHistDetail.lastCommitDate && (
                <div className="file-stats-row file-stats-last-modified">
                  <span>Last changed {formatHistoryAge(fileHistDetail.lastCommitDate)}</span>
                  {fileHistDetail.lastAuthorName && (
                    <span className="file-stats-muted"> · {fileHistDetail.lastAuthorName}</span>
                  )}
                </div>
              )}

              {fileHotspotRank != null && (
                <div className="file-stats-row file-stats-churn-rank">
                  {fileHotspotRank > 0.66 ? (
                    <span className="file-stats-verdict file-stats-verdict--warn">Hot</span>
                  ) : fileHotspotRank > 0.33 ? (
                    <span className="file-stats-churn-active">Active</span>
                  ) : (
                    <span className="file-stats-muted">Stable</span>
                  )}
                </div>
              )}

              <div className="file-stats-row file-stats-sparkline-row">
                {sparkStatus === "fetching" && (
                  <span className="file-stats-muted">Loading activity…</span>
                )}
                {sparkStatus === "no-commits" && (
                  <span className="file-stats-muted">No commit history</span>
                )}
                {sparkStatus === "error" && (
                  <span className="file-stats-muted">History unavailable</span>
                )}
                {sparkStatus === "done" && fileHistDetail && (
                  <CommitSparkline historyDetail={fileHistDetail} />
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
