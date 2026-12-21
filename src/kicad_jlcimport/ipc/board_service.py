"""PCB Editor IPC service for component placement and interactive cursor attachment."""

from __future__ import annotations

import logging
import os
import re
import time
import uuid
from typing import Tuple

from .connection import get_ipc_connection, raise_kicad_window

logger = logging.getLogger(__name__)


def _find_footprint_file(lib_name: str, footprint_name: str, lib_dir: str = "") -> Tuple[str, str]:
    """Find the .kicad_mod file and its parent .pretty directory across all candidate paths."""
    candidates_dirs = []
    if lib_dir:
        candidates_dirs.append(lib_dir)

    try:
        from ..kicad.library import get_global_lib_dir, load_config

        cfg = load_config()
        g_dir = cfg.get("global_lib_dir", "")
        if g_dir:
            candidates_dirs.append(g_dir)
        d_dir = get_global_lib_dir()
        if d_dir:
            candidates_dirs.append(d_dir)
    except Exception:
        pass

    candidates_dirs.extend([
        r"D:\Libraries\JLC",
        os.path.expanduser(r"~\Documents\KiCad\libraries"),
    ])

    env_dir = os.environ.get("KICAD_JLC_DIR", "")
    if env_dir:
        candidates_dirs.append(env_dir)

    for base in candidates_dirs:
        if not base or not os.path.isdir(base):
            continue

        # 1. Direct check in {lib_name}.pretty
        p1 = os.path.join(base, f"{lib_name}.pretty", f"{footprint_name}.kicad_mod")
        if os.path.isfile(p1):
            return p1, os.path.dirname(p1)

        # 2. Check directly in base
        p2 = os.path.join(base, f"{footprint_name}.kicad_mod")
        if os.path.isfile(p2):
            return p2, base

        # 3. Check all subdirectories ending with .pretty
        try:
            for entry in os.scandir(base):
                if entry.is_dir() and entry.name.endswith(".pretty"):
                    p3 = os.path.join(entry.path, f"{footprint_name}.kicad_mod")
                    if os.path.isfile(p3):
                        return p3, entry.path
        except Exception:
            pass

    # 4. Search KiCad configured footprint libraries (e.g. official Resistor_SMD, Package_QFP, etc.)
    try:
        from ..kicad.library import _iter_footprint_libraries

        for name_lib, path_lib in _iter_footprint_libraries(lib_dir):
            if name_lib == lib_name:
                p4 = os.path.join(path_lib, f"{footprint_name}.kicad_mod")
                if os.path.isfile(p4):
                    return p4, path_lib
    except Exception:
        pass

    return "", ""


def _build_pcb_footprint_clipboard_sexpr(mod_content: str, full_ref: str) -> str:
    """Convert a .kicad_mod file body into a KiCad Pcbnew clipboard (footprint ...) block.

    KiCad 8/9/10 Pcbnew paste expects a top-level ``(footprint "lib:name" ...)``
    instance with ``(at 0 0)`` and without standalone library file header tokens
    like ``(version ...)`` or ``(generator ...)`` or an outer ``(kicad_pcb ...)`` wrapper.
    """
    text = mod_content.strip()
    if not text.startswith("(footprint"):
        return text

    # Replace footprint name with full lib:name reference
    text = re.sub(r'^\(footprint\s+"[^"]*"', f'(footprint "{full_ref}"', text, count=1)

    # Strip library-only header lines inside (footprint ...)
    text = re.sub(r"^\s*\(version\s+[^\)]+\)\r?\n?", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\(generator(?:_version)?\s+[^\)]+\)\r?\n?", "", text, flags=re.MULTILINE)

    # Ensure top-level (at 0 0) and (uuid ...) exist right after (layer ...)
    if not re.search(r"^\s*\(at\s+", text, flags=re.MULTILINE):
        text = re.sub(
            r'(\(layer\s+"[^"]+"\))',
            rf'\1\n\t(uuid "{uuid.uuid4()}")\n\t(at 0 0)',
            text,
            count=1,
        )

    return text


def _set_clipboard_pcb_data(sexpr: str) -> bool:
    """Safely put text onto Windows / wxWidgets system clipboard with fallback."""
    # 1. wxWidgets clipboard attempt
    try:
        import wx

        if wx.TheClipboard.Open():
            try:
                wx.TheClipboard.Clear()
                wx.TheClipboard.SetData(wx.TextDataObject(sexpr))
                wx.TheClipboard.Flush()
                return True
            finally:
                wx.TheClipboard.Close()
    except Exception:
        pass

    # 2. Win32 native clipboard fallback (64-bit safe) with retry
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL

        for _ in range(10):
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    u16 = sexpr.encode("utf-16-le") + b"\x00\x00"
                    GMEM_MOVEABLE = 0x0002
                    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(u16))
                    if h_mem:
                        p_mem = kernel32.GlobalLock(h_mem)
                        if p_mem:
                            ctypes.memmove(p_mem, u16, len(u16))
                            kernel32.GlobalUnlock(h_mem)
                            CF_UNICODETEXT = 13
                            user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                            return True
                finally:
                    user32.CloseClipboard()
            time.sleep(0.05)
    except Exception:
        pass

    return False


