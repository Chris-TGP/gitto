import type { Answer, AnswerHistory, CurrentUser, FileHistoryDetail, MagicLinkRequest, RepoFile, RepoHistory, RepoOverview, UpstreamDiff } from "./contracts";

// Forward the caller's session cookie to the backend on SERVER-SIDE requests.
// Server components/actions call the API directly (e.g. http://gitto-api:8000),
// bypassing the cookie-forwarding /api proxy — so without this an auth-on backend
// returns 401 (the analyze-ingest bug). Guarded + dynamic-imported because this
// module is also bundled client-side, where `next/headers` is unavailable; in the
// browser it returns {} (a no-op) and same-origin /api requests carry cookies anyway.
export async function serverCookieHeader(): Promise<Record<string, string>> {
  if (typeof window !== "undefined") return {};
  try {
    const { cookies } = await import("next/headers");
    const store = await cookies();
    const header = store.getAll().map((c) => `${c.name}=${c.value}`).join("; ");
    return header ? { cookie: header } : {};
  } catch {
    return {};
  }
}

export type OverviewResult = {
  overview: RepoOverview | null;
  source: "api" | "error";
  error?: string;
};

type RepoOverviewFromGitHubRequest = {
  githubUrl: string;
};

export type IndexedRepo = {
  repoId: string;
  name: string;
  sourceUrl: string;
  status: string;
  indexedAt: string | null;
  ingestKind: string;
  upstreamStatus: string | null;
  summary?: string | null;
  languages?: string[];
  fileCount?: number | null;
};

const DEFAULT_API_BASE_URL = "http://localhost:8000";
const DEFAULT_REPO_PATH = "";

type RepoOverviewRequest = {
  repoPath?: string;
};

export function getDefaultRepoPath(): string {
  return process.env.GITTO_DEFAULT_REPO_PATH ?? DEFAULT_REPO_PATH;
}

export async function getRepoOverview(request: RepoOverviewRequest = {}): Promise<OverviewResult> {
  const apiBaseUrl = process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL;
  const repoPath = request.repoPath || getDefaultRepoPath();
  const repoId = process.env.GITTO_DEFAULT_REPO_ID ?? "gitto";
  const repoName = process.env.GITTO_DEFAULT_REPO_NAME ?? "Gitto";

  const url = new URL("/repos/local/overview", apiBaseUrl);
  url.searchParams.set("path", repoPath);
  url.searchParams.set("repo_id", repoId);
  url.searchParams.set("repo_name", repoName);

  try {
    const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
    if (!response.ok) {
      return {
        overview: null,
        source: "error",
        error: `API returned ${response.status}`,
      };
    }

    return {
      overview: (await response.json()) as RepoOverview,
      source: "api",
    };
  } catch (error) {
    return {
      overview: null,
      source: "error",
      error: error instanceof Error ? error.message : "Unknown API error",
    };
  }
}

export async function getRepoOverviewFromGitHub(request: RepoOverviewFromGitHubRequest): Promise<OverviewResult> {
  const apiBaseUrl = process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL;

  try {
    const ingestResponse = await fetch(new URL("/repos", apiBaseUrl), {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(await serverCookieHeader()) },
      body: JSON.stringify({ source_url: request.githubUrl }),
      cache: "no-store",
    });

    if (!ingestResponse.ok) {
      const detail = await ingestResponse.json().catch(() => ({})) as { detail?: string };
      return {
        overview: null,
        source: "error",
        error: detail.detail ?? `Ingest failed: ${ingestResponse.status}`,
      };
    }

    const { repoId } = (await ingestResponse.json()) as { repoId: string; status: string };

    const overviewResponse = await fetch(new URL(`/repos/${repoId}/overview`, apiBaseUrl), {
      cache: "no-store",
      headers: await serverCookieHeader(),
    });

    if (overviewResponse.status !== 200) {
      return {
        overview: null,
        source: "error",
        error: `Overview fetch failed: ${overviewResponse.status}`,
      };
    }

    return {
      overview: (await overviewResponse.json()) as RepoOverview,
      source: "api",
    };
  } catch (error) {
    return {
      overview: null,
      source: "error",
      error: error instanceof Error ? error.message : "Unknown API error",
    };
  }
}

