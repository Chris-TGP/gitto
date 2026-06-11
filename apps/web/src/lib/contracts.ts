// AUTO-GENERATED — do not edit by hand.
// Source: apps/api/app/core/contracts.py  (GIT-ADR-016)
// Regenerate: make contracts

export type ID = string;

export type SummarySource = "readme" | "structural";

export type IndexStatus = "queued" | "cloning" | "scanning" | "parsing" | "embedding" | "summarising" | "ready" | "failed";

export type GraphNodeKind = "module" | "file" | "route" | "symbol" | "config" | "test";

export type GraphEdgeKind = "imports" | "contains" | "routes_to" | "references" | "tests";

export type FileRole = "entry" | "route" | "config" | "test" | "source" | "unknown";

export type ChunkType = "file" | "function" | "class" | "route" | "config" | "test" | "window" | "symbol";

export type RetrievalSource = "vector" | "keyword" | "metadata" | "hybrid";

export type Confidence = "high" | "medium" | "low";

export type JourneyKind = "architecture" | "find_implementation" | "ask_code" | "change_plan";

export type OpStatus = "available" | "available_on_demand" | "unsupported";

export type ProviderInfo = {
  provider: string;
  model: string;
  onPrem: boolean;
};

export type ActiveProviders = {
  llm: ProviderInfo;
  embedding: ProviderInfo;
};

export type OpStates = {
  ask: OpStatus;
  history: OpStatus;
  graph: OpStatus;
  journeys: OpStatus;
};

export type RepoCapabilities = {
  ops: OpStates;
  activeProviders: ActiveProviders;
};

export type LanguageStat = {
  language: string;
  fileCount: number;
  lineCount: number;
  percentage: number;
};

export type RepoStats = {
  filesScanned: number;
  filesIndexed: number;
  filesSkipped: number;
  chunksIndexed: number;
  languages: LanguageStat[];
};

export type Repo = {
  id: string;
  name: string;
  sourceUrl: string;
  status: IndexStatus;
  createdAt: string;
  updatedAt: string;
  defaultBranch?: string | null;
  commitSha?: string | null;
  stats?: RepoStats | null;
  lastError?: string | null;
};

export type FileRef = {
  path: string;
  language?: string | null;
  role: FileRole;
  startLine?: number | null;
  endLine?: number | null;
};

export type ModuleSummary = {
  id: string;
  label: string;
  path: string;
  fileCount: number;
  summary: string;
  importantFiles: FileRef[];
};

export type RouteRef = {
  routePath: string;
  filePath: string;
  method?: string | null;
  startLine?: number | null;
  handlerName?: string | null;
};

export type RepoFile = {
  path: string;
  language?: string | null;
  sizeBytes: number;
  lineCount: number;
  content: string;
};

export type ImportRef = {
  sourcePath: string;
  specifier: string;
  targetPath?: string | null;
  kind: "relative" | "package";
};

export type GraphMetrics = {
  inboundEdges: number;
  outboundEdges: number;
  lines?: number | null;
};

export type GraphNode = {
  id: string;
  label: string;
  kind: GraphNodeKind;
  importance: number;
  path?: string | null;
  language?: string | null;
  risk?: number | null;
  summary?: string | null;
  metrics?: GraphMetrics | null;
};

export type GraphEdge = {
  source: string;
  target: string;
  kind: GraphEdgeKind;
  weight?: number | null;
};

export type RepoGraph = {
  nodes: GraphNode[];
  edges: GraphEdge[];
};

export type Citation = {
  filePath: string;
  startLine: number;
  endLine: number;
  snippet: string;
  chunkId?: string | null;
};

export type JourneyStep = {
  title: string;
  description: string;
  focusNodeIds: string[];
  citations: Citation[];
  suggestedQuestions: string[];
};

export type Journey = {
  id: string;
  title: string;
  description: string;
  kind: JourneyKind;
  steps: JourneyStep[];
};

