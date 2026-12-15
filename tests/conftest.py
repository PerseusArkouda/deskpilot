from __future__ import annotations

from pathlib import Path
import pytest

from deskpilot_core.audit import InMemoryAuditStore
from deskpilot_core.config import ConfigStore, DeskPilotConfig
from deskpilot_core.models import UIElement
from deskpilot_perception.service import DeskPilotService
from deskpilot_platform.mock.adapter import MockPlatformAdapter


class FakeVLMClient:
    """Deterministic fake VLM provider for tests without requiring a live GPU server."""

    def __init__(self, elements: list[UIElement] | None = None, fail_call: bool = False) -> None:
        self.elements = elements or []
        self.fail_call = fail_call
        self.ground_calls = 0
        self.region_calls = 0

    async def list_models(self, config):
        return ["qwen3-vl-8b-instruct", "fara-7b"]

    async def test_connection(self, config):
        from deskpilot_core.models import VLMTestResult

        return VLMTestResult(
            ok=not self.fail_call,
            base_url=config.base_url,
            model=config.model,
            latency_ms=4.2,
            available_models=["qwen3-vl-8b-instruct"],
            model_found=True,
            error="Simulated failure" if self.fail_call else None,
        )

    async def ground_elements(
        self, config, image_b64, img_w, img_h, origin_x, origin_y, scale_x, scale_y, query=None
    ):
        self.ground_calls += 1
        if self.fail_call:
            raise RuntimeError("VLM unreachable")
        return list(self.elements)

    async def describe_region(self, config, image_b64, prompt):
        self.region_calls += 1
        return f"Fake OCR response for: {prompt}"


@pytest.fixture
def tmp_config_store(tmp_path: Path) -> ConfigStore:
    store = ConfigStore(path=tmp_path / "config.json")
    store.save(DeskPilotConfig())
    return store


@pytest.fixture
def mock_platform() -> MockPlatformAdapter:
    return MockPlatformAdapter()


@pytest.fixture
def fake_vlm() -> FakeVLMClient:
    return FakeVLMClient()


@pytest.fixture
async def deskpilot_service(
    tmp_config_store: ConfigStore,
    mock_platform: MockPlatformAdapter,
    fake_vlm: FakeVLMClient,
) -> DeskPilotService:
    svc = DeskPilotService(
        platform=mock_platform,
        config_store=tmp_config_store,
        audit_store=InMemoryAuditStore(),
        vlm_client=fake_vlm,
    )
    await svc.start()
    yield svc
    await svc.stop()
