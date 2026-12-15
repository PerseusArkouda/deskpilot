from __future__ import annotations

import json
import httpx
import pytest

from deskpilot_core.config import VLMConfig
from deskpilot_core.models import BBox
from deskpilot_perception.vlm.client import OpenAICompatibleVLMClient
from deskpilot_perception.vlm.parsers import parse_vlm_elements


def test_parse_qwen_norm_1000_bbox() -> None:
    raw = """```json
    [
      {"role": "Button", "name": "Submit", "bbox_2d": [500, 500, 600, 600], "confidence": 0.94}
    ]
    ```"""
    els = parse_vlm_elements(
        raw_text=raw,
        img_w=1000,
        img_h=500,
        origin_x=0,
        origin_y=0,
        scale_x=2.0,
        scale_y=2.0,
        coordinate_mode="norm_1000",
    )
    assert len(els) == 1
    assert els[0].name == "Submit"
    assert els[0].bbox.x == 1000
    assert els[0].bbox.y == 500
    assert els[0].bbox.width == 200
    assert els[0].bbox.height == 100


def test_parse_ui_tars_start_box() -> None:
    raw = "Thought: click the Settings icon.\nAction: click(start_box='(250, 500)')"
    els = parse_vlm_elements(
        raw_text=raw,
        img_w=1000,
        img_h=1000,
        coordinate_mode="norm_1000",
        default_name="Settings",
    )
    assert len(els) == 1
    assert els[0].bbox.cx == 250
    assert els[0].bbox.cy == 500


def test_parse_fara_coordinate_json() -> None:
    raw = '{"name": "Sign In", "coordinate": [0.5, 0.25]}'
    els = parse_vlm_elements(
        raw_text=raw,
        img_w=1200,
        img_h=800,
        coordinate_mode="auto",
    )
    assert len(els) == 1
    assert els[0].bbox.cx == 600
    assert els[0].bbox.cy == 200


def test_parse_malformed_returns_empty() -> None:
    assert parse_vlm_elements("I cannot find anything.", img_w=800, img_h=600) == []


def test_parse_truncated_json_array_recovers_complete_items() -> None:
    raw = (
        '[{"role":"Button","name":"Search","bbox_2d":[100,20,400,60]},'
        '{"role":"Hyperlink","name":"Asmongold Video","bbox_2d":[120,220,500,400]},'
        '{"role":"Button","name":"CutOff'
    )
    els = parse_vlm_elements(raw, img_w=1000, img_h=1000, coordinate_mode="norm_1000")
    assert len(els) == 2
    assert els[0].name == "Search"
    assert els[1].name == "Asmongold Video"


@pytest.mark.asyncio
async def test_openai_vlm_client_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200, json={"data": [{"id": "qwen3-vl-8b-instruct"}, {"id": "fara-7b"}]}
            )
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    [{"role": "Button", "name": "Deploy", "bbox_2d": [100, 100, 200, 150]}]
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    client = OpenAICompatibleVLMClient(transport=httpx.MockTransport(handler))
    cfg = VLMConfig(base_url="http://mock.local/v1", model="qwen3-vl-8b-instruct")

    test_res = await client.test_connection(cfg)
    assert test_res.ok
    assert test_res.model_found
    assert "fara-7b" in test_res.available_models

    els = await client.ground_elements(cfg, "AAAA", 1000, 1000, 0, 0, 1.0, 1.0)
    assert len(els) == 1
    assert els[0].name == "Deploy"


def test_parse_strips_think_tags_and_supports_point_box_variants() -> None:
    raw_think = (
        "<think>Looking at the YouTube thumbnail near the center-left...</think>\n"
        '[{"role":"Hyperlink","name":"ESP32 Demo","box_2d":[100,200,400,450]}]'
    )
    els1 = parse_vlm_elements(raw_think, img_w=1000, img_h=1000, coordinate_mode="norm_1000")
    assert len(els1) == 1
    assert els1[0].name == "ESP32 Demo"
    assert els1[0].bbox == BBox(x=100, y=200, width=300, height=250)

    raw_pt = '<think>unclosed reasoning before json {"name":"Play","point_2d":[500,300]}'
    els2 = parse_vlm_elements(raw_pt, img_w=1000, img_h=1000, coordinate_mode="norm_1000")
    assert len(els2) == 1
    assert els2[0].bbox.cx == 500
    assert els2[0].bbox.cy == 300

    raw_xy = '{"name":"Video Card","x":250,"y":600}'
    els3 = parse_vlm_elements(raw_xy, img_w=1000, img_h=1000, coordinate_mode="norm_1000")
    assert len(els3) == 1
    assert els3[0].bbox.cx == 250
    assert els3[0].bbox.cy == 600

