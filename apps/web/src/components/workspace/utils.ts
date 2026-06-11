import type { Edge } from "@xyflow/react";
import type { BundledLanguage, SpecialLanguage } from "shiki";

import type { Answer, AnswerHistory, Confidence, GraphEdge, GraphNode, RepoFile, RepoHistory, RepoOverview } from "../../lib/contracts";
import type {
  ArchitectureBucket,
  ArchitectureLanguageStat,
  ArchitectureStat,
  FlowNodeState,
  GitHealth,
  GraphFilterKey,
  GraphLayout,
  NodeEvidence,
  OverviewChartItem,
  OverviewHighlight,
  RepoHealth,
} from "./types";

// ── Color palettes ────────────────────────────────────────────────────────────

export const kindColors: Record<string, string> = {
  module: "#111111",
  file: "#737373",
  route: "#16a34a",
  config: "#2563eb",
  test: "#22c55e",
  symbol: "#a855f7",
};

export const languageColors: Record<string, string> = {
  CSS: "#2563eb",
  Docker: "#0ea5e9",
  Git: "#a3a3a3",
  HTML: "#f97316",
  INI: "#a3a3a3",
  JSON: "#a3a3a3",
  Makefile: "#737373",
  Markdown: "#737373",
  Mako: "#a855f7",
  Python: "#16a34a",
  reStructuredText: "#737373",
  Shell: "#ca8a04",
  SQL: "#2563eb",
  Text: "#d4d4d4",
  "TypeScript React": "#22c55e",
  TypeScript: "#111111",
  Unknown: "#a3a3a3",
  YAML: "#eab308",
};

export const categoryColors: Record<"frontend" | "backend" | "tests" | "config" | "docs", string> = {
  frontend: "#38bdf8",
  backend: "#a78bfa",
  tests: "#22c55e",
  config: "#fbbf24",
  docs: "#94a3b8",
};

// ── Graph filter constants ────────────────────────────────────────────────────

export const graphFilterLabels: Record<GraphFilterKey, string> = {
  module: "Modules",
  file: "Files",
  route: "Routes",
  test: "Tests",
  config: "Config",
  imports: "Imports",
};

export const graphFilterIcons: Record<GraphFilterKey, string> = {
  module: "⬡",
  file: "≡",
  route: "→",
  test: "✓",
  config: "⚙",
  imports: "↗",
};

export const filterShortLabels: Record<GraphFilterKey, string> = {
  module: "Mod",
  file: "Files",
  route: "Routes",
  test: "Tests",
  config: "Config",
  imports: "Imports",
};

export const defaultGraphFilters: Record<GraphFilterKey, boolean> = {
  module: true,
  file: true,
  route: true,
  test: true,
  config: true,
  imports: true,
};

// ── Input helpers ─────────────────────────────────────────────────────────────

