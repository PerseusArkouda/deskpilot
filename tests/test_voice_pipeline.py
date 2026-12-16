from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import httpx
import pytest

from deskpilot_core.audit import InMemoryAuditStore
from deskpilot_core.config import DeskPilotConfig, VoiceConfig
from deskpilot_core.models import CompanionMood, VoiceState
from deskpilot_daemon.app import create_app
from deskpilot_perception.service import DeskPilotService
from deskpilot_voice.audio import AudioOutputStream
from deskpilot_voice.backends.base import VoiceCallbacks
from deskpilot_voice.backends.cli_bridge import (
    SubscriptionCliVoiceBackend,
    build_cli_command,
    detect_installed_clis,
    launch_cli_login,
)
from deskpilot_voice.backends.gemini_live import (
    build_live_connect_config,
    handle_live_message,
)
from deskpilot_voice.backends.local_llm import LocalLlmVoiceBackend
from deskpilot_voice.manager import VoiceManager
from deskpilot_voice.stt import STTService
from deskpilot_voice.tools import DeskPilotToolRegistry
from deskpilot_voice.tts import TTSService


class _FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.stopped = 0

    async def speak(self, text: str, _config: VoiceConfig, on_level=None) -> None:
        self.spoken.append(text)
        if on_level:
            on_level(0.3)
            on_level(0.0)

    async def stop(self) -> None:
        self.stopped += 1


class _FakeVoiceBackend:
    name = "fake_voice"

    def __init__(self) -> None:
        self.started = False
        self.listening = False
        self.texts: list[str] = []
        self.interrupted = 0
        self.callbacks: VoiceCallbacks | None = None

    async def start(self, config: DeskPilotConfig, callbacks: VoiceCallbacks) -> None:
        self.started = True
        self.callbacks = callbacks
        callbacks.on_state(VoiceState.IDLE, "Ready")

    async def stop(self) -> None:
        self.started = False
        self.listening = False

    async def start_listening(self) -> None:
        self.listening = True
        if self.callbacks:
            self.callbacks.on_state(VoiceState.LISTENING, "Listening...")
            self.callbacks.on_audio_level(0.42)

    async def stop_listening(self) -> None:
        self.listening = False
        if self.callbacks:
            self.callbacks.on_audio_level(0.0)
            self.callbacks.on_state(VoiceState.IDLE, "Ready")

    async def send_text(self, text: str) -> None:
        self.texts.append(text)
        if self.callbacks:
            self.callbacks.on_transcript("user", text)
            self.callbacks.on_transcript("assistant", f"Echo: {text}")
            self.callbacks.on_state(VoiceState.IDLE, "Ready")

    async def interrupt(self) -> None:
        self.interrupted += 1
        if self.callbacks:
            self.callbacks.on_state(VoiceState.IDLE, "Interrupted")


def test_voice_config_defaults_and_roundtrip(tmp_config_store) -> None:
    cfg = DeskPilotConfig(
        voice=VoiceConfig(
            enabled=True,
            backend="subscription_cli",
            cli_provider="claude",
            ptt_hotkey="ctrl+space",
        )
    )
    saved = tmp_config_store.save(cfg)
    reloaded = tmp_config_store.load()
    assert saved.voice.enabled is True
    assert reloaded.voice.backend == "subscription_cli"
    assert reloaded.voice.cli_provider == "claude"
    assert reloaded.voice.ptt_hotkey == "ctrl+space"
    assert reloaded.voice.gemini_model == "gemini-3.8-live"


@pytest.mark.asyncio
async def test_voice_tool_registry_exports_15_tools_and_executes(deskpilot_service: DeskPilotService) -> None:
    registry = DeskPilotToolRegistry(deskpilot_service)
    assert len(registry.tool_names) == 15

    openai_tools = registry.to_openai_tools()
    assert len(openai_tools) == 15
    assert {t["function"]["name"] for t in openai_tools} == set(registry.tool_names)

    gemini_decls = registry.to_gemini_function_declarations()
    assert len(gemini_decls) == 15
    for decl in gemini_decls:
        assert str(decl.behavior).endswith("NON_BLOCKING")

    safety = await registry.execute("get_safety_status", {})
    assert safety["mode"] == "guide"

    windows = await registry.execute("list_windows", {})
    assert len(windows["windows"]) >= 1

    screen = await registry.execute("get_screen_state", {"mode": "tree"})
    assert screen["element_count"] >= 1


