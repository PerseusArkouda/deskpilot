from __future__ import annotations

from typing import Any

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


@pytest.mark.asyncio
async def test_dense_browser_tree_preserves_ocr_youtube_match_and_clicks(
    deskpilot_service, mock_platform
) -> None:
    from deskpilot_core.models import SafetyMode, WindowContext

    await deskpilot_service.set_safety_mode(SafetyMode.ACT)
    mock_platform.accessibility.window = WindowContext(
        title="YouTube — Mozilla Firefox",
        app_name="firefox.exe",
        hwnd=5001,
        bbox=BBox(x=0, y=0, width=1920, height=1080),
    )
    # Fill all 80 max_tree_elements slots with generic browser UIA items
    mock_platform.accessibility.elements = [
        UIElement(
            id=f"e{i}",
            role="Button",
            name=f"Chrome Control {i}",
            bbox=BBox(x=20 + (i % 10) * 60, y=50, width=50, height=28),
            source=ElementSource.TREE,
        )
        for i in range(1, 81)
    ]
    fake_ocr = FakeOCRProvider(
        elements=[
            UIElement(
                id="o1",
                role="Text",
                name="How I Built an ESP32 Voice Assistant",
                bbox=BBox(x=420, y=520, width=360, height=40),
                source=ElementSource.OCR,
            )
        ]
    )
    deskpilot_service.platform.ocr = fake_ocr

    res = await deskpilot_service.click_target("the YouTube video How I Built an ESP32 Voice Assistant")
    assert res.ok
    assert deskpilot_service.vlm.ground_calls == 0
    assert res.target_x == 600
    assert res.target_y == 540


@pytest.mark.asyncio
async def test_ocr_cache_invalidates_on_window_title_and_misses_and_greek_fuzzy_matching(
    deskpilot_service, mock_platform, fake_vlm
) -> None:
    from deskpilot_core.models import SafetyMode, WindowContext

    await deskpilot_service.set_safety_mode(SafetyMode.ACT)
    mock_platform.accessibility.window = WindowContext(
        title="YouTube — Mozilla Firefox",
        app_name="firefox.exe",
        hwnd=7001,
        bbox=BBox(x=0, y=0, width=1920, height=1080),
    )
    mock_platform.accessibility.elements = [
        UIElement(
            id="e1",
            role="TabItem",
            name="YouTube",
            bbox=BBox(x=120, y=12, width=160, height=32),
            source=ElementSource.TREE,
        )
    ]
    fake_ocr = FakeOCRProvider(
        elements=[
            UIElement(
                id="o1",
                role="Text",
                name="Πώς φτιάχνω ESP32",
                bbox=BBox(x=500, y=420, width=260, height=36),
                source=ElementSource.OCR,
            )
        ]
    )
    deskpilot_service.platform.ocr = fake_ocr

    # Unaccented Greek query with conversational filler matches accented OCR video title
    res = await deskpilot_service.click_target("πάτα στο βίντεο 'Πως Φτιαχνω ESP32'")
    assert res.ok
    assert res.target_x == 630
    assert res.target_y == 438
    # click_target's ActionVerifier may add one cropped popup-OCR call after the click.
    assert fake_ocr.calls >= 1
    calls_after_click = fake_ocr.calls

    # Switching tab title in the SAME hwnd invalidates OCR cache
    mock_platform.accessibility.window = WindowContext(
        title="Different Tab — Mozilla Firefox",
        app_name="firefox.exe",
        hwnd=7001,
        bbox=BBox(x=0, y=0, width=1920, height=1080),
    )
    # Generic phrase "click the first video" must NOT falsely match the "YouTube" tab
    fake_vlm.elements = []
    miss_res = await deskpilot_service.click_target("click the first video")
    assert not miss_res.ok
    assert miss_res.status == "not_found"
    assert "Different Tab — Mozilla Firefox" in miss_res.message
    assert fake_ocr.calls == calls_after_click + 1
    assert fake_vlm.ground_calls == 1

    entries = [
        e
        for e in await deskpilot_service.audit.query(limit=20, category="action")
        if e.event == "action.click_target"
    ]
    assert len(entries) == 1
    assert entries[0].status == "warning"
    assert "Different Tab — Mozilla Firefox" in entries[0].summary


