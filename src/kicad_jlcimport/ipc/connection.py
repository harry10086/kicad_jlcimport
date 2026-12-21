"""KiCad IPC API connection management."""

from __future__ import annotations

import logging
import os
import site
import sys
import threading
from typing import Any, Callable

logger = logging.getLogger(__name__)


def _ensure_user_site() -> None:
    """Ensure KiCad and Python user site-packages are in sys.path."""
    candidates = []
    try:
        user_site = site.getusersitepackages()
        if user_site:
            candidates.append(user_site)
    except Exception:
        pass

    home = os.path.expanduser("~")
    candidates.extend(
        [
            os.path.join(home, "Documents", "KiCad", "10.0", "3rdparty", "Python311", "site-packages"),
            os.path.join(home, "Documents", "KiCad", "9.0", "3rdparty", "Python311", "site-packages"),
            os.path.join(home, "AppData", "Roaming", "Python", "Python311", "site-packages"),
        ]
    )
    for p in candidates:
        if os.path.isdir(p) and p not in sys.path:
            sys.path.append(p)


_ensure_user_site()

# Check kipy availability
try:
    import kipy
    from kipy import KiCad
    from kipy.client import ApiError
    from kipy.proto.common.types import DocumentType

    KIPY_AVAILABLE = True
except ImportError:
    kipy = None
    KiCad = None
    ApiError = Exception
    DocumentType = None
    KIPY_AVAILABLE = False


def try_install_kipy() -> tuple[bool, str]:
    """Attempt to install kicad-python into user site-packages using pip."""
    import subprocess

    cmd = [sys.executable, "-m", "pip", "install", "--user", "kicad-python"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            return False, f"安装失败: {proc.stderr or proc.stdout}"
        _ensure_user_site()
        global kipy, KiCad, ApiError, DocumentType, KIPY_AVAILABLE
        try:
            import kipy as _k
            from kipy import KiCad as _KC
            from kipy.client import ApiError as _AE
            from kipy.proto.common.types import DocumentType as _DT

            kipy, KiCad, ApiError, DocumentType, KIPY_AVAILABLE = _k, _KC, _AE, _DT, True
            return True, "kicad-python 安装成功！"
        except ImportError as imp_err:
            return False, f"安装完成但导入失败: {imp_err}"
    except Exception as e:
        return False, f"安装执行异常: {e}"


class KiCadIPCConnection:
    """Manages connection to the running KiCad IPC API server."""

    def __init__(self, socket_path: str | None = None):
        self._socket_path = socket_path
        self._kicad: Any | None = None
        self._connected = False
        self._lock = threading.RLock()
        self._listeners: list[Callable[[bool, str], None]] = []

    @property
    def is_library_available(self) -> bool:
        """True if kicad-python (kipy) library is installed and importable."""
        return KIPY_AVAILABLE

    @property
    def is_connected(self) -> bool:
        return self._connected and self._kicad is not None

    def add_listener(self, listener: Callable[[bool, str], None]) -> None:
        """Register a callback (connected: bool, message: str) for connection changes."""
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[bool, str], None]) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def _notify(self, connected: bool, message: str) -> None:
        for listener in list(self._listeners):
            try:
                listener(connected, message)
            except Exception as e:
                logger.debug("Error in IPC connection listener: %s", e)

    def connect(self) -> tuple[bool, str]:
        """Attempt to connect to KiCad IPC server.

        Returns (success: bool, status_message: str).
        """
        if not KIPY_AVAILABLE:
            self._connected = False
            msg = "kicad-python library not available"
            self._notify(False, msg)
            return False, msg

        with self._lock:
            try:
                client = KiCad(socket_path=self._socket_path, timeout_ms=4000)
                client.ping()
                version = client.get_version()
                self._kicad = client
                self._connected = True
                msg = f"Connected to KiCad {version.major}.{version.minor}"
                self._notify(True, msg)
                return True, msg
            except Exception as e:
                self._kicad = None
                self._connected = False
                msg = f"Not connected to KiCad: {e}"
                self._notify(False, msg)
                return False, msg

    def check_connection(self) -> bool:
        """Quickly check if the existing connection is still alive."""
        if not self._connected or self._kicad is None:
            return False
        try:
            self._kicad.ping()
            return True
        except Exception:
            self.disconnect()
            return False

    def disconnect(self) -> None:
        """Disconnect and cleanly close the IPC connection socket."""
        with self._lock:
            if self._kicad and hasattr(self._kicad, "_client") and hasattr(self._kicad._client, "_conn"):
                try:
                    self._kicad._client._conn.close()
                except Exception:
                    pass
            self._kicad = None
            self._connected = False
            self._notify(False, "Disconnected")

    def get_kicad(self) -> Any | None:
        """Return the connected KiCad instance if available, auto-reconnecting on drop."""
        with self._lock:
            if not self._connected or self._kicad is None:
                self.connect()
            else:
                try:
                    self._kicad.ping()
                except Exception:
                    logger.debug("IPC ping failed, auto-reconnecting...")
                    self.disconnect()
                    self.connect()
            return self._kicad if self._connected else None

    def get_open_board(self) -> Any | None:
        """Return the open Board instance or None."""
        k = self.get_kicad()
        if not k:
            return None
        try:
            return k.get_board()
        except Exception as e:
            logger.debug("Failed to get open board: %s", e)
            self.disconnect()
            return None

    def get_open_schematic(self) -> Any | None:
        """Return the open Schematic instance or document descriptor."""
        k = self.get_kicad()
        if not k:
            return None
        try:
            if hasattr(k, "get_schematic"):
                return k.get_schematic()
            if DocumentType is not None:
                docs = k.get_open_documents(DocumentType.DOCTYPE_SCHEMATIC)
                if docs:
                    try:
                        from kipy.schematic import Schematic

                        return Schematic(k._client, docs[0])
                    except Exception:
                        return docs[0]
        except Exception as e:
            logger.debug("Failed to get open schematic: %s", e)
            self.disconnect()
            return None

    def run_action(self, action_name: str) -> bool:
        """Run a KiCad TOOL_ACTION via IPC."""
        k = self.get_kicad()
        if not k:
            return False
        try:
            k.run_action(action_name)
            return True
        except Exception as e:
            logger.warning("Failed to run action %s: %s", action_name, e)
            return False


