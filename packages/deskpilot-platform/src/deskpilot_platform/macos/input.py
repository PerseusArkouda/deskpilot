from __future__ import annotations

import asyncio
import time

from deskpilot_core.models import ActionType


class MacInputExecutor:
    """macOS input executor via pynput (with Quartz CGEvent compatibility)."""

    def _execute_sync(
        self,
        action: ActionType,
        x: int | None,
        y: int | None,
        to_x: int | None,
        to_y: int | None,
        text: str | None,
        keys: list[str] | None,
        delta_y: int,
    ) -> None:
        from pynput import keyboard, mouse

        m = mouse.Controller()
        k = keyboard.Controller()

        if x is not None and y is not None and action in (
            ActionType.MOVE,
            ActionType.CLICK,
            ActionType.DOUBLE_CLICK,
            ActionType.RIGHT_CLICK,
            ActionType.SCROLL,
            ActionType.TYPE,
        ):
            m.position = (x, y)
            time.sleep(0.02)

        if action == ActionType.DRAG and x is not None and y is not None and to_x is not None and to_y is not None:
            m.press(mouse.Button.left)
            time.sleep(0.03)
            m.position = (to_x, to_y)
            time.sleep(0.03)
            m.release(mouse.Button.left)
        elif action == ActionType.CLICK:
            m.click(mouse.Button.left, 1)
        elif action == ActionType.DOUBLE_CLICK:
            m.click(mouse.Button.left, 2)
        elif action == ActionType.RIGHT_CLICK:
            m.click(mouse.Button.right, 1)
        elif action == ActionType.SCROLL:
            m.scroll(0, delta_y or -3)
        elif action == ActionType.TYPE and text:
            if x is not None and y is not None:
                m.click(mouse.Button.left, 1)
                time.sleep(0.04)
            k.type(text)
        elif action == ActionType.HOTKEY and keys:
            key_objs = [getattr(keyboard.Key, name.lower(), name) for name in keys]
            for ko in key_objs:
                k.press(ko)
            for ko in reversed(key_objs):
                k.release(ko)

    async def execute(
        self,
        action: ActionType,
        x: int | None = None,
        y: int | None = None,
        to_x: int | None = None,
        to_y: int | None = None,
        text: str | None = None,
        keys: list[str] | None = None,
        delta_y: int = 0,
    ) -> None:
        await asyncio.to_thread(self._execute_sync, action, x, y, to_x, to_y, text, keys, delta_y)
