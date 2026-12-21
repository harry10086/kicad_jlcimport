"""Schematic Editor IPC service for symbol injection and placement."""

from __future__ import annotations

import logging
import os
import re
import uuid
from typing import Tuple

from .connection import get_ipc_connection, raise_kicad_window

logger = logging.getLogger(__name__)


def _extract_symbol_sexpr(sym_file: str, sym_name: str) -> str | None:
    """Extract a complete top-level (symbol "sym_name" ...) block with matching parentheses."""
    try:
        with open(sym_file, encoding="utf-8") as f:
            content = f.read()
    except Exception:
        return None

    pattern = re.compile(r'^\s*\(symbol\s+"' + re.escape(sym_name) + r'"', re.MULTILINE)
    m = pattern.search(content)
    if not m:
        return None

    start_idx = content.find("(", m.start())
    if start_idx == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    idx = start_idx
    length = len(content)

    while idx < length:
        ch = content[idx]
        if escape:
            escape = False
        elif ch == "\\":
            escape = True
        elif ch == '"':
            in_string = not in_string
        elif not in_string:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return content[start_idx : idx + 1]
        idx += 1

    return None


def _format_lib_symbol_for_clipboard(lib_name: str, sym_name: str, sym_block: str) -> str:
    """Prefix only the top-level symbol with lib_name: and wrap in (lib_symbols ...).

    Sub-symbols (e.g. sym_0_1) MUST NOT have the lib_name: prefix because KiCad's
    parseLibSymbol checks if name.StartsWith(m_symbolName), where m_symbolName is
    the LibItemName without the library nickname.
    """
    res = re.sub(
        r'^\s*\(symbol\s+"' + re.escape(sym_name) + r'"',
        f'(symbol "{lib_name}:{sym_name}"',
        sym_block,
        count=1,
        flags=re.MULTILINE,
    )
    return f"(lib_symbols\n  {res}\n)"


def build_schematic_symbol_clipboard_sexpr(
    lib_name: str,
    symbol_name: str,
    reference: str = "U",
    value: str = "",
    footprint_ref: str = "",
    datasheet: str = "~",
    description: str = "",
    lib_dir: str = "",
) -> str:
    """Build a complete KiCad Schematic clipboard S-expression payload.

    KiCad Schematic Editor's paste engine (SCH_IO_KICAD_SEXPR::LoadContent) parses
    clipboard data. If it encounters a valid (symbol ...) instance, it triggers
    EE_ACTIONS::move and hangs the symbol directly onto the user's cursor.
    """
    val = value or symbol_name
    inst_uuid = str(uuid.uuid4())

    # Locate the .kicad_sym library file to grab the full symbol definition if available
    lib_sym_block = ""
    candidate_paths = []
    if lib_dir:
        candidate_paths.append(os.path.join(lib_dir, f"{lib_name}.kicad_sym"))
    # Common default paths
    for base in [r"D:\Libraries\JLC", os.path.expanduser(r"~\Documents\KiCad\libraries")]:
        candidate_paths.append(os.path.join(base, f"{lib_name}.kicad_sym"))

    for p in candidate_paths:
        if os.path.isfile(p):
            sym_raw = _extract_symbol_sexpr(p, symbol_name)
            if sym_raw:
                lib_sym_block = _format_lib_symbol_for_clipboard(lib_name, symbol_name, sym_raw) + "\n"
                break

    sch_instance = f"""(symbol
  (lib_id "{lib_name}:{symbol_name}")
  (at 0 0 0)
  (unit 1)
  (exclude_from_sim no)
  (in_bom yes)
  (on_board yes)
  (dnp no)
  (uuid "{inst_uuid}")
  (property "Reference" "{reference}" (at 0 -2.54 0)
    (effects (font (size 1.27 1.27)))
  )
  (property "Value" "{val}" (at 0 2.54 0)
    (effects (font (size 1.27 1.27)))
  )
  (property "Footprint" "{footprint_ref}" (at 0 5.08 0)
    (effects (font (size 1.27 1.27)) (hide yes))
  )
  (property "Datasheet" "{datasheet}" (at 0 0 0)
    (effects (font (size 1.27 1.27)) (hide yes))
  )
  (property "Description" "{description}" (at 0 0 0)
    (effects (font (size 1.27 1.27)) (hide yes))
  )
)"""

    return f"{lib_sym_block}{sch_instance}"


