"use client";

import { Background, ReactFlow, type Edge, type Node, type ReactFlowInstance, type Viewport } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";

import { askQuestion, getAnswerHistory, getFileExplanation, getIndexedReposList, getRemoteRepoFile, getRepoFile, getRepoHistory, getRepoOverviewById, pullHistory, syncRepo, type IndexedRepo } from "../lib/api";
import type { Answer, AnswerHistory, Citation, CurrentUser, GraphNode, Journey, RepoFile, RepoHistory, RepoOverview } from "../lib/contracts";
import type { FlowNodeState, GraphFilterKey, GraphLayout, LineRange, OverviewHighlight } from "./workspace/types";
import { buildCitedNodeIds, buildNeighbourhoodNodeIds, buildNodeEvidence, buildOverviewHighlightNodeIds, buildSpotlightNodeIds, buildVisibleNodeIds, canOpenGraphNode, categoryColors, computeFocusLayout, computeLayoutPositions, defaultGraphFilters, detectInputType, filterShortLabels, formatHistoryAge, getNodePosition, graphFilterLabels, historyToAnswer, inferLanguageFromPath, kindColors, KIND_GLYPH, languageColors, nodeAccentColor, toFlowEdge, matchesOverviewHighlight, VALID_CONFIDENCE } from "./workspace/utils";
import { OverviewPane } from "./workspace/OverviewPane";
import { FileDrawer } from "./workspace/FileDrawer";
import { JourneyCallout } from "./workspace/JourneyCallout";
import { RepoHealthPanel } from "./workspace/RepoHealthPanel";

type RepoWorkspaceProps = {
  overview: RepoOverview | null;
  repoPath: string;
  source: "api" | "error";
  error?: string;
  currentUser?: CurrentUser | null;
  children?: React.ReactNode;
};

