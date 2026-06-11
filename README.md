# GITTO

**Understand any codebase, fast.** GITTO is a web app that helps you get your bearings in an unfamiliar repository.

Point it at a repo and it answers the question every developer hits in new code:

> *"How does this thing work, and where do I go next?"*

It builds a map of the code, walks you through it, and lets you ask plain-English questions. Every answer shows you the exact files it came from, so you are never trusting a guess.

---

## Who it's for

Anyone landing in code they don't know yet:

- a **new joiner** ramping up on a large project
- a **contributor** sizing up an open-source repo before a first PR
- a **reviewer** doing a code or security pass
- or **you, six months from now**, back in code you have forgotten

Any language, any size, any experience level. The goal is to get you from "where is anything?" to "right, I see the shape of this" in a single sitting.

---

## The big idea: structure first, then AI

Most "chat with your code" tools hand your files to a language model and hope. The trouble is that models make things up: invented file paths, line numbers that do not exist, answers you cannot check.

GITTO flips the order.

1. **It analyses the real code first**, with no AI involved. It scans the files and works out the entry points, the modules, how things connect, and which files matter most. These are facts, derived from your actual source.
2. **The AI explains on top of those facts**, and only those facts. Ask a question and GITTO retrieves the relevant code, hands that to the model, and the answer comes back with citations to the exact files and lines.

If GITTO cannot find supporting code, it says so rather than inventing an answer. That is the whole point: answers you can verify.

---

## What GITTO is not

A few things GITTO deliberately is not:

- **Not a generic chat box over your files.** The deterministic model is the foundation; the LLM only explains on top of it.
- **Not a documentation generator.** The model is computed on demand from the live code, so it does not go stale the way pre-baked docs do.
- **Not a code editor or PR bot.** GITTO explores and explains; it does not write your code.
- **Not a plausibility machine.** An answer that looks right but cannot be checked defeats the purpose, which is why citations and evidence are not optional polish. They are the promise.

---

## What you can do with it

- **🗺️ See the shape.** An automatic overview plus a zoomable map of the codebase: modules, entry points, and how files depend on each other.
- **🧭 Take a guided tour.** "Journeys" step you through the important parts, with a plain-English explanation of each node as you go. A narrated walkthrough, not just a diagram.
- **💬 Ask, and get cited answers.** "Where does auth happen?" returns a grounded answer plus the files and snippets behind it. Click a citation to jump straight to the code.
- **🔍 Inspect the evidence.** Every answer exposes the exact chunks it used, so you can check the reasoning yourself.
- **📖 Read a file in plain English.** Open any file and get a "what does this actually do" summary next to the source.
- **📊 Check the repo's health** *(opt-in)*. Pull git history for top contributors, churn (which files change most), activity, and which files are risky to touch.

---

## Quickstart

You need **Docker** and **Docker Compose**, plus an API key for answers (Anthropic or OpenAI). Semantic search runs on a local embedding model; without it, search falls back to keyword and still works.

```bash
git clone https://github.com/Chris-TGP/gitto.git gitto && cd gitto
cp .env.example .env        # add your API key, see "Providers" below
docker compose up -d --build
```

That brings up three services: Postgres (with the `pgvector` extension for similarity search), the API, and the web app. The API runs its own migrations on first boot, so there is nothing else to set up.

Open **http://localhost:3005** and paste a public **GitHub URL**. GitHub only for now; GitLab and other hosts are not supported yet. To point at a folder on your own machine instead, see the local-path note in `docker-compose.yml`.

---

## Providers

GITTO uses two models: a **language model** for answers, and an **embeddings model** so search can match code by meaning rather than just keywords. They are configured independently in `.env`.

### Answers run on a hosted model

The language model is hosted. Anthropic is the default; OpenAI is an option. Set one key:

```bash
GITTO_LLM_PROVIDER=anthropic
GITTO_ANTHROPIC_API_KEY=sk-ant-...
# or
GITTO_LLM_PROVIDER=openai
GITTO_OPENAI_API_KEY=sk-...
```

