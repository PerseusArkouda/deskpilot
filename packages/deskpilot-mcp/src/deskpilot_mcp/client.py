from __future__ import annotations

from typing import Any

import httpx

from deskpilot_core.models import (
    ActionRequest,
    ActionType,
    BBox,
    PerceptionMode,
    WindowActionRequest,
)


class DaemonHTTPClient:
    """Async proxy client forwarding MCP tool calls to a running DeskPilot Daemon."""

    def __init__(self, base_url: str = "http://127.0.0.1:8765", timeout_s: float = 45.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._http: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=self.timeout_s)
        return self._http

    async def aclose(self) -> None:
        client, self._http = self._http, None
        if client is not None and not client.is_closed:
            await client.aclose()

    async def is_alive(self) -> bool:
        try:
            resp = await self._get_client().get(f"{self.base_url}/api/v1/health", timeout=1.2)
            return resp.status_code == 200
        except Exception:
            return False

    async def get_screen_state(
        self,
        mode: PerceptionMode = PerceptionMode.AUTO,
        query: str | None = None,
        max_elements: int = 70,
        include_diff: bool = True,
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/perception/inspect",
            json={
                "mode": mode.value,
                "query": query,
                "max_elements": max_elements,
                "include_diff": include_diff,
                "include_screenshot": False,
                "compact": True,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def find_element(
        self, target: str, mode: PerceptionMode = PerceptionMode.AUTO
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/perception/find",
            json={"target": target, "mode": mode.value},
        )
        resp.raise_for_status()
        return resp.json()

    async def guide_user(
        self,
        label: str,
        element_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int = 0,
        height: int = 0,
        style: str = "box",
        duration_ms: int = 5000,
        target: str | None = None,
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/overlay/show",
            json={
                "label": label,
                "element_id": element_id,
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "style": style,
                "duration_ms": duration_ms,
                "target": target,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def annotate_screen(
        self,
        items: list[dict[str, Any]],
        coord_space: str = "pixel",
        clear_existing: bool = False,
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/overlay/annotate",
            json={
                "items": items,
                "coord_space": coord_space,
                "clear_existing": clear_existing,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def clear_overlay(self, annotation_id: str | None = None) -> dict[str, Any]:
        client = self._get_client()
        params = {"annotation_id": annotation_id} if annotation_id else None
        resp = await client.delete(f"{self.base_url}/api/v1/overlay", params=params)
        resp.raise_for_status()
        return resp.json()

    async def perform_action(self, request: ActionRequest) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/actions/execute",
            json=request.model_dump(mode="json"),
        )
        resp.raise_for_status()
        return resp.json()

    async def click_target(
        self,
        target: str,
        action: ActionType = ActionType.CLICK,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/actions/click-target",
            json={"target": target, "action": action.value, "mode": mode.value},
        )
        resp.raise_for_status()
        return resp.json()

    async def type_into(
        self,
        text: str,
        target: str | None = None,
        press_enter: bool = False,
        clear_first: bool = False,
        mode: PerceptionMode = PerceptionMode.AUTO,
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/actions/type-into",
            json={
                "text": text,
                "target": target,
                "press_enter": press_enter,
                "clear_first": clear_first,
                "mode": mode.value,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def list_windows(self) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.get(f"{self.base_url}/api/v1/windows")
        resp.raise_for_status()
        return resp.json()

    async def control_window(self, request: WindowActionRequest) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/windows/control",
            json=request.model_dump(mode="json"),
        )
        resp.raise_for_status()
        return resp.json()

    async def launch_or_open(self, target: str, kind: str = "auto") -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/system/launch",
            json={"target": target, "kind": kind},
        )
        resp.raise_for_status()
        return resp.json()

    async def clipboard_action(
        self, action: str = "read", text: str | None = None
    ) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/system/clipboard",
            json={"action": action, "text": text},
        )
        resp.raise_for_status()
        return resp.json()

    async def inspect_region(self, bbox: BBox, prompt: str) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/perception/region",
            json={
                "x": bbox.x,
                "y": bbox.y,
                "width": bbox.width,
                "height": bbox.height,
                "prompt": prompt,
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def capture_screen(self, max_dim: int = 1280) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(
                f"{self.base_url}/api/v1/perception/capture",
                params={"max_dim": max_dim},
            )
            resp.raise_for_status()
            return resp.json()

    async def visual_step(self, goal: str, execute: bool = True) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            resp = await client.post(
                f"{self.base_url}/api/v1/perception/visual-step",
                json={"goal": goal, "execute": execute},
            )
            resp.raise_for_status()
            return resp.json()

    async def describe_screen(self, prompt: str) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.post(
            f"{self.base_url}/api/v1/perception/describe",
            json={"prompt": prompt},
        )
        resp.raise_for_status()
        return resp.json()

    async def get_safety_status(self) -> dict[str, Any]:
        client = self._get_client()
        resp = await client.get(f"{self.base_url}/api/v1/safety/status")
        resp.raise_for_status()
        return resp.json()
