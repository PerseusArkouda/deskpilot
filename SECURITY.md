# Security Policy

DeskPilot grants an external assistant read access to desktop UI trees and, when **Act Mode** is explicitly enabled, mouse/keyboard injection.

## Built-in Protections
- **Guide Mode by default:** Autonomous input injection is disabled until the user explicitly switches to **Act Mode**.
- **Window & Process Blacklist:** Password managers, banking windows, and private browsing windows are redacted from both accessibility perception and screenshot capture.
- **AI Guardrails (ACT Mode):** Protected Apps cannot be closed without explicit user confirmation (`confirmed=True`), destructive hotkeys (`Alt+F4`, `Ctrl+Q`, `Ctrl+Shift+W`) are blocked on protected apps, and delegated CLI agents are restricted to DeskPilot MCP tools only.
- **Localhost binding:** The daemon binds to `127.0.0.1` by default.
- **Hardware Kill-Switch:** Press `Esc` twice, press `Ctrl+Alt+K`, double-click the Companion orb, or move the mouse during execution to halt immediately.

## Reporting a Vulnerability
Please report security issues privately via GitHub Security Advisories rather than opening a public issue.
