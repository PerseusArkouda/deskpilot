from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any

from deskpilot_core.config import DeskPilotConfig, VoiceConfig
from deskpilot_core.models import VoiceState
from deskpilot_voice.audio import AudioInputStream
from deskpilot_voice.backends.base import VoiceCallbacks
from deskpilot_voice.stt import STTService
from deskpilot_voice.tools import DEFAULT_VOICE_SYSTEM_PROMPT
from deskpilot_voice.tts import TTSService

logger = logging.getLogger("deskpilot.voice.cli_bridge")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

_TOKENS_RE = re.compile(r"tokens used\s+([0-9,]+)", re.IGNORECASE)

CLI_USAGE_STATS: dict[str, Any] = {
    "codex_calls": 0,
    "codex_tokens": 0,
    "codex_total_s": 0.0,
    "codex_last_s": 0.0,
    "codex_last_tokens": 0,
}


def record_codex_usage(stderr_text: str, duration_s: float) -> int:
    m = _TOKENS_RE.search(stderr_text or "")
    tokens = int(m.group(1).replace(",", "")) if m else 0
    CLI_USAGE_STATS["codex_calls"] += 1
    CLI_USAGE_STATS["codex_tokens"] += tokens
    CLI_USAGE_STATS["codex_total_s"] = round(CLI_USAGE_STATS["codex_total_s"] + duration_s, 2)
    CLI_USAGE_STATS["codex_last_s"] = round(duration_s, 2)
    CLI_USAGE_STATS["codex_last_tokens"] = tokens
    return tokens



def _resolve_cli_binary(binary: str) -> str | None:
    """Resolve CLI executable on PATH or known default install locations."""
    found = shutil.which(binary)
    if found:
        return found
    if binary == "agy":
        candidates = []
        if sys.platform == "win32":
            local_app = os.environ.get("LOCALAPPDATA", "")
            if local_app:
                candidates.append(Path(local_app) / "agy" / "bin" / "agy.exe")
        else:
            candidates.append(Path.home() / ".local" / "bin" / "agy")
        for cand in candidates:
            if cand.is_file():
                return str(cand)
    return None


_AUTH_CACHE: dict[str, tuple[float, bool | None, str]] = {}


def _check_cli_auth_status(
    cli_id: str, binary: str, force_refresh: bool = False
) -> tuple[bool | None, str]:
    """Query the installed CLI's official login status without touching user credentials."""
    if os.environ.get("DESKPILOT_HEADLESS") == "1":
        return None, ""
    now = time.monotonic()
    if not force_refresh and cli_id in _AUTH_CACHE:
        ts, cached_ok, cached_msg = _AUTH_CACHE[cli_id]
        if (now - ts) < 15.0:
            return cached_ok, cached_msg

    signed_in: bool | None = None
    detail = ""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        if cli_id == "agy":
            proc = subprocess.run(
                [binary, "login", "--status"],
                capture_output=True,
                text=True,
                timeout=4.0,
                creationflags=creationflags,
            )
            signed_in = proc.returncode == 0
            out = (proc.stdout or proc.stderr or "").strip()
            detail = out.splitlines()[0][:80] if out else ("Signed in" if signed_in else "Not signed in")
        elif cli_id == "codex":
            proc = subprocess.run(
                [binary, "login", "status"],
                capture_output=True,
                text=True,
                timeout=4.0,
                creationflags=creationflags,
            )
            signed_in = proc.returncode == 0
            out = (proc.stdout or proc.stderr or "").strip()
            detail = out.splitlines()[0][:80] if out else ("Logged in" if signed_in else "Not logged in")
        elif cli_id == "claude":
            if (Path.home() / ".claude" / ".credentials.json").is_file() or (
                Path.home() / ".claude.json"
            ).is_file():
                signed_in = True
                detail = "Credentials found"
    except Exception:
        signed_in = None
        detail = ""

    _AUTH_CACHE[cli_id] = (now, signed_in, detail)
    return signed_in, detail



_MODELS_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}


