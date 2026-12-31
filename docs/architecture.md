# Claimtrail architecture

Claimtrail investigates patent publications and produces ranked product leads with inspectable evidence. The patent workbench and chat share conversations, request execution, research files and published results. Management lives in chat settings; legacy admin routes redirect to chat.

## Application layers

- `frontend/`: patent input, investigation history, ranked results, chat, activity and settings.
- `packages/`: shared chat and dynamic-form components.
- `backend/`: request APIs, persistence, model execution, agent configuration and tool access.
- `backend/seed_data/agents/` and `backend/seed_data/skills/`: role definitions and research instructions.
- `backend/evaluation/infringement/`: dataset loading, identity matching, metrics, reports and experiment policies.
- `evals/`: saved evaluation outputs and analyses.

## Runtime and storage

The React/Vite frontend uses FastAPI REST endpoints and server-sent events (SSE). The patent workbench enqueues an ordinary conversation request, so both entry points share the message processor and agent runtime. Agent, tool, skill, memory and evaluation settings use the same API layer.

PostgreSQL persists queued requests, conversations, agent/skill configuration and published research records. Redis supports SSE event distribution and rate limiting; it is not the research request database. Local `data/` holds conversation and knowledge files, `runs/` holds evidence and immutable research snapshots, and `evals/` holds benchmark reports served by the API.

Local development runs the queue and background services inside the API process. Docker Compose supplies PostgreSQL and Redis; `scripts/dev.sh` starts the API and Vite. An optional worker mode exists for agent-job and platform-evaluation services. The diagram shows logical components, not separate deployed services.

## Research execution

The supervisor chooses searches, delegates tasks and decides when to publish. Research strategy lives in prompts and skills rather than a fixed workflow in application code. The supervisor and research subagents use Claude Opus 5.5 (`claude-opus-5-5`). All roles use a shared runtime with role-specific tools and skills.

Patent researchers retrieve exact publications and claims. Product researchers investigate named products and sellers. Evidence analysts connect captured quotations to claim limitations and record uncertainty. The result reporter assembles the final structured file. Deterministic publication validates that file and creates versioned results and exports.

```mermaid
flowchart TB
  UI["React + TypeScript UI<br/>Research, chat, agents, tools, skills, evals, memory"]
  API["FastAPI<br/>Auth, REST APIs and SSE streaming"]
  Queue["Request queue and background services"]
  Runtime["Shared agent runtime<br/>Opus 5.5 supervisor + specialist agents"]
  Publish["Validate and publish<br/>Ranked products, evidence, JSON and CSV"]
  Eval["Separate evaluator<br/>Identity scoring and evidence judge"]
  PG[("PostgreSQL<br/>Requests, conversations, configuration and results")]
  Redis[("Redis<br/>Event pub/sub and rate limits")]
  Files[("Local files<br/>data/, runs/ and evals/")]
  Models["Anthropic API<br/>Claude Opus 5.5"]
  Web["Exa search + Firecrawl<br/>Patents and product sources"]
  GT["Optional local workbook<br/>Evaluator only"]
  UI <-->|REST / SSE| API
  API --> Queue
  API <--> PG
  API <--> Redis
  API <--> Files
  Queue <--> PG
  Queue --> Runtime
  Runtime <--> Models
  Runtime <--> Web
  Runtime <--> Files
  Runtime --> Publish
  Publish --> PG
  Publish --> Files
  API --> Eval
  Publish -->|Saved result| Eval
  GT --> Eval
  Eval <--> Models
  Eval <--> Files
```

The separate evaluator reads published results and captured evidence, scores identities when labels are available, and invokes the model judge. Saved file-based benchmark summaries and platform evaluation definitions are separate views in Evals. The research CLI can also run evaluations without the UI.

## Tools and durable state

`fetch_patent` retrieves an exact Google Patents publication through Firecrawl. `search_web` uses Exa; `scrape_page` captures source pages through Firecrawl. Search results are leads, and captured source text supports quotations and evidence inspection.

Agents use `read_file`, `write_file`, `apply_diff`, `grep_files` and `list_files` for durable research memory. File access is scoped to the run; delegated agents write into their task directories. `apply_diff` requires the current content hash and performs an exact replacement. Research agents have no arbitrary shell tool.

A run stores its manifest, captured sources and metadata, claim text, task findings, candidate analysis, tool-output files, trace and result snapshots. The database stores conversations, configuration, skill assignments and published records. Research files preserve the evidence behind those records.

## Budgets and publication

Shared model, token, retrieval and time budgets account for supervisor and child activity. Near the limit, retrieval and delegation are restricted and each role receives a finalization notice; a separate reporting reserve is not guaranteed. Oversized text tool results are saved to files and returned as bounded previews. Reads and searches support pagination.

Publication checks structure, publication identity, claim and limitation references, and quotation occurrence in captured sources. It does not establish semantic support or infringement. Partial evidence, missing limitations and failures remain explicit. Products and evidence CSVs accompany the versioned JSON result.

## Evaluation boundary

Ground truth and expected outputs are evaluator-only. They do not enter discovery prompts or research files. Evaluation distinguishes normalized-name recall, frozen-alias recall and automated judge findings. Missing outputs count as misses; unknown products are not automatically false positives.
