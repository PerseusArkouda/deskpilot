from __future__ import annotations

from pathlib import Path
import pytest

from deskpilot_core.audit import SQLiteAuditStore
from deskpilot_core.config import ConfigStore, DeskPilotConfig, SafetyConfig
from deskpilot_core.models import ActionType, AuditEntry, SafetyMode, WindowContext
from deskpilot_core.safety import SafetyEngine


def test_safety_guide_vs_act_and_blacklist() -> None:
    engine = SafetyEngine(SafetyConfig())
    normal_win = WindowContext(title="Visual Studio Code", app_name="Code.exe")
    pwd_win = WindowContext(title="Vault", app_name="1Password.exe")
    bank_win = WindowContext(title="My Online Banking Portal", app_name="chrome.exe")

    # Default mode is GUIDE
    allowed, status, _ = engine.check_action_allowed(normal_win, ActionType.CLICK)
    assert not allowed
    assert status == "guide_only"

    # Switching to ACT allows normal windows
    engine.set_mode(SafetyMode.ACT)
    allowed, status, _ = engine.check_action_allowed(normal_win, ActionType.CLICK)
    assert allowed
    assert status == "ok"

    # Blacklisted app and title pattern still blocked even in ACT mode
    allowed_pwd, status_pwd, _ = engine.check_action_allowed(pwd_win, ActionType.CLICK)
    assert not allowed_pwd
    assert status_pwd == "blocked"

    allowed_bank, status_bank, _ = engine.check_action_allowed(bank_win, ActionType.TYPE)
    assert not allowed_bank
    assert status_bank == "blocked"


def test_safety_kill_switch_trigger_and_reset() -> None:
    engine = SafetyEngine(SafetyConfig(mode=SafetyMode.ACT))
    win = WindowContext(title="Notepad", app_name="notepad.exe")

    engine.trigger_kill_switch("double_esc_hotkey")
    assert engine.is_killed
    allowed, status, _ = engine.check_action_allowed(win, ActionType.CLICK)
    assert not allowed
    assert status == "killed"

    engine.reset_kill_switch()
    assert not engine.is_killed
    allowed2, _, _ = engine.check_action_allowed(win, ActionType.CLICK)
    assert allowed2


def test_config_store_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "nested" / "config.json"
    store = ConfigStore(path=cfg_path)
    cfg = DeskPilotConfig()
    cfg.vlm.model = "fara-7b"
    cfg.companion.corner = "top-left"
    store.save(cfg)

    loaded = store.load()
    assert loaded.vlm.model == "fara-7b"
    assert loaded.companion.corner == "top-left"


@pytest.mark.asyncio
async def test_sqlite_audit_store(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    store = SQLiteAuditStore(db_path=db_path)

    await store.record(AuditEntry(category="perception", event="inspect", summary="Found 10 elements"))
    await store.record(
        AuditEntry(category="action", event="click", status="blocked", summary="Blocked in Guide Mode")
    )

    all_rows = await store.query(limit=50)
    assert len(all_rows) == 2

    blocked_rows = await store.query(status="blocked")
    assert len(blocked_rows) == 1
    assert blocked_rows[0].event == "click"

    await store.clear()
    assert await store.query() == []
