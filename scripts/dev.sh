#!/usr/bin/env bash
set -euo pipefail

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

.venv/bin/python -m pip install -e packages/deskpilot-core -e packages/deskpilot-platform -e packages/deskpilot-perception -e packages/deskpilot-mcp -e packages/deskpilot-daemon pytest pytest-asyncio

if [ ! -f "apps/dashboard/dist/index.html" ]; then
  (cd apps/dashboard && npm install && npm run build)
fi

.venv/bin/deskpilot doctor
.venv/bin/deskpilot start