def _discover_cli_models(
    cli_id: str, binary: str, force_refresh: bool = False
) -> list[dict[str, str]]:
    """Dynamically read available models from each installed CLI or its local cache."""
    if os.environ.get("DESKPILOT_HEADLESS") == "1":
        return []
    now = time.monotonic()
    if not force_refresh and cli_id in _MODELS_CACHE:
        ts, cached = _MODELS_CACHE[cli_id]
        if (now - ts) < 30.0:
            return cached

    models: list[dict[str, str]] = []
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        if cli_id == "agy":
            proc = subprocess.run(
                [binary, "models"],
                capture_output=True,
                text=True,
                timeout=5.0,
                creationflags=creationflags,
            )
            if proc.returncode == 0:
                for raw_line in (proc.stdout or "").splitlines():
                    line = _ANSI_RE.sub("", raw_line).strip()
                    if not line:
                        continue
                    parts = re.split(r"\s{2,}", line, maxsplit=1)
                    mid = parts[0].strip()
                    mname = parts[1].strip() if len(parts) > 1 else mid
                    if mid and not mid.startswith("-"):
                        models.append({"id": mid, "name": mname})
        elif cli_id == "codex":
            import json as _json

            cache_path = Path.home() / ".codex" / "models_cache.json"
            if cache_path.is_file():
                data = _json.loads(cache_path.read_text(encoding="utf-8"))
                for item in data.get("models", []):
                    slug = str(item.get("slug") or "").strip()
                    if slug:
                        models.append(
                            {"id": slug, "name": str(item.get("display_name") or slug)}
                        )
        elif cli_id == "claude":
            models = [
                {"id": "sonnet", "name": "Claude Sonnet"},
                {"id": "opus", "name": "Claude Opus"},
                {"id": "haiku", "name": "Claude Haiku"},
            ]
    except Exception:
        models = []

    _MODELS_CACHE[cli_id] = (now, models)
    return models


def detect_installed_clis(force_refresh: bool = False) -> list[dict[str, Any]]:
    """Inspect PATH and default locations for official subscription-backed AI CLIs."""
    agy_install = (
        "irm https://antigravity.google/cli/install.ps1 | iex"
        if sys.platform == "win32"
        else "curl -fsSL https://antigravity.google/cli/install.sh | bash"
    )
    specs = [
        (
            "agy",
            "Antigravity CLI (Google Free / Pro / Ultra)",
            agy_install,
            "agy login",
            "Shares your local Antigravity App Google login automatically, or sign in via 'agy login'.",
        ),
        (
            "claude",
            "Claude Code CLI (Claude Pro / Max)",
            "npm install -g @anthropic-ai/claude-code && claude",
            "claude",
            "Sign in with your Claude Pro/Max subscription.",
        ),
        (
            "codex",
            "OpenAI Codex CLI (ChatGPT Plus / Pro)",
            "npm install -g @openai/codex && codex login",
            "codex login",
            "Sign in with your ChatGPT Plus/Pro account via `codex login`.",
        ),
    ]
    out: list[dict[str, Any]] = []
    for binary, label, install_hint, login_hint, auth_note in specs:
        resolved = _resolve_cli_binary(binary)
        signed_in, auth_status = (
            _check_cli_auth_status(binary, resolved, force_refresh=force_refresh)
            if resolved
            else (None, "")
        )
        out.append(
            {
                "id": binary,
                "name": label,
                "installed": bool(resolved),
                "path": resolved or "",
                "install_hint": install_hint,
                "login_hint": login_hint,
                "auth_note": auth_note,
                "signed_in": signed_in,
                "auth_status": auth_status,
                "models": _discover_cli_models(binary, resolved, force_refresh=force_refresh) if resolved else [],
            }
        )
    return out


_LOGIN_SUBCOMMANDS: dict[str, list[str]] = {
    "agy": ["login"],
    "claude": [],
    "codex": ["login"],
}


def launch_cli_login(provider: str) -> tuple[bool, str]:
    """Open an interactive terminal running the selected CLI's official login command."""
    key = (provider or "").strip().lower()
    if key not in _LOGIN_SUBCOMMANDS:
        return False, f"Unsupported CLI provider: {provider}"

    binary = _resolve_cli_binary(key)
    if not binary:
        return False, f"'{key}' CLI was not found on PATH. Install it first."

    args = _LOGIN_SUBCOMMANDS[key]
    cmd_str = " ".join([key, *args])
    if os.environ.get("DESKPILOT_HEADLESS") == "1":
        return True, f"Headless mode: run '{cmd_str}' in your terminal to sign in."

    try:
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen(["cmd.exe", "/k", binary, *args], creationflags=creationflags)
        elif sys.platform == "darwin":
            subprocess.Popen(
                [
                    "osascript",
                    "-e",
                    f'tell application "Terminal" to do script "{cmd_str}"',
                    "-e",
                    'tell application "Terminal" to activate',
                ]
            )
        else:
            launched = False
            for term, extra in (
                ("x-terminal-emulator", ["-e", binary, *args]),
                ("gnome-terminal", ["--", binary, *args]),
                ("konsole", ["-e", binary, *args]),
                ("xterm", ["-e", cmd_str]),
            ):
                if shutil.which(term):
                    subprocess.Popen([term, *extra])
                    launched = True
                    break
            if not launched:
                return False, f"No terminal emulator found; run '{cmd_str}' manually."
    except Exception as exc:
        return False, f"Failed to launch login terminal for {key}: {exc}"

    return True, f"Opened terminal to sign in with '{cmd_str}'."