def _set_clipboard_data(sexpr: str) -> bool:
    """Put schematic S-expression onto the system clipboard."""
    # 1. wxWidgets clipboard (preferred inside KiCad)
    try:
        import wx

        if wx.TheClipboard.Open():
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(sexpr))
                return True
            finally:
                wx.TheClipboard.Close()
    except Exception:
        pass

    # 2. Win32 native clipboard fallback (64-bit safe) with retry
    try:
        import ctypes
        import time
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


def _raise_schematic_window() -> bool:
    """Attempt to bring the KiCad Schematic Editor window to the foreground."""
    # 1. wxWidgets window search
    try:
        import wx

        sch_frame = wx.FindWindowByName("SchematicFrame")
        if sch_frame:
            if hasattr(sch_frame, "IsIconized") and sch_frame.IsIconized():
                sch_frame.Iconize(False)
            sch_frame.Raise()
            sch_frame.SetFocus()
            return True
    except Exception:
        pass

    # 2. Windows Win32 window search
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        target_hwnd = None

        def enum_cb(hwnd, lparam):
            nonlocal target_hwnd
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                t = buff.value
                if "Schematic" in t or "原理图" in t:
                    target_hwnd = hwnd
                    return False
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        if target_hwnd:
            user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(target_hwnd)
            return True
    except Exception:
        pass
    return False


def _trigger_schematic_paste() -> None:
    """Send 'Ctrl+V' key to the active window to trigger schematic paste & cursor attachment."""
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


def inject_symbol_to_schematic(
    lib_name: str,
    symbol_name: str,
    reference: str = "U?",
    value: str = "",
    footprint_ref: str = "",
    datasheet: str = "",
    description: str = "",
    pos_mm: Tuple[float, float] = (100.0, 100.0),
    symbol_content: str | None = None,
    lib_dir: str = "",
) -> Tuple[bool, str]:
    """Inject a symbol into the active KiCad Schematic or attach to cursor via clipboard paste."""
    conn = get_ipc_connection()
    full_ref = f"{lib_name}:{symbol_name}"

    # Build KiCad schematic S-expression clipboard payload
    sexpr_data = build_schematic_symbol_clipboard_sexpr(
        lib_name=lib_name,
        symbol_name=symbol_name,
        reference=reference,
        value=value,
        footprint_ref=footprint_ref,
        datasheet=datasheet or "~",
        description=description,
        lib_dir=lib_dir,
    )

    # Store onto clipboard
    _set_clipboard_data(sexpr_data)

    # Bring schematic window to front
    raised = raise_kicad_window("sch")

    # If KiCad IPC is active, invoke place/paste action
    if conn.is_connected:
        try:
            conn.run_action("eeschema.EditorControl.placeSymbol")
        except Exception as e:
            logger.debug("IPC run_action placeSymbol failed: %s", e)

    # Trigger Ctrl+V hotkey so KiCad loads the S-expression and hangs the symbol on the mouse cursor
    if raised:
        try:
            import wx

            wx.CallLater(200, _trigger_schematic_paste)
        except Exception:
            _trigger_schematic_paste()
        return (
            True,
            f"已切换至原理图编辑器！符号 '{full_ref}' 已挂接至光标（按鼠标左键放置，或按 Ctrl+V 重新粘贴）已复制到剪贴板",
        )

    return True, f"符号 '{full_ref}' 已就绪于库并复制到剪贴板，请在原理图按快捷键 Ctrl+V 直接放置"