export type RepoOverview = {
  repoId: string;
  name: string;
  languages: LanguageStat[];
  entryPoints: FileRef[];
  modules: ModuleSummary[];
  routes: RouteRef[];
  graph: RepoGraph;
  imports: ImportRef[];
  suggestedJourneys: Journey[];
  indexingNotes: string[];
  summary?: string | null;
  summarySource?: "readme" | "structural" | null;
  summaryModel?: string | null;
  ingestKind?: "remote" | "local" | null;
  indexedAt?: string | null;
  commitSha?: string | null;
  commitDate?: string | null;
  isShallow?: boolean | null;
  cloneDepth?: number | null;
  upstreamStatus?: "current" | "stale" | "unknown" | null;
  lastUpstreamCheckAt?: string | null;
  lastKnownUpstreamHead?: string | null;
  capabilities?: RepoCapabilities | null;
};

export type CodeChunk = {
  id: string;
  repoId: string;
  filePath: string;
  chunkType: ChunkType;
  startLine: number;
  endLine: number;
  content: string;
  contentHash: string;
  language?: string | null;
  symbolName?: string | null;
};

export type RetrievedChunk = {
  id: string;
  repoId: string;
  filePath: string;
  chunkType: ChunkType;
  startLine: number;
  endLine: number;
  content: string;
  contentHash: string;
  language?: string | null;
  symbolName?: string | null;
  score: number;
  retrievalSource: RetrievalSource;
  matchReason?: string | null;
};

export type Answer = {
  id: string;
  repoId: string;
  question: string;
  answer: string;
  citations: Citation[];
  evidence: RetrievedChunk[];
  confidence: Confidence;
  followUps: string[];
  createdAt: string;
};

export type AnswerHistory = {
  id: string;
  repoId: string;
  question: string;
  answer: string;
  citations: Citation[];
  evidence: RetrievedChunk[];
  followUps: string[];
  retrievalSource?: string | null;
  confidence?: string | null;
  model?: string | null;
  createdAt: string;
};

export type IndexProgress = {
  repoId: string;
  status: IndexStatus;
  currentStep: string;
  completedSteps: string[];
  filesScanned: number;
  filesIndexed: number;
  chunksIndexed: number;
  message?: string | null;
};

export type FileHistory = {
  path: string;
  churn: number;
  lastCommitDate: string;
  hotspotRank: number;
};

export type ContributorSummary = {
  name: string;
  commitCount: number;
  profileUrl?: string | null;
};

export type ActivityBucket = {
  period: string;
  count: number;
};

export type RepoHistory = {
  status: string;
  totalCommits: number;
  files: FileHistory[];
  topContributors: ContributorSummary[];
  activityBuckets: ActivityBucket[];
};

export type FileExplanation = {
  path: string;
  explanation: string;
  explanationSource: "llm" | "structural";
  explanationModel?: string | null;
};

export type RepoSyncResult = {
  repoId: string;
  status: "synced" | "no_change" | "failed";
  commitShaBefore: string;
  commitShaAfter: string;
  changed: boolean;
};

export type EntityChange = {
  entityName: string;
  entityType: string;
  filePath: string;
  changeType: "added" | "deleted" | "modified";
};

export type UpstreamDiff = {
  repoId: string;
  fromSha: string;
  toSha?: string | null;
  available: boolean;
  entities: EntityChange[];
};

export type CurrentUser = {
  userId: string;
  username: string;
  githubLogin?: string | null;
  email?: string | null;
  avatarUrl?: string | null;
  authEnabled: boolean;
};

export type RepoListItem = {
  repoId: string;
  name: string;
  sourceUrl?: string | null;
  status: string;
  indexedAt?: string | null;
  ingestKind: string;
  upstreamStatus: string;
  summary?: string | null;
  languages: string[];
  fileCount?: number | null;
};

export type FileHistoryDetail = {
  path: string;
  totalCommits: number;
  lastCommitDate?: string | null;
  lastAuthorName?: string | null;
  activityBuckets: ActivityBucket[];
};

export type MagicLinkRequest = {
  email: string;
};

export type PasswordLoginRequest = {
  email: string;
  password: string;
};


// ---------------------------------------------------------------------------
// Request/response types (ADR-009 ingest — wire format mirrors FastAPI body)
// ---------------------------------------------------------------------------

export type IngestRequest = {
  source_url: string;
};

export type IngestResponse = {
  repoId: ID;
  status: IndexStatus;
};