A local LLM is also provided for in config: set `GITTO_LLM_PROVIDER=ollama` (with a model pulled in Ollama) to run answers fully on-machine. The hosted path is the recommended default for answer quality, but the local option is there if you would rather keep everything off the network.

### Search embeddings run locally by default

Semantic search uses a local embedding model through [Ollama](https://ollama.com), so your code stays on your machine for the search step. Install Ollama and pull the model:

```bash
ollama pull embeddinggemma     # 768-dim, matches the database schema
```

GITTO reaches Ollama at `GITTO_OLLAMA_BASE_URL` (default `http://host.docker.internal:11434`):

- **Docker Desktop (Mac/Windows):** works as-is.
- **Linux:** works too. The compose file maps `host.docker.internal` to the host gateway.
- **Ollama on another host or port:** set `GITTO_OLLAMA_BASE_URL=http://<host>:<port>` in `.env`.

There are two other embedding options:

```bash
GITTO_EMBEDDING_PROVIDER=ollama   # default, local embeddinggemma (768-dim)
GITTO_EMBEDDING_PROVIDER=openai   # hosted; sends code to OpenAI, so public repos only
GITTO_EMBEDDING_PROVIDER=noop     # no embeddings, keyword-only search
```

If embeddings are unavailable for any reason (no Ollama running, no key), GITTO falls back to keyword search automatically and indexing still completes. Keys live in `.env`, which is git-ignored, so never commit it. Every option is documented in `.env.example`.

---

## How it works

```mermaid
flowchart LR
  A[GitHub URL<br/>or local folder] --> B[Scan files]
  B --> C[Build the model<br/>entry points · modules · imports · importance]
  C --> D[Map + overview]
  C --> E[Split into code chunks]
  E --> F[(Store: Postgres + pgvector)]
  D --> F
  G[Your question] --> H[Find relevant code]
  F --> H
  H --> I[AI writes a grounded answer]
  I --> J[Answer + citations + evidence]
```

Two halves, and the order is the point.

- **Deterministic half** (scan, model, map) is computed from your real code and saved. Same repo in, same map out. The interface is drawn from these stored facts, with no AI in the loop.
- **Generative half** (find code, explain) sits strictly on top. If no relevant code is found, the model is never called, and you get an honest "not enough evidence" instead of a fabrication. Citations come from the code that was actually retrieved, not from the model's prose.

Repos are indexed once and served from the database, so you are not re-scanning on every question.

---

## Why it's built this way

A handful of deliberate choices shape GITTO. Each had obvious alternatives. Here is what I picked, and what I left out.

**Analyse the code deterministically before involving AI.**
Chosen so answers are verifiable and the map is reproducible: the structure is computed fact, not a model's guess. Handing raw files straight to an LLM hallucinates paths and structure you cannot trust, and generating static docs up front goes stale and is not tied to the live code.

**Fetch repos with `git clone`, not the GitHub API.**
One anonymous download gives the complete, exact file tree, needs no API token, and yields the commit SHA for free, so re-indexing only touches what changed. The unauthenticated GitHub API exhausts its 60-requests-an-hour budget on a few-hundred-file repo, and beating that needs a token, which reintroduces the OAuth or PAT surface (storage, scope, revocation) that I deliberately avoid. A tarball download (codeload) works for a one-shot fetch but does not carry the resolved commit SHA, and that SHA is the keystone of incremental re-index: repos are keyed on commit SHA plus content hash, so re-indexing an unchanged repo takes about 0.03s. Clone gives the complete tree, anonymously, in one operation, with provenance, and extends naturally to incremental `git fetch` rather than a full re-download. Scraping the website is fragile and is not the real source.

**One database for everything: Postgres with the `pgvector` extension.**
This keeps the code's structure and its search vectors side by side, so the whole store is a single container. A separate dedicated vector database would add infrastructure, cost, and moving parts that a local-first tool does not need.

**Swappable model providers behind one boundary.**
A single client interface selects the provider from config, so moving between Anthropic, OpenAI, and the local Ollama embedder is an env change, not a code change. Hardwiring one provider would mean vendor lock-in and no local option for the parts that can run locally.

**The UI only ever reads structured data, never the model's prose.**
The interface is built from computed facts, which keeps it predictable and testable. Letting the frontend parse free text from the model would be brittle, and it would let unchecked text pose as fact.

**Handle errors as named types at one boundary, not ad hoc inside each handler.**
Request bodies are validated by Pydantic before a handler runs, so a bad input returns a clean 422 with no branching in the handler. Failures surface as honest status codes: a downstream outage like the email service being unreachable returns a retryable 503, not a silent 200 or a misleading 500. Internal state names are turned into readable progress copy in one place, and error detail is clipped to its first line in responses so stack traces and internal paths stay server-side.

---

## What it skips, and what it promises

- **Skips secrets and noise.** `.env` files, private keys, binaries, build output, and dependency folders such as `node_modules` are never indexed.
- **Requires evidence.** Implementation claims come with citations; weak evidence yields an explicit "insufficient evidence" answer rather than a guess.
- **Never dresses up a guess as a fact.** Generated summaries stay visibly distinct from the computed structure.

---

## Technical notes (for reviewers)

This section goes deeper on productionisation, the retrieval and LLM approach, and the engineering standards behind the build.

### What it would take to productionise this

GITTO today is a single-machine Docker Compose stack, deliberately simple. The path to a hosted, scalable deployment on AWS, GCP, Azure, or Cloudflare is mostly a question of swapping the moving parts, not rewriting them.

- **Container orchestration.** Replace Docker Compose with a managed container platform: ECS or Fargate (AWS), Cloud Run (GCP), or Azure Container Apps. The API and web containers are stateless and scale horizontally without code changes. The ingest worker is the exception (see async ingest below).
- **Database.** The only stateful service is Postgres. Swap the local container for a managed instance: RDS, Cloud SQL, or Azure Database for PostgreSQL, all of which support the `pgvector` extension that semantic search depends on. Migrations are Alembic-managed and run on boot, so the move is a connection-string change.
- **Async ingest pipeline.** This is the biggest structural change. Today `POST /repos` is synchronous: it blocks until cloning and indexing complete (30 to 90 seconds for a typical repo). At scale that becomes: the request returns a job ID immediately, a background worker pool handles the clone and index, and the client polls for status. The status contract (`IndexStatus`, `IndexProgress`) already exists in the codebase; what is missing is the queue (SQS, Cloud Tasks, or Redis) and a worker process separated from the API.
- **Repo storage.** Cloned repos land on the local filesystem today. A multi-instance deployment needs shared storage (EFS, GCS, or Azure Files), or a re-clone-on-demand pattern, which is possible because GITTO tracks the commit SHA and only re-indexes on change.
- **Auth.** The account layer exists in code (JWT, `GITTO_AUTH_ENABLED`) but is off by default. Productionising it means wiring a real identity provider (Auth0, Cognito, Entra) to the existing surface. The multi-tenant scoping (every query is owner-scoped) is already enforced at the data layer.
- **Secrets.** `.env` becomes AWS Secrets Manager, GCP Secret Manager, or Azure Key Vault: same env-var interface, different backend.
- **Frontend.** The Next.js app is a standard Node process. It can deploy to Cloudflare Pages or Vercel independently of the API, or stay a container behind a CDN.

What would genuinely need rethinking at large scale, rather than a config swap: per-tenant LLM cost quotas, rate limiting on the answering endpoint, a real observability pipeline (see below), and whether to keep `pgvector` or move to a dedicated vector store. `pgvector` handles millions of vectors comfortably; the threshold is tens of millions at high query concurrency.

### Retrieval and LLM approach

**Chunking.** GITTO chunks for code, not prose, in two tiers. The parser extracts named symbols (functions, classes, routes, top-level declarations) and makes each one its own chunk, up to 120 lines, so a function is indexed whole. For the space between symbols, and for languages without a strong structural parse, it falls back to overlapping line windows of 60 lines with a 10-line overlap. The overlap prevents a relevant passage from being split across a chunk boundary. The payoff: ask "where does the auth middleware run?" and the retriever can return the exact middleware function as a single unit, not a 60-line window that starts mid-import.

**Embedding model and vector store.** The default embedding model is `embeddinggemma` via Ollama (768-dimensional, runs locally). The alternative is `text-embedding-3-small`, requested at the same 768 dimensions so the database schema stays constant either way. A `noop` provider disables embedding and the system degrades to keyword search rather than breaking. Vectors live in `pgvector` inside Postgres, next to the structural data: one database, one container, one backup target. A dedicated vector database (Pinecone, Weaviate) was rejected for a local-first tool because the overhead outweighs the benefit until query concurrency demands it.

**Retrieval.** Hybrid: a TF-IDF-style keyword score blended with vector cosine similarity, with the vector contribution calibrated to the keyword range so the two combine sensibly rather than one drowning the other. Chunks with no keyword signal and only weak vector similarity are dropped as noise rather than ranked low. If embeddings are unavailable, retrieval falls back to keyword automatically, and every answer reports which path it used (`keyword`, `vector`, or `hybrid`) so the mode is never hidden.

**Prompt and context management.** Retrieved chunks are wrapped in `<snippet>` tags carrying file path and start and end lines, so the model sees structured evidence rather than a raw blob. The evidence is the actual retrieved code, not a summary of it. The grounded guarantee is enforced as a gate: if retrieval returns nothing, the LLM is never called and the response is a plain "not enough evidence". Untrusted file content is wrapped so the model's instruction about untrusted input is reinforced, which matters because indexed content includes config files and templated code.

**LLM selection.** Answers run on a hosted model, Anthropic by default with OpenAI as an option, chosen for answer quality on code explanation without asking the user to run a multi-gigabyte local model. The provider sits behind a single `LlmClient` interface, so adding another is one file. The same prompt and the same evidence wrapping apply whichever backend is selected.

**Orchestration framework.** There is none, by choice. The pipeline (scan, model, chunk, embed, retrieve, answer) is a small amount of explicit Python. A framework like LangChain or LlamaIndex would add abstraction and dependency weight for control flow that is short and clear when written directly, and it would make the grounded-gate guarantee harder to see and test.

**Guardrails.**
- *No answer without evidence:* the LLM is not called unless retrieval returns at least one chunk.
- *Secret-file exclusion:* `.env`, `*.pem`, `*.key`, `*.crt`, `id_rsa`, `id_ed25519`, `.netrc`, `.npmrc`, `.pypirc`, and `.env.*` variants are excluded at the scanner layer, so they never reach embedding or retrieval.
- *Repo-path containment:* the `path` parameter on file-read endpoints is validated against `GITTO_BASE_REPO_DIR` before any filesystem access; paths that resolve outside it return 400.
- *Tenant scoping:* in multi-user mode every retrieval query is scoped to the requesting user's own repos, with the owner ID as a required join rather than an optional filter.
- *Structure versus generated text:* the UI keeps computed structure (graph, module list, entry points) visually distinct from AI-generated summaries, and labels generated text with its source model.

**Quality.** Retrieval quality was benchmarked before and after the code-aware chunking change, on a set of semantic questions against the GITTO codebase itself: 10 of 10 semantic recall and 0 of 10 no-evidence false positives afterwards, up from 6 of 10 recall before. Beyond that, answers carry a confidence value derived from retrieval signal strength, and the answering pass suggests follow-up questions. Every Q&A pair (question, answer, citations, evidence, model, retrieval source, confidence) is stored in Postgres and browsable per repo.

**Observability.** This is thin today and acknowledged as a gap. The answer store gives per-question visibility, but there are no application metrics (answer latency, retrieval hit rate, embedding failure rate), no distributed tracing, and no structured log aggregation. These are the first things to add before a hosted deployment.

### Engineering standards

Followed:

- **Containerised from the start.** All three services run in Docker Compose; `docker compose up -d --build` is the only setup step beyond copying `.env.example`.
- **Database migrations.** Alembic handles every schema change and runs on API boot, so a new deployment never needs a manual schema step.
- **Tests.** Over 400 pytest tests cover the API layer, core modules, and integration paths. Integration tests hit a real database rather than mocks, a deliberate choice after seeing mock-versus-real divergence hide failures.
- **Typed front to back.** The web app is fully typed with zero TypeScript errors enforced as a build gate, and the API contracts (`contracts.py`) have a TypeScript mirror (`contracts.ts`) kept in sync.
- **Secret hygiene.** `.env` is git-ignored, `.env.example` is committed with safe placeholders, and no private IPs, internal hostnames, or absolute home paths appear as code defaults; host-specific values are all configuration.
- **Clear error handling.** Failures are named error types mapped to HTTP status codes with handlers at the app boundary, and messages tell the user what to do next rather than leaking a stack trace. (Consolidating these into a single error module is in progress.)
- **Security by default.** Secret exclusion, path containment, and owner-scoped retrieval are enforced in the pipeline and data layer, not left to per-endpoint discipline.
- **MIT licensed,** with no copyleft dependencies in the shipping stack.

Consciously skipped, given a time-boxed build:

- **CI/CD.** No automated test run on commit. The suite exists and runs locally; wiring a pipeline is straightforward but was not the highest-value use of the time.
- **Observability pipeline.** No OpenTelemetry or log collector yet. This is the most significant gap and the first thing to close before hosting.
- **Async ingest.** `POST /repos` is synchronous; the status contract exists but the queue does not. Documented as a rough edge.
- **Rate limiting.** No per-user quota on LLM calls. Fine for single-user local use, not for a hosted version.

---

## Roadmap

GITTO today is a single-user, run-it-locally app, and that loop is complete: explore public GitHub repos (or local folders), get a map, take guided tours, and ask cited questions.

Where it is headed:

- **Better answers.** Richer semantic search and deeper analysis (test-coverage maps, dead-code detection, "who owns this module?").
- **Team use.** Shared workspaces, saved journeys, and annotated findings for onboarding together. The account plumbing exists but is off by default; the solo loop comes first.

**Rough edges.** Indexing is silent for now, so expect a 30 to 90 second wait with no visible progress before the workspace loads. There is no repo-management dashboard yet; previously indexed repos appear as a quick-access strip on the homepage.

---

## Tech stack

| Layer | Tech |
|---|---|
| Web app | Next.js, React, TypeScript |
| Visual map | React Flow |
| API | FastAPI, Python |
| Database and vector search | PostgreSQL with pgvector |
| Answers (LLM) | Anthropic (default) or OpenAI, swappable via config |
| Search embeddings | Ollama `embeddinggemma` (local) or OpenAI, swappable via config |
| Local runtime | Docker Compose |

---

## How I used AI tools in this build

I don't use a single AI assistant, I run a **fleet of role-specialised Claude Code agents** that work as a team on one box, coordinating through a file-based "fabric." Each owns a fixed slice: *architect* (decides, writes ADRs), *design* (product/UX specs), *backend* and *frontend* (build), *security* (audits), *test* (verifies). I direct, making the judgment calls the agents surface. GITTO was built end-to-end this way.

**How I use them, and keep the code to my standards.** Preferences are written, single-sourced rules, not vibes:

- Each agent has a **role brief** (remit / authority / guardrails) plus a shared behavioural contract, so it knows what it owns, what it may decide alone, and the binding constraints.
- **Decision before code:** every non-trivial choice is an ADR written *first*, and the agent that decides isn't the one that builds (decider ≠ doer), a built-in review check.
- **Grounding over generation:** the AI is for explanation, never the source of truth. In GITTO the repo map is computed *deterministically* (import graph, AST chunking) and only *then* does the LLM explain it. Every answer cites the real code, and "no retrieval ⇒ no LLM call" (a canned fallback, never a guess).

**Repeatable and maintainable.** The whole system is **files + git**: backlog, decisions, role contracts, coordination, so state is inspectable and versioned, and a new project boots from the same scaffolding. Drift is caught **mechanically**: one `fabric-lint` aggregates schema/contract/convention checks, with periodic human reviews for the semantic drift a linter can't see. A rule is encoded once and *pointed at*, never paraphrased (a paraphrase *is* the drift). New checks ship as warnings and harden once the fleet is clean. GITTO grew ADR-by-ADR: each capability specced, sequenced, built, audited, tested.

**Do's** record the decision before the code (decider ≠ doer); single-source every rule and lint the drift; keep the human on the judgment calls (the fabric surfaces a recommendation and a default, the human decides); make AI output auditable (small attributed commits, grounded in citations / real code); design for portability from day one (config not code, secrets out of the tree, runs from a clean clone).

**Don'ts** don't let an assistant act outside its lane or make a cross-cutting / ambiguous call without surfacing it; don't trust ungrounded output (require it to show the code it's derived from); don't hand-maintain what a machine can compute, or duplicate a rule into two places; don't bake host-specifics as defaults, or commit secrets.

