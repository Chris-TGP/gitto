import { getIndexedRepos } from "../lib/api";
import { formatHistoryAge } from "./workspace/utils";

function sourceLabel(sourceUrl: string): string {
  try {
    const url = new URL(sourceUrl);
    const host = url.hostname.toLowerCase();
    if (host.includes("github.com")) return "GitHub";
    if (host.includes("gitlab.com")) return "GitLab";
  } catch {
    // local path
  }
  return "local";
}

function ownerRepo(sourceUrl: string): string {
  try {
    const url = new URL(sourceUrl);
    const parts = url.pathname.replace(/\.git$/, "").split("/").filter(Boolean);
    if (parts.length >= 2) return `${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
    if (parts.length === 1) return parts[0];
  } catch {
    // local path — use last two path segments
    const parts = sourceUrl.replace(/\.git$/, "").split("/").filter(Boolean);
    if (parts.length >= 2) return `${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
    if (parts.length === 1) return parts[0];
  }
  return sourceUrl;
}

function statusDotClass(status: string): string {
  if (status === "ready") return "repo-card-dot repo-card-dot--ready";
  if (status === "failed") return "repo-card-dot repo-card-dot--failed";
  return "repo-card-dot repo-card-dot--indexing";
}

export async function RepoGrid() {
  const repos = await getIndexedRepos();

  if (!repos.length) {
    return (
      <p className="repo-grid-empty">
        No repos yet — paste a GitHub URL above to get started.
      </p>
    );
  }

  return (
    <ul className="repo-grid" role="list">
      {repos.map((repo) => (
        <li key={repo.repoId} className="repo-card">
          <a href={`/?path=${encodeURIComponent(repo.repoId)}`} className="repo-card-link">
            <div className="repo-card-header">
              <span className={statusDotClass(repo.status)} aria-label={`Status: ${repo.status}`} />
              <span className="repo-card-source">{sourceLabel(repo.sourceUrl)}</span>
            </div>
            <p className="repo-card-name">{ownerRepo(repo.sourceUrl)}</p>
            {repo.summary && (
              <p className="repo-card-summary">{repo.summary}</p>
            )}
            {repo.languages && repo.languages.length > 0 && (
              <div className="repo-card-langs">
                {repo.languages.map((lang) => (
                  <span key={lang} className="repo-card-lang-chip">{lang}</span>
                ))}
              </div>
            )}
            <p className="repo-card-meta">
              {repo.fileCount != null && (
                <span className="repo-card-file-count">{repo.fileCount} files</span>
              )}
              {repo.fileCount != null && repo.indexedAt && (
                <span className="repo-card-meta-sep"> · </span>
              )}
              {repo.indexedAt && (
                <span className="repo-card-age">{formatHistoryAge(repo.indexedAt)}</span>
              )}
              {repo.upstreamStatus === "stale" && (
                <span className="repo-card-stale">upstream changes</span>
              )}
            </p>
          </a>
        </li>
      ))}
    </ul>
  );
}