@pytest.mark.asyncio
async def test_browser_tab_scoring_and_wide_tree_fetch_and_vision_rescue(
    deskpilot_service, mock_platform, fake_vlm
) -> None:
    from deskpilot_core.models import SafetyMode, WindowContext

    await deskpilot_service.set_safety_mode(SafetyMode.ACT)
    mock_platform.accessibility.window = WindowContext(
        title="AgroKtem (@agroktem) | TikTok — Mozilla Firefox",
        app_name="firefox.exe",
        hwnd=8801,
        bbox=BBox(x=0, y=0, width=2560, height=1400),
    )

    # 1. Exact YouTube tab outranks partial tab & page hyperlink for "YouTube tab" / "καρτέλα YouTube"
    mock_platform.accessibility.elements = [
        UIElement(
            id="e1",
            role="TabItem",
            name="AgroKtem - YouTube",
            bbox=BBox(x=458, y=0, width=90, height=52),
            source=ElementSource.TREE,
        ),
        UIElement(
            id="e2",
            role="Hyperlink",
            name="YouTube",
            bbox=BBox(x=320, y=540, width=110, height=32),
            source=ElementSource.TREE,
        ),
        UIElement(
            id="e3",
            role="TabItem",
            name="YouTube",
            bbox=BBox(x=2157, y=0, width=89, height=52),
            source=ElementSource.TREE,
        ),
    ]
    for query in ("YouTube tab", "καρτέλα YouTube"):
        el, _ = await deskpilot_service.find_element(target=query)
        assert el is not None
        assert el.id == "e3"
        assert el.role == "TabItem"

    # 2. Target at position #95 (past default 80 limit) is reached by query-mode wide tree fetch
    dense_tree = [
        UIElement(
            id=f"e{i}",
            role="Hyperlink",
            name=f"TikTok Feed Item {i}",
            bbox=BBox(x=400, y=200 + (i % 8) * 90, width=200, height=40),
            source=ElementSource.TREE,
        )
        for i in range(1, 95)
    ]
    dense_tree.append(
        UIElement(
            id="e95",
            role="TabItem",
            name="YouTube",
            bbox=BBox(x=2157, y=0, width=89, height=52),
            source=ElementSource.TREE,
        )
    )
    mock_platform.accessibility.elements = dense_tree
    el_wide, _ = await deskpilot_service.find_element(target="YouTube")
    assert el_wide is not None
    assert el_wide.id == "e95"
    assert el_wide.bbox.cx == 2201

    # 3. mode="vision" with empty VLM response rescues via fast OS tree in click_target/find_element,
    # while strict inspect_screen(mode=VISION) preserves empty VLM output.
    from deskpilot_core.models import PerceptionMode

    fake_vlm.elements = []
    strict_res = await deskpilot_service.inspect_screen(mode=PerceptionMode.VISION)
    assert strict_res.elements == []

    click_res = await deskpilot_service.click_target("YouTube", mode=PerceptionMode.VISION)
    assert click_res.ok
    assert click_res.target_x == 2201
    assert click_res.target_y == 26