export async function getIndexedRepos(): Promise<IndexedRepo[]> {
  const apiBaseUrl = process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL;
  try {
    const response = await fetch(new URL("/repos", apiBaseUrl), { cache: "no-store", headers: await serverCookieHeader() });
    if (!response.ok) return [];
    return (await response.json()) as IndexedRepo[];
  } catch {
    return [];
  }
}

export async function getIndexedReposList(): Promise<IndexedRepo[]> {
  const url = typeof window === "undefined"
    ? new URL("/repos", process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL).toString()
    : "/api/repos/list";
  try {
    const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
    if (!response.ok) return [];
    return (await response.json()) as IndexedRepo[];
  } catch {
    return [];
  }
}

export type RepoSummaryResult = {
  summary: string | null;
  summarySource: "readme" | "structural" | null;
  summaryModel?: string | null;
};

export type StalenessResult = {
  upstreamStatus: "current" | "stale" | "unknown" | null;
  lastUpstreamCheckAt: string | null;
  lastKnownUpstreamHead: string | null;
  indexedAt: string | null;
};

export async function getRepoSummary(repoId: string): Promise<RepoSummaryResult> {
  const url = typeof window === "undefined"
    ? new URL(`/repos/${encodeURIComponent(repoId)}/summary`, process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL).toString()
    : `/api/repos/${encodeURIComponent(repoId)}/summary`;

  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) {
    return { summary: null, summarySource: null };
  }
  return (await response.json()) as RepoSummaryResult;
}

type AskQuestionRequest = {
  repoPath: string;
  repoId: string;
  question: string;
  isRemote?: boolean;
};

export async function askQuestion(request: AskQuestionRequest): Promise<Answer> {
  let url: string;
  let body: Record<string, string>;

  if (request.isRemote) {
    url = getBrowserSafeApiPath(
      `/api/repos/${encodeURIComponent(request.repoId)}/questions`,
      `/repos/${encodeURIComponent(request.repoId)}/questions`,
    );
    body = { question: request.question };
  } else {
    url = getBrowserSafeApiPath("/api/repos/local/questions", "/repos/local/questions");
    body = { path: request.repoPath, repo_id: request.repoId, question: request.question };
  }

  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await serverCookieHeader()) },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    throw new Error(`Question API returned ${response.status}`);
  }

  return (await response.json()) as Answer;
}

type GetRepoFileRequest = {
  repoPath: string;
  filePath: string;
};

export async function getRepoFile(request: GetRepoFileRequest): Promise<RepoFile> {
  const url = new URL(getBrowserSafeApiPath("/api/repos/local/files", "/repos/local/files"), getClientUrlBase());
  url.searchParams.set("path", request.repoPath);
  url.searchParams.set("file_path", request.filePath);

  const response = await fetch(url, { headers: await serverCookieHeader() });
  if (!response.ok) {
    throw new Error(`File API returned ${response.status}`);
  }

  return (await response.json()) as RepoFile;
}

type GetRemoteRepoFileRequest = {
  repoId: string;
  filePath: string;
};

export async function getRemoteRepoFile(request: GetRemoteRepoFileRequest): Promise<RepoFile> {
  let url: URL;
  if (typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL) {
    url = new URL(`/api/repos/${encodeURIComponent(request.repoId)}/files`, window.location.origin);
  } else {
    const apiBaseUrl = process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL;
    url = new URL(`/repos/${encodeURIComponent(request.repoId)}/files`, apiBaseUrl);
  }
  url.searchParams.set("file_path", request.filePath);

  const response = await fetch(url, { headers: await serverCookieHeader() });
  if (!response.ok) {
    throw new Error(`File API returned ${response.status}`);
  }

  return (await response.json()) as RepoFile;
}

export type FileExplanationResult = {
  path: string;
  explanation: string;
  explanationSource: "llm" | "structural";
  explanationModel?: string | null;
};

export async function getRepoOverviewById(repoId: string): Promise<RepoOverview> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/overview`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/overview`;
  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) throw new Error(`Overview fetch returned ${response.status}`);
  return (await response.json()) as RepoOverview;
}

export type SyncStatus = "synced" | "no_change" | "failed";

