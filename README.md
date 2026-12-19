# DeskPilot

**Local-First Hybrid Computer-Use Daemon, Web Cockpit, Ambient Companion & MCP Server**

[![CI](https://github.com/PerseusArkouda/deskpilot/actions/workflows/ci.yml/badge.svg)](https://github.com/PerseusArkouda/deskpilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-emerald.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-stdio%20%2B%20Streamable%20HTTP-cyan.svg)](https://modelcontextprotocol.io/)
[![M8ven Score](https://m8ven.ai/badge/mcp/perseusarkouda/deskpilot)](https://m8ven.ai/mcp/perseusarkouda/deskpilot?s=readme)

> **Invert the computer-use pipeline:** Instead of streaming continuous raw desktop video to a cloud frontier model, **DeskPilot** runs locally as your fast, private **eyes, overlay, and hands** — prioritizing deterministic OS Accessibility Trees + in-memory frame diffs in milliseconds, falling back to a local Vision-Language Model only when needed, and exposing a token-efficient **MCP** interface to external reasoning or voice assistants (Antigravity, Claude Desktop, Cursor, or any MCP-compatible voice/reasoning client).

---

## Architecture Overview

```mermaid
flowchart LR
    LLM["External Assistant / Voice Client<br/>(Antigravity, Claude, Cursor, Voice Clients)"]
    MCP["deskpilot-mcp<br/>(stdio or Streamable HTTP /mcp)"]
    SVC["DeskPilotService<br/>(Safety, Verifier, Audit, EventBus)"]
    T1["Tier 1 Fast Path<br/>OS Accessibility Tree + mss Frame Diff"]
    T2["Tier 2 Fallback<br/>Local OpenAI-Compatible VLM<br/>(LM Studio, Ollama, llama.cpp, Lemonade)"]
    OV["Click-Through Screen Overlay<br/>+ Ambient Companion Pet"]
    ACT["Verified OS Input<br/>(Win32 SendInput / Quartz / pynput)"]
    WEB["Local Web Cockpit<br/>(http://127.0.0.1:8765)"]

    LLM <-->|JSON-RPC / MCP Tools| MCP
    MCP <--> SVC
    SVC --> T1
    T1 -->|Sparse tree / Canvas / Query miss| T2
    SVC --> OV
    SVC -->|Act Mode + Non-Blacklisted| ACT
    WEB <-->|REST + WebSocket| SVC
```

## Key Features

- **Two-Tier Hybrid Perception (+ Instant Tier 1.5 Local OCR):**
  - **Tier 1 (OS Tree & Diff):** Native OS Accessibility Trees (Windows UI Automation via dedicated STA COM worker, macOS `AXUIElement`, Linux `AT-SPI2`) + NumPy downsampled frame differencing (`mss`).
  - **Tier 1.5 (Fast Local OCR):** Cross-platform multi-language OCR (**Windows WinRT OCR**, **macOS Apple Vision**, **Linux/Universal Tesseract**) with multi-line paragraph block clustering and speculative background caching (~170ms cold, <1ms cached).
  - **Tier 2 (VLM Fallback):** Queries a local OpenAI-compatible Vision API (`/v1/chat/completions`) when UI trees + OCR miss pure visual icons or full-screen visual descriptions are requested.
- **Runtime-Agnostic Local VLM Support:**
  - Built-in presets for **LM Studio**, **Ollama**, **llama.cpp (`llama-server`)**, **Lemonade Server (Vulkan)**, or any OpenAI-compatible endpoint.
  - Grounding parsers supporting **`Qwen3-VL`**, **`Fara-7B`**, **`UI-TARS`**, and generic JSON coordinates.
- **60fps Cross-Platform Click-Through Overlay, Ghost Cursor, AR Whiteboard & Ambient Companion Orb:**
  - **PySide6 / Qt6** per-pixel-alpha transparent overlay (with automatic Tkinter fallback) featuring an **AI Ghost Cursor** + live **Keycap HUD**, full **AR Whiteboard** (`annotate_screen` supporting highlights, circles, arrows, freehand lines, spotlights, and non-overlapping leader-line notes), and a customizable **Companion Orb** (custom name, theme color, optional PNG mascot, System Tray icon, and Act-mode golden-yellow eyes).
- **Safety-First by Design:**
  - **Guide Mode** (default, read-only + visual highlights) vs **Act Mode** (autonomous mouse/keyboard execution with pre-action preview and post-action screen-diff verification).
  - **Application & Window Title Blacklist** (blocks password managers, banking, private browsing — redacting both perception and actions).
  - **Hardware Kill-Switch:** Double-`Esc`, `Ctrl+Alt+K`, dashboard button, companion double-click, and automatic **user mouse-override detection**.
  - **AI Guardrails (ACT Mode):** Configurable **Protected Apps** list (e.g., Firefox, Chrome, Edge, Brave) that blocks accidental window closing until explicitly confirmed (`confirmed=True`), blocks destructive hotkeys (`Alt+F4`, `Ctrl+Q`, `Ctrl+Shift+W`) on protected apps, and syncs user-defined **Custom Safety Rules** across all connected AI models (Voice, Codex/CLI, and MCP clients).
- **Built-in Voice & Brain-Split Delegation (`deskpilot-voice`):** Talk hands-free via Gemini Live while delegating complex multi-step desktop tasks to Codex/Claude CLI over MCP — including a Subscription Bridge for direct screenshot coordinate perception without requiring a local VLM.
- **Modular Multi-Package Layout:**
  - `deskpilot-core` — Pure OS-agnostic domain models, port interfaces, EventBus, SafetyEngine, SQLite AuditStore.
  - `deskpilot-platform` — Pluggable OS adapters (`windows`, `macos`, `linux`, `mock`) + entry-point plugin discovery (`deskpilot.platforms`).
  - `deskpilot-perception` — Hybrid pipeline, VLM presets/parsers/client, ActionVerifier, `DeskPilotService`.
  - `deskpilot-mcp` — `MCPServer` exposing 15 token-efficient tools (perception, overlays, native window control, app/URL launching, 1-step semantic click/type, drag, media keys, clipboard) over `stdio` and Streamable HTTP.
  - `deskpilot-daemon` — FastAPI + WebSocket server, mounted `/mcp` Streamable HTTP endpoint, CLI (`deskpilot`), and React Web Cockpit (`apps/dashboard`).
  - `deskpilot-voice` — Real-time Voice & Brain-Split engine supporting Gemini Live voice, Subscription CLI Bridge (Codex / Claude CLI delegation with MCP-only enforcement), and Text-Only mode.

---

## Recommended Local VLM Models (LM Studio / llama.cpp / Ollama)

| Use Case | Model | Notes |
| --- | --- | --- |
| **Best All-Round (Grounding + OCR + Reasoning)** | **`Qwen3-VL-8B-Instruct`** (GGUF `Q4_K_M` / `Q6_K`) | Strongest general spatial UI grounding and text reading. Use `Qwen3-VL-4B-Instruct` for lower VRAM, or `Qwen3-VL-30B-A3B` on 24GB+ systems. |
| **Dedicated Computer-Use / Action Grounding** | **`Fara-7B`** (Microsoft Research, GGUF) | Compact Computer-Use Agent purpose-built for desktop/browser coordinate grounding. |
| **Pure Click Grounding** | **`UI-TARS-7B-DPO`** (`lmstudio-community` GGUF) | RL-tuned specifically for `start_box` GUI click coordinates. |

> **LM Studio Tip:** When loading a GGUF vision model in LM Studio, ensure its multimodal projector (`mmproj`) is loaded and start the Local Server on `http://localhost:1234/v1`.

---

## Download Standalone App (No Python Required)

Pre-built standalone bundles include Python, PySide6/Qt6, FastAPI, native OCR, MCP server, and the Web Cockpit — just download and run!

### Windows
1. Download **`DeskPilot-Setup-0.2.0-win64.exe`** (or **`DeskPilot-0.2.0-win64-portable.zip`**) from [GitHub Releases](https://github.com/PerseusArkouda/deskpilot/releases).
2. Double-click **`DeskPilot.exe`**. Your Web Cockpit opens automatically at `http://127.0.0.1:8765`, and you can control everything from the **Companion Orb** or **System Tray icon**.
   *(If Windows SmartScreen warns on an unsigned open-source installer, click **More info → Run anyway**.)*
3. For additional OCR languages on Windows: *Settings → Time & language → Language & region → Add a language*, then click **Refresh Languages** in the Web Cockpit (**VLM & Perception**).

### macOS (Unsigned Open-Source Build)
Because DeskPilot is an open-source app not yet notarized with a paid Apple Developer ID, Apple Gatekeeper quarantines downloaded `.app`/`.dmg` bundles by default:
1. Open the `.dmg` and drag **`DeskPilot.app`** into **`/Applications`**.
2. Remove the Gatekeeper quarantine attribute once in Terminal:
   ```bash
   xattr -cr /Applications/DeskPilot.app
   ```
   *(Alternative UI method: Right-click `DeskPilot.app` → **Open**, then go to **System Settings → Privacy & Security → Open Anyway**.)*
3. Launch **`DeskPilot.app`** and grant **Accessibility** and **Screen Recording** permissions in *System Settings → Privacy & Security*.

### Linux
1. Extract **`DeskPilot-0.2.0-linux-x86_64.tar.gz`** and run `./DeskPilot/DeskPilot`.
2. For fast local multi-language OCR, install Tesseract & desired language packs (e.g. English + Greek):
   ```bash
   sudo apt install tesseract-ocr tesseract-ocr-ell
   ```

---

## Install from Source (Developers)

### Windows (PowerShell)
```powershell
git clone https://github.com/PerseusArkouda/deskpilot.git
cd deskpilot
.\scripts\dev.ps1
```

Or manually:
```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e packages\deskpilot-core -e packages\deskpilot-platform -e packages\deskpilot-perception -e packages\deskpilot-mcp -e packages\deskpilot-daemon -e packages\deskpilot-voice
cd apps\dashboard
npm install
npm run build
cd ..\..
.\.venv\Scripts\deskpilot.exe doctor
.\.venv\Scripts\deskpilot.exe start
```

Open **`http://127.0.0.1:8765`** in your browser for the DeskPilot Web Cockpit.

### macOS / Linux
```bash
./scripts/dev.sh
```
> **macOS Permissions:** Grant **Accessibility** and **Screen Recording** permissions to your terminal/Python binary in *System Settings → Privacy & Security*.
> **Linux:** Install `python3-pyatspi` (or `xdotool` for active window metadata) under X11 / XWayland.

---

## Connecting to MCP Clients

Start the daemon (`deskpilot start`) if you want the live Web Cockpit, Overlay, Companion Pet, and Audit Log synced in real time — or let `deskpilot-mcp` boot standalone automatically.

### Antigravity / Claude Desktop / Cursor (`stdio`)
```json
{
  "mcpServers": {
    "deskpilot": {
      "command": "deskpilot-mcp",
      "args": ["--transport", "stdio", "--daemon-url", "http://127.0.0.1:8765"]
    }
  }
}
```
*(If using a virtualenv without activating it, pass the full path to `.venv/Scripts/deskpilot-mcp.exe` or `.venv/bin/deskpilot-mcp`. You can copy your exact machine-specific snippet directly from the **MCP Integration** tab in the Web Cockpit.)*

### Streamable HTTP (Voice / Custom MCP Clients)
While `deskpilot start` is running, connect directly to:
```
http://127.0.0.1:8765/mcp
```

---

## Development & Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

See [docs/architecture.md](docs/architecture.md) and [docs/adding-an-os-adapter.md](docs/adding-an-os-adapter.md) to extend DeskPilot or contribute a new platform adapter.

## License
MIT — see [LICENSE](LICENSE).
