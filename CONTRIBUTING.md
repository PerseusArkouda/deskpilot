# Contributing to DeskPilot

Contributions are welcome across OS adapters, VLM grounding templates, MCP tools, and the Web Cockpit!

## Local Development Setup

1. Create a Python 3.10+ virtual environment and install all workspace packages in editable mode:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\python.exe -m pip install -e packages/deskpilot-core -e packages/deskpilot-platform -e packages/deskpilot-perception -e packages/deskpilot-mcp -e packages/deskpilot-daemon pytest pytest-asyncio
   ```
2. Build or run the dashboard (`apps/dashboard`):
   ```bash
   cd apps/dashboard
   npm install
   npm run dev   # proxies /api and /ws to http://127.0.0.1:8765
   ```
3. Run tests before opening a PR:
   ```bash
   pytest -v
   ```

## Guidelines
- Keep `deskpilot-core` free of OS-specific or UI dependencies.
- Never write diagnostic logs to `stdout` in `deskpilot-mcp` or library modules (`stdio` MCP relies on a clean stdout JSON-RPC stream; log strictly to `stderr`).
- Ensure tests pass cleanly with `DESKPILOT_HEADLESS=1` and `DESKPILOT_PLATFORM=mock`.