def test_winuia_browser_chrome_extraction_and_offscreen_menu_skip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deskpilot_core.models import WindowContext
    import deskpilot_platform.windows.accessibility as win_uia

    class FakeRect:
        def __init__(self, x: int, y: int, w: int, h: int) -> None:
            self.left = x
            self.top = y
            self.right = x + w
            self.bottom = y + h

    class FakeNode:
        def __init__(
            self,
            ctrl_type: int,
            name: str,
            rect: tuple[int, int, int, int],
            *,
            offscreen: bool = False,
            children: list[FakeNode] | None = None,
        ) -> None:
            self.CurrentControlType = ctrl_type
            self.CurrentName = name
            self.CurrentBoundingRectangle = FakeRect(*rect)
            self.CurrentIsOffscreen = offscreen
            self.CurrentIsEnabled = True
            self.CurrentHasKeyboardFocus = False
            self.CurrentAutomationId = ""
            self.children = children or []

        def FindAll(self, scope: int, condition: Any) -> Any:
            matched: list[FakeNode] = []

            def visit(node: FakeNode) -> None:
                for ch in node.children:
                    prop_id, expected = condition
                    if prop_id == win_uia._UIA_CONTROL_TYPE_PROPERTY_ID and ch.CurrentControlType == expected:
                        matched.append(ch)
                    elif prop_id == win_uia._UIA_IS_OFFSCREEN_PROPERTY_ID and ch.CurrentIsOffscreen == expected:
                        matched.append(ch)
                    visit(ch)

            visit(self)

            class FakeArray:
                def __init__(self, items: list[FakeNode]) -> None:
                    self._items = items
                    self.Length = len(items)

                def GetElement(self, idx: int) -> FakeNode:
                    return self._items[idx]

            return FakeArray(matched)

    class FakeWalker:
        def __init__(self, root_node: FakeNode) -> None:
            self._parent_children: dict[int, tuple[FakeNode, int]] = {}
            self._index_children(root_node)

        def _index_children(self, node: FakeNode) -> None:
            for idx, ch in enumerate(node.children):
                self._parent_children[id(ch)] = (node, idx)
                self._index_children(ch)

        def GetFirstChildElement(self, node: FakeNode) -> FakeNode | None:
            return node.children[0] if node.children else None

        def GetNextSiblingElement(self, node: FakeNode) -> FakeNode | None:
            info = self._parent_children.get(id(node))
            if not info:
                return None
            parent, idx = info
            return parent.children[idx + 1] if idx + 1 < len(parent.children) else None

    class FakeUIA:
        def __init__(self, root_node: FakeNode) -> None:
            self._root = root_node
            self.ControlViewWalker = FakeWalker(root_node)

        def ElementFromHandle(self, hwnd: int) -> FakeNode:
            return self._root

        def CreatePropertyCondition(self, prop_id: int, value: Any) -> tuple[int, Any]:
            return (prop_id, value)

    # Hidden context Menu whose MenuItems report offscreen=False (like Firefox)
    hidden_menu = FakeNode(
        win_uia._UIA_MENU_CONTROL_TYPE,
        "",
        (150, 20, 220, 400),
        offscreen=True,
        children=[
            FakeNode(50011, f"HiddenMenu {i}", (160, 30 + i * 24, 200, 24), offscreen=False)
            for i in range(15)
        ],
    )
    # 55 browser tabs: first 30 scrolled offscreen, last 25 visible including YouTube at #54
    tab_nodes = [
        FakeNode(
            win_uia._UIA_TAB_ITEM_CONTROL_TYPE,
            "YouTube" if i == 54 else f"Other Tab {i}",
            ((i - 30) * 88, 0, 88, 52),
            offscreen=(i < 30),
        )
        for i in range(55)
    ]
    tab_toolbar = FakeNode(
        win_uia._UIA_TOOLBAR_CONTROL_TYPE,
        "Browser tabs",
        (0, 0, 2560, 52),
        children=tab_nodes
        + [
            FakeNode(50000, "Search and manage tabs", (2355, 0, 42, 52)),
            FakeNode(50000, "\ue921", (2397, 0, 54, 52)),
        ],
    )
    dom_doc = FakeNode(
        win_uia._UIA_DOCUMENT_CONTROL_TYPE,
        "TikTok",
        (0, 100, 2560, 1300),
        children=[
            FakeNode(50005, f"DOM Link {i}", (300, 150 + i * 20, 200, 18))
            for i in range(60)
        ],
    )
    root = FakeNode(
        win_uia._UIA_WINDOW_CONTROL_TYPE,
        "TikTok — Mozilla Firefox",
        (0, 0, 2560, 1400),
        children=[hidden_menu, tab_toolbar, dom_doc],
    )

    provider = win_uia.WinUIAAccessibilityProvider()
    fake_uia = FakeUIA(root)
    monkeypatch.setattr(provider, "_ensure_uia", lambda: (fake_uia, None))
    monkeypatch.setattr(
        win_uia,
        "_get_foreground_window_info",
        lambda: WindowContext(
            title="TikTok — Mozilla Firefox",
            app_name="firefox.exe",
            hwnd=99999,
            bbox=BBox(x=0, y=0, width=2560, height=1400),
        ),
    )

    try:
        _, elements = provider._get_tree_sync(max_elements=80, max_depth=8, timeout_ms=650)
        names = [el.name for el in elements]
        assert "YouTube" in names
        assert "Search and manage tabs" in names
        assert "\ue921" not in names
        assert not any(n.startswith("HiddenMenu") for n in names)
        assert any(n.startswith("DOM Link") for n in names)
    finally:
        provider.close()


