# Claimtrail — Open-source patent research

**Find products that may use the technology in a patent.**

Enter a patent publication number. Claimtrail searches the web and ranks the most likely matches.

For each product, you can see which features the manual or specs confirm and which are still unclear. Follow the links to check the original sources.

[Quick start](#quick-start) · [Watch the 24-second demo](docs/videos/claimtrail.mp4) · [Architecture](#architecture) · [MIT license](LICENSE)

[![Claimtrail ranks two products and shows how manual excerpts match individual patent claim requirements](docs/images/claimtrail.gif)](docs/videos/claimtrail.mp4)

## What does a match look like?

In the fictional demo above, a patent claim describes a cutter with three features. Here’s what the C8 manual supports.

| Claim requirement | Evidence from the manual |
| --- | --- |
| Steel shaft | “The C8 has a stainless steel shaft.” |
| Removable cutting head | “The cutting head can be removed for cleaning.” |
| Quarter-turn lock | No passage explains how the head locks in place. |

The C8 is worth investigating. The next step is to find a drawing or service guide that shows the lock. Claimtrail links each quote to its source so you can check the context.

## Quick start

You’ll need Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.13+ with npm, and Docker running with Compose v2 (`--wait` support).

**1. Install Claimtrail.** Setup creates `.env` and starts PostgreSQL and Redis.

```sh
git clone https://github.com/absaravanan/claimtrail.git
cd claimtrail
./scripts/setup.sh
```

**2. Add your API keys** to `.env` in the project root. Use [`.env.example`](.env.example) as a template and keep your keys private.

| Key | Purpose |
| --- | --- |
| `ANTHROPIC_API_KEY` | Analyze claims and review evidence |
| `EXA_API_KEY` | Search for products |
| `FIRECRAWL_API_KEY` | Retrieve patent text and product documents |

For direct Anthropic access, leave `OPENROUTER_API_KEY` unset in both your shell and `.env`.

**3. Start the app.** Local authentication is off by default. Keep the app on localhost.

```sh
./scripts/dev.sh
```

**Before your first search**, check the `RESEARCH_MAX_*` limits in `.env`. External APIs can incur charges. A single investigation can use up to 300 model calls and 200 retrievals by default.

Open the [patent workbench](http://localhost:3101/#/patents), enter a US, EP or WO publication number including its suffix (for example, `US7654321B2`), and select **Investigate patent**.

## Frequently asked questions

### Can Claimtrail determine patent infringement?

No. It checks that quotations appear in captured sources. You still need to verify the exact product model and decide whether the evidence supports each claim requirement.

### Can I export the results?

Yes. Download the ranked products or claim-by-claim evidence as CSV, or save the full report as JSON.

### Can I review a report without repeating the search?

Yes. Select **Run evaluation** to have a separate AI agent review the saved evidence. [Evaluation](docs/evaluation.md) uses its own API budget.

## Architecture

```mermaid
flowchart TD
    UI[React workbench and chat] <--> API[FastAPI]
    API <--> DB[(PostgreSQL records)]
    API <--> Cache[(Redis events)]
    API --> Agents[LangGraph research agents]
    Agents <--> Web[Exa search and Firecrawl retrieval]
    Agents --> Report[Validated report and source links]
    Report --> Export[CSV and JSON exports]
    Report --> Review[Optional evidence review]
```

[Architecture guide](docs/architecture.md) · [Agent prompts](backend/seed_data/agents) · [Contributing](CONTRIBUTING.md)
