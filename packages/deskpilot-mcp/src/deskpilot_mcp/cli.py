from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from deskpilot_core.config import ConfigStore
from deskpilot_mcp.client import DaemonHTTPClient
from deskpilot_mcp.server import create_mcp_server
from deskpilot_perception.service import DeskPilotService
from deskpilot_platform.registry import create_platform_adapter


def _configure_stderr_logging(level: str = "WARNING") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.WARNING),
        stream=sys.stderr,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        force=True,
    )


async def _run_mcp(args: argparse.Namespace) -> None:
    http_client = DaemonHTTPClient(base_url=args.daemon_url)
    use_daemon = (not args.standalone) and (await http_client.is_alive())

    service: DeskPilotService | None = None
    if use_daemon:
        logging.getLogger("deskpilot.mcp").info(
            "Connected to running DeskPilot Daemon at %s", args.daemon_url
        )
        mcp = create_mcp_server(http_client)
    else:
        cfg = ConfigStore().load()
        platform = create_platform_adapter(
            name=args.platform,
            enable_overlay=not args.no_overlay,
            companion_config=cfg.companion,
        )
        service = DeskPilotService(platform=platform)
        await service.start()
        mcp = create_mcp_server(service)

    try:
        if args.transport == "stdio":
            await mcp.run_stdio_async()
        elif args.transport == "streamable-http":
            await mcp.run_streamable_http_async()
        else:
            await mcp.run_sse_async()
    finally:
        if service is not None:
            await service.stop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="deskpilot-mcp",
        description="Run the DeskPilot MCP server (proxies to DeskPilot Daemon if running, else runs standalone).",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http", "sse"),
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    parser.add_argument(
        "--daemon-url",
        default="http://127.0.0.1:8765",
        help="Running DeskPilot Daemon URL to bridge with (default: http://127.0.0.1:8765)",
    )
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="Force in-process DeskPilotService instead of bridging to a running daemon.",
    )
    parser.add_argument(
        "--platform",
        default="auto",
        help="Platform adapter in standalone mode (auto, windows, macos, linux, mock).",
    )
    parser.add_argument(
        "--no-overlay",
        action="store_true",
        help="Disable transparent overlay & companion in standalone mode.",
    )
    parser.add_argument(
        "--log-level",
        default="WARNING",
        help="Log level sent strictly to stderr.",
    )
    args = parser.parse_args(argv)
    _configure_stderr_logging(args.log_level)
    asyncio.run(_run_mcp(args))


if __name__ == "__main__":
    main()