@pytest.mark.asyncio
async def test_local_llm_voice_backend_runs_tool_calling_loop(
    deskpilot_service: DeskPilotService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DESKPILOT_HEADLESS", "1")
    turn = {"n": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        turn["n"] += 1
        body = json.loads(request.content.decode("utf-8"))
        assert len(body["tools"]) == 15
        if turn["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_safety_status",
                                            "arguments": "{}",
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Safety mode is currently Guide.",
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(_handler)
    tts = _FakeTTS()
    backend = LocalLlmVoiceBackend(DeskPilotToolRegistry(deskpilot_service), tts=tts, transport=transport)

    transcripts: list[tuple[str, str]] = []
    states: list[VoiceState] = []
    callbacks = VoiceCallbacks(
        on_state=lambda s, _t: states.append(s),
        on_transcript=lambda r, txt: transcripts.append((r, txt)),
        on_audio_level=lambda _lvl: None,
        on_error=lambda err: pytest.fail(f"Unexpected error: {err}"),
    )

    cfg = deskpilot_service.config.model_copy(
        update={
            "voice": VoiceConfig(
                enabled=True,
                backend="local_llm",
                local_llm_base_url="http://127.0.0.1:1234/v1",
                local_llm_model="qwen3-vl-8b-instruct",
            )
        }
    )
    await backend.start(cfg, callbacks)
    try:
        await backend.send_text("What safety mode am I in?")
    finally:
        await backend.stop()

    assert turn["n"] == 2
    assert any(role == "tool" and "get_safety_status" in txt for role, txt in transcripts)
    assert ("assistant", "Safety mode is currently Guide.") in transcripts
    assert tts.spoken == ["Safety mode is currently Guide."]
    assert states[-1] == VoiceState.IDLE


def test_subscription_cli_command_builder_and_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    # Legacy 'gemini' value in existing config.json migrates cleanly to 'agy'
    migrated = VoiceConfig(cli_provider="gemini")  # type: ignore[arg-type]
    assert migrated.cli_provider == "agy"

    clis = detect_installed_clis()
    assert {c["id"] for c in clis} == {"agy", "claude", "codex"}
    assert all("login_hint" in c and "auth_note" in c for c in clis)

    ok_bad, msg_bad = launch_cli_login("invalid_provider")
    assert ok_bad is False
    assert "Unsupported" in msg_bad

    monkeypatch.setenv("DESKPILOT_HEADLESS", "1")
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    ok_agy, msg_agy = launch_cli_login("agy")
    assert ok_agy is True
    assert "agy login" in msg_agy

    ok_codex, msg_codex = launch_cli_login("codex")
    assert ok_codex is True
    assert "codex login" in msg_codex

    cmd_agy = build_cli_command(VoiceConfig(backend="subscription_cli", cli_provider="agy"), "Hello")
    assert cmd_agy[1] == "-p"
    assert "[System Instructions]" in cmd_agy[2]
    assert "DeskPilot" in cmd_agy[2]
    assert cmd_agy[2].endswith("User: Hello")
    assert cmd_agy[3:5] == ["--output-format", "text"]
    assert "--settings" in cmd_agy
    assert any("mcp(deskpilot/*)" in part for part in cmd_agy)

    cmd_claude = build_cli_command(VoiceConfig(backend="subscription_cli", cli_provider="claude"), "Hello")
    assert cmd_claude[1:5] == ["-p", "Hello", "--output-format", "text"]
    assert "--allowedTools" in cmd_claude
    assert "mcp__deskpilot__*" in cmd_claude

    tts_caps = TTSService.detect_capabilities(VoiceConfig())
    assert tts_caps["edge_neural_available"] is True
    voice_ids = {v["id"] for v in tts_caps["neural_voices"]}
    assert {"en-US-AvaMultilingualNeural", "el-GR-AthinaNeural"}.issubset(voice_ids)

    cmd_codex = build_cli_command(VoiceConfig(backend="subscription_cli", cli_provider="codex"), "Hello")
    assert cmd_codex[1] == "exec"
    assert "--skip-git-repo-check" in cmd_codex
    assert cmd_codex[-1] == "-"  # Codex reads the prompt from stdin.
    assert "model_reasoning_effort" in " ".join(cmd_codex)
    assert len(cmd_codex) == 6

    cmd_custom = build_cli_command(
        VoiceConfig(backend="subscription_cli", cli_provider="custom", cli_custom_command='mycli --ask "{prompt}"'),
        "Minimize browser",
    )
    assert cmd_custom == ["mycli", "--ask", "Minimize browser"]


@pytest.mark.asyncio
async def test_subscription_cli_backend_executes_and_speaks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESKPILOT_HEADLESS", "1")
    class _FakeProc:
        returncode = 0

        async def communicate(self):
            return b"\x1b[32mOpened Notepad.\x1b[0m\n", b""

        def terminate(self):
            return None

    async def _fake_exec(*_args, **_kwargs):
        return _FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    tts = _FakeTTS()
    backend = SubscriptionCliVoiceBackend(tts=tts)
    transcripts: list[tuple[str, str]] = []
    callbacks = VoiceCallbacks(
        on_state=lambda _s, _t: None,
        on_transcript=lambda r, txt: transcripts.append((r, txt)),
        on_audio_level=lambda _lvl: None,
        on_error=lambda err: pytest.fail(err),
    )
    cfg = DeskPilotConfig(
        voice=VoiceConfig(
            enabled=True,
            backend="subscription_cli",
            cli_provider="custom",
            cli_custom_command="fake-agent {prompt}",
        )
    )
    await backend.start(cfg, callbacks)
    try:
        await backend.send_text("Open notepad")
    finally:
        await backend.stop()
    assert ("assistant", "Opened Notepad.") in transcripts
    assert tts.spoken == ["Opened Notepad."]


@pytest.mark.asyncio
async def test_gemini_live_config_and_message_handling(
    deskpilot_service: DeskPilotService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DESKPILOT_HEADLESS", "1")
    registry = DeskPilotToolRegistry(deskpilot_service)

    cfg_base = build_live_connect_config(VoiceConfig(gemini_model="gemini-3.8-live", gemini_voice="Kore"), registry)
    assert cfg_base.thinking_config is None
    assert cfg_base.speech_config.voice_config.prebuilt_voice_config.voice_name == "Kore"

    cfg_think = build_live_connect_config(
        VoiceConfig(gemini_model="gemini-3.8-live-extended-thinking"), registry
    )
    assert cfg_think.thinking_config is not None
    assert str(cfg_think.thinking_config.thinking_level).lower().endswith("low")

    sent_tool_responses = []

    class _FakeSession:
        async def send_tool_response(self, function_responses):
            sent_tool_responses.extend(function_responses)

    out_stream = AudioOutputStream()
    events: list[tuple[VoiceState, str]] = []
    transcripts: list[tuple[str, str]] = []
    callbacks = VoiceCallbacks(
        on_state=lambda s, txt: events.append((s, txt)),
        on_transcript=lambda r, txt: transcripts.append((r, txt)),
        on_audio_level=lambda _lvl: None,
        on_error=lambda err: pytest.fail(err),
    )

    msg = SimpleNamespace(
        server_content=SimpleNamespace(
            interrupted=False,
            turn_complete=False,
            model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"\x01\x00\x02\x00"))]),
            input_transcription=SimpleNamespace(text="Check safety"),
            output_transcription=SimpleNamespace(text="Checking now."),
        ),
        tool_call=SimpleNamespace(
            function_calls=[SimpleNamespace(id="fc_1", name="get_safety_status", args={})]
        ),
        interaction_status="IDLE",
    )

    await handle_live_message(msg, _FakeSession(), registry, callbacks, out_stream)
    assert ("user", "Check safety") in transcripts
    assert ("assistant", "Checking now.") in transcripts
    assert len(sent_tool_responses) == 1
    assert sent_tool_responses[0].name == "get_safety_status"
    assert sent_tool_responses[0].response["result"]["mode"] == "guide"

    # Barge-in interruption clears queued playback audio immediately
    interrupt_msg = SimpleNamespace(
        server_content=SimpleNamespace(
            interrupted=True,
            turn_complete=False,
            model_turn=None,
            input_transcription=None,
            output_transcription=None,
        ),
        tool_call=None,
        interaction_status="IDLE",
    )
    await handle_live_message(interrupt_msg, _FakeSession(), registry, callbacks, out_stream)
    assert out_stream.is_playing is False
    assert any(st == VoiceState.IDLE for st, _ in events)


