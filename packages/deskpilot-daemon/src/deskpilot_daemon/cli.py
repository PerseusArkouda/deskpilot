from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading
import time
import webbrowser

import uvicorn

from deskpilot_core.config import ConfigStore
from deskpilot_perception.vlm.client import OpenAICompatibleVLMClient
from deskpilot_platform.registry import create_platform_adapter
from deskpilot_daemon.app import create_app


async def _run_doctor(platform_name: str) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    print("DeskPilot Environment Doctor")
    print("=" * 48)
    print(f"Python       : {sys.version.split()[0]} ({sys.executable})")

    cfg = ConfigStore().load()
    try:
        platform = create_platform_adapter(
            name=platform_name, enable_overlay=False, headless=True
        )
        caps = platform.capabilities()
        print(f"Platform     : {caps.os_display}")
        print(f"Notes        : {caps.notes or 'none'}")
    except Exception as exc:
        print(f"Platform     : ERROR ({exc})")
        return 1

    # Screen capture + frame diff check
    try:
        diff = await platform.capture.compute_diff()
        print(
            f"Screen Diff  : OK ({diff.screen_width}x{diff.screen_height} in {diff.compute_ms} ms)"
        )
    except Exception as exc:
        print(f"Screen Diff  : ERROR ({exc})")

    # Accessibility tree check
    try:
        win, els = await platform.accessibility.get_active_window_tree(
            max_elements=25, max_depth=5, timeout_ms=600
        )
        print(
            f"OS Tree      : OK (window='{win.title[:40]}', app='{win.app_name}', elements={len(els)})"
        )
    except Exception as exc:
        print(f"OS Tree      : ERROR ({exc})")

    # Tkinter availability check
    try:
        import tkinter  # noqa: F401

        print("Overlay/Tk   : OK (Tkinter available)")
    except Exception as exc:
        print(f"Overlay/Tk   : WARN ({exc})")

    # VLM endpoint reachability
    vlm = OpenAICompatibleVLMClient()
    res = await vlm.test_connection(cfg.vlm)
    if res.ok:
        print(
            f"Local VLM    : OK ({res.base_url}, {res.latency_ms} ms, models={len(res.available_models)})"
        )
    else:
        print(f"Local VLM    : OFFLINE ({res.base_url} -> {res.error})")

    await platform.shutdown()
    return 0


def _schedule_open_browser(host: str, port: int) -> None:
    browser_host = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
    url = f"http://{browser_host}:{port}"

    def _open() -> None:
        time.sleep(1.2)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=_open, name="deskpilot-open-dashboard", daemon=True).start()


def main(argv: list[str] | None = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Single-binary helper modes for frozen builds & 1-binary MCP stdio clients.
    if "--overlay-helper" in raw_argv:
        from deskpilot_platform.common.qt_overlay_process import main as overlay_main

        raise SystemExit(overlay_main())

    if "--mcp-stdio" in raw_argv:
        from deskpilot_mcp.cli import main as mcp_main

        rest = [arg for arg in raw_argv if arg != "--mcp-stdio"]
        mcp_main(["--transport", "stdio", *rest])
        return

    if not raw_argv:
        raw_argv = ["start", "--open-dashboard"]

    parser = argparse.ArgumentParser(
        prog="deskpilot",
        description="DeskPilot: Local-first hybrid computer-use daemon, web cockpit, and MCP server.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="Start the DeskPilot daemon, Web Cockpit, and Streamable MCP endpoint.")
    p_start.add_argument("--host", default=None, help="Bind host (defaults to saved config, e.g. 127.0.0.1 or 0.0.0.0)")
    p_start.add_argument("--port", type=int, default=None, help="Bind port (defaults to saved config, e.g. 8765)")
    p_start.add_argument("--auth-token", default=None, help="Optional Bearer token required for non-localhost /mcp and /api requests")
    p_start.add_argument("--allowed-host", action="append", default=[], help="Additional allowed Host header(s) for /mcp DNS rebinding protection")
    p_start.add_argument("--platform", default="auto", help="auto, windows, macos, linux, mock")
    p_start.add_argument("--no-overlay", action="store_true", help="Disable screen overlay annotations.")
    p_start.add_argument("--no-companion", action="store_true", help="Disable the ambient companion widget.")
    p_start.add_argument("--open-dashboard", action="store_true", help="Open Web Cockpit in your default browser after startup.")
    p_start.add_argument("--log-level", default="info")

    p_mcp = sub.add_parser("mcp", help="Run the DeskPilot MCP server (proxies to daemon or standalone).")
    p_mcp.add_argument("--transport", choices=("stdio", "streamable-http", "sse"), default="stdio")
    p_mcp.add_argument("--daemon-url", default="http://127.0.0.1:8765")
    p_mcp.add_argument("--standalone", action="store_true")
    p_mcp.add_argument("--platform", default="auto")
    p_mcp.add_argument("--no-overlay", action="store_true")

    p_doc = sub.add_parser("doctor", help="Diagnose OS accessibility, screen capture, overlay, and local VLM.")
    p_doc.add_argument("--platform", default="auto")

    args = parser.parse_args(raw_argv)

    if args.command == "start":
        logging.basicConfig(
            level=getattr(logging, args.log_level.upper(), logging.INFO),
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )
        cfg_store = ConfigStore()
        cfg = cfg_store.load()
        if args.host is not None:
            cfg.daemon.host = args.host
        if args.port is not None:
            cfg.daemon.port = args.port
        if args.auth_token is not None:
            cfg.daemon.auth_token = args.auth_token
        for h in args.allowed_host:
            if h and h not in cfg.daemon.allowed_hosts:
                cfg.daemon.allowed_hosts.append(h)
        cfg_store.save(cfg)

        app = create_app(
            config_store=cfg_store,
            platform_name=args.platform,
            enable_overlay=not args.no_overlay,
            enable_companion=False if args.no_companion else None,
        )
        if args.open_dashboard:
            _schedule_open_browser(cfg.daemon.host, cfg.daemon.port)
        uvicorn.run(
            app,
            host=cfg.daemon.host,
            port=cfg.daemon.port,
            log_level=args.log_level,
            log_config=None if getattr(sys, "frozen", False) else uvicorn.config.LOGGING_CONFIG,
        )
    elif args.command == "mcp":
        from deskpilot_mcp.cli import main as mcp_main

        mcp_argv = [
            "--transport",
            args.transport,
            "--daemon-url",
            args.daemon_url,
            "--platform",
            args.platform,
        ]
        if args.standalone:
            mcp_argv.append("--standalone")
        if args.no_overlay:
            mcp_argv.append("--no-overlay")
        mcp_main(mcp_argv)
    elif args.command == "doctor":
        code = asyncio.run(_run_doctor(args.platform))
        raise SystemExit(code)


if __name__ == "__main__":
    main()
