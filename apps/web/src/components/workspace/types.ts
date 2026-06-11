import type { GraphEdge, GraphNode, ImportRef } from "../../lib/contracts";

export type GraphFilterKey = "module" | "file" | "route" | "test" | "config" | "imports";

export type OverviewHighlight = {
  type: "category" | "language" | "kind";
  value: string;
};

export type OverviewChartItem = {
  value: string;
  label: string;
  count: number;
  pct: number;
  color: string;
};

export type LineRange = {
  startLine: number;
  endLine: number;
};

export type ArchitectureLanguageStat = {
  language: string;
  fileCount: number;
  percentage: number;
  color: string;
};

export type ArchitectureStat = {
  label: string;
  kind: "frontend" | "backend" | "tests" | "config" | "docs";
  fileCount: number;
  description: string;
  languages: ArchitectureLanguageStat[];
};

export type ArchitectureBucket = {
  fileCount: number;
  languages: Map<string, number>;
};

export type NodeEvidence = {
  connectedEdges: GraphEdge[];
  relatedImports: ImportRef[];
  inboundImports: ImportRef[];
  outboundImports: ImportRef[];
  adjacentNodes: GraphNode[];
  relatedTests: GraphNode[];
};

export type RepoHealth = {
  relativeImports: number;
  packageImports: number;
  peakFanIn: { count: number; label: string } | null;
  largestFanOut: { count: number; label: string } | null;
  isolatedFiles: number;
  importCycles: number;
};

export type GitHealth = {
  busFactor: { value: string; note: string };
  maintenance: { value: string; note: string };
  growthVelocity: { value: string; note: string };
};

export type FlowNodeState = {
  selected: boolean;
  cited: boolean;
  spotlighted: boolean;
  evidenceMode: boolean;
  neighbourhoodMode: boolean;
  inNeighbourhood: boolean;
  overviewHighlightMode: boolean;
  inOverviewHighlight: boolean;
  position?: { x: number; y: number };
  isDark: boolean;
  journeyActive?: boolean;
};

export type GraphLayout = "grid" | "circle" | "kind" | "tree";

export type Eli5Status = "idle" | "loading" | "done" | "error";

export type HighlightedLine = Array<{
  content: string;
  color?: string;
  fontStyle?: number;
}>;
