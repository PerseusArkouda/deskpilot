# DeskPilot Architecture

DeskPilot follows a **hexagonal (ports-and-adapters)** architecture split across five decoupled Python packages and a standalone React Web Cockpit.

## Package Dependency Graph

```text
deskpilot-core          (zero OS/HTTP/UI dependencies; Pydantic models, Port Protocols, SafetyEngine, EventBus, SQLiteAuditStore)
   ▲
   ├── deskpilot-platform     (Windows UIA/SendInput, macOS AX, Linux AT-SPI, Common mss/TkOverlay/KillSwitch, Mock)
   ├── deskpilot-perception   (HybridPerceptionEngine, OpenAI VLM Client/Parsers, ActionVerifier, DeskPilotService)
   ├── deskpilot-mcp          (MCPServer exposing 7 token-efficient tools via DaemonHTTPClient or ServiceMCPBackend)
   └── deskpilot-daemon       (FastAPI + WebSocket hub + /mcp Streamable HTTP mount + CLI + Dashboard host)
```

## Concurrency Model

Four concurrent subsystems run without blocking one another:

1. **Async Control Plane (`asyncio`):** FastAPI HTTP routes, `/ws/events` WebSocket fan-out, `/mcp` Streamable HTTP, and `httpx.AsyncClient` VLM requests.
2. **Windows COM STA Worker (`ThreadPoolExecutor(max_workers=1)`):** Windows `IUIAutomation` COM objects require Single-Threaded Apartment initialization. All UIA queries run sequentially on one dedicated thread so COM never collides with `asyncio` worker threads.
3. **Screen Overlay & Companion Thread (`threading.Thread`):** Tkinter owns an isolated GUI loop fed by a non-blocking `queue.Queue`. On Windows, the annotation overlay sets `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE` for 100% click-through rendering, while the Companion Pet sets `WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE` so dragging or clicking it never steals focus from active apps.
4. **Kill-Switch & Mouse Guard Thread (`pynput`):** Monitors `double-Esc` and `Ctrl+Alt+K` globally and watches pointer displacement during active `Act Mode` steps to abort immediately on human intervention.

## Hybrid Perception Decision Flow

1. `HybridPerceptionEngine.inspect()` runs Tier-1 OS tree extraction and `MssScreenCapture.compute_diff()` concurrently via `asyncio.gather()`.
2. `SafetyEngine.annotate_window()` checks process name and title regexes against the active blacklist. If matched, tree elements and screenshots are redacted immediately.
3. In `auto` mode, Tier-2 local VLM grounding runs **only** when:
   - The active window class matches an opaque/canvas class (e.g., Unity, Unreal, RDP, custom canvas), OR
   - Returned OS tree elements are fewer than `min_tree_elements`, OR
   - A `query` was supplied and no tree element fuzzy-matched it.
4. In `compare` mode, both Tier-1 and Tier-2 run and are returned separately for visual inspection in the Web Cockpit.