def test_winuia_finds_active_document_past_16_background_tabs_and_orders_dom_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deskpilot_core.models import WindowContext
    import deskpilot_platform.windows.accessibility as win_uia

    class FakeRect:
        def __init__(self, x: int, y: int, w: int, h: int) -> None:
            self.left = x
            self.top = y
            self.right = x + w
            self.bottom = y + h

    class FakeNode:
        def __init__(
            self,
            ctrl_type: int,
            name: str,
            rect: tuple[int, int, int, int],
            *,
            offscreen: bool = False,
            children: list[FakeNode] | None = None,
        ) -> None:
            self.CurrentControlType = ctrl_type
            self.CurrentName = name
            self.CurrentBoundingRectangle = FakeRect(*rect)
            self.CurrentIsOffscreen = offscreen
            self.CurrentIsEnabled = True
            self.CurrentHasKeyboardFocus = False
            self.CurrentAutomationId = ""
            self.children = children or []

        def FindAll(self, scope: int, condition: Any) -> Any:
            matched: list[FakeNode] = []

            def matches(node: FakeNode, cond: Any) -> bool:
                op = cond[0]
                if op == "prop":
                    prop_id, expected = cond[1], cond[2]
                    if prop_id == win_uia._UIA_CONTROL_TYPE_PROPERTY_ID:
                        return node.CurrentControlType == expected
                    if prop_id == win_uia._UIA_IS_OFFSCREEN_PROPERTY_ID:
                        return node.CurrentIsOffscreen == expected
                    return False
                if op == "or":
                    return matches(node, cond[1]) or matches(node, cond[2])
                if op == "and":
                    return matches(node, cond[1]) and matches(node, cond[2])
                return False

            def visit(node: FakeNode, recursive: bool) -> None:
                for ch in node.children:
                    if matches(ch, condition):
                        matched.append(ch)
                    if recursive:
                        visit(ch, True)

            visit(self, scope == win_uia._TREESCOPE_DESCENDANTS)

            class FakeArray:
                def __init__(self, items: list[FakeNode]) -> None:
                    self._items = items
                    self.Length = len(items)

                def GetElement(self, idx: int) -> FakeNode:
                    return self._items[idx]

            return FakeArray(matched)

    class FakeWalker:
        def __init__(self, root_node: FakeNode) -> None:
            self._parent_children: dict[int, tuple[FakeNode, int]] = {}
            self._index_children(root_node)

        def _index_children(self, node: FakeNode) -> None:
            for idx, ch in enumerate(node.children):
                self._parent_children[id(ch)] = (node, idx)
                self._index_children(ch)

        def GetFirstChildElement(self, node: FakeNode) -> FakeNode | None:
            return node.children[0] if node.children else None

        def GetNextSiblingElement(self, node: FakeNode) -> FakeNode | None:
            info = self._parent_children.get(id(node))
            if not info:
                return None
            parent, idx = info
            return parent.children[idx + 1] if idx + 1 < len(parent.children) else None

    class FakeUIA:
        def __init__(self, root_node: FakeNode) -> None:
            self._root = root_node
            self.ControlViewWalker = FakeWalker(root_node)

        def ElementFromHandle(self, hwnd: int) -> FakeNode:
            return self._root

        def CreatePropertyCondition(self, prop_id: int, value: Any) -> Any:
            return ("prop", prop_id, value)

        def CreateOrCondition(self, c1: Any, c2: Any) -> Any:
            return ("or", c1, c2)

        def CreateAndCondition(self, c1: Any, c2: Any) -> Any:
            return ("and", c1, c2)

    # 22 background offscreen tab documents BEFORE the active visible Document (past old [:16] cutoff!)
    bg_docs = [
        FakeNode(
            win_uia._UIA_PANE_CONTROL_TYPE,
            "",
            (0, 100, 2560, 1300),
            offscreen=True,
            children=[
                FakeNode(
                    win_uia._UIA_DOCUMENT_CONTROL_TYPE,
                    f"Background Tab {i}",
                    (0, 100, 2560, 1300),
                    offscreen=True,
                )
            ],
        )
        for i in range(22)
    ]

    # Active YouTube Document with named Group wrapper ('Share Share') wrapping interactive Button ('Share')
    active_doc = FakeNode(
        win_uia._UIA_PANE_CONTROL_TYPE,
        "",
        (0, 100, 2560, 1300),
        offscreen=False,
        children=[
            FakeNode(
                win_uia._UIA_DOCUMENT_CONTROL_TYPE,
                "Active Video - YouTube",
                (0, 100, 2560, 1300),
                offscreen=False,
                children=[
                    FakeNode(
                        50026,  # Group
                        "Share Share",
                        (90, 950, 90, 130),
                        children=[FakeNode(50000, "Share", (90, 950, 90, 90))],
                    ),
                    FakeNode(50003, "Search", (350, 120, 800, 45)),
                    FakeNode(50005, "Cool Video Title", (350, 300, 320, 40)),
                ],
            )
        ],
    )

    # 30 visible tabs (exceeds max_chrome_budget) with 'YouTube' at rightmost end + 'Close tab' noise
    visible_tabs: list[FakeNode] = [
        FakeNode(50000, "Scroll backwards", (85, 0, 33, 52)),
    ]
    for i in range(29):
        visible_tabs.append(FakeNode(win_uia._UIA_TAB_ITEM_CONTROL_TYPE, f"Tab {i}", (120 + i * 70, 0, 70, 52)))
        visible_tabs.append(FakeNode(50000, "Close tab", (165 + i * 70, 14, 24, 24)))
    visible_tabs.append(FakeNode(win_uia._UIA_TAB_ITEM_CONTROL_TYPE, "YouTube", (2157, 0, 89, 52)))
    visible_tabs.append(FakeNode(50000, "Search and manage tabs", (2355, 0, 42, 52)))

    tab_toolbar = FakeNode(
        win_uia._UIA_TOOLBAR_CONTROL_TYPE,
        "Browser tabs",
        (0, 0, 2560, 52),
        children=visible_tabs,
    )

    root = FakeNode(
        win_uia._UIA_WINDOW_CONTROL_TYPE,
        "Active Video - YouTube — Mozilla Firefox",
        (0, 0, 2560, 1400),
        children=[tab_toolbar] + bg_docs + [active_doc],
    )

    provider = win_uia.WinUIAAccessibilityProvider()
    fake_uia = FakeUIA(root)
    monkeypatch.setattr(provider, "_ensure_uia", lambda: (fake_uia, None))
    monkeypatch.setattr(
        win_uia,
        "_get_foreground_window_info",
        lambda: WindowContext(
            title="Active Video - YouTube — Mozilla Firefox",
            app_name="firefox.exe",
            hwnd=99998,
            bbox=BBox(x=0, y=0, width=2560, height=1400),
        ),
    )

    try:
        _, elements = provider._get_tree_sync(max_elements=50, max_depth=8, timeout_ms=650)
        names = [el.name for el in elements]
        # Active DOM controls discovered & named Group wrapper skipped
        assert "Share" in names
        assert "Search" in names
        assert "Cool Video Title" in names
        assert "Share Share" not in names
        # Rightmost tab 'YouTube' & key chrome button preserved even past chrome budget
        assert "YouTube" in names
        assert "Search and manage tabs" in names
        assert "Close tab" not in names
        # Active DOM elements come BEFORE browser TabItems
        assert names.index("Cool Video Title") < names.index("YouTube")
    finally:
        provider.close()