export async function syncRepo(repoId: string): Promise<SyncStatus> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/sync`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/sync`;
  const response = await fetch(url, { method: "POST", cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) throw new Error(`Sync returned ${response.status}`);
  const body = await response.json() as { status?: SyncStatus };
  return body.status ?? "failed";
}

export async function getUpstreamDiff(repoId: string): Promise<UpstreamDiff> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/upstream-diff`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/upstream-diff`;
  const response = await fetch(url, { method: "POST", cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) throw new Error(`Upstream diff returned ${response.status}`);
  return (await response.json()) as UpstreamDiff;
}

export async function pullHistory(repoId: string): Promise<void> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/history`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/history`;
  const response = await fetch(url, { method: "POST", cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) throw new Error(`History pull returned ${response.status}`);
}

export async function getFileExplanation(repoId: string, filePath: string): Promise<FileExplanationResult> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/explain-file?path=${encodeURIComponent(filePath)}`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/explain-file?path=${encodeURIComponent(filePath)}`;

  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) throw new Error(`ELI5 API returned ${response.status}`);
  return (await response.json()) as FileExplanationResult;
}

export async function checkStaleness(repoId: string): Promise<StalenessResult> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/overview?refresh=true`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/overview?refresh=true`;

  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) throw new Error(`Staleness check returned ${response.status}`);
  const body = await response.json() as Record<string, unknown>;
  return {
    upstreamStatus: (body.upstreamStatus as StalenessResult["upstreamStatus"]) ?? null,
    lastUpstreamCheckAt: (body.lastUpstreamCheckAt as string | null) ?? null,
    lastKnownUpstreamHead: (body.lastKnownUpstreamHead as string | null) ?? null,
    indexedAt: (body.indexedAt as string | null) ?? null,
  };
}

export async function getRepoHistory(repoId: string): Promise<RepoHistory | null> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/history`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/history`;
  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`History fetch returned ${response.status}`);
  return (await response.json()) as RepoHistory;
}

export async function getFileHistoryDetail(repoId: string, filePath: string): Promise<FileHistoryDetail> {
  const url = typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL
    ? `/api/repos/${encodeURIComponent(repoId)}/history/file?path=${encodeURIComponent(filePath)}`
    : `${process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL}/repos/${encodeURIComponent(repoId)}/history/file?path=${encodeURIComponent(filePath)}`;
  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) {
    const err = new Error(`File history returned ${response.status}`);
    (err as Error & { status?: number }).status = response.status;
    throw err;
  }
  return (await response.json()) as FileHistoryDetail;
}

export async function getAnswerHistory(repoId: string): Promise<AnswerHistory[]> {
  const url = typeof window === "undefined"
    ? new URL(`/repos/${encodeURIComponent(repoId)}/answers`, process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL).toString()
    : `/api/repos/${encodeURIComponent(repoId)}/answers`;
  const response = await fetch(url, { cache: "no-store", headers: await serverCookieHeader() });
  if (!response.ok) return [];
  return (await response.json()) as AnswerHistory[];
}

export async function getCurrentUser(): Promise<CurrentUser | null> {
  try {
    const response = await fetch("/api/auth/me", { cache: "no-store" });
    if (response.status === 401) return null;
    if (!response.ok) return null;
    return (await response.json()) as CurrentUser;
  } catch {
    return null;
  }
}

export async function requestMagicLink(email: string): Promise<void> {
  const body: MagicLinkRequest = { email };
  const response = await fetch("/api/auth/magic-link", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const data = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(data.detail ?? `Request failed (${response.status})`);
  }
}

function getBrowserSafeApiPath(browserPath: string, apiPath: string): string {
  if (typeof window !== "undefined" && !process.env.NEXT_PUBLIC_GITTO_API_BASE_URL) {
    return browserPath;
  }

  const apiBaseUrl = process.env.NEXT_PUBLIC_GITTO_API_BASE_URL ?? process.env.GITTO_API_BASE_URL ?? DEFAULT_API_BASE_URL;
  return `${apiBaseUrl}${apiPath}`;
}

function getClientUrlBase(): string {
  if (typeof window === "undefined") {
    return "http://localhost";
  }

  return window.location.origin;
}
