const REPO_URL = process.env.NEXT_PUBLIC_GITTO_REPO_URL ?? "";
const VERSION = process.env.NEXT_PUBLIC_GITTO_VERSION || process.env.PACKAGE_VERSION || "";
const SHA = process.env.NEXT_PUBLIC_GITTO_SHA ?? "";

export function AppFooter() {
  const versionTag = VERSION || SHA ? `${VERSION ? `v${VERSION}` : ""}${VERSION && SHA ? " · " : ""}${SHA ? SHA.slice(0, 7) : ""}`.trim() : null;

  return (
    <footer className="app-footer">
      <div className="app-footer-left">
        <span className="app-footer-wordmark">GITTO</span>
        <span className="app-footer-tagline">Understand any codebase</span>
        <span className="app-footer-copy">© 2026</span>
      </div>
      <div className="app-footer-right">
        <a href="/how-it-works" className="app-footer-link">How it works</a>
        {REPO_URL && (
          <>
            <a href={REPO_URL} target="_blank" rel="noopener noreferrer" className="app-footer-link">GitHub</a>
            <a href={`${REPO_URL}/blob/main/LICENSE`} target="_blank" rel="noopener noreferrer" className="app-footer-link">MIT License</a>
          </>
        )}
        {versionTag && <span className="app-footer-version">{versionTag}</span>}
      </div>
    </footer>
  );
}
