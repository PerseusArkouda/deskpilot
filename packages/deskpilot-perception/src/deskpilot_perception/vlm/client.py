from __future__ import annotations

import time
from typing import Any

import httpx

from deskpilot_core.config import VLMConfig
from deskpilot_core.models import UIElement, VLMTestResult
from deskpilot_perception.vlm.parsers import parse_vlm_elements
from deskpilot_perception.vlm.presets import get_template


class OpenAICompatibleVLMClient:
    """Runtime-agnostic OpenAI-compatible Vision API client (LM Studio, Ollama, llama.cpp, Lemonade, custom)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    @staticmethod
    def _normalize_base_url(base_url: str) -> str:
        url = base_url.strip().rstrip("/")
        if not url:
            return "http://localhost:1234/v1"
        return url

    @staticmethod
    def _headers(config: VLMConfig) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key}"
        return headers

    def _client(self, timeout_s: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout_s, transport=self._transport)

    async def list_models(self, config: VLMConfig) -> list[str]:
        base = self._normalize_base_url(config.base_url)
        async with self._client(min(config.timeout_s, 10.0)) as client:
            resp = await client.get(f"{base}/models", headers=self._headers(config))
            resp.raise_for_status()
            payload = resp.json()
        data = payload.get("data", []) if isinstance(payload, dict) else []
        models = [str(item["id"]) for item in data if isinstance(item, dict) and "id" in item]
        return models

    async def test_connection(self, config: VLMConfig) -> VLMTestResult:
        base = self._normalize_base_url(config.base_url)
        t0 = time.perf_counter()
        try:
            models = await self.list_models(config)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            model_found = config.model in models if config.model else bool(models)
            return VLMTestResult(
                ok=True,
                base_url=base,
                model=config.model,
                latency_ms=latency_ms,
                available_models=models,
                model_found=model_found,
                error=None if model_found or not config.model else f"Model '{config.model}' not listed in /models",
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return VLMTestResult(
                ok=False,
                base_url=base,
                model=config.model,
                latency_ms=latency_ms,
                available_models=[],
                model_found=False,
                error=str(exc),
            )

    async def _chat_vision(
        self,
        config: VLMConfig,
        system_prompt: str,
        user_prompt: str,
        image_b64: str,
        mime: str = "image/jpeg",
        max_tokens_override: int | None = None,
    ) -> str:
        base = self._normalize_base_url(config.base_url)
        body: dict[str, Any] = {
            "model": config.model,
            "temperature": config.temperature,
            "max_tokens": max_tokens_override if max_tokens_override is not None else config.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{image_b64}"},
                        },
                    ],
                },
            ],
        }
        async with self._client(config.timeout_s) as client:
            resp = await client.post(
                f"{base}/chat/completions", headers=self._headers(config), json=body
            )
            resp.raise_for_status()
            payload = resp.json()

        choices = payload.get("choices", [])
        if not choices:
            return ""
        msg = choices[0].get("message", {})
        content = msg.get("content", "")
        if isinstance(content, list):
            parts = [str(p.get("text", "")) for p in content if isinstance(p, dict)]
            return "\n".join(parts)
        return str(content)

    async def ground_elements(
        self,
        config: VLMConfig,
        image_b64: str,
        img_w: int,
        img_h: int,
        origin_x: int,
        origin_y: int,
        scale_x: float,
        scale_y: float,
        query: str | None = None,
    ) -> list[UIElement]:
        tpl = get_template(config.grounding_template)
        sys_prompt = config.custom_system_prompt.strip() or tpl.system_prompt
        if query:
            raw_user = config.custom_user_prompt.strip() or tpl.user_prompt_target
            user_prompt = raw_user.replace("{query}", query)
        else:
            user_prompt = config.custom_user_prompt.strip() or tpl.user_prompt_all

        max_tok = min(config.max_tokens, 512) if query else config.max_tokens
        raw_text = await self._chat_vision(
            config,
            sys_prompt,
            user_prompt,
            image_b64,
            max_tokens_override=max_tok,
        )
        return parse_vlm_elements(
            raw_text=raw_text,
            img_w=img_w,
            img_h=img_h,
            origin_x=origin_x,
            origin_y=origin_y,
            scale_x=scale_x,
            scale_y=scale_y,
            coordinate_mode=tpl.coordinate_mode,
            default_name=query or "VLM Element",
        )

    async def describe_region(
        self,
        config: VLMConfig,
        image_b64: str,
        prompt: str,
    ) -> str:
        sys_prompt = (
            "You are a concise, accurate screen reader. Be concise and direct "
            "(3-5 short bullets or 2-3 crisp sentences). Focus on visible text, media titles, and key controls."
        )
        return await self._chat_vision(
            config,
            sys_prompt,
            prompt,
            image_b64,
            max_tokens_override=min(config.max_tokens, 320),
        )

    async def plan_visual_step(
        self,
        config: VLMConfig,
        image_b64: str,
        goal: str,
    ) -> dict[str, Any]:
        import json as _json
        import re as _re

        sys_prompt = (
            "You are a precise desktop computer-use vision agent. "
            "Given a screenshot and a user goal, return ONLY a valid single-line JSON object with NO markdown fences and NO extra prose. "
            "Use normalized 0..1000 coordinates [x, y] relative to the full image (0,0 is top-left; 1000,1000 is bottom-right). "
            'Schema: {"observation": "short factual description of relevant state", '
            '"reasoning": "short step rationale", '
            '"actions": [{"action": "click|double_click|right_click|drag|type|hotkey|scroll", '
            '"point_2d": [x, y], "to_point_2d": [x2, y2], "text": "...", "keys": ["..."], "delta_y": 0}]} '
            "Rules: Whenever a task requires selecting a source and then clicking a destination (e.g. moving a chess piece or item), you MUST output BOTH click objects in the actions array in order [source_click, destination_click] in this single response (never output only one click). "
            "Only include fields needed for each action. If no action is needed or possible, return actions: []."
        )
        user_prompt = f"Goal: {goal}\nReturn ONLY the JSON object."
        raw = await self._chat_vision(
            config,
            sys_prompt,
            user_prompt,
            image_b64,
            max_tokens_override=min(config.max_tokens, 600),
        )
        cleaned = _re.sub(r"<think>.*?</think>", "", raw, flags=_re.DOTALL | _re.IGNORECASE).strip()
        cleaned = _re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=_re.IGNORECASE).strip()
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
        try:
            data = _json.loads(cleaned)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {"observation": cleaned[:400], "reasoning": "Failed to parse JSON from VLM", "actions": []}