_GLOBAL_IPC_CONNECTION: KiCadIPCConnection | None = None
_IPC_LOCK = threading.RLock()


def get_ipc_connection() -> KiCadIPCConnection:
    """Get or create the global KiCad IPC connection singleton."""
    global _GLOBAL_IPC_CONNECTION
    with _IPC_LOCK:
        if _GLOBAL_IPC_CONNECTION is None:
            _GLOBAL_IPC_CONNECTION = KiCadIPCConnection()
        return _GLOBAL_IPC_CONNECTION


def get_active_project_dir() -> str:
    """Detect the currently active KiCad project directory via IPC."""
    conn = get_ipc_connection()
    k = conn.get_kicad()
    if not k:
        return ""
    try:
        b = conn.get_open_board()
        if b and hasattr(b, "document") and hasattr(b.document, "project") and b.document.project.path:
            return b.document.project.path
        if DocumentType is not None:
            docs = k.get_open_documents(DocumentType.DOCTYPE_SCHEMATIC)
            if docs and hasattr(docs[0], "project") and docs[0].project.path:
                return docs[0].project.path
    except Exception as e:
        logger.debug("Failed detecting active project dir via IPC: %s", e)
    return ""


def raise_kicad_window(target: str = "pcb") -> bool:
    """Bring target KiCad editor window (pcb or sch) to the foreground reliably."""
    # 1. wxWidgets in-process search
    try:
        import wx

        name = "PcbFrame" if target == "pcb" else "SchematicFrame"
        frame = wx.FindWindowByName(name)
        if frame:
            if hasattr(frame, "IsIconized") and frame.IsIconized():
                frame.Iconize(False)
            frame.Raise()
            frame.SetFocus()
            return True
    except Exception:
        pass

    # 2. Windows Win32 native foreground activation (with ThreadInput attachment & Alt trick)
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            match_kws = ["pcb", "pcbnew"] if target == "pcb" else ["schematic", "eeschema", "原理图"]
            target_hwnd = None

            def enum_cb(hwnd, _):
                nonlocal target_hwnd
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    t = buff.value.lower()
                    if any(k in t for k in match_kws):
                        target_hwnd = hwnd
                        return False
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

            if target_hwnd:
                fore_hwnd = user32.GetForegroundWindow()
                cur_thread_id = kernel32.GetCurrentThreadId()
                target_thread_id = user32.GetWindowThreadProcessId(target_hwnd, None)
                fore_thread_id = user32.GetWindowThreadProcessId(fore_hwnd, None) if fore_hwnd else 0

                if target_thread_id != cur_thread_id:
                    user32.AttachThreadInput(cur_thread_id, target_thread_id, True)
                if fore_thread_id and fore_thread_id != cur_thread_id:
                    user32.AttachThreadInput(fore_thread_id, target_thread_id, True)

                # Simulate Alt key to break UIPI foreground lock
                VK_MENU = 0x12
                user32.keybd_event(VK_MENU, 0, 0, 0)
                user32.keybd_event(VK_MENU, 0, 2, 0)

                user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE
                user32.BringWindowToTop(target_hwnd)
                user32.SetForegroundWindow(target_hwnd)

                if target_thread_id != cur_thread_id:
                    user32.AttachThreadInput(cur_thread_id, target_thread_id, False)
                if fore_thread_id and fore_thread_id != cur_thread_id:
                    user32.AttachThreadInput(fore_thread_id, target_thread_id, False)
                return True
        except Exception as e:
            logger.debug("Win32 raise_kicad_window error: %s", e)

    return False

