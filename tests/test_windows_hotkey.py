from __future__ import annotations

import pytest

from deskpilot_platform.windows.input import resolve_vk_codes


def test_resolve_media_and_pause_aliases() -> None:
    assert resolve_vk_codes(["pause"]) == [0xB3]
    assert resolve_vk_codes(["media_play_pause"]) == [0xB3]
    assert resolve_vk_codes(["play_pause"]) == [0xB3]
    assert resolve_vk_codes(["pause_break"]) == [0x13]


def test_resolve_hotkey_chords_and_spacebar() -> None:
    assert resolve_vk_codes(["spacebar"]) == [0x20]
    assert resolve_vk_codes(["ctrl", "shift", "t"]) == [0x11, 0x10, ord("T")]
    assert resolve_vk_codes(["ctrl+k"]) == [0x11, ord("K")]


def test_resolve_unknown_key_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Unknown key name"):
        resolve_vk_codes(["nonexistent_key"])
