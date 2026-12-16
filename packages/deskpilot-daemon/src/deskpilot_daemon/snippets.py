from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys


def _resolve_mcp_command() -> tuple[str, list[str]]:
    """Resolve the command and base stdio args for packaged or venv installs."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for cli_name in ("deskpilot-cli.exe", "deskpilot-cli"):
            cli_path = exe_dir / cli_name
            if cli_path.exists():
                return str(cli_path), ["--mcp-stdio"]
        return str(Path(sys.executable).resolve()), ["--mcp-stdio"]

    scripts_dir = Path(sys.executable).parent
    for candidate_name in ("deskpilot-mcp.exe", "deskpilot-mcp"):
        cand = scripts_dir / candidate_name
        if cand.exists():
            return str(cand), ["--transport", "stdio"]
    found = shutil.which("deskpilot-mcp")
    return (found or "deskpilot-mcp"), ["--transport", "stdio"]


def build_mcp_snippets(host: str = "127.0.0.1", port: int = 8765) -> dict[str, dict[str, str]]:
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    _cli_cmd, _cli_args = _resolve_mcp_command()
    _cli_full = " ".join([f'"{_cli_cmd}"' if " " in _cli_cmd else _cli_cmd, *_cli_args])
    """Build ready-to-paste MCP client configuration snippets."""
    cmd, base_args = _resolve_mcp_command()
    http_url = f"http://{host}:{port}/mcp"

    antigravity_stdio = {
        "mcpServers": {
            "deskpilot": {
                "command": cmd,
                "args": [*base_args, "--daemon-url", f"http://{host}:{port}"],
            }
        }
    }

    antigravity_http = {
        "mcpServers": {
            "deskpilot": {
                "url": http_url,
            }
        }
    }

    claude_desktop = {
        "mcpServers": {
            "deskpilot": {
                "command": cmd,
                "args": list(base_args),
            }
        }
    }

    streamable_http = {
        "mcpServers": {
            "deskpilot": {
                "transport": "streamable_http",
                "url": http_url,
            }
        }
    }

    cursor_mcp = {
        "mcpServers": {
            "deskpilot": {
                "command": cmd,
                "args": list(base_args),
            }
        }
    }

    return {
        "antigravity_stdio": {
            "title": "Antigravity (Local stdio — Recommended)",
            "description": "Connects Antigravity directly to DeskPilot via stdio. Automatically bridges to the running daemon (overlay, companion pet & dashboard stay synced) or boots standalone.",
            "code": json.dumps(antigravity_stdio, indent=2),
        },
        "antigravity_http": {
            "title": "Antigravity / MCP Streamable HTTP",
            "description": "Connects directly to the live DeskPilot Daemon Streamable HTTP endpoint while `deskpilot start` is running.",
            "code": json.dumps(antigravity_http, indent=2),
        },
        "claude_desktop": {
            "title": "Claude Desktop (claude_desktop_config.json)",
            "description": "Standard stdio configuration for Claude Desktop on Windows, macOS, or Linux.",
            "code": json.dumps(claude_desktop, indent=2),
        },
        "streamable_http": {
            "title": "Streamable HTTP (Voice / Live Assistants)",
            "description": "Low-latency local Streamable HTTP MCP transport for voice-first or custom MCP clients.",
            "code": json.dumps(streamable_http, indent=2),
        },
        "cursor": {
            "title": "Cursor (.cursor/mcp.json)",
            "description": "Add DeskPilot UI perception and guide overlays inside Cursor.",
            "code": json.dumps(cursor_mcp, indent=2),
        },
        "codex_cli": {
            "title": "OpenAI Codex CLI (codex mcp add)",
            "description": "Registers DeskPilot as an MCP server in OpenAI Codex CLI so Subscription Bridge and terminal sessions can control the desktop.",
            "code": f"codex mcp add deskpilot -- {_cli_full}",
        },
        "claude_code_cli": {
            "title": "Claude Code CLI (claude mcp add)",
            "description": "Registers DeskPilot as an MCP server in Claude Code CLI for Subscription Bridge and terminal workflows.",
            "code": f"claude mcp add deskpilot -- {_cli_full}",
        },
    }