def test_daemon_voice_rest_endpoints_lifecycle(
    tmp_config_store, mock_platform, fake_vlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESKPILOT_HEADLESS", "1")
    svc = DeskPilotService(
        platform=mock_platform,
        config_store=tmp_config_store,
        audit_store=InMemoryAuditStore(),
        vlm_client=fake_vlm,
    )
    fake_backend = _FakeVoiceBackend()
    v_mgr = VoiceManager(svc, backend_factories={"gemini_live": lambda: fake_backend})
    app = create_app(service=svc, voice_manager=v_mgr)

    with TestClient(app) as client:
        caps = client.get("/api/v1/voice/capabilities")
        assert caps.status_code == 200
        assert caps.json()["tools_count"] == 15

        bad_login = client.post("/api/v1/voice/cli-login", json={"provider": "unknown"})
        assert bad_login.status_code == 400

        monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
        good_login = client.post("/api/v1/voice/cli-login", json={"provider": "codex"})
        assert good_login.status_code == 200
        assert good_login.json()["ok"] is True
        assert "codex login" in good_login.json()["message"]

        st0 = client.get("/api/v1/voice/status").json()
        assert st0["running"] is False
        assert st0["state"] == "off"

        started = client.post("/api/v1/voice/start")
        assert started.status_code == 200
        assert started.json()["running"] is True
        assert fake_backend.started is True

        ptt_on = client.post("/api/v1/voice/ptt", json={"active": True})
        assert ptt_on.status_code == 200
        assert ptt_on.json()["ptt_active"] is True
        assert ptt_on.json()["state"] == "listening"
        assert svc.companion_state().mood == CompanionMood.LISTENING

        ptt_off = client.post("/api/v1/voice/ptt", json={"active": False})
        assert ptt_off.status_code == 200
        assert ptt_off.json()["ptt_active"] is False
        assert svc.companion_state().mood == CompanionMood.IDLE

        sent = client.post("/api/v1/voice/text", json={"text": "Hello Orb"})
        assert sent.status_code == 200
        tx = sent.json()["transcript"]
        assert any(item["role"] == "assistant" and "Echo: Hello Orb" in item["text"] for item in tx)

        intr = client.post("/api/v1/voice/interrupt")
        assert intr.status_code == 200
        assert fake_backend.interrupted == 1

        stopped = client.post("/api/v1/voice/stop")
        assert stopped.status_code == 200
        assert stopped.json()["running"] is False
        assert stopped.json()["state"] == "off"


@pytest.mark.asyncio
async def test_builtin_stt_ready_and_describe_screen_optional_vlm_fallback(
    deskpilot_service: DeskPilotService,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stt_caps = STTService().detect_capabilities(VoiceConfig())
    assert stt_caps["faster_whisper_installed"] is True
    assert stt_caps["ready"] is True

    monkeypatch.setenv("DESKPILOT_DATA_DIR", str(tmp_path / "dp_data"))
    cfg_no_vlm = deskpilot_service.config.model_copy(
        update={"vlm": deskpilot_service.config.vlm.model_copy(update={"enabled": False})}
    )
    await deskpilot_service.update_config(cfg_no_vlm)
    res = await deskpilot_service.describe_screen("What is on screen?")
    assert "Active window:" in res["answer"]
    assert "latest_screen.jpg" in res["answer"]
    assert deskpilot_service.vlm.region_calls == 0

    # Even when enabled, if local VLM server raises/unreachable, it degrades gracefully instead of crashing
    cfg_vlm_on = deskpilot_service.config.model_copy(
        update={"vlm": deskpilot_service.config.vlm.model_copy(update={"enabled": True})}
    )
    await deskpilot_service.update_config(cfg_vlm_on)

    async def _boom(*_args, **_kwargs):
        raise RuntimeError("LM Studio offline")

    monkeypatch.setattr(deskpilot_service.vlm, "describe_region", _boom)
    res_fallback = await deskpilot_service.describe_screen("Read screen")
    assert "Active window:" in res_fallback["answer"]
    assert "latest_screen.jpg" in res_fallback["answer"]


@pytest.mark.asyncio
async def test_codex_cli_stdin_and_timeout_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESKPILOT_HEADLESS", "1")
    monkeypatch.setattr("deskpilot_voice.backends.cli_bridge._resolve_cli_binary", lambda p: "codex" if p == "codex" else None)

    captured_stdin: list[bytes | None] = []
    killed = {"flag": False}

    class _FakeCodexProc:
        returncode = 0

        async def communicate(self, input=None):
            captured_stdin.append(input)
            return b"Codex completed.\n", b""

        def kill(self):
            killed["flag"] = True

        async def wait(self):
            return 0

    async def _fake_exec(*_args, **_kwargs):
        return _FakeCodexProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    backend = SubscriptionCliVoiceBackend(tts=_FakeTTS())
    errors: list[str] = []
    transcripts: list[tuple[str, str]] = []
    callbacks = VoiceCallbacks(
        on_state=lambda _s, _t: None,
        on_transcript=lambda r, txt: transcripts.append((r, txt)),
        on_audio_level=lambda _lvl: None,
        on_error=lambda err: errors.append(err),
    )
    cfg = DeskPilotConfig(
        voice=VoiceConfig(enabled=True, text_only=True, backend="subscription_cli", cli_provider="codex")
    )
    await backend.start(cfg, callbacks)
    await backend.send_text("Open calculator")
    assert errors == []
    assert captured_stdin and b"User: Open calculator" in (captured_stdin[0] or b"")
    assert ("assistant", "Codex completed.") in transcripts

    # Now simulate timeout
    async def _timeout_wait_for(coro, timeout=None):
        coro.close()
        raise asyncio.TimeoutError()

    monkeypatch.setattr(asyncio, "wait_for", _timeout_wait_for)
    await backend.send_text("Hang forever")
    assert killed["flag"] is True
    assert any("timed out" in e for e in errors)