export function detectInputType(value: string): "local" | "github" | "gitlab" | "unknown" {
  const v = value.trim();
  if (v.startsWith("/") || v.startsWith("~")) return "local";
  if (/^https?:\/\/gitlab\.com\//i.test(v) || /^gitlab\.com\//i.test(v)) return "gitlab";
  if (/^https?:\/\//i.test(v) || /^[a-zA-Z0-9-]+\.[a-zA-Z]{2,}\//i.test(v)) return "github";
  return "unknown";
}

// True when a github-classified input is a complete owner/repo URL (≥2 path
// segments after the host). Owner-only URLs (e.g. github.com/swiftbar) are
// incomplete — the backend rejects them with a 400, so we catch it client-side
// and keep Explore disabled with a hint instead of round-tripping to an error.
export function isCompleteRepoUrl(value: string): boolean {
  if (detectInputType(value) !== "github") return false;
  const withoutScheme = value.trim().replace(/^https?:\/\//i, "");
  const firstSlash = withoutScheme.indexOf("/");
  if (firstSlash === -1) return false; // host only, no path
  const path = withoutScheme.slice(firstSlash + 1).replace(/\.git$/i, "").replace(/\/+$/, "");
  return path.split("/").filter(Boolean).length >= 2; // owner/repo
}

// ── Language utilities ────────────────────────────────────────────────────────

export function inferLanguageFromPath(path: string): string {
  const name = (path.split("/").pop() ?? "").toLowerCase();
  const ext = name.includes(".") ? name.split(".").pop() ?? "" : "";

  if (name === "dockerfile" || ext === "dockerfile") return "Docker";
  if (name === "makefile" || ext === "mk") return "Makefile";
  if (ext === "sh" || ext === "bash") return "Shell";
  if (ext === "ini" || ext === "cfg") return "INI";
  if (ext === "mako") return "Mako";
  if (name === ".gitignore" || name === ".gitattributes") return "Git";
  if (name === ".dockerignore") return "Docker";
  if (ext === "txt" || ext === "lock" || ext === "text") return "Text";
  if (ext === "rst") return "reStructuredText";
  if (ext === "sql") return "SQL";
  return "Unknown";
}

// ── Answer history helpers ────────────────────────────────────────────────────

export const VALID_CONFIDENCE: Confidence[] = ["high", "medium", "low"];

export function historyToAnswer(h: AnswerHistory): Answer {
  const conf = h.confidence && (VALID_CONFIDENCE as string[]).includes(h.confidence)
    ? (h.confidence as Confidence)
    : "medium";
  return {
    id: h.id,
    repoId: h.repoId,
    question: h.question,
    answer: h.answer,
    citations: h.citations,
    evidence: h.evidence,
    confidence: conf,
    followUps: h.followUps,
    createdAt: h.createdAt,
  };
}

export function formatHistoryAge(iso: string): string {
  const diffMs = Date.now() - new Date(iso).getTime();
  const diffMin = Math.floor(diffMs / 60000);
  if (diffMin < 1) return "just now";
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffH = Math.floor(diffMin / 60);
  if (diffH < 24) return `${diffH}h ago`;
  return `${Math.floor(diffH / 24)}d ago`;
}

// ── Overview summaries ────────────────────────────────────────────────────────

export function buildStructuralSummary(overview: RepoOverview): string {
  const topLang = overview.languages[0]?.language ?? "Multi-language";
  const entryCount = overview.entryPoints.length;
  const routeCount = overview.routes.length;
  return `${topLang} project · ${entryCount} entry ${entryCount === 1 ? "point" : "points"} · ${routeCount} ${routeCount === 1 ? "route" : "routes"}`;
}

export function buildOverviewHighlightNodeIds(overview: RepoOverview, highlight: OverviewHighlight | null): Set<string> {
  if (!highlight) return new Set();
  return new Set(
    overview.graph.nodes
      .filter((node) => matchesOverviewHighlight(node, highlight))
      .map((node) => node.id),
  );
}

export function matchesOverviewHighlight(node: GraphNode, highlight: OverviewHighlight): boolean {
  if (highlight.type === "category") {
    if (!node.path || node.kind === "module" || node.kind === "symbol") return false;
    return classifyArchitecturePath(node.path, node.kind) === highlight.value;
  }
  if (highlight.type === "language") {
    const lang = node.language ?? inferLanguageFromPath(node.path ?? "");
    return lang === highlight.value;
  }
  if (highlight.type === "kind") {
    return node.kind === highlight.value;
  }
  return false;
}

export function buildCategoryChartItems(overview: RepoOverview): OverviewChartItem[] {
  const stats = buildArchitectureStats(overview);
  const total = stats.reduce((s, x) => s + x.fileCount, 0) || 1;
  return stats
    .filter((s) => s.fileCount > 0)
    .map((s) => ({
      value: s.kind,
      label: s.label,
      count: s.fileCount,
      pct: (s.fileCount / total) * 100,
      color: categoryColors[s.kind],
    }));
}

export function buildLanguageChartItems(overview: RepoOverview): OverviewChartItem[] {
  const total = overview.graph.nodes.filter((n) => n.path && n.kind !== "module" && n.kind !== "symbol").length || 1;
  const langMap = new Map<string, number>();
  for (const node of overview.graph.nodes) {
    if (!node.path || node.kind === "module" || node.kind === "symbol") continue;
    const lang = node.language ?? inferLanguageFromPath(node.path);
    langMap.set(lang, (langMap.get(lang) ?? 0) + 1);
  }
  return [...langMap.entries()]
    .map(([lang, count]) => ({
      value: lang,
      label: lang,
      count,
      pct: (count / total) * 100,
      color: languageColors[lang] ?? "#94a3b8",
    }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 6);
}

// ── Architecture classification ───────────────────────────────────────────────

export function buildArchitectureStats(overview: RepoOverview): ArchitectureStat[] {
  const fileNodes = overview.graph.nodes.filter(
    (node) => node.path && node.kind !== "module" && node.kind !== "symbol",
  );
  const buckets = createArchitectureBuckets();

  for (const node of fileNodes) {
    const category = classifyArchitecturePath(node.path ?? "", node.kind);
    buckets[category].fileCount += 1;
    const language = node.language ?? inferLanguageFromPath(node.path ?? "");
    buckets[category].languages.set(language, (buckets[category].languages.get(language) ?? 0) + 1);
  }

  return [
    {
      label: "Frontend",
      kind: "frontend",
      fileCount: buckets.frontend.fileCount,
      description: "UI routes, React components, styles, and client helpers.",
      languages: toArchitectureLanguages(buckets.frontend),
    },
    {
      label: "Backend",
      kind: "backend",
      fileCount: buckets.backend.fileCount,
      description: "API routes, core services, model code, and server logic.",
      languages: toArchitectureLanguages(buckets.backend),
    },
    {
      label: "Tests",
      kind: "tests",
      fileCount: buckets.tests.fileCount,
      description: "Automated checks and behavioural contracts.",
      languages: toArchitectureLanguages(buckets.tests),
    },
    {
      label: "Config",
      kind: "config",
      fileCount: buckets.config.fileCount,
      description: "Build, package, Docker, and project configuration.",
      languages: toArchitectureLanguages(buckets.config),
    },
    {
      label: "Docs",
      kind: "docs",
      fileCount: buckets.docs.fileCount,
      description: "README, roadmap, model instructions, and notes.",
      languages: toArchitectureLanguages(buckets.docs),
    },
  ];
}

export function createArchitectureBuckets(): Record<ArchitectureStat["kind"], ArchitectureBucket> {
  return {
    frontend: { fileCount: 0, languages: new Map() },
    backend: { fileCount: 0, languages: new Map() },
    tests: { fileCount: 0, languages: new Map() },
    config: { fileCount: 0, languages: new Map() },
    docs: { fileCount: 0, languages: new Map() },
  };
}

export function toArchitectureLanguages(bucket: ArchitectureBucket): ArchitectureLanguageStat[] {
  if (!bucket.fileCount) {
    return [
      {
        language: "None",
        fileCount: 0,
        percentage: 100,
        color: "#334155",
      },
    ];
  }

  return [...bucket.languages.entries()]
    .map(([language, fileCount]) => ({
      language,
      fileCount,
      percentage: (fileCount / bucket.fileCount) * 100,
      color: languageColors[language] ?? "#94a3b8",
    }))
    .sort((first, second) => second.fileCount - first.fileCount || first.language.localeCompare(second.language));
}

export function classifyArchitecturePath(path: string, kind: GraphNode["kind"]): ArchitectureStat["kind"] {
  const lowerPath = path.toLowerCase();
  const fileName = lowerPath.split("/").pop() ?? "";
  const ext = fileName.includes(".") ? fileName.split(".").pop() ?? "" : "";

  // Tests — strongest signal
  if (
    kind === "test" ||
    lowerPath.includes("/tests/") ||
    lowerPath.includes("/test/") ||
    lowerPath.includes("/spec/") ||
    lowerPath.includes("/__tests__/") ||
    lowerPath.includes(".test.") ||
    lowerPath.includes(".spec.") ||
    fileName.endsWith("_test.go") ||
    fileName.endsWith("_test.py")
  ) {
    return "tests";
  }

  // Config — catch .config.ts/js before extension-based frontend/backend
  if (
    kind === "config" ||
    fileName.includes("dockerfile") ||
    fileName === "makefile" ||
    fileName.startsWith("docker-compose") ||
    fileName.endsWith(".config.js") ||
    fileName.endsWith(".config.ts") ||
    fileName.endsWith(".config.mjs") ||
    fileName === "package.json" ||
    fileName === "pyproject.toml" ||
    fileName === "cargo.toml" ||
    fileName === "go.mod" ||
    fileName.startsWith(".env") ||
    ext === "toml" ||
    ext === "ini" ||
    ext === "cfg" ||
    (ext === "json" && !lowerPath.includes("/src/")) ||
    ext === "yml" ||
    ext === "yaml"
  ) {
    return "config";
  }

  // Docs
  if (
    ext === "md" ||
    ext === "rst" ||
    lowerPath.startsWith("docs/") ||
    lowerPath.includes("/docs/") ||
    lowerPath.includes("/documentation/") ||
    fileName.startsWith("readme") ||
    fileName.startsWith("changelog") ||
    fileName.startsWith("license") ||
    fileName.startsWith("contributing")
  ) {
    return "docs";
  }

  // Frontend — UI-side extensions and universal directory signals
  if (
    ext === "tsx" ||
    ext === "jsx" ||
    ext === "vue" ||
    ext === "svelte" ||
    ext === "html" ||
    ext === "css" ||
    ext === "scss" ||
    ext === "sass" ||
    ext === "less" ||
    lowerPath.includes("/components/") ||
    lowerPath.includes("/pages/") ||
    lowerPath.includes("/views/") ||
    lowerPath.includes("/layouts/") ||
    lowerPath.includes("/templates/") ||
    lowerPath.includes("/styles/") ||
    lowerPath.includes("/public/") ||
    lowerPath.includes("/assets/") ||
    lowerPath.includes("/static/") ||
    lowerPath.includes("/ui/") ||
    lowerPath.includes("/frontend/") ||
    lowerPath.includes("/client/") ||
    lowerPath.includes("/web/")
  ) {
    return "frontend";
  }

  // Backend — server-side language extensions and directory signals
  if (
    ext === "py" ||
    ext === "go" ||
    ext === "rs" ||
    ext === "java" ||
    ext === "rb" ||
    ext === "php" ||
    ext === "cs" ||
    ext === "cpp" ||
    ext === "c" ||
    ext === "h" ||
    ext === "hpp" ||
    ext === "swift" ||
    ext === "kt" ||
    lowerPath.includes("/api/") ||
    lowerPath.includes("/server/") ||
    lowerPath.includes("/backend/") ||
    lowerPath.includes("/controllers/") ||
    lowerPath.includes("/handlers/") ||
    lowerPath.includes("/services/") ||
    lowerPath.includes("/models/") ||
    lowerPath.includes("/middleware/") ||
    lowerPath.includes("/core/") ||
    lowerPath.includes("/pkg/") ||
    lowerPath.includes("/internal/")
  ) {
    return "backend";
  }

  // Plain TS/JS — use path context; default backend
  if (ext === "ts" || ext === "js" || ext === "mjs" || ext === "cjs") {
    if (
      lowerPath.includes("/hooks/") ||
      lowerPath.includes("/app/") ||
      lowerPath.includes("/store/") ||
      lowerPath.includes("/context/")
    ) {
      return "frontend";
    }
  }

  return "backend";
}

// ── Node graph utilities ──────────────────────────────────────────────────────

export function canOpenGraphNode(node: GraphNode): node is GraphNode & { path: string } {
  return Boolean(node.path && node.kind !== "module");
}

// ── Repo health metrics ───────────────────────────────────────────────────────

export function countImportCycles(nodes: GraphNode[], edges: GraphEdge[]): number {
  const adj = new Map<string, string[]>();
  for (const n of nodes) adj.set(n.id, []);
  for (const e of edges) {
    if (e.kind !== "imports") continue;
    adj.get(e.source)?.push(e.target);
  }
  const color = new Map<string, 0 | 1 | 2>();
  let cycles = 0;
  for (const n of nodes) {
    if ((color.get(n.id) ?? 0) !== 0) continue;
    const stack: Array<{ id: string; iter: number }> = [{ id: n.id, iter: 0 }];
    while (stack.length > 0) {
      const frame = stack[stack.length - 1]!;
      const neighbors = adj.get(frame.id) ?? [];
      if (frame.iter === 0) color.set(frame.id, 1);
      if (frame.iter < neighbors.length) {
        const w = neighbors[frame.iter]!;
        frame.iter++;
        const c = color.get(w) ?? 0;
        if (c === 0) stack.push({ id: w, iter: 0 });
        else if (c === 1) cycles++;
      } else {
        color.set(frame.id, 2);
        stack.pop();
      }
    }
  }
  return cycles;
}

export function buildRepoHealth(overview: RepoOverview): RepoHealth {
  const relativeImports = overview.imports.filter((i) => i.kind === "relative").length;
  const packageImports = overview.imports.filter((i) => i.kind === "package").length;

  const inDegree = new Map<string, number>();
  const outDegree = new Map<string, number>();
  for (const edge of overview.graph.edges) {
    inDegree.set(edge.target, (inDegree.get(edge.target) ?? 0) + 1);
    if (edge.kind === "imports") {
      outDegree.set(edge.source, (outDegree.get(edge.source) ?? 0) + 1);
    }
  }

  let peakNodeId: string | null = null;
  let peakCount = 0;
  for (const [nodeId, count] of inDegree) {
    if (count > peakCount) { peakCount = count; peakNodeId = nodeId; }
  }
  const peakNode = peakNodeId ? overview.graph.nodes.find((n) => n.id === peakNodeId) : null;
  const peakFanIn = peakNode ? { count: peakCount, label: peakNode.label } : null;

  let peakOutId: string | null = null;
  let peakOutCount = 0;
  for (const [nodeId, count] of outDegree) {
    if (count > peakOutCount) { peakOutCount = count; peakOutId = nodeId; }
  }
  const peakOutNode = peakOutId ? overview.graph.nodes.find((n) => n.id === peakOutId) : null;
  const largestFanOut = peakOutNode ? { count: peakOutCount, label: peakOutNode.label } : null;

  const connectedNodeIds = new Set<string>();
  for (const edge of overview.graph.edges) {
    connectedNodeIds.add(edge.source);
    connectedNodeIds.add(edge.target);
  }
  const fileNodes = overview.graph.nodes.filter(
    (n) => n.path && n.kind !== "module" && n.kind !== "symbol",
  );
  const isolatedFiles = fileNodes.filter((n) => !connectedNodeIds.has(n.id)).length;
  const importCycles = countImportCycles(overview.graph.nodes, overview.graph.edges);

  return { relativeImports, packageImports, peakFanIn, largestFanOut, isolatedFiles, importCycles };
}

export function deriveGitHealth(history: RepoHistory): GitHealth {
  const total = history.totalCommits;

  let cumulative = 0;
  let busFactorN = history.topContributors.length;
  for (let i = 0; i < history.topContributors.length; i++) {
    cumulative += history.topContributors[i]?.commitCount ?? 0;
    if (total > 0 && cumulative / total >= 0.7) { busFactorN = i + 1; break; }
  }
  const busFactor = {
    value: String(busFactorN),
    note: `of ${history.topContributors.length} contributor${history.topContributors.length === 1 ? "" : "s"}`,
  };

  const lastCommitDate = history.files
    .map((f) => f.lastCommitDate)
    .filter(Boolean)
    .sort()
    .at(-1);
  let maintenanceValue = "unknown";
  let maintenanceNote = "";
  if (lastCommitDate) {
    const daysAgo = Math.floor((Date.now() - new Date(lastCommitDate).getTime()) / 86_400_000);
    if (daysAgo < 30) { maintenanceValue = "recent"; maintenanceNote = `${daysAgo}d ago`; }
    else if (daysAgo < 90) { maintenanceValue = "active"; maintenanceNote = `${Math.floor(daysAgo / 30)}mo ago`; }
    else if (daysAgo < 365) { maintenanceValue = "aging"; maintenanceNote = `${Math.floor(daysAgo / 30)}mo ago`; }
    else { maintenanceValue = "stale"; maintenanceNote = `${Math.floor(daysAgo / 365)}y ago`; }
  }
  const maintenance = { value: maintenanceValue, note: maintenanceNote };

  const recent = history.activityBuckets.slice(-3);
  const recentTotal = recent.reduce((s, b) => s + b.count, 0);
  const avgPerMonth = recent.length > 0 ? Math.round(recentTotal / 3) : 0;
  const growthVelocity = {
    value: `${avgPerMonth}/mo`,
    note: `${recentTotal} in last ${recent.length} periods`,
  };

  return { busFactor, maintenance, growthVelocity };
}

// ── File workbench helpers ────────────────────────────────────────────────────

export function toShikiLanguage(file: RepoFile): BundledLanguage | SpecialLanguage {
  const lowerPath = file.path.toLowerCase();
  if (lowerPath.endsWith(".tsx")) return "tsx";
  if (lowerPath.endsWith(".ts")) return "ts";
  if (lowerPath.endsWith(".jsx")) return "jsx";
  if (lowerPath.endsWith(".js")) return "js";
  if (lowerPath.endsWith(".py")) return "python";
  if (lowerPath.endsWith(".css")) return "css";
  if (lowerPath.endsWith(".json")) return "json";
  if (lowerPath.endsWith(".md")) return "markdown";
  if (lowerPath.endsWith(".yml") || lowerPath.endsWith(".yaml")) return "yaml";
  if (lowerPath.endsWith(".toml")) return "toml";
  if (lowerPath.endsWith(".html")) return "html";

  const language = file.language?.toLowerCase() ?? "";
  if (language.includes("typescript react")) return "tsx";
  if (language.includes("typescript")) return "ts";
  if (language.includes("javascript react")) return "jsx";
  if (language.includes("javascript")) return "js";
  if (language.includes("python")) return "python";
  if (language.includes("markdown")) return "markdown";
  if (language.includes("yaml")) return "yaml";
  return "text";
}

export function splitLines(content: string): string[] {
  if (!content) {
    return [""];
  }
  return content.replace(/\n$/, "").split("\n");
}

export function formatBytes(sizeBytes: number): string {
  if (sizeBytes < 1024) {
    return `${sizeBytes} B`;
  }
  return `${(sizeBytes / 1024).toFixed(1)} KB`;
}

// ── Node evidence ─────────────────────────────────────────────────────────────

export function buildNodeEvidence(overview: RepoOverview, node: GraphNode | null): NodeEvidence {
  if (!node) {
    return {
      connectedEdges: [],
      relatedImports: [],
      inboundImports: [],
      outboundImports: [],
      adjacentNodes: [],
      relatedTests: [],
    };
  }

  const connectedEdges = overview.graph.edges.filter((edge) => edge.source === node.id || edge.target === node.id);
  const adjacentNodeIds = new Set(
    connectedEdges.flatMap((edge) => [edge.source, edge.target]).filter((nodeId) => nodeId !== node.id),
  );
  const adjacentNodes = overview.graph.nodes.filter((graphNode) => adjacentNodeIds.has(graphNode.id));
  const inboundImports = overview.imports.filter((item) => item.targetPath === node.path);
  const outboundImports = overview.imports.filter((item) => item.sourcePath === node.path);
  const relatedImports = overview.imports.filter(
    (item) => item.sourcePath === node.path || item.targetPath === node.path,
  );
  const relatedTests = buildRelatedTests(overview, node);

  return { connectedEdges, relatedImports, inboundImports, outboundImports, adjacentNodes, relatedTests };
}

export function buildRelatedTests(overview: RepoOverview, node: GraphNode): GraphNode[] {
  if (!node.path || isTestPath(node.path)) {
    return [];
  }

  const stem = pathStem(node.path);
  const parent = node.path.split("/").slice(0, -1).join("/");

  return overview.graph.nodes
    .filter((candidate) => candidate.path && isTestPath(candidate.path))
    .filter((candidate) => {
      const candidatePath = candidate.path ?? "";
      return candidatePath.toLowerCase().includes(stem) || (parent && candidatePath.startsWith(parent));
    })
    .slice(0, 8);
}

export function isTestPath(path: string): boolean {
  const lowerPath = path.toLowerCase();
  return lowerPath.includes("/tests/") || lowerPath.includes(".test.") || lowerPath.includes(".spec.");
}

export function pathStem(path: string): string {
  const fileName = path.split("/").pop() ?? path;
  return fileName.replace(/\.[^.]+$/, "").toLowerCase();
}

export function describeRelationship(edge: GraphEdge, node: GraphNode, adjacentNodes: GraphNode[]): string {
  const adjacentNodeId = edge.source === node.id ? edge.target : edge.source;
  const adjacentNode = adjacentNodes.find((item) => item.id === adjacentNodeId);
  const arrow = edge.source === node.id ? "→" : "←";
  return `${arrow} ${adjacentNode?.label ?? adjacentNodeId}`;
}

// ── Graph visibility + spotlight ─────────────────────────────────────────────

export function buildCitedNodeIds(overview: RepoOverview, answer: Answer | null): Set<string> {
  if (!answer) {
    return new Set();
  }

  const citedPaths = new Set(answer.citations.map((citation) => citation.filePath));
  return new Set(
    overview.graph.nodes
      .filter((node) => node.path && citedPaths.has(node.path))
      .map((node) => node.id),
  );
}

export function buildSpotlightNodeIds(overview: RepoOverview, citedNodeIds: Set<string>): Set<string> {
  if (!citedNodeIds.size) {
    return new Set();
  }

  const spotlightNodeIds = new Set(citedNodeIds);
  for (const edge of overview.graph.edges) {
    if (citedNodeIds.has(edge.source)) {
      spotlightNodeIds.add(edge.target);
    }
    if (citedNodeIds.has(edge.target)) {
      spotlightNodeIds.add(edge.source);
    }
  }

  return spotlightNodeIds;
}

export function buildNeighbourhoodNodeIds(overview: RepoOverview, selectedNodeId: string | null): Set<string> {
  if (!selectedNodeId) {
    return new Set();
  }

  const nodeIds = new Set([selectedNodeId]);
  for (const edge of overview.graph.edges) {
    if (edge.source === selectedNodeId) {
      nodeIds.add(edge.target);
    }
    if (edge.target === selectedNodeId) {
      nodeIds.add(edge.source);
    }
  }

  return nodeIds;
}

export function buildVisibleNodeIds(
  overview: RepoOverview,
  filters: Record<GraphFilterKey, boolean>,
): Set<string> {
  return new Set(
    overview.graph.nodes
      .filter((node) => filters[node.kind as GraphFilterKey] ?? true)
      .map((node) => node.id),
  );
}

// ── ReactFlow edge builder ────────────────────────────────────────────────────

export function toFlowEdge(
  edge: GraphEdge,
  selectedNodeId: string | null,
  spotlightNodeIds: Set<string>,
  evidenceMode: boolean,
  neighbourhoodMode: boolean,
  neighbourhoodNodeIds: Set<string>,
): Edge {
  const isSelected = selectedNodeId ? edge.source === selectedNodeId || edge.target === selectedNodeId : false;
  const isImport = edge.kind === "imports";
  const isSpotlighted = spotlightNodeIds.has(edge.source) && spotlightNodeIds.has(edge.target);
  const isNeighbourhoodEdge = neighbourhoodNodeIds.has(edge.source) && neighbourhoodNodeIds.has(edge.target);
  const isDimmed = (evidenceMode && !isSpotlighted) || (neighbourhoodMode && !isNeighbourhoodEdge);

  return {
    id: `${edge.source}->${edge.target}:${edge.kind}`,
    source: edge.source,
    target: edge.target,
    animated: isImport,
    label: isImport ? "imports" : undefined,
    style: {
      opacity: isDimmed ? 0.12 : 1,
      stroke: isSelected ? "#e8e8e4" : isSpotlighted ? "#22c55e" : isImport ? "#16a34a" : "#444444",
      strokeWidth: isSelected ? 3 : isSpotlighted ? 2.5 : isImport ? 2 : 1,
    },
    labelStyle: { fill: "#737373", fontSize: 11 },
  };
}

// ── ReactFlow layout utilities ────────────────────────────────────────────────

export function getNodePosition(index: number): { x: number; y: number } {
  const column = index % 4;
  const row = Math.floor(index / 4);
  return { x: column * 260, y: row * 150 };
}

export function computeGridLayout(nodes: GraphNode[]): Record<string, { x: number; y: number }> {
  return Object.fromEntries(nodes.map((n, i) => [n.id, { x: (i % 4) * 260, y: Math.floor(i / 4) * 150 }]));
}

export function computeCircleLayout(nodes: GraphNode[]): Record<string, { x: number; y: number }> {
  const n = nodes.length;
  if (n === 0) return {};
  const radius = Math.max(240, n * 52);
  return Object.fromEntries(
    nodes.map((node, i) => {
      const angle = (2 * Math.PI * i) / n - Math.PI / 2;
      return [node.id, { x: radius + radius * Math.cos(angle), y: radius + radius * Math.sin(angle) }];
    }),
  );
}

export const KIND_COLUMN_ORDER = ["module", "route", "config", "file", "test", "symbol"] as const;

export function computeKindLayout(nodes: GraphNode[]): Record<string, { x: number; y: number }> {
  const groups = new Map<string, GraphNode[]>();
  for (const node of nodes) {
    if (!groups.has(node.kind)) groups.set(node.kind, []);
    groups.get(node.kind)!.push(node);
  }
  const positions: Record<string, { x: number; y: number }> = {};
  let col = 0;
  for (const kind of KIND_COLUMN_ORDER) {
    const group = groups.get(kind) ?? [];
    group.forEach((node, row) => {
      positions[node.id] = { x: col * 270, y: row * 140 };
    });
    if (group.length > 0) col++;
  }
  return positions;
}

export function computeTreeLayout(nodes: GraphNode[], edges: GraphEdge[]): Record<string, { x: number; y: number }> {
  const childMap: Record<string, string[]> = {};
  const hasParent = new Set<string>();
  for (const edge of edges) {
    if (edge.kind === "contains") {
      (childMap[edge.source] ??= []).push(edge.target);
      hasParent.add(edge.target);
    }
  }
  const nodeIds = new Set(nodes.map((n) => n.id));
  const roots = nodes.filter((n) => !hasParent.has(n.id)).map((n) => n.id);
  const positions: Record<string, { x: number; y: number }> = {};
  const COL_W = 240, ROW_H = 160;
  let cursor = 0;

  function place(id: string, depth: number) {
    if (!nodeIds.has(id)) return;
    const kids = (childMap[id] ?? []).filter((k) => nodeIds.has(k));
    if (kids.length === 0) {
      positions[id] = { x: cursor * COL_W, y: depth * ROW_H };
      cursor++;
      return;
    }
    const start = cursor;
    for (const kid of kids) place(kid, depth + 1);
    positions[id] = { x: ((start + cursor - 1) / 2) * COL_W, y: depth * ROW_H };
  }

  for (const root of roots) place(root, 0);
  for (const node of nodes) {
    if (!(node.id in positions)) {
      positions[node.id] = { x: cursor * COL_W, y: 0 };
      cursor++;
    }
  }
  return positions;
}

export function computeLayoutPositions(
  layout: GraphLayout,
  nodes: GraphNode[],
  edges: GraphEdge[],
): Record<string, { x: number; y: number }> {
  if (layout === "circle") return computeCircleLayout(nodes);
  if (layout === "kind") return computeKindLayout(nodes);
  if (layout === "tree") return computeTreeLayout(nodes, edges);
  return computeGridLayout(nodes);
}

export function computeFocusLayout(
  centreId: string,
  nodes: GraphNode[],
  edges: GraphEdge[],
): Record<string, { x: number; y: number }> {
  const adjacent = new Map<string, Set<string>>();
  for (const n of nodes) adjacent.set(n.id, new Set());
  for (const e of edges) {
    adjacent.get(e.source)?.add(e.target);
    adjacent.get(e.target)?.add(e.source);
  }
  const ringOf = new Map<string, number>();
  ringOf.set(centreId, 0);
  const queue: string[] = [centreId];
  while (queue.length) {
    const id = queue.shift()!;
    for (const nb of adjacent.get(id) ?? []) {
      if (!ringOf.has(nb)) {
        ringOf.set(nb, ringOf.get(id)! + 1);
        queue.push(nb);
      }
    }
  }
  const RING_R = 300;
  const groups = new Map<number, string[]>();
  for (const [id, r] of ringOf) {
    if (!groups.has(r)) groups.set(r, []);
    groups.get(r)!.push(id);
  }
  const positions: Record<string, { x: number; y: number }> = {};
  for (const [r, ids] of groups) {
    if (r === 0) { positions[ids[0]!] = { x: 0, y: 0 }; continue; }
    const radius = r * RING_R;
    ids.forEach((id, i) => {
      const angle = (2 * Math.PI * i) / ids.length - Math.PI / 2;
      positions[id] = { x: radius * Math.cos(angle), y: radius * Math.sin(angle) };
    });
  }
  let cursor = nodes.length;
  for (const n of nodes) {
    if (!(n.id in positions)) { positions[n.id] = { x: cursor * 240, y: 0 }; cursor++; }
  }
  return positions;
}

// ── Node visual helpers ───────────────────────────────────────────────────────

export function nodeAccentColor(node: GraphNode): string {
  if (node.kind === "module" || node.kind === "symbol") return kindColors[node.kind] ?? "#94a3b8";
  const lang = node.language ?? (node.path ? inferLanguageFromPath(node.path) : "Unknown");
  return languageColors[lang] ?? kindColors[node.kind] ?? "#94a3b8";
}

export const KIND_GLYPH: Record<string, string> = {
  module: "⬡",
  file: "◻",
  route: "↗",
  test: "✓",
  config: "⚙",
  symbol: "◎",
};