@pytest.mark.asyncio
async def test_compact_mcp_and_describe_screen_include_browser_tabs_excluding_page_aria_tabs(
    deskpilot_service, mock_platform
) -> None:
    import json
    from deskpilot_core.models import PerceptionMode, WindowContext

    mock_platform.accessibility.window = WindowContext(
        title="DeskPilot — Accessible Voice & Screen Assistant — Mozilla Firefox",
        app_name="firefox.exe",
        hwnd=9100,
        bbox=BBox(x=0, y=0, width=2560, height=1400),
    )
    mock_platform.accessibility.elements = [
        UIElement(
            id="e1",
            role="TabItem",
            name="Assistant",
            bbox=BBox(x=529, y=232, width=149, height=56),
            source=ElementSource.TREE,
        ),
        UIElement(
            id="e2",
            role="TabItem",
            name="VOICE & AI",
            bbox=BBox(x=563, y=430, width=156, height=52),
            source=ElementSource.TREE,
        ),
        UIElement(
            id="e3",
            role="Button",
            name="Save",
            bbox=BBox(x=600, y=320, width=120, height=36),
            source=ElementSource.TREE,
        ),
        UIElement(
            id="e4",
            role="TabItem",
            name="DeskPilot",
            bbox=BBox(x=2068, y=0, width=89, height=52),
            source=ElementSource.TREE,
            metadata={"browser_tab": True},
        ),
        UIElement(
            id="e5",
            role="TabItem",
            name="YouTube",
            bbox=BBox(x=2157, y=0, width=89, height=52),
            source=ElementSource.TREE,
        ),
    ]

    inspect_res = await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO)
    compact = inspect_res.to_compact_mcp_dict()
    keys = list(compact.keys())
    assert "browser_tabs" in keys
    assert keys.index("browser_tabs") < keys.index("elements")
    assert compact["browser_tabs"] == [
        {"id": "e4", "name": "DeskPilot"},
        {"id": "e5", "name": "YouTube"},
    ]
    serialized = json.dumps(compact, ensure_ascii=False)
    assert serialized.index('"browser_tabs"') < serialized.index('"elements"')
    assert serialized.index('"YouTube"') < 1024

    desc_res = await deskpilot_service.describe_screen("What is on screen?")
    assert desc_res["browser_tabs"] == ["DeskPilot", "YouTube"]
    assert "Open visible browser tabs (2): DeskPilot | YouTube" in desc_res["answer"]

    # Non-browser windows omit browser_tabs from both compact MCP output and describe_screen
    mock_platform.accessibility.window = WindowContext(
        title="Settings",
        app_name="notepad.exe",
        hwnd=9101,
        bbox=BBox(x=100, y=100, width=800, height=600),
    )
    mock_platform.accessibility.elements = [
        UIElement(
            id="e1",
            role="TabItem",
            name="General",
            bbox=BBox(x=120, y=120, width=100, height=30),
            source=ElementSource.TREE,
        ),
        UIElement(
            id="e2",
            role="Button",
            name="OK",
            bbox=BBox(x=200, y=500, width=80, height=30),
            source=ElementSource.TREE,
        ),
    ]
    non_browser_compact = (
        await deskpilot_service.inspect_screen(mode=PerceptionMode.AUTO)
    ).to_compact_mcp_dict()
    assert "browser_tabs" not in non_browser_compact

    non_browser_desc = await deskpilot_service.describe_screen("Read window")
    assert "browser_tabs" not in non_browser_desc
    assert "Open visible browser tabs" not in non_browser_desc


