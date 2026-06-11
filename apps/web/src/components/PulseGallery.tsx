import { getIndexedRepos, type IndexedRepo } from "../lib/api";

function repoHref(repo: IndexedRepo): string {
  if (repo.sourceUrl.startsWith("https://") || repo.sourceUrl.startsWith("http://")) {
    return `/?github_url=${encodeURIComponent(repo.sourceUrl)}`;
  }
  return `/?path=${encodeURIComponent(repo.sourceUrl)}`;
}

function displayUrl(sourceUrl: string): string {
  return sourceUrl.replace(/^https?:\/\/github\.com\//, "").replace(/^\/home\/[^/]+\/projects\//, "~/");
}

export async function PulseGallery() {
  const indexed = await getIndexedRepos();

  if (indexed.length === 0) return null;

  return (
    <section className="pulse-gallery" aria-label="Repository gallery">
      <div className="pulse-gallery-track">
        {indexed.map((repo) => (
          <a key={repo.repoId} href={repoHref(repo)} className="pulse-card">
            <span className="pulse-card-name">{repo.name}</span>
            <span className="pulse-card-url">{displayUrl(repo.sourceUrl)}</span>
            <span className="pulse-badge pulse-badge-ready">Ready</span>
            <span className="pulse-card-cta">Explore →</span>
          </a>
        ))}
      </div>
    </section>
  );
}
