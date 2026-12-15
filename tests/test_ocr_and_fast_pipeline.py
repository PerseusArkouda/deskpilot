from __future__ import annotations

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
import pytest

from deskpilot_core.audit import InMemoryAuditStore
from deskpilot_core.models import BBox, ElementSource, UIElement
from deskpilot_daemon.app import create_app
from deskpilot_platform.common.ocr import cluster_ocr_lines_into_blocks, parse_tesseract_tsv
from deskpilot_platform.windows.ocr import WinRTOCRProvider


class FakeOCRProvider:
    def __init__(self, elements: list[UIElement]) -> None:
        self.elements = elements
        self.calls = 0
        self.last_language = ""

    @property
    def engine_name(self) -> str:
        return "fake_ocr"

    @property
    def available(self) -> bool:
        return True

    def available_languages(self) -> list[str]:
        return ["el", "en-US"]

    async def extract_elements(
        self,
        rgba_bytes: bytes,
        width: int,
        height: int,
        origin_x: int = 0,
        origin_y: int = 0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        language: str = "auto",
    ) -> list[UIElement]:
        self.calls += 1
        self.last_language = language
        return list(self.elements)


def test_cluster_ocr_lines_into_blocks_groups_paragraphs_and_splits_columns() -> None:
    lines = [
        # Column 1, 3-line reply
        UIElement(id="o1", role="Text", name="Όλα καλά με το νέο Orb,", bbox=BBox(x=200, y=100, width=260, height=22), source=ElementSource.OCR),
        UIElement(id="o2", role="Text", name="είναι πολύ ωραίο στην όψη", bbox=BBox(x=200, y=128, width=240, height=22), source=ElementSource.OCR),
        UIElement(id="o3", role="Text", name="και τα κίτρινα μάτια φαίνονται καθαρά.", bbox=BBox(x=200, y=156, width=310, height=22), source=ElementSource.OCR),
        # Separate right column far away
        UIElement(id="o4", role="Text", name="Sidebar Item", bbox=BBox(x=900, y=100, width=150, height=22), source=ElementSource.OCR),
    ]
    blocks = cluster_ocr_lines_into_blocks(lines)
    assert len(blocks) == 1
    blk = blocks[0]
    assert blk.role == "TextBlock"
    assert blk.bbox == BBox(x=200, y=100, width=310, height=78)
    assert "Όλα καλά" in blk.name and "καθαρά." in blk.name


@pytest.mark.asyncio
async def test_three_tier_pipeline_resolves_text_via_ocr_without_calling_vlm(deskpilot_service) -> None:
    # Simulate Electron app returning only 1 root container in UIA tree
    deskpilot_service.platform.accessibility.elements = [
        UIElement(
            id="e_root",
            role="Pane",
            name="Antigravity",
            bbox=BBox(x=0, y=0, width=1280, height=720),
            source=ElementSource.TREE,
        )
    ]
    fake_ocr = FakeOCRProvider(
        elements=[
            UIElement(
                id="o1",
                role="Text",
                name="DeskPilot ready line 1",
                bbox=BBox(x=320, y=220, width=260, height=24),
                source=ElementSource.OCR,
            ),
            UIElement(
                id="ob1",
                role="TextBlock",
                name="DeskPilot ready line 1 Full assistant reply paragraph",
                bbox=BBox(x=320, y=220, width=420, height=110),
                source=ElementSource.OCR,
            ),
        ]
    )
    deskpilot_service.platform.ocr = fake_ocr
    deskpilot_service.vlm.elements = [
        UIElement(
            id="v_heart",
            role="Button",
            name="red heart icon",
            bbox=BBox(x=900, y=420, width=32, height=32),
            source=ElementSource.VLM,
        )
    ]

    # Text / reply block query resolves cleanly in Tier 1.5 OCR -> 0 VLM calls!
    el, res = await deskpilot_service.find_element(target="reply paragraph")
    assert deskpilot_service.vlm.ground_calls == 0
    assert el is not None
    assert el.id == "ob1"
    assert el.bbox == BBox(x=320, y=220, width=420, height=110)

    # Pure visual icon not in UIA or OCR still falls through cleanly to Tier 2 VLM
    el_icon, res_icon = await deskpilot_service.find_element(target="red heart icon")
    assert deskpilot_service.vlm.ground_calls == 1
    assert el_icon is not None
    assert el_icon.id == "v_heart"


