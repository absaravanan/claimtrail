# Contributing to Claimtrail

Start with the [local setup](README.md#run-locally). For a bug report, include the steps to reproduce it, the expected behavior and what you observed. Use a public patent or a synthetic example. Remove credentials, private queries and captured documents from logs and screenshots.

Keep each pull request focused on one change. Describe how you tested it and include a screenshot for visible UI changes. Add a regression test for behavior changes.

## Checks

Run these commands from the repository root with the local database initialized and running.

```sh
(cd backend && .venv/bin/python -m pytest -q tests/test_research_workspace.py)
(cd frontend && npm test && npm run build)
```

For broader backend coverage, run `(cd backend && .venv/bin/python -m pytest -q)`. Some integration tests depend on local service configuration. Include any failures in your pull request.

Keep tests independent of paid APIs. Use synthetic evidence and mock network calls. When changing scoring, keep reference labels separate from the discovery prompts and check how missing or duplicate candidates affect the metrics.
