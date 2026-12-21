"""Global hotkey registration and handler for JLCImport 2.0."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import platform
import threading
from typing import Callable

logger = logging.getLogger(__name__)


class GlobalHotkeyManager:
    """Manages global keyboard shortcut to bring JLCImport window to front.

    Default hotkey: Alt + Shift + J (or custom modifiers/keys).
    """

    # Windows virtual keycodes and modifiers
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_WIN = 0x0008
    MOD_NOREPEAT = 0x4000

    def __init__(self, callback: Callable[[], None]):
        self._callback = callback
        self._thread: threading.Thread | None = None
        self._running = False
        self._hotkey_id = 9001
        self._is_windows = platform.system() == "Windows"

    def start(self, modifiers: int = 0x0001 | 0x0004, vk_code: int = ord("J")) -> bool:
        """Start listening for global hotkey (default: Alt + Shift + J)."""
        if not self._is_windows:
            logger.debug("Global hotkey via Win32 API only available on Windows")
            return False

        if self._running:
            return True

        self._running = True
        self._thread = threading.Thread(
            target=self._msg_loop,
            args=(modifiers, vk_code),
            daemon=True,
            name="JLCImportHotkeyThread",
        )
        self._thread.start()
        return True

    def stop(self):
        """Stop listening and unregister hotkey."""
        self._running = False

    def _msg_loop(self, modifiers: int, vk_code: int):
        user32 = ctypes.windll.user32
        registered_ids = []

        # Register primary (Alt + Shift + J) and secondary (Ctrl + Alt + J)
        combos = [
            (self._hotkey_id, modifiers, vk_code),
            (self._hotkey_id + 1, self.MOD_CONTROL | self.MOD_ALT, vk_code),
        ]

        for hid, mods, vk in combos:
            reg_ok = user32.RegisterHotKey(None, hid, mods | self.MOD_NOREPEAT, vk)
            if not reg_ok:
                reg_ok = user32.RegisterHotKey(None, hid, mods, vk)
            if reg_ok:
                registered_ids.append(hid)

        if not registered_ids:
            logger.warning("Failed to register any global hotkeys")
            return

        try:
            msg = ctypes.wintypes.MSG()
            while self._running:
                if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):  # PM_REMOVE = 1
                    if msg.message == 0x0312:  # WM_HOTKEY
                        if msg.wParam in registered_ids:
                            try:
                                self._callback()
                            except Exception as e:
                                logger.debug("Hotkey callback error: %s", e)
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
                else:
                    ctypes.windll.kernel32.Sleep(50)
        finally:
            for hid in registered_ids:
                user32.UnregisterHotKey(None, hid)
