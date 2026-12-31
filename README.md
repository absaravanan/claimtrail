# Claimtrail

**Find commercial products that may match a patent claim, then check the evidence behind each lead.**

Claimtrail is an open-source research workbench for patent analysts, engineers and researchers. Give it a publication number and it searches for named products, ranks candidates and connects individual claim requirements to quotations from product manuals, specifications and other sources.

[Watch the 24-second walkthrough](https://github.com/absaravanan/claimtrail/raw/refs/heads/main/docs/videos/claimtrail.mp4) · [Run locally](#run-locally) · [Architecture](#architecture) · [Contributing](CONTRIBUTING.md)

[![Claimtrail workbench showing a publication search, agent activity, two ranked cutters, quoted evidence, claim text and export options](docs/images/claimtrail.gif)](docs/videos/claimtrail.mp4)

*The walkthrough uses the React workbench with fictional sample data. The six screens show a condensed investigation.*

## What a result tells you

Suppose a claim describes a tool with a steel shaft and a detachable cutting head secured by a quarter-turn lock. A product manual might support only part of that description.

| Claim requirement | Sample manual excerpt | What you can conclude |
| --- | --- | --- |
| Steel shaft | “The C8 has a stainless steel shaft.” | The manual directly identifies the material. |
| Detachable head | “The cutting head can be removed for cleaning.” | The manual confirms that the head comes off. |
| Quarter-turn lock | No passage found | The locking mechanism remains unknown. |

Claimtrail keeps the missing detail visible alongside the matching features. Open the source to read the quotation in context, follow up in chat, or export the evidence for review. A product lead alone cannot establish infringement.

## How an investigation works

1. **Retrieve the patent.** The patent researcher fetches the exact publication through Firecrawl and breaks its claims into individual requirements.
2. **Find products.** The product researcher searches with Exa, follows leads to named models and captures relevant pages and manuals with Firecrawl.
3. **Map the evidence.** The evidence analyst links quotations to claim requirements and flags inferences, contradictions and missing details.
4. **Publish the report.** The reporter assembles ranked candidates. The backend checks claim references and verifies that quoted text appears in the saved sources. It records omissions and saves a versioned report.
5. **Review the result.** Choose **Run evaluation** to have a separate agent review the saved evidence without repeating discovery. Optional [reference labels](docs/evaluation.md) let you measure how many known products the ranking recovered.

## Architecture

The patent workbench and chat share a FastAPI backend and a common agent runtime. The supervisor decides which specialists to call and when to publish. The diagram shows how a request moves through the system.

```mermaid
flowchart TD
    UI["React + TypeScript<br/>Patent workbench and chat"]
    API["FastAPI<br/>Request queue and event streaming"]
    DB[("PostgreSQL<br/>Requests, conversations and results")]
    Cache[("Redis<br/>Events and rate limits")]
    Agents["Supervisor and specialist agents<br/>LangGraph + Anthropic"]
    Web["Exa and Firecrawl<br/>Search and source capture"]
    Files[("Local files<br/>Sources, traces and snapshots")]
    Report["Validation and publication<br/>Ranked products, JSON and CSV"]
    Review["Optional evaluation<br/>Evidence review and identity scoring"]
    UI <-->|REST and SSE| API
    API <--> DB
    API <--> Cache
    API -->|Queued request| Agents
    Agents <--> Web
    Agents <--> Files
    Agents --> Report
    Report --> DB
    Report --> Files
    Report -->|Saved result| Review
```

For a local installation, FastAPI runs the queue and background services in the API process. Docker Compose runs PostgreSQL and Redis. The [architecture guide](docs/architecture.md) covers storage, agent coordination and publication checks.

## Run locally

You need Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.13 or newer with npm, and Docker with Compose v2 and support for `--wait`. Start Docker first.

Clone the repository and run setup.

```sh
git clone https://github.com/absaravanan/claimtrail.git
cd claimtrail
./scripts/setup.sh
```

Setup installs dependencies, copies [the example configuration](.env.example) to `.env` if needed, starts PostgreSQL and Redis, and initializes the database and research agents.

Add your keys to the root `.env` file.

| Variable | Used for |
| --- | --- |
| `ANTHROPIC_API_KEY` | Research agents and evidence review |
| `EXA_API_KEY` | Searching for product leads |
| `FIRECRAWL_API_KEY` | Retrieving patent text and product documentation |

For direct Anthropic access, leave `OPENROUTER_API_KEY` unset in both the shell and `.env`. Keep secrets out of `VITE_` variables, which are visible in the browser.

```sh
./scripts/dev.sh
```

Open the [patent workbench](http://localhost:3101/#/patents). The API runs on port 9096, PostgreSQL on 5544, and Redis on 6394. Authentication is disabled by default for local development. Keep these services on localhost.

**Check costs before starting a run.** Research and evaluation use paid external APIs. The default research limits allow up to 300 model calls, 200 retrievals, five million estimated tokens and 30 minutes per investigation. Adjust the `RESEARCH_MAX_*` settings in `.env` and restart the app to change them. Evaluation uses a separate budget.

## Your first investigation

Enter an EP, US or WO publication number including the kind code, such as `US7654321B2`. Select **Investigate patent** and expand **Agent activity** to follow the search. When results appear, open a candidate to inspect its evidence and gaps.

| Export | Contents |
| --- | --- |
| JSON | Structured report with claims, candidates, mappings and source metadata |
| Products CSV | Ranked products, company names, rationale and gaps |
| Evidence CSV | One row per mapping with the claim requirement, quotation and source URL |

To inspect a run locally, look in `runs/<run-id>/`. The `trace.jsonl` file records activity, `sources/` holds captured documents, and `snapshots/` holds published revisions.

## Development

Explore the [agent prompts](backend/seed_data/agents), [skills](backend/seed_data/skills) and the [research implementation](backend/services/research).

Local files in `data/`, `runs/` and `evals/` can contain sensitive research and captured documents. Keep them private. Stop the app with Ctrl+C and the supporting services with `docker compose stop`. Restart them with `docker compose up -d --wait` before running the development script again.

[Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