---

## What I'd do differently with more time

- **MVP focus.** I became distracted by the prospect of putting the tool online so got forked into OAuth and magic link setup. I still intend to do that (there's still stubs in the code for this) but it wasn't the most important thing to do.
- **UI polish!** there's lots of bad alignment, buffers and borders. My agent fabric is still learning how to handle frontend design and this project has really helped to do that, if I started over it would be slicker.
- **Async ingest for GitHub URLs.** `getRepoOverviewFromGitHub` runs the full clone + index synchronously inside the Next.js SSR request. Any transient network hiccup between the web container and the API during that window surfaces to the user as bare "fetch failed" with no diagnostic detail. The fix is to return a 202 from `POST /repos` immediately, poll from the client, and show a progress state. The landing page already has the `demoStatus` polling pattern for exactly this.
- **Observability.** Right now I can see the per-question history in the database and not much else. There are no real metrics on answer latency, retrieval hit rate, or how often embeddings quietly fall back to keyword, and no tracing or log aggregation. It's the first thing I'd add before running this anywhere hosted, because at the moment I'm going on logs and gut feel.
- **A proper evaluation set.** The 10 out of 10 retrieval number I quote comes from ten questions against GITTO's own codebase, which is a fine sanity check but not something I'd stake much on. I'd build a bigger set across several different repos and run it in CI so retrieval quality is measured on every change rather than asserted once.
- **And a longer list I'd work through:** wire the 400+ tests into CI so they run on every commit; pull the error handling into a single module; turn the self-demo (GITTO indexing its own code on first load) on by default; add richer per-language parsing with tree-sitter so single-file apps stop slipping past the structure detection; layer reranking and query expansion onto the hybrid search; support more sources (GitLab is switched off until I've tested it) and subtree ingest for repos over the 5000 file cap; benchmark larger embedders instead of squeezing OpenAI down to 768 dimensions; and actually finish team workspaces, where the owner-scoping and JWT plumbing is already in but not wired to a login.


---

## Contributing

GITTO is MIT-licensed and contributions are welcome. The code splits into `apps/api` (Python and FastAPI backend, with tests) and `apps/web` (Next.js frontend). Run the stack with `docker compose up`, make your change, and open a PR.

---

## License

[MIT](LICENSE). Free to use, modify, and distribute.
