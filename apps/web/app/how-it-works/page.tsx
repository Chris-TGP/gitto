import type { ComponentProps } from "react";
import type { ActiveProviders } from "../../src/lib/contracts";
import { getIndexedRepos } from "../../src/lib/api";
import Section1 from "../../content/how-it-works/section-1-promise.mdx";
import Section2 from "../../content/how-it-works/section-2-indexing-wrapper.mdx";
import Section3 from "../../content/how-it-works/section-3-trust.mdx";
import Section4 from "../../content/how-it-works/section-4-data-wrapper.mdx";
import Section5 from "../../content/how-it-works/section-5-capabilities.mdx";
import Section6 from "../../content/how-it-works/section-6-whats-next.mdx";

export const dynamic = "force-dynamic";

const PIPELINE_STAGES = ["clone", "scan", "parse", "embed", "summarise", "ready"] as const;

function PipelineStages() {
  return (
    <div className="hiw-pipeline">
      {PIPELINE_STAGES.map((stage, i) => (
        <div key={stage} className="hiw-pipeline-step">
          <span className="hiw-pipeline-label">{stage}</span>
          {i < PIPELINE_STAGES.length - 1 && <span className="hiw-pipeline-arrow">→</span>}
        </div>
      ))}
    </div>
  );
}

function ActiveProvidersWidget({ providers }: { providers: ActiveProviders | null }) {
  if (!providers) {
    return <p className="hiw-no-data">Connect a repository to see active providers.</p>;
  }
  return (
    <div className="hiw-providers-table">
      <div className="hiw-provider-row">
        <span className="hiw-provider-role">LLM</span>
        <span className="hiw-provider-name">{providers.llm.provider}</span>
        <span className="hiw-provider-model">{providers.llm.model}</span>
        <span className={`hiw-provider-location ${providers.llm.onPrem ? "on-prem" : "hosted"}`}>
          {providers.llm.onPrem ? "on-prem" : "hosted"}
        </span>
      </div>
      <div className="hiw-provider-row">
        <span className="hiw-provider-role">Embedding</span>
        <span className="hiw-provider-name">{providers.embedding.provider}</span>
        <span className="hiw-provider-model">{providers.embedding.model}</span>
        <span className={`hiw-provider-location ${providers.embedding.onPrem ? "on-prem" : "hosted"}`}>
          {providers.embedding.onPrem ? "on-prem" : "hosted"}
        </span>
      </div>
    </div>
  );
}

function Subheading({ children, ...props }: ComponentProps<"h3">) {
  return <h3 className="hiw-subheading" {...props}>{children}</h3>;
}

async function getActiveProviders(): Promise<ActiveProviders | null> {
  const apiBaseUrl = process.env.GITTO_API_BASE_URL ?? "http://localhost:8000";
  try {
    const repos = await getIndexedRepos();
    const ready = repos.find((r) => r.status === "ready");
    if (!ready) return null;
    const resp = await fetch(
      `${apiBaseUrl}/repos/${encodeURIComponent(ready.repoId)}/overview`,
      { cache: "no-store" },
    );
    if (!resp.ok) return null;
    const body = (await resp.json()) as {
      capabilities?: { activeProviders?: ActiveProviders } | null;
    };
    return body?.capabilities?.activeProviders ?? null;
  } catch {
    return null;
  }
}

export default async function HowItWorksPage() {
  const providers = await getActiveProviders();

  const section2Components = { PipelineStages };
  const section4Components = {
    ActiveProviders: () => <ActiveProvidersWidget providers={providers} />,
  };
  const subComponents = { h2: Subheading };

  return (
    <main className="hiw-shell">
      <nav className="app-nav" aria-label="Gitto navigation">
        <a className="nav-brand" href="/">
          <strong>gitto_</strong>
        </a>
        <div className="nav-links">
          <a href="/">Explore</a>
          <a href="/how-it-works" aria-current="page">How it works</a>
        </div>
      </nav>

      <article className="hiw-content">
        <header className="hiw-hero">
          <h1>How GITTO works</h1>
        </header>

        <section className="hiw-section" id="the-promise">
          <h2>The Promise</h2>
          <div className="hiw-mdx-body">
            <Section1 />
          </div>
        </section>

        <section className="hiw-section" id="how-indexing-works">
          <h2>How Indexing Works</h2>
          <div className="hiw-mdx-body">
            <Section2 components={section2Components} />
          </div>
        </section>

        <section className="hiw-section" id="why-answers-are-trustworthy">
          <h2>Why Answers Are Trustworthy</h2>
          <div className="hiw-mdx-body">
            <Section3 />
          </div>
        </section>

        <section className="hiw-section" id="your-data-your-control">
          <h2>Your Data, Your Control</h2>
          <div className="hiw-mdx-body">
            <Section4 components={section4Components} />
          </div>
        </section>

        <section className="hiw-section" id="what-you-can-do">
          <h2>What You Can Do</h2>
          <div className="hiw-mdx-body">
            <Section5 components={subComponents} />
          </div>
        </section>

        <section className="hiw-section" id="whats-next">
          <h2>What&apos;s Next</h2>
          <div className="hiw-mdx-body">
            <Section6 components={subComponents} />
          </div>
        </section>
      </article>
    </main>
  );
}
