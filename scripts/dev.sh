#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
(cd backend && .venv/bin/uvicorn main:app --host 127.0.0.1 --port 9096) &
backend_pid=$!
trap 'kill "$backend_pid" 2>/dev/null || true' EXIT INT TERM
(cd frontend && npm run dev -- --host 127.0.0.1 --port 3101)
