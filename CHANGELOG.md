# Changelog

## [0.2.0] - 2026-12-16
### Added
- **Voice & Brain-Split Engine (`deskpilot-voice`):** Real-time hands-free voice control via Gemini Live paired with delegated desktop task execution via Codex / Claude CLI over MCP.
- **Subscription Bridge:** Allows frontier LLM CLIs to inspect screenshots with coordinate mapping directly without requiring a local VLM.
- **AI Guardrails (ACT Mode) in Web Cockpit:**
  - Configurable **Protected Apps** list (`firefox`, `chrome`, `msedge`, `brave` by default) preventing accidental window closure.
  - Explicit confirmation loop (`confirmed=True` on `control_window`) so protected apps only close after user approval.
  - Destructive hotkey blocking (`Alt+F4`, `Ctrl+Q`, `Ctrl+Shift+W`) on protected apps.
  - Unified **Custom Safety & Behavior Rules** propagated across Gemini Live, delegated Codex tasks, Text-Only CLI mode, and MCP `get_safety_status`.
- **MCP-Only Enforcement:** Hardened system prompts for both Hybrid Voice+CLI and Text-Only modes to strictly use DeskPilot MCP tools instead of built-in shell/browser tools.

### Fixed
- Resolved confirmation infinite loop when closing protected windows.
- Fixed delegated task execution errors in `gemini_live.py`.

## [0.1.0]
- Initial release: Hybrid OS Tree + Local OCR + Local VLM perception, PySide6 click-through overlay & Companion Orb, MCP server (stdio + Streamable HTTP), and React Web Cockpit.