def _format_history(history: list[tuple[str, str]] | None) -> str:
    if not history:
        return ""
    lines = ["[Recent Conversation]"]
    for user_msg, reply in history[-6:]:
        lines.append(f"User: {user_msg}")
        lines.append(f"Assistant: {reply}")
    return "\n".join(lines) + "\n\n"


def build_cli_command(
    config: VoiceConfig, prompt: str, history: list[tuple[str, str]] | None = None
) -> list[str]:
    """Construct the argv list for the selected official subscription CLI (never shell=True)."""
    provider = config.cli_provider
    sys_prompt = (config.system_prompt or "").strip() or DEFAULT_VOICE_SYSTEM_PROMPT
    hist_txt = _format_history(history)
    if provider == "custom":
        parts = shlex.split(config.cli_custom_command or "")
        if not parts:
            raise RuntimeError("Custom CLI command is empty.")
        if any("{prompt}" in p for p in parts):
            return [p.replace("{prompt}", prompt) for p in parts]
        return [*parts, prompt]

    binary = _resolve_cli_binary(provider) or provider
    model = (getattr(config, "cli_model", "") or "").strip()
    full_prompt = f"[System Instructions]\n{sys_prompt}\n\n{hist_txt}User: {prompt}"
    if provider == "agy":
        cmd = [
            binary,
            "-p",
            full_prompt,
            "--output-format",
            "text",
            "--settings",
            '{"permissions":{"allow":["mcp(deskpilot/*)"]}}',
        ]
        if model:
            cmd.extend(["--model", model])
        return cmd
    if provider == "claude":
        cmd = [
            binary,
            "-p",
            f"{hist_txt}User: {prompt}" if hist_txt else prompt,
            "--output-format",
            "text",
            "--allowedTools",
            "mcp__deskpilot__*",
            "--append-system-prompt",
            sys_prompt,
        ]
        if model:
            cmd.extend(["--model", model])
        return cmd
    if provider == "codex":
        effort = (getattr(config, "cli_reasoning_effort", "low") or "low").strip().lower()
        cmd = [binary, "exec", "--skip-git-repo-check"]
        if effort in ("low", "medium", "high"):
            cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
        if model:
            cmd.extend(["-m", model])
        cmd.append("-")
        return cmd
    raise RuntimeError(f"Unsupported CLI provider: {provider}")


