#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then cp .env.example .env; fi
(cd backend && uv sync --no-dev)
(cd frontend && npm ci)
if [ ! -e node_modules ]; then ln -s frontend/node_modules node_modules; fi
docker compose up -d --wait postgres redis

(cd backend && .venv/bin/python -c 'import cruds.auth, cruds.platform_models, cruds.research_models; from cruds.db import init_db; init_db()')
(cd backend && .venv/bin/python scripts/seed_research_evals.py)
echo 'Setup complete. Fill .env API keys, then run scripts/dev.sh.'
echo 'For direct Anthropic routing, unset OPENROUTER_API_KEY in your shell and remove any definition from .env; an existing value overrides the model provider.'