def _trigger_pcb_paste() -> None:
    """Send 'Ctrl+V' key to the active window to trigger PCB paste & cursor attachment."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        VK_CONTROL = 0x11
        VK_V = 0x56

        # Key down: Ctrl, V
        user32.keybd_event(VK_CONTROL, 0, 0, 0)
        user32.keybd_event(VK_V, 0, 0, 0)
        # Key up: V, Ctrl
        user32.keybd_event(VK_V, 0, 2, 0)
        user32.keybd_event(VK_CONTROL, 0, 2, 0)
    except Exception:
        pass


def place_footprint_interactive(
    lib_name: str,
    footprint_name: str,
    pos_mm: Tuple[float, float] = (0.0, 0.0),
    footprint_obj: object | None = None,
    lib_dir: str = "",
) -> Tuple[bool, str]:
    """Inject a footprint into the active KiCad PCB and attach to cursor.

    Supports in-process pcbnew loading (centered and focused) and clipboard cursor attachment.
    """
    full_ref = f"{lib_name}:{footprint_name}"
    fp_file, pretty_path = _find_footprint_file(lib_name, footprint_name, lib_dir)

    # Prepare PCB clipboard S-expression (raw top-level (footprint ...) block)
    pcb_sexpr = ""
    if fp_file and os.path.isfile(fp_file):
        try:
            with open(fp_file, encoding="utf-8", errors="replace") as f:
                mod_content = f.read().strip()
            pcb_sexpr = _build_pcb_footprint_clipboard_sexpr(mod_content, full_ref)
        except Exception as read_err:
            logger.debug("Failed reading .kicad_mod file: %s", read_err)

    # 1. In-process placement when running inside KiCad with pcbnew module available
    try:
        import pcbnew

        current_board = pcbnew.GetBoard()
        if current_board:
            fp_loaded = None
            if pretty_path:
                try:
                    fp_loaded = pcbnew.FootprintLoad(pretty_path, footprint_name)
                except Exception as load_err:
                    logger.debug("FootprintLoad error: %s", load_err)

            if fp_loaded:
                bbox = current_board.GetBoardEdgesBoundingBox()
                if not bbox.IsValid() or bbox.GetWidth() == 0:
                    bbox = current_board.GetBoundingBox()
                if bbox.IsValid() and bbox.GetWidth() > 0:
                    center = bbox.GetCenter()
                    fp_loaded.SetPosition(center)
                else:
                    fp_loaded.SetPosition(pcbnew.VECTOR2I_MM(100, 100))

                current_board.Add(fp_loaded)
                fp_loaded.SetSelected()
                try:
                    pcbnew.FocusOnItem(fp_loaded)
                except Exception:
                    pass
                pcbnew.Refresh()

                # Also populate clipboard
                if pcb_sexpr:
                    _set_clipboard_pcb_data(pcb_sexpr)

                raise_kicad_window("pcb")
                return True, f"已将封装 {full_ref} 放置于 PCB 画布中心并高亮选中"
    except Exception as inproc_err:
        logger.debug("In-process placement error: %s", inproc_err)

    # 2. Standalone / External placement: Copy to clipboard and trigger Ctrl+V paste onto cursor
    conn = get_ipc_connection()

    if pcb_sexpr:
        _set_clipboard_pcb_data(pcb_sexpr)
        raised = raise_kicad_window("pcb")

        if raised:
            try:
                import wx

                wx.CallLater(250, _trigger_pcb_paste)
            except Exception:
                _trigger_pcb_paste()
            return (
                True,
                f"已切换至 PCB 编辑器！封装 '{full_ref}' 已挂接至光标（按鼠标左键放置，或按 Ctrl+V 重新粘贴）",
            )

        return (
            True,
            f"封装 '{full_ref}' 已就绪并复制到剪贴板，请在 PCB 编辑器按快捷键 Ctrl+V 直接放置",
        )

    # Fallback if footprint file was not found on disk: try IPC board item creation
    if conn.is_connected:
        board = conn.get_open_board()
        if board is not None:
            try:
                from kipy.board_types import FootprintInstance
                from kipy.geometry import Vector2

                fp = FootprintInstance()
                fp.id.value = str(uuid.uuid4())
                fp.definition.id.library = lib_name
                fp.definition.id.name = footprint_name
                fp.position = Vector2.from_xy_mm(pos_mm[0], pos_mm[1])
                fp.reference_field.text.value = "REF**"
                fp.value_field.text.value = footprint_name

                created_items = board.create_items([fp])
                if created_items:
                    created_fp = created_items[0]
                    raise_kicad_window("pcb")
                    if hasattr(board, "interactive_move") and hasattr(created_fp, "id") and created_fp.id.value:
                        try:
                            board.interactive_move(created_fp.id)
                            return True, f"已通过 IPC 将封装 {full_ref} 注入 PCB 并挂接至光标"
                        except Exception as move_err:
                            logger.warning("interactive_move failed: %s", move_err)
                    return True, f"已通过 IPC 将封装 {full_ref} 注入 PCB 画布"
            except Exception as e:
                logger.warning("IPC place footprint failed: %s", e)

    if not conn.is_library_available:
        return False, "kicad-python (kipy) 库未安装，且未处于 KiCad 内部环境"

    return False, "未检测到可用的 PCB 编辑器，请确保 KiCad 正在运行并打开了 PCB"