class SubscriptionCliVoiceBackend:
    """Routes spoken requests through installed official subscription CLIs + Local STT & TTS."""

    name = "subscription_cli"

    def __init__(self, stt: STTService | None = None, tts: TTSService | None = None) -> None:
        self._stt = stt or STTService()
        self._tts = tts or TTSService()
        self._config: DeskPilotConfig | None = None
        self._callbacks: VoiceCallbacks | None = None
        self._mic: AudioInputStream | None = None
        self._pcm_buf = bytearray()
        self._listening = False
        self._proc: asyncio.subprocess.Process | None = None
        self._history: list[tuple[str, str]] = []

    async def start(self, config: DeskPilotConfig, callbacks: VoiceCallbacks) -> None:
        self._config = config
        self._callbacks = callbacks
        if not getattr(config.voice, "text_only", False):
            try:
                self._mic = AudioInputStream(
                    on_chunk=self._on_mic_chunk,
                    device=config.voice.input_device,
                    sample_rate=16000,
                    blocksize=1600,
                )
                self._mic.start()
            except Exception as exc:
                logger.warning("Audio input unavailable; continuing in text-only mode: %s", exc)
                self._mic = None
        mode_tag = "text-only" if getattr(config.voice, "text_only", False) else "ready"
        callbacks.on_state(VoiceState.IDLE, f"CLI {mode_tag} ({config.voice.cli_provider})")

    def _on_mic_chunk(self, chunk: bytes, level: float) -> None:
        if not self._listening or not self._callbacks:
            return
        self._pcm_buf.extend(chunk)
        self._callbacks.on_audio_level(level)

    async def stop(self) -> None:
        self._listening = False
        self._history.clear()
        if self._mic:
            self._mic.stop()
            self._mic = None
        await self.interrupt()

    async def start_listening(self) -> None:
        await self.interrupt()
        self._pcm_buf.clear()
        self._listening = True
        if self._callbacks:
            self._callbacks.on_state(VoiceState.LISTENING, "Listening...")

    async def stop_listening(self) -> None:
        self._listening = False
        if self._config is None or self._callbacks is None:
            return
        self._callbacks.on_audio_level(0.0)
        raw = bytes(self._pcm_buf)
        self._pcm_buf.clear()
        if len(raw) < 640:
            self._callbacks.on_state(VoiceState.IDLE, "Ready")
            return

        self._callbacks.on_state(VoiceState.THINKING, "Transcribing...")
        try:
            text = await self._stt.transcribe_pcm16(raw, self._config.voice)
        except Exception as exc:
            self._callbacks.on_error(str(exc))
            self._callbacks.on_state(VoiceState.ERROR, "STT error")
            return

        if not text:
            self._callbacks.on_state(VoiceState.IDLE, "Ready")
            return
        await self.send_text(text)

    async def send_text(self, text: str) -> None:
        if self._config is None or self._callbacks is None:
            return
        cleaned = text.strip()
        if not cleaned:
            return
        vcfg = self._config.voice
        self._callbacks.on_transcript("user", cleaned)
        self._callbacks.on_state(VoiceState.THINKING, f"Asking {vcfg.cli_provider}...")

        try:
            cmd = build_cli_command(vcfg, cleaned, history=self._history)
            if vcfg.cli_provider != "custom" and _resolve_cli_binary(vcfg.cli_provider) is None:
                # Allow mocked tests where build_cli_command target may still be invoked directly
                if os.path.basename(cmd[0]) == vcfg.cli_provider and not _resolve_cli_binary(cmd[0]):
                    raise RuntimeError(
                        f"'{vcfg.cli_provider}' CLI was not found on PATH. Install and sign in first."
                    )

            use_stdin = vcfg.cli_provider == "codex"
            stdin_payload: bytes | None = None
            if use_stdin:
                sys_prompt = (vcfg.system_prompt or "").strip() or DEFAULT_VOICE_SYSTEM_PROMPT
                mcp_rules = (
                    "RULES: Exclusively use the deskpilot MCP tools for all screen perception "
                    "and desktop/browser actions. NEVER use built-in shell, PowerShell, cmd, "
                    "or browser tools."
                )
                safety_rules = (self._config.safety.custom_safety_rules or "").strip()
                extra = f"\n\n{mcp_rules}"
                if safety_rules:
                    extra += f"\nUSER SAFETY RULES: {safety_rules}"
                hist_txt = _format_history(self._history)
                stdin_payload = f"[System Instructions]\n{sys_prompt}{extra}\n\n{hist_txt}User: {cleaned}\n".encode("utf-8")
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE if use_stdin else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._proc = proc
            raw_timeout = float(vcfg.cli_timeout_s or 90.0)
            if raw_timeout <= 45.0:
                raw_timeout = 90.0
            timeout_s = max(5.0, raw_timeout)
            communicate = (
                proc.communicate(input=stdin_payload)
                if use_stdin
                else proc.communicate()
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    communicate,
                    timeout=timeout_s,
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                raise RuntimeError(f"'{vcfg.cli_provider}' CLI timed out after {int(timeout_s)}s.")
            self._proc = None
            out_txt = _ANSI_RE.sub("", stdout_b.decode("utf-8", errors="replace")).strip()
            err_txt = _ANSI_RE.sub("", stderr_b.decode("utf-8", errors="replace")).strip()
            if proc.returncode != 0:
                detail = err_txt or out_txt or f"CLI exited with code {proc.returncode}"
                low = detail.lower()
                if any(
                    tok in low
                    for tok in ("auth method", "not logged in", "login", "no longer supported", "unauthorized")
                ):
                    detail = (
                        f"{detail}\n\nTip: Click 'Sign in' in the Voice Companion tab, "
                        "or switch to Gemini 3.8 Live / Local Offline."
                    )
                raise RuntimeError(detail)
            reply = out_txt or err_txt or "Done."
        except Exception as exc:
            self._proc = None
            msg = str(exc)
            self._callbacks.on_error(msg)
            self._callbacks.on_state(VoiceState.ERROR, "CLI error")
            return

        self._callbacks.on_transcript("assistant", reply)
        self._history.append((cleaned, reply))
        del self._history[:-3]
        if getattr(vcfg, "text_only", False):
            self._callbacks.on_audio_level(0.0)
            self._callbacks.on_state(VoiceState.IDLE, f"CLI text-only ({vcfg.cli_provider})")
            return
        self._callbacks.on_state(VoiceState.SPEAKING, "Speaking...")
        try:
            await self._tts.speak(reply, vcfg, on_level=self._callbacks.on_audio_level)
        finally:
            self._callbacks.on_audio_level(0.0)
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass
            self._callbacks.on_state(VoiceState.IDLE, "Done — Ready")

    async def interrupt(self) -> None:
        await self._tts.stop()
        proc = self._proc
        self._proc = None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except Exception:
                pass
        if self._callbacks:
            self._callbacks.on_audio_level(0.0)
            self._callbacks.on_state(VoiceState.IDLE, "Ready")