@pytest.mark.asyncio
async def test_winrt_ocr_extracts_greek_and_english_lines() -> None:
    ocr = WinRTOCRProvider()
    if not ocr.available:
        pytest.skip("WinRT OCR unavailable in this environment")

    img = Image.new("RGBA", (900, 260), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("segoeui.ttf", 34)
    except Exception:
        font = ImageFont.load_default()
    draw.text((40, 40), "DeskPilot Ready", fill=(10, 15, 25, 255), font=font)
    draw.text((40, 100), "Κίτρινα μάτια στο Act Mode", fill=(10, 15, 25, 255), font=font)

    els = await ocr.extract_elements(img.tobytes("raw", "RGBA"), 900, 260, language="el")
    joined = " | ".join(e.name for e in els).lower()
    assert len(els) >= 2
    assert "deskpilot" in joined
    assert any(tok in joined for tok in ("κίτρινα", "μάτια", "act"))

    langs = ocr.available_languages()
    assert len(langs) >= 1
    if "en-US" in langs:
        els_en = await ocr.extract_elements(img.tobytes("raw", "RGBA"), 900, 260, language="en-US")
        assert "deskpilot" in " ".join(e.name.lower() for e in els_en)


@pytest.mark.asyncio
async def test_ocr_disable_and_language_switch_invalidates_cache(deskpilot_service) -> None:
    deskpilot_service.platform.accessibility.elements = []
    fake_ocr = FakeOCRProvider(
        elements=[
            UIElement(
                id="o1",
                role="Text",
                name="Sample OCR Button",
                bbox=BBox(x=100, y=100, width=180, height=30),
                source=ElementSource.OCR,
            )
        ]
    )
    deskpilot_service.platform.ocr = fake_ocr
    deskpilot_service.platform.capture.diff_changed = False
    deskpilot_service.platform.capture.diff_ratio = 0.0
    deskpilot_service.vlm.elements = [
        UIElement(
            id="v1",
            role="Button",
            name="VLM Fallback",
            bbox=BBox(x=200, y=200, width=120, height=36),
            source=ElementSource.VLM,
        )
    ]

    cfg_el = deskpilot_service.config.model_copy(
        update={
            "perception": deskpilot_service.config.perception.model_copy(
                update={"ocr_enabled": True, "ocr_language": "el"}
            )
        }
    )
    await deskpilot_service.update_config(cfg_el)
    await deskpilot_service.find_element(target="Sample OCR Button")
    assert fake_ocr.calls == 1
    assert fake_ocr.last_language == "el"

    # Switching language invalidates cached OCR elements cleanly
    cfg_en = deskpilot_service.config.model_copy(
        update={
            "perception": deskpilot_service.config.perception.model_copy(
                update={"ocr_enabled": True, "ocr_language": "en-US"}
            )
        }
    )
    await deskpilot_service.update_config(cfg_en)
    await deskpilot_service.find_element(target="Sample OCR Button")
    assert fake_ocr.calls == 2
    assert fake_ocr.last_language == "en-US"

    # Disabling OCR skips OCR completely and falls back to VLM
    cfg_off = deskpilot_service.config.model_copy(
        update={
            "perception": deskpilot_service.config.perception.model_copy(
                update={"ocr_enabled": False}
            )
        }
    )
    await deskpilot_service.update_config(cfg_off)
    el, _ = await deskpilot_service.find_element(target="Sample OCR Button")
    assert fake_ocr.calls == 2
    assert deskpilot_service.vlm.ground_calls == 1
    assert el is not None
    assert el.id == "v1"


def test_parse_tesseract_tsv_groups_lines_and_blocks() -> None:
    tsv = "\n".join(
        [
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
            "5\t1\t1\t1\t1\t1\t100\t100\t80\t22\t95\tHello",
            "5\t1\t1\t1\t1\t2\t190\t100\t90\t22\t92\tΚόσμε",
            "5\t1\t1\t1\t2\t1\t100\t128\t180\t22\t90\tSecondLine",
            "5\t1\t1\t1\t2\t2\t290\t128\t40\t22\t10\tNoiseLowConf",
        ]
    )
    els = parse_tesseract_tsv(tsv)
    lines = [e for e in els if e.role == "Text"]
    blocks = [e for e in els if e.role == "TextBlock"]
    assert len(lines) == 2
    assert lines[0].name == "Hello Κόσμε"
    assert lines[1].name == "SecondLine"
    assert len(blocks) == 1
    assert blocks[0].bbox == BBox(x=100, y=100, width=180, height=50)


def test_daemon_ocr_endpoint_returns_capabilities_and_languages(
    tmp_config_store, mock_platform, fake_vlm
) -> None:
    mock_platform.ocr = FakeOCRProvider([])
    app = create_app(
        platform=mock_platform,
        config_store=tmp_config_store,
        audit_store=InMemoryAuditStore(),
        vlm_client=fake_vlm,
        enable_overlay=False,
    )
    with TestClient(app) as client:
        resp = client.get("/api/v1/perception/ocr")
        assert resp.status_code == 200
        data = resp.json()
        assert data["available"] is True
        assert data["engine"] == "fake_ocr"
        assert data["enabled"] is True
        assert data["language"] == "auto"
        assert data["available_languages"] == ["el", "en-US"]

        ref_resp = client.post("/api/v1/perception/ocr/refresh")
        assert ref_resp.status_code == 200
        assert ref_resp.json()["available_languages"] == ["el", "en-US"]


def test_frozen_cli_dispatch_and_mcp_snippets(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    import sys
    import types
    import deskpilot_daemon.cli as daemon_cli
    import deskpilot_daemon.snippets as daemon_snippets
    import deskpilot_mcp.cli as mcp_cli

    called: dict[str, object] = {}
    fake_qt_mod = types.ModuleType("deskpilot_platform.common.qt_overlay_process")
    fake_qt_mod.main = lambda: 0  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "deskpilot_platform.common.qt_overlay_process", fake_qt_mod)
    with pytest.raises(SystemExit) as exc_info:
        daemon_cli.main(["--overlay-helper"])
    assert exc_info.value.code == 0

    monkeypatch.setattr(mcp_cli, "main", lambda args: called.setdefault("mcp_args", args))
    daemon_cli.main(["--mcp-stdio", "--daemon-url", "http://127.0.0.1:9999"])
    assert called["mcp_args"] == ["--transport", "stdio", "--daemon-url", "http://127.0.0.1:9999"]

    fake_cli = tmp_path / "deskpilot-cli.exe"
    fake_cli.write_text("", encoding="utf-8")
    fake_gui = tmp_path / "DeskPilot.exe"
    fake_gui.write_text("", encoding="utf-8")
    monkeypatch.setattr(daemon_snippets.sys, "frozen", True, raising=False)
    monkeypatch.setattr(daemon_snippets.sys, "executable", str(fake_gui))
    snips = daemon_snippets.build_mcp_snippets()
    assert "--mcp-stdio" in snips["claude_desktop"]["code"]
    assert "deskpilot-cli.exe" in snips["claude_desktop"]["code"]
