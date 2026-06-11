"""API contracts — the single source of truth for every request and response shape.

All Pydantic models here are generated into TypeScript types in
apps/web/src/lib/contracts.ts via `make contracts` (scripts/gen_contracts.py).
If you add or change a model, regenerate contracts.ts before committing — the
CI gate (`make check-contracts`) will fail otherwise.

The models are grouped by feature area with section comments. The key ones:
  Repo / IndexStatus — repo lifecycle and status values
  RepoOverview       — the full analysis result (graph, modules, routes, summary)
  RepoHistory        — git history signals (churn, contributors, activity)
  Answer             — a grounded Q&A response with citations and evidence
"""
from __future__ import annotations

from enum import Enum
from typing import Literal, TypeAlias

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Primitive type aliases
# ---------------------------------------------------------------------------

ID: TypeAlias = str
SummarySource: TypeAlias = Literal["readme", "structural"]


class IndexStatus(str, Enum):
    queued = "queued"
    cloning = "cloning"
    scanning = "scanning"
    parsing = "parsing"
    embedding = "embedding"
    summarising = "summarising"
    ready = "ready"
    failed = "failed"


class GraphNodeKind(str, Enum):
    module = "module"
    file = "file"
    route = "route"
    symbol = "symbol"
    config = "config"
    test = "test"


class GraphEdgeKind(str, Enum):
    imports = "imports"
    contains = "contains"
    routes_to = "routes_to"
    references = "references"
    tests = "tests"


class FileRole(str, Enum):
    entry = "entry"
    route = "route"
    config = "config"
    test = "test"
    source = "source"
    unknown = "unknown"


class ChunkType(str, Enum):
    file = "file"
    function = "function"
    class_ = "class"
    route = "route"
    config = "config"
    test = "test"
    window = "window"
    symbol = "symbol"


class RetrievalSource(str, Enum):
    vector = "vector"
    keyword = "keyword"
    metadata = "metadata"
    hybrid = "hybrid"


class Confidence(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class JourneyKind(str, Enum):
    architecture = "architecture"
    find_implementation = "find_implementation"
    ask_code = "ask_code"
    change_plan = "change_plan"


class OpStatus(str, Enum):
    available = "available"
    available_on_demand = "available_on_demand"
    unsupported = "unsupported"


class ProviderInfo(BaseModel):
    provider: str
    model: str
    on_prem: bool


class ActiveProviders(BaseModel):
    llm: ProviderInfo
    embedding: ProviderInfo


class OpStates(BaseModel):
    ask: OpStatus
    history: OpStatus
    graph: OpStatus
    journeys: OpStatus


class RepoCapabilities(BaseModel):
    ops: OpStates
    active_providers: ActiveProviders


class LanguageStat(BaseModel):
    language: str
    file_count: int = Field(ge=0)
    line_count: int = Field(ge=0)
    percentage: float = Field(ge=0, le=100)


class RepoStats(BaseModel):
    files_scanned: int = Field(ge=0)
    files_indexed: int = Field(ge=0)
    files_skipped: int = Field(ge=0)
    chunks_indexed: int = Field(ge=0)
    languages: list[LanguageStat]


class Repo(BaseModel):
    id: str
    name: str
    source_url: str
    status: IndexStatus
    created_at: str
    updated_at: str
    default_branch: str | None = None
    commit_sha: str | None = None
    stats: RepoStats | None = None
    last_error: str | None = None


class FileRef(BaseModel):
    path: str
    language: str | None = None
    role: FileRole = FileRole.unknown
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)


class ModuleSummary(BaseModel):
    id: str
    label: str
    path: str
    file_count: int = Field(ge=0)
    summary: str
    important_files: list[FileRef]


class RouteRef(BaseModel):
    route_path: str
    file_path: str
    method: str | None = None
    start_line: int | None = Field(default=None, ge=1)
    handler_name: str | None = None


class RepoFile(BaseModel):
    path: str
    language: str | None = None
    size_bytes: int
    line_count: int
    content: str


class ImportRef(BaseModel):
    source_path: str
    specifier: str
    target_path: str | None = None
    kind: Literal["relative", "package"]


class GraphMetrics(BaseModel):
    inbound_edges: int = Field(ge=0)
    outbound_edges: int = Field(ge=0)
    lines: int | None = Field(default=None, ge=0)


class GraphNode(BaseModel):
    id: str
    label: str
    kind: GraphNodeKind
    importance: float = Field(ge=0, le=1)
    path: str | None = None
    language: str | None = None
    risk: float | None = Field(default=None, ge=0, le=1)
    summary: str | None = None
    metrics: GraphMetrics | None = None


class GraphEdge(BaseModel):
    source: str
    target: str
    kind: GraphEdgeKind
    weight: float | None = Field(default=None, ge=0)


class RepoGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class Citation(BaseModel):
    file_path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    snippet: str
    chunk_id: str | None = None