export function RepoWorkspace({ overview: initialOverview, repoPath, source, error, currentUser, children }: RepoWorkspaceProps) {
  const [overview, setOverview] = useState<RepoOverview | null>(initialOverview);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(initialOverview?.graph.nodes[0]?.id ?? null);
  const [flowInstance, setFlowInstance] = useState<ReactFlowInstance | null>(null);
  const [nodePositions, setNodePositions] = useState<Record<string, { x: number; y: number }>>({});
  const [graphFilters, setGraphFilters] = useState(defaultGraphFilters);
  const [neighbourhoodMode, setNeighbourhoodMode] = useState(false);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [evidenceMode, setEvidenceMode] = useState(true);
  const [openFile, setOpenFile] = useState<RepoFile | null>(null);
  const [fileHighlight, setFileHighlight] = useState<LineRange | null>(null);
  const [fileStatus, setFileStatus] = useState<"idle" | "loading" | "error">("idle");
  const [fileError, setFileError] = useState<string | null>(null);
  const [askStatus, setAskStatus] = useState<"idle" | "loading" | "error">("idle");
  const [askError, setAskError] = useState<string | null>(null);
  const [heroInput, setHeroInput] = useState(repoPath);
  const [inputType, setInputType] = useState<"local" | "github" | "gitlab" | "unknown">(() => detectInputType(repoPath));
  const [heroValidationError, setHeroValidationError] = useState<string | null>(null);
  const [answerHistory, setAnswerHistory] = useState<AnswerHistory[]>([]);
  const [expandedHistoryIds, setExpandedHistoryIds] = useState<Set<string>>(new Set());
  const [askFocused, setAskFocused] = useState(false);
  const [activeJourney, setActiveJourney] = useState<{ journey: Journey; stepIndex: number; walkIndex: number } | null>(null);
  const [journeyPickerOpen, setJourneyPickerOpen] = useState(false);
  const [conceptJourney, setConceptJourney] = useState<Journey | null>(null);
  const [conceptText, setConceptText] = useState("");
  const [narrationText, setNarrationText] = useState<string | null>(null);
  const [narrationStatus, setNarrationStatus] = useState<"idle" | "loading" | "done">("idle");
  const [repoHistory, setRepoHistory] = useState<RepoHistory | null>(null);
  const [pullingHistory, setPullingHistory] = useState(false);
  const [historyPulled, setHistoryPulled] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [graphLayout, setGraphLayout] = useState<GraphLayout>("grid");
  const [overviewHighlight, setOverviewHighlight] = useState<OverviewHighlight | null>(null);
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [activeModuleId, setActiveModuleId] = useState<string | null>(null);
  const [panelCollapsed, setPanelCollapsed] = useState(false);
  const [controlsCollapsed, setControlsCollapsed] = useState(false);
  const askTextareaRef = useRef<HTMLTextAreaElement>(null);
  const [galleryRepos, setGalleryRepos] = useState<IndexedRepo[]>([]);
  const [showRecent, setShowRecent] = useState(false);
  const [activeTab, setActiveTab] = useState<"ask" | "journeys" | "health">("ask");
  const [flowViewport, setFlowViewport] = useState<Viewport>({ x: 0, y: 0, zoom: 1 });
  const mapViewportRef = useRef<HTMLDivElement>(null);
  const narrationCache = useRef<Map<string, string>>(new Map());

  useEffect(() => {
    const saved = document.documentElement.getAttribute("data-theme");
    if (saved === "dark") setTheme("dark");
  }, []);

  async function handleSignOut() {
    await fetch("/auth/logout", { method: "POST" }).catch(() => {});
    window.location.href = "/login";
  }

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

  const isRemoteRepo = /^https?:\/\//i.test(repoPath);

  const caps = overview?.capabilities ?? null;
  const canAsk = caps ? caps.ops.ask !== "unsupported" : source === "api";
  const canJourneys = caps ? caps.ops.journeys !== "unsupported" : true;

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        (document.getElementById("command-repo-path") as HTMLInputElement | null)?.focus();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!canAsk || !overview?.repoId) return;
    getAnswerHistory(overview.repoId).then(setAnswerHistory).catch(() => {});
  }, [overview?.repoId, canAsk]);

  useEffect(() => {
    if (!overview?.repoId || caps?.ops.history !== "available") return;
    getRepoHistory(overview.repoId).then(setRepoHistory).catch(() => {});
  }, [overview?.repoId, caps?.ops.history]);

  useEffect(() => {
    void getIndexedReposList().then(setGalleryRepos);
  }, []);

  useEffect(() => {
    const focusNodeId = flatStops[activeJourney?.walkIndex ?? 0]?.id;
    if (!activeJourney || !focusNodeId) {
      setNarrationText(null);
      setNarrationStatus("idle");
      return;
    }
    if (narrationCache.current.has(focusNodeId)) {
      setNarrationText(narrationCache.current.get(focusNodeId)!);
      setNarrationStatus("done");
      return;
    }
    const node = overview?.graph.nodes.find((n) => n.id === focusNodeId);
    if (!node) {
      setNarrationText(null);
      setNarrationStatus("done");
      return;
    }
    if (node.kind === "module") {
      const mod = overview?.modules.find((m) => m.id === node.id);
      const text = mod?.summary ?? null;
      if (text) narrationCache.current.set(focusNodeId, text);
      setNarrationText(text);
      setNarrationStatus("done");
      return;
    }
    if (node.summary) {
      narrationCache.current.set(focusNodeId, node.summary);
      setNarrationText(node.summary);
      setNarrationStatus("done");
      return;
    }
    if (!node.path) {
      setNarrationText(null);
      setNarrationStatus("done");
      return;
    }
    let cancelled = false;
    setNarrationText(null);
    setNarrationStatus("loading");
    void (async () => {
      try {
        const result = await getFileExplanation(overview?.repoId ?? "", node.path!);
        if (!cancelled) {
          const text = result.explanation || null;
          if (text) narrationCache.current.set(focusNodeId, text);
          setNarrationText(text);
          setNarrationStatus("done");
        }
      } catch {
        if (!cancelled) {
          setNarrationText(null);
          setNarrationStatus("done");
        }
      }
    })();
    return () => { cancelled = true; };
  }, [activeJourney?.journey.id, activeJourney?.walkIndex]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (activeJourney !== null) setActiveTab("journeys");
    if (activeJourney?.journey.id) narrationCache.current = new Map();
  }, [activeJourney?.journey.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const selectedNode = overview?.graph.nodes.find((node) => node.id === selectedNodeId) ?? null;
  const citedNodeIds = useMemo(() => overview ? buildCitedNodeIds(overview, answer) : new Set<string>(), [overview, answer]);
  const spotlightNodeIds = useMemo(
    () => overview ? buildSpotlightNodeIds(overview, citedNodeIds) : new Set<string>(),
    [overview, citedNodeIds],
  );
  const neighbourhoodNodeIds = useMemo(
    () => overview ? buildNeighbourhoodNodeIds(overview, selectedNodeId) : new Set<string>(),
    [overview, selectedNodeId],
  );
  const visibleNodeIds = useMemo(
    () => overview ? buildVisibleNodeIds(overview, graphFilters) : new Set<string>(),
    [overview, graphFilters],
  );
  const overviewHighlightNodeIds = useMemo(
    () => overview ? buildOverviewHighlightNodeIds(overview, overviewHighlight) : new Set<string>(),
    [overview, overviewHighlight],
  );
  const moduleFilterNodeIds = useMemo(() => {
    if (!activeModuleId || !overview) return null;
    const ids = new Set<string>([activeModuleId]);
    overview.graph.edges.forEach((e) => {
      if (e.source === activeModuleId && e.kind === "contains") ids.add(e.target);
    });
    return ids;
  }, [overview, activeModuleId]);

  const fileDrawerNode = useMemo(() => {
    if (!openFile || !overview) return null;
    return overview.graph.nodes.find((n) => n.path === openFile.path) ?? null;
  }, [openFile, overview]);

  const fileDrawerStats = useMemo(() => {
    if (!fileDrawerNode || !overview) return { importCount: 0, usedByCount: 0, moduleName: null, nodeKind: undefined } as const;
    const edges = overview.graph.edges;
    const importCount = edges.filter((e) => e.source === fileDrawerNode.id && e.kind === "imports").length;
    const usedByCount = edges.filter((e) => e.target === fileDrawerNode.id && e.kind === "imports").length;
    const containsEdge = edges.find((e) => e.target === fileDrawerNode.id && e.kind === "contains");
    const moduleName = containsEdge ? (overview.graph.nodes.find((n) => n.id === containsEdge.source)?.label ?? null) : null;
    return { importCount, usedByCount, moduleName, nodeKind: fileDrawerNode.kind };
  }, [fileDrawerNode, overview]);

  const fileHotspotRank = useMemo(
    () => (repoHistory && openFile ? (repoHistory.files.find((f) => f.path === openFile.path)?.hotspotRank ?? null) : null),
    [repoHistory, openFile],
  );

  const flatStops = useMemo(
    () =>
      activeJourney?.journey.steps.flatMap((s, si) =>
        s.focusNodeIds.map((id) => ({ id, stepIndex: si })),
      ) ?? [],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [activeJourney?.journey.id],
  );

  const activeStopNodeId = flatStops[activeJourney?.walkIndex ?? 0]?.id ?? null;

  const recentRepos = useMemo(() => {
    const sorted = [...galleryRepos].sort((a, b) => {
      if (!a.indexedAt) return 1;
      if (!b.indexedAt) return -1;
      return b.indexedAt.localeCompare(a.indexedAt);
    });
    const seen = new Set<string>();
    const deduped: IndexedRepo[] = [];
    for (const r of sorted) {
      if (!r.sourceUrl.includes("/tmp/") && !seen.has(r.sourceUrl)) {
        seen.add(r.sourceUrl);
        deduped.push(r);
      }
    }
    return deduped.slice(0, 10);
  }, [galleryRepos]);

  const nodes = (overview?.graph.nodes ?? [])
    .filter((node) => visibleNodeIds.has(node.id))
    .filter((node) => !moduleFilterNodeIds || moduleFilterNodeIds.has(node.id))
    .map((node, index) =>
      toFlowNode(node, index, {
        selected: node.id === selectedNodeId,
        cited: citedNodeIds.has(node.id),
        spotlighted: spotlightNodeIds.has(node.id),
        evidenceMode: evidenceMode && citedNodeIds.size > 0,
        neighbourhoodMode,
        inNeighbourhood: neighbourhoodNodeIds.has(node.id),
        overviewHighlightMode: overviewHighlight !== null,
        inOverviewHighlight: overviewHighlightNodeIds.has(node.id),
        position: nodePositions[node.id],
        isDark: theme === "dark",
        journeyActive: node.id === activeStopNodeId,
      }),
    );
  const edges = ((overview?.graph.edges ?? []) as RepoOverview["graph"]["edges"])
    .filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
    .filter((edge) => !moduleFilterNodeIds || (moduleFilterNodeIds.has(edge.source) && moduleFilterNodeIds.has(edge.target)))
    .filter((edge) => graphFilters.imports || edge.kind !== "imports")
    .map((edge) =>
      toFlowEdge(
        edge,
        selectedNodeId,
        spotlightNodeIds,
        evidenceMode && citedNodeIds.size > 0,
        neighbourhoodMode,
        neighbourhoodNodeIds,
      ),
    ) satisfies Edge[];

  async function askDirectly(q: string) {
    const fd = new FormData();
    fd.append("question", q);
    await handleAsk(fd);
  }

  async function handleAsk(formData: FormData) {
    const nextQuestion = String(formData.get("question") ?? "").trim();
    if (!nextQuestion) {
      return;
    }

    setQuestion(nextQuestion);
    setAskStatus("loading");
    setAskError(null);

    try {
      const nextAnswer = await askQuestion({
        repoPath,
        repoId: overview!.repoId,
        question: nextQuestion,
        isRemote: isRemoteRepo,
      });
      setAnswer(nextAnswer);
      setEvidenceMode(true);
      setAskStatus("idle");
      getAnswerHistory(overview!.repoId).then(setAnswerHistory).catch(() => {});
    } catch (caughtError) {
      setAskStatus("error");
      setAskError(caughtError instanceof Error ? caughtError.message : "Question request failed");
    }
  }

  async function handleFileOpen(filePath: string, highlight?: LineRange) {
    setFileStatus("loading");
    setFileError(null);
    setFileHighlight(highlight ?? null);

    try {
      const file = isRemoteRepo
        ? await getRemoteRepoFile({ repoId: overview!.repoId, filePath })
        : await getRepoFile({ repoPath, filePath });
      setOpenFile(file);
      setFileStatus("idle");
    } catch (caughtError) {
      setFileStatus("error");
      setFileError(caughtError instanceof Error ? caughtError.message : "File request failed");
    }
  }

  function handleCitationOpen(citation: Citation) {
    const filePath = citation.filePath;
    const matchingNode = overview!.graph.nodes.find((node) => node.path === filePath);
    if (matchingNode) {
      setSelectedNodeId(matchingNode.id);
      focusNode(matchingNode);
    }
    void handleFileOpen(filePath, { startLine: citation.startLine, endLine: citation.endLine });
  }

  function focusNode(node: GraphNode) {
    const nodeIndex = overview!.graph.nodes.findIndex((item) => item.id === node.id);
    if (nodeIndex === -1) {
      return;
    }

    const position = nodePositions[node.id] ?? getNodePosition(nodeIndex);
    flowInstance?.setCenter(position.x + 105, position.y + 46, { zoom: 1.5, duration: 650 });
    document.querySelector(".map-panel")?.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => {
      if (flowInstance) setFlowViewport(flowInstance.getViewport());
    }, 700);
  }

  function fitGraph() {
    flowInstance?.fitView({ padding: 0.18, duration: 500 });
  }

  function focusSelectedNode() {
    if (selectedNode) {
      focusNode(selectedNode);
    }
  }

  function jumpToStop(idx: number) {
    if (!activeJourney) return;
    const stop = flatStops[idx];
    if (!stop) return;
    const graphNode = overview?.graph.nodes.find((n) => n.id === stop.id);
    setActiveJourney({ ...activeJourney, stepIndex: stop.stepIndex, walkIndex: idx });
    if (graphNode) { setSelectedNodeId(graphNode.id); focusNode(graphNode); }
  }

  function applyLayout(layout: GraphLayout) {
    setGraphLayout(layout);
    const visibleNodes = overview!.graph.nodes.filter((n) => visibleNodeIds.has(n.id));
    const positions = layout === "grid" ? {} : computeLayoutPositions(layout, visibleNodes, overview!.graph.edges);
    setNodePositions(positions);
    setTimeout(() => flowInstance?.fitView({ padding: 0.18, duration: 500 }), 50);
  }

  function applyFocusLayout(centreId: string) {
    const visibleNodes = overview!.graph.nodes.filter((n) => visibleNodeIds.has(n.id));
    const positions = computeFocusLayout(centreId, visibleNodes, overview!.graph.edges);
    setNodePositions(positions);
    setTimeout(() => flowInstance?.fitView({ padding: 0.22, duration: 500 }), 50);
  }

  function toggleModuleFilter(moduleId: string) {
    setActiveModuleId((prev) => (!moduleId || prev === moduleId ? null : moduleId));
    setTimeout(() => flowInstance?.fitView({ padding: 0.18, duration: 500 }), 50);
  }

  async function handlePullHistory() {
    setPullingHistory(true);
    setHistoryError(null);
    setHistoryPulled(false);
    try {
      await pullHistory(overview!.repoId);
      const refreshed = await getRepoOverviewById(overview!.repoId);
      setOverview(refreshed);
      const history = await getRepoHistory(overview!.repoId);
      if (history) setRepoHistory(history);
      setHistoryPulled(true);
      setTimeout(() => setHistoryPulled(false), 4000);
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "History pull failed");
    } finally {
      setPullingHistory(false);
    }
  }

  function toggleGraphFilter(filter: GraphFilterKey) {
    setGraphFilters((current) => ({ ...current, [filter]: !current[filter] }));
  }

  function handleHeroInputChange(e: React.ChangeEvent<HTMLInputElement>) {
    const value = e.target.value;
    setHeroInput(value);
    setInputType(detectInputType(value));
    setHeroValidationError(null);
  }

  function handleHeroSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setShowRecent(false);
    const value = heroInput.trim();
    if (!value) return;

    if (inputType === "github") {
      const normalized = value.startsWith("http") ? value : `https://${value}`;
      if (!/^https?:\/\/[a-zA-Z0-9-]+\.[a-zA-Z]{2,}\/[^/]+\/[^/]+/.test(normalized)) {
        setHeroValidationError("Paste a full repository URL like https://github.com/owner/repo");
        return;
      }
      window.location.href = `/?github_url=${encodeURIComponent(normalized)}`;
      return;
    }

    if (!value.startsWith("/") && !value.startsWith("~")) {
      setHeroValidationError("Enter an absolute path like /home/user/project");
      return;
    }

    window.location.href = `/?path=${encodeURIComponent(value)}`;
  }

  if (!overview) {
    return (
      <main className="workspace-shell">
        <nav className="app-nav" aria-label="Gitto navigation">
          <a className="nav-brand" href="/"><strong>gitto_</strong></a>
        </nav>
        <header className="address-bar" id="ask" aria-label="Repository">
          <form className="address-form" onSubmit={handleHeroSubmit}>
            <div className="command-input-wrap">
              <div className="command-input-shell">
                <input id="command-repo-path" value={heroInput} onChange={handleHeroInputChange} placeholder="Paste a GitHub URL or local path..." spellCheck={false} autoComplete="off" />
                <button type="submit">Explore →</button>
              </div>
            </div>
          </form>
        </header>
        <div className="workspace-error-state">
          <h2 className="workspace-error-heading">Couldn&#39;t analyse this repository</h2>
          {error && <p className="workspace-error-msg">{error}</p>}
          <a
            className="workspace-error-retry"
            href={repoPath.startsWith("http") ? `/?github_url=${encodeURIComponent(repoPath)}` : `/?path=${encodeURIComponent(repoPath)}`}
          >
            Try again →
          </a>
        </div>
      </main>
    );
  }

  return (
    <main className="workspace-shell">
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
        <form className="address-form" onSubmit={handleHeroSubmit}>
          <div className="command-input-wrap">
            <div className="command-input-shell">
              <input
                id="command-repo-path"
                value={heroInput}
                onChange={handleHeroInputChange}
                onFocus={() => setShowRecent(true)}
                onBlur={() => setTimeout(() => setShowRecent(false), 150)}
                onKeyDown={(e) => { if (e.key === "Escape") setShowRecent(false); }}
                placeholder="Paste a GitHub URL or local path..."
                spellCheck={false}
                autoComplete="off"
              />
              <button type="submit">Explore →</button>
            </div>
            {showRecent && recentRepos.length > 0 && (
              <div className="recent-repos-dropdown">
                <span className="recent-repos-label">Recent</span>
                {recentRepos.map((repo) => {
                  const href = repo.sourceUrl.startsWith("http")
                    ? `/?github_url=${encodeURIComponent(repo.sourceUrl)}`
                    : `/?path=${encodeURIComponent(repo.sourceUrl)}`;
                  const label = repo.sourceUrl
                    .replace(/^https?:\/\/github\.com\//, "")
                    .replace(/^\/home\/[^/]+\/projects\//, "~/");
                  return (
                    <a
                      key={repo.repoId}
                      href={href}
                      className="recent-repo-item"
                      onMouseDown={(e) => e.preventDefault()}
                    >
                      <span className="recent-repo-name">{repo.name}</span>
                      <span className="recent-repo-url">{label}</span>
                    </a>
                  );
                })}
              </div>
            )}
          </div>
        </form>
        {heroValidationError && <p className="command-input-error">{heroValidationError}</p>}
      </header>

      <OverviewPane
        overview={overview}
        repoId={overview.repoId}
        source={source}
        highlight={overviewHighlight}
        onHighlight={setOverviewHighlight}
        pullingHistory={pullingHistory}
        historyPulled={historyPulled}
        historyError={historyError}
        onPullHistory={() => { void handlePullHistory(); }}
        onResynced={async () => {
          const refreshed = await getRepoOverviewById(overview.repoId);
          setOverview(refreshed);
        }}
        repoHistory={repoHistory}
        historyCapability={caps?.ops.history ?? null}
        onFocusNode={(nodeId) => {
          setSelectedNodeId(nodeId);
          applyFocusLayout(nodeId);
        }}
      />

      {children}

      <section className={`workspace-grid${panelCollapsed ? " workspace-grid--ask-collapsed" : ""}`}>
        <section id="map" className="map-panel" aria-label="Repository map">
          <div className="map-canvas-area">
            <div className={`map-control-deck${controlsCollapsed ? " map-control-deck--collapsed" : ""}`} aria-label="Repository map controls">
              {controlsCollapsed ? (
                <button
                  type="button"
                  className="map-controls-expand-strip"
                  onClick={() => setControlsCollapsed(false)}
                  aria-label="Expand graph controls"
                >
                  ⟩
                </button>
              ) : (<>
              <div className="map-control-row">
                <button
                  type="button"
                  className="map-controls-collapse-btn"
                  onClick={() => setControlsCollapsed(true)}
                  title="Collapse controls"
                  aria-label="Collapse graph controls"
                >⟨</button>
              </div>

              <p className="map-control-section-label map-control-section-label--first">VIEW</p>
              <div className="map-control-row">
                <button type="button" onClick={fitGraph} title="Fit all nodes in view">Fit view</button>
                <button type="button" onClick={focusSelectedNode} disabled={!selectedNode}>Focus</button>
                <button
                  type="button"
                  className={neighbourhoodMode ? "map-filter-active" : ""}
                  onClick={() => setNeighbourhoodMode((current) => !current)}
                  disabled={!selectedNode}
                >
                  {neighbourhoodMode ? "Show all" : "Neighbours"}
                </button>
              </div>

              <p className="map-control-section-label">LAYOUT</p>
              <div className="map-control-row" aria-label="Layout presets">
                {(["grid", "circle", "kind", "tree"] as const).map((l) => (
                  <button
                    key={l}
                    type="button"
                    className={graphLayout === l ? "map-filter-active" : ""}
                    onClick={() => applyLayout(l)}
                  >
                    {l === "grid" ? "Grid" : l === "circle" ? "Circle" : l === "kind" ? "By kind" : "Tree"}
                  </button>
                ))}
              </div>

              <p className="map-control-section-label">FILTER</p>
              <div className="map-control-row map-filter-row" aria-label="Graph filters">
                {(Object.keys(graphFilterLabels) as GraphFilterKey[]).map((filter) => (
                  <button
                    key={filter}
                    type="button"
                    className={graphFilters[filter] ? "map-filter-active" : ""}
                    title={graphFilterLabels[filter]}
                    aria-label={`${graphFilters[filter] ? "Hide" : "Show"} ${graphFilterLabels[filter]}`}
                    onClick={() => toggleGraphFilter(filter)}
                  >
                    {filterShortLabels[filter]}
                  </button>
                ))}
              </div>

              <p className="map-control-section-label">NAVIGATE</p>
              {answer && citedNodeIds.size ? (
                <div className="map-control-row">
                  <button
                    type="button"
                    className={evidenceMode ? "map-filter-active" : ""}
                    onClick={() => setEvidenceMode((current) => !current)}
                  >
                    {evidenceMode ? `${citedNodeIds.size} cited` : "Evidence"}
                  </button>
                </div>
              ) : null}

              {overview.modules.length > 0 && (<>
                <p className="map-control-section-label">MODULES</p>
                <div className="map-control-row map-module-row" aria-label="Module filters">
                  <button
                    type="button"
                    className={activeModuleId === null ? "map-filter-active" : ""}
                    onClick={() => toggleModuleFilter("")}
                    title="Show all modules"
                  >
                    All
                  </button>
                  {overview.modules.map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      className={activeModuleId === m.id ? "map-filter-active" : ""}
                      onClick={() => toggleModuleFilter(m.id)}
                      title={`${m.label} — ${m.fileCount} file${m.fileCount === 1 ? "" : "s"}`}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>
              </>)}
              <p className="map-control-section-label">LEGEND</p>
              <div className="map-control-row map-legend-row" aria-label="Edge type legend">
                <span className="map-legend-edge">
                  <svg width="20" height="8" aria-hidden="true"><line x1="0" y1="4" x2="20" y2="4" stroke="#555555" strokeWidth="1.5" /></svg>
                  contains
                </span>
                <span className="map-legend-edge">
                  <svg width="20" height="8" aria-hidden="true"><line x1="0" y1="4" x2="20" y2="4" stroke="#16a34a" strokeWidth="2" strokeDasharray="4 3" /></svg>
                  imports
                </span>
                <span className="map-legend-sep" />
                {(["module", "file", "route", "config", "test", "symbol"] as const).map((k) => (
                  <span key={k} className="map-legend-kind">
                    <span className="map-legend-dot" style={{ background: kindColors[k] }} />
                    {k}
                  </span>
                ))}
              </div>
              <p className="map-node-count">{nodes.length} / {overview.graph.nodes.length} nodes visible</p>
              </>)}
            </div>
            <div className="map-flow-viewport" ref={mapViewportRef}>
              <ReactFlow
                nodes={nodes}
                edges={edges}
                fitView
                minZoom={0.05}
                maxZoom={1.5}
                onInit={(instance) => {
                  setFlowInstance(instance);
                  setFlowViewport(instance.getViewport());
                }}
                onMove={(_event, vp) => setFlowViewport(vp)}
                onNodeDragStop={(_event, node) => {
                  setNodePositions((current) => ({
                    ...current,
                    [node.id]: node.position,
                  }));
                }}
                onNodeClick={(_event, node) => {
                  setSelectedNodeId(node.id);
                  const graphNode = overview.graph.nodes.find((item) => item.id === node.id);
                  if (graphNode && canOpenGraphNode(graphNode)) {
                    void handleFileOpen(graphNode.path);
                  }
                }}
                onNodeDoubleClick={(_event, node) => applyFocusLayout(node.id)}
                onPaneClick={() => {
                  setSelectedNodeId(null);
                  setNeighbourhoodMode(false);
                }}
              >
                <Background color={theme === "dark" ? "#1a1a1a" : "#e5e7eb"} gap={24} />
              </ReactFlow>
              {activeJourney && (
                <JourneyCallout
                  activeJourney={activeJourney}
                  flatStops={flatStops}
                  overview={overview}
                  flowInstance={flowInstance}
                  flowViewport={flowViewport}
                  containerRef={mapViewportRef}
                  onDismiss={() => setActiveJourney(null)}
                  onPrev={() => jumpToStop(activeJourney.walkIndex - 1)}
                  onNext={() => jumpToStop(activeJourney.walkIndex + 1)}
                />
              )}
            </div>
          </div>
        </section>

        <aside className={`panel ask-side-panel${panelCollapsed ? " ask-side-panel--collapsed" : ""}`}>
          {panelCollapsed ? (
            <button
              type="button"
              className="ask-panel-expand-strip"
              onClick={() => setPanelCollapsed(false)}
              aria-label="Expand ask panel"
            >
              ⟩ Ask
            </button>
          ) : (
            <>
              <div className="ask-panel-header">
                <span className="ask-panel-title">{overview.name}</span>
                <button
                  type="button"
                  className="ask-panel-collapse-btn"
                  onClick={() => setPanelCollapsed(true)}
                  aria-label="Collapse panel"
                  title="Collapse"
                >⟨</button>
              </div>

              <div className="panel-tab-bar" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "ask"}
                  className={`panel-tab${activeTab === "ask" ? " panel-tab--active" : ""}`}
                  onClick={() => setActiveTab("ask")}
                >Ask</button>
                {canJourneys && overview.suggestedJourneys.length > 0 && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === "journeys"}
                    className={`panel-tab${activeTab === "journeys" ? " panel-tab--active" : ""}${activeJourney ? " panel-tab--live" : ""}`}
                    onClick={() => setActiveTab("journeys")}
                  >Journeys</button>
                )}
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === "health"}
                  className={`panel-tab${activeTab === "health" ? " panel-tab--active" : ""}`}
                  onClick={() => setActiveTab("health")}
                >Health</button>
              </div>

              {activeTab === "ask" && (<>
                <div className="ask-panel-footer" style={{ position: "relative" }}>
                  <form action={handleAsk} className="ask-form">
                    <div className="ask-input-shell">
                      <textarea
                        ref={askTextareaRef}
                        id="command-question"
                        name="question"
                        placeholder="Ask anything about this repo…"
                        value={question}
                        rows={1}
                        onChange={(e) => {
                          const val = e.target.value;
                          setQuestion(val);
                          const el = e.currentTarget;
                          el.style.height = "auto";
                          el.style.height = `${Math.min(el.scrollHeight, 96)}px`;
                        }}
                        onFocus={() => setAskFocused(true)}
                        onBlur={() => setAskFocused(false)}
                        onKeyDown={(e) => {
                          if (e.key === "Escape") return;
                          if (e.key === "Enter" && !e.shiftKey) {
                            e.preventDefault();
                            e.currentTarget.form?.requestSubmit();
                          }
                        }}
                        disabled={!canAsk || askStatus === "loading"}
                      />
                      <button type="submit" className="ask-submit-btn" disabled={askStatus === "loading" || !canAsk}>
                        {askStatus === "loading" ? "…" : "Ask"}
                      </button>
                    </div>
                  </form>
                  {askFocused && (
                    <p className="ask-shift-hint">Shift+Enter for a new line</p>
                  )}
                </div>

                <div className="ask-panel-body">
                  {askStatus === "loading" && (
                    <div className="ask-thinking-inline">
                      <div className="ask-thinking-orb" />
                      <span className="ask-thinking-text">Tracing evidence…</span>
                    </div>
                  )}

                  {askStatus === "error" && askError && (
                    <div className="ask-error-state">
                      <p>{askError}</p>
                      <button type="button" onClick={() => { if (question) void askDirectly(question); }}>
                        Try again
                      </button>
                    </div>
                  )}

                  {answer && (
                    <div className="ask-answer-view">
                      <p className="ask-question-label">{answer.question}</p>
                      <div className="ask-answer-text">{answer.answer}</div>
                      {answer.citations.length > 0 && (
                        <div className="ask-citation-chips" aria-label="Cited files">
                          {answer.citations.map((citation) => (
                            <button
                              key={`${citation.filePath}:${citation.startLine}`}
                              type="button"
                              className="citation-chip"
                              onClick={() => handleCitationOpen(citation)}
                              title={`${citation.filePath} lines ${citation.startLine}–${citation.endLine}`}
                            >
                              {citation.filePath.split("/").pop()}:{citation.startLine}
                            </button>
                          ))}
                        </div>
                      )}
                      {answer.followUps.length > 0 && (
                        <div className="ask-follow-ups">
                          {answer.followUps.map((followUp) => (
                            <button
                              key={followUp}
                              type="button"
                              className="ask-follow-up-btn"
                              onClick={() => {
                                setQuestion(followUp);
                                void askDirectly(followUp);
                              }}
                            >
                              {followUp}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {!answer && !answerHistory.length && askStatus === "idle" && (
                    <p className="ask-empty-state">Ask a question to get an evidence-backed answer with cited source files.</p>
                  )}

                  {!canAsk && (
                    <p className="muted" style={{ fontSize: "12px" }}>Add a model provider in .env to ask questions — see Providers in the README.</p>
                  )}

                  {answerHistory.length > 0 && (
                    <div className="ask-history-list">
                      <p className="ask-history-list-heading">Previous questions</p>
                      <div className="ask-history-list-scroll">
                        {answerHistory.map((h) => {
                          const isExpanded = expandedHistoryIds.has(h.id);
                          return (
                            <div key={h.id} className="ask-history-row">
                              <button
                                type="button"
                                className="ask-history-row-header"
                                onClick={() => {
                                  setExpandedHistoryIds((prev) => {
                                    const next = new Set(prev);
                                    if (next.has(h.id)) next.delete(h.id); else next.add(h.id);
                                    return next;
                                  });
                                }}
                              >
                                <span className="ask-history-chevron">{isExpanded ? "▾" : "▸"}</span>
                                <span className="ask-history-q-text">{h.question}</span>
                                <span className="ask-history-age">{formatHistoryAge(h.createdAt)}</span>
                              </button>
                              {isExpanded && (
                                <div className="ask-history-expanded">
                                  <p className="ask-history-answer-text">{h.answer}</p>
                                  {h.citations.length > 0 && (
                                    <div className="ask-citation-chips">
                                      {h.citations.map((c) => (
                                        <button
                                          key={`${c.filePath}:${c.startLine}`}
                                          type="button"
                                          className="citation-chip"
                                          onClick={() => handleCitationOpen(c)}
                                          title={`${c.filePath} lines ${c.startLine}–${c.endLine}`}
                                        >
                                          {c.filePath.split("/").pop()}:{c.startLine}
                                        </button>
                                      ))}
                                    </div>
                                  )}
                                  {h.confidence && (
                                    <span className={`confidence confidence-${h.confidence}`}>{h.confidence}</span>
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              </>)}

              {activeTab === "journeys" && (
                <div className="journeys-tab-body">
                  {activeJourney ? (() => {
                    const stop = flatStops[activeJourney.walkIndex];
                    const stopNode = stop ? (overview.graph.nodes.find((n) => n.id === stop.id) ?? null) : null;
                    const activeStep = stop ? activeJourney.journey.steps[stop.stepIndex] : null;
                    return (
                      <div className="journey-tour-panel">
                        <div className="journey-tour-header">
                          <span className="journey-tour-title">{activeJourney.journey.title}</span>
                          <button type="button" className="journey-tour-stop-btn" onClick={() => setActiveJourney(null)}>Stop tour</button>
                        </div>

                        {flatStops.length > 0 && (
                          <div className="journey-arc-nav">
                            <button
                              type="button"
                              className="journey-arc-chevron"
                              onClick={() => jumpToStop(activeJourney.walkIndex - 1)}
                              disabled={activeJourney.walkIndex === 0}
                              aria-label="Previous stop"
                            >&#8249;</button>
                            <div className="journey-arc" aria-label="Journey stops">
                              {flatStops.map((s, i) => (
                                <button
                                  key={`${s.id}-${i}`}
                                  type="button"
                                  className={`journey-arc-dot${i === activeJourney.walkIndex ? " journey-arc-dot--current" : i < activeJourney.walkIndex ? " journey-arc-dot--past" : ""}`}
                                  onClick={() => jumpToStop(i)}
                                  title={overview.graph.nodes.find((n) => n.id === s.id)?.label ?? `Stop ${i + 1}`}
                                  aria-label={`Stop ${i + 1}`}
                                />
                              ))}
                            </div>
                            <button
                              type="button"
                              className="journey-arc-chevron"
                              onClick={() => jumpToStop(activeJourney.walkIndex + 1)}
                              disabled={activeJourney.walkIndex === flatStops.length - 1}
                              aria-label="Next stop"
                            >&#8250;</button>
                          </div>
                        )}

                        {stopNode && (
                          <div className="journey-node-identity">
                            <span className="journey-node-label">{stopNode.label}</span>
                            <div className="journey-node-meta">
                              {stopNode.kind && <span className="journey-node-kind">{stopNode.kind}</span>}
                              {stopNode.path && <span className="journey-node-path">{stopNode.path}</span>}
                            </div>
                          </div>
                        )}

                        <div className="journey-narration-area">
                          {narrationStatus === "loading" ? (
                            <>
                              <div className="journey-narration-skeleton" />
                              <div className="journey-narration-skeleton journey-narration-skeleton-short" />
                            </>
                          ) : narrationText ? (
                            <p className="journey-narration-text">{narrationText}</p>
                          ) : null}
                        </div>

                        {activeStep && activeStep.suggestedQuestions.length > 0 && (
                          <div className="journey-question-chips">
                            {activeStep.suggestedQuestions.map((q) => (
                              <button
                                key={q}
                                type="button"
                                className="journey-question-chip"
                                onClick={() => {
                                  setQuestion(q);
                                  void askDirectly(q);
                                  setActiveTab("ask");
                                }}
                              >
                                {q}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })() : (
                    <div className="journey-cards">
                      {overview.suggestedJourneys.map((j) => {
                        const isConceptDriven = j.steps.every((s) => !s.focusNodeIds.length);
                        const stopCount = j.steps.flatMap((s) => s.focusNodeIds).length;
                        return (
                          <div key={j.id} className="journey-card">
                            <div className="journey-card-top">
                              <span className="journey-card-title">{j.title}</span>
                              <span className="journey-card-badge">
                                {isConceptDriven ? "Concept-driven" : `${stopCount} stop${stopCount === 1 ? "" : "s"}`}
                              </span>
                            </div>
                            <p className="journey-card-desc">{j.description}</p>
                            {isConceptDriven ? (
                              conceptJourney?.id === j.id ? (
                                <div className="journey-concept-panel">
                                  <input
                                    className="journey-concept-input"
                                    type="text"
                                    placeholder="What are you looking for?"
                                    value={conceptText}
                                    onChange={(e) => setConceptText(e.target.value)}
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter" && conceptText.trim()) {
                                        setQuestion(conceptText.trim());
                                        setActiveJourney({ journey: j, stepIndex: 0, walkIndex: 0 });
                                        setConceptJourney(null);
                                      }
                                    }}
                                    autoFocus
                                  />
                                  <button
                                    type="button"
                                    className="journey-concept-go"
                                    disabled={!conceptText.trim()}
                                    onClick={() => {
                                      if (!conceptText.trim()) return;
                                      setQuestion(conceptText.trim());
                                      setActiveJourney({ journey: j, stepIndex: 0, walkIndex: 0 });
                                      setConceptJourney(null);
                                    }}
                                  >Go</button>
                                </div>
                              ) : (
                                <button
                                  type="button"
                                  className="journey-card-start"
                                  onClick={() => { setConceptJourney(j); setConceptText(""); }}
                                >Start →</button>
                              )
                            ) : (
                              <button
                                type="button"
                                className="journey-card-start"
                                onClick={() => {
                                  const firstStop = j.steps.flatMap((s) => s.focusNodeIds)[0];
                                  setActiveJourney({ journey: j, stepIndex: 0, walkIndex: 0 });
                                  if (firstStop) {
                                    const graphNode = overview.graph.nodes.find((n) => n.id === firstStop);
                                    setSelectedNodeId(firstStop);
                                    if (graphNode) focusNode(graphNode);
                                  }
                                }}
                              >Start →</button>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {activeTab === "health" && (
                <div className="health-tab-body">
                  <RepoHealthPanel
                    overview={overview}
                    repoHistory={repoHistory}
                    historyCapability={caps?.ops.history ?? null}
                    pullingHistory={pullingHistory}
                    historyPulled={historyPulled}
                    onPullHistory={() => { void handlePullHistory(); }}
                    onFocusNode={(nodeId) => {
                      setSelectedNodeId(nodeId);
                      applyFocusLayout(nodeId);
                    }}
                    variant="full"
                  />
                </div>
              )}
            </>
          )}
        </aside>
      </section>
      <FileDrawer
        file={openFile}
        status={fileStatus}
        error={fileError}
        highlight={fileHighlight}
        repoId={overview.repoId}
        isDark={theme === "dark"}
        importCount={fileDrawerStats.importCount}
        usedByCount={fileDrawerStats.usedByCount}
        moduleName={fileDrawerStats.moduleName}
        nodeKind={fileDrawerStats.nodeKind}
        overview={overview}
        fileHotspotRank={fileHotspotRank}
        historyPulled={historyPulled}
        pullingHistory={pullingHistory}
        onPullHistory={() => { void handlePullHistory(); }}
        historyCapability={caps?.ops.history ?? null}
        canExplain={canAsk}
        onResync={async () => {
          await syncRepo(overview.repoId);
          const refreshed = await getRepoOverviewById(overview.repoId);
          setOverview(refreshed);
        }}
        onClose={() => {
          setOpenFile(null);
          setFileHighlight(null);
          setFileError(null);
          setFileStatus("idle");
        }}
      />
    </main>
  );
}

function toFlowNode(node: GraphNode, index: number, state: FlowNodeState): Node {
  const accent = nodeAccentColor(node);
  const dimmed = (state.evidenceMode && !state.spotlighted) || (state.neighbourhoodMode && !state.inNeighbourhood) || (state.overviewHighlightMode && !state.inOverviewHighlight);
  const nonOpenable = node.kind === "module" || node.kind === "symbol";
  const borderColor = state.selected
    ? "#16a34a"
    : state.cited
      ? "#f59e0b"
      : nonOpenable
        ? (state.isDark ? "#1e1e1e" : "#d1d5db")
        : (state.isDark ? "#2a2a2a" : "#e5e7eb");
  const boxShadow = state.journeyActive
    ? "0 0 0 3px #7c3aed, 0 0 20px rgba(124,58,237,0.25)"
    : state.selected
      ? "0 0 0 3px rgba(34,197,94,0.25)"
      : state.cited
        ? "0 0 0 3px rgba(245,158,11,0.22), 0 0 28px rgba(245,158,11,0.15)"
        : "none";

  const risk = node.risk ?? 0;
  const riskBarColor = risk > 0.6
    ? `rgba(239,68,68,${Math.min(0.9, risk * 0.9)})`
    : risk > 0.3
      ? `rgba(245,158,11,${Math.min(0.9, risk * 0.9)})`
      : null;

  const glyph = KIND_GLYPH[node.kind] ?? "◻";

  return {
    id: node.id,
    type: "default",
    position: state.position ?? getNodePosition(index),
    data: {
      color: accent,
      label: (
        <>
          <div style={{ height: 3, background: accent, borderRadius: "14px 14px 0 0" }} />
          <div className={state.cited ? "map-node map-node-cited" : "map-node"}>
            <span style={{ color: accent }}>{glyph} {node.kind}</span>
            <strong>{node.label}</strong>
            {node.path ? <small>{node.path}</small> : null}
            {state.cited ? <em>cited evidence</em> : null}
          </div>
          {riskBarColor && (
            <div style={{ height: 3, background: riskBarColor, borderRadius: "0 0 14px 14px" }} />
          )}
        </>
      ),
    },
    style: {
      width: 210,
      minHeight: 92,
      background: state.isDark
        ? (nonOpenable ? "#080808" : "#0d0d0d")
        : (nonOpenable ? "#f5f5f3" : "#ffffff"),
      border: `${state.selected || state.cited ? 2 : 1}px ${nonOpenable ? "dashed" : "solid"} ${borderColor}`,
      borderRadius: 14,
      overflow: "hidden",
      color: state.isDark ? "#e8e8e4" : "#111827",
      opacity: dimmed ? 0.15 : 1,
      padding: 0,
      boxShadow,
      transition: "opacity 180ms ease, box-shadow 180ms ease, border-color 180ms ease",
    },
  };
}