class JourneyStep(BaseModel):
    title: str
    description: str
    focus_node_ids: list[str]
    citations: list[Citation] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)


class Journey(BaseModel):
    id: str
    title: str
    description: str
    kind: JourneyKind
    steps: list[JourneyStep]


class RepoOverview(BaseModel):
    repo_id: str
    name: str
    languages: list[LanguageStat]
    entry_points: list[FileRef]
    modules: list[ModuleSummary]
    routes: list[RouteRef]
    graph: RepoGraph
    imports: list[ImportRef]
    suggested_journeys: list[Journey]
    indexing_notes: list[str] = Field(default_factory=list)
    summary: str | None = None
    summary_source: SummarySource | None = None
    summary_model: str | None = None
    ingest_kind: Literal["remote", "local"] | None = None
    indexed_at: str | None = None
    commit_sha: str | None = None
    commit_date: str | None = None
    is_shallow: bool | None = None
    clone_depth: int | None = None
    upstream_status: Literal["current", "stale", "unknown"] | None = None
    last_upstream_check_at: str | None = None
    last_known_upstream_head: str | None = None
    capabilities: RepoCapabilities | None = None


class CodeChunk(BaseModel):
    id: str
    repo_id: str
    file_path: str
    chunk_type: ChunkType
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    content: str
    content_hash: str
    language: str | None = None
    symbol_name: str | None = None


class RetrievedChunk(CodeChunk):
    score: float = Field(ge=0)
    retrieval_source: RetrievalSource
    match_reason: str | None = None


class Answer(BaseModel):
    id: str
    repo_id: str
    question: str
    answer: str
    citations: list[Citation]
    evidence: list[RetrievedChunk]
    confidence: Confidence
    follow_ups: list[str]
    created_at: str


class AnswerHistory(BaseModel):
    id: str
    repo_id: str
    question: str
    answer: str
    citations: list[Citation]
    evidence: list[RetrievedChunk]
    follow_ups: list[str]
    retrieval_source: str | None = None
    confidence: str | None = None
    model: str | None = None
    created_at: str


class IndexProgress(BaseModel):
    repo_id: str
    status: IndexStatus
    current_step: str
    completed_steps: list[str]
    files_scanned: int = Field(ge=0)
    files_indexed: int = Field(ge=0)
    chunks_indexed: int = Field(ge=0)
    message: str | None = None


# GIT-ADR-014: on-demand git history contracts

class FileHistory(BaseModel):
    path: str
    churn: int = Field(ge=0)
    last_commit_date: str
    hotspot_rank: float = Field(ge=0, le=1)


class ContributorSummary(BaseModel):
    name: str   # author display name — never email (PII)
    commit_count: int = Field(ge=0)
    profile_url: str | None = None   # public GitHub profile URL (None if not derivable)


class ActivityBucket(BaseModel):
    period: str     # ISO week "YYYY-WNN"
    count: int = Field(ge=0)


class RepoHistory(BaseModel):
    status: str
    total_commits: int = Field(ge=0)
    files: list[FileHistory]
    top_contributors: list[ContributorSummary]
    activity_buckets: list[ActivityBucket]


# F-file-eli5: on-demand plain-English file explanation

class FileExplanation(BaseModel):
    path: str
    explanation: str
    explanation_source: Literal["llm", "structural"]
    explanation_model: str | None = None


class RepoSyncResult(BaseModel):
    repo_id: str
    status: Literal["synced", "no_change", "failed"]
    commit_sha_before: str
    commit_sha_after: str
    changed: bool


# GIT-ADR-019: SEM upstream diff

class EntityChange(BaseModel):
    entity_name: str
    entity_type: str
    file_path: str
    change_type: Literal["added", "deleted", "modified"]


class UpstreamDiff(BaseModel):
    repo_id: str
    from_sha: str
    to_sha: str | None
    available: bool
    entities: list[EntityChange] = Field(default_factory=list)


# GIT-ADR-021: auth identity response
class CurrentUser(BaseModel):
    user_id: str
    username: str
    github_login: str | None = None
    email: str | None = None
    avatar_url: str | None = None
    auth_enabled: bool


# GET /repos list item — additive fields from persisted overview JSONB (ADR-002)
class RepoListItem(BaseModel):
    repo_id: str
    name: str
    source_url: str | None
    status: str
    indexed_at: str | None
    ingest_kind: str
    upstream_status: str
    summary: str | None = None
    languages: list[str] = Field(default_factory=list)
    file_count: int | None = None


# Per-file history detail — GET /repos/{id}/history/file
class FileHistoryDetail(BaseModel):
    path: str
    total_commits: int = Field(ge=0)
    last_commit_date: str | None = None
    last_author_name: str | None = None
    activity_buckets: list[ActivityBucket] = Field(default_factory=list)


# GIT-ADR-021: magic-link request
class MagicLinkRequest(BaseModel):
    email: str


# GIT-ADR-025: password sign-in request
class PasswordLoginRequest(BaseModel):
    email: str
    password: str
