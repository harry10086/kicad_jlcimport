"""System tray icon integration for JLCImport 2.0."""

from __future__ import annotations

import os
import sys

import wx
import wx.adv


def get_app_icon_bundle() -> wx.IconBundle:
    """Return IconBundle with all resolutions for window titlebar and taskbar."""
    candidates = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "resources", "icon.ico"))
        candidates.append(os.path.join(sys._MEIPASS, "resources", "icon.png"))
        candidates.append(os.path.join(sys._MEIPASS, "kicad_jlcimport", "icon.png"))

    pkg_dir = os.path.dirname(os.path.dirname(__file__))
    candidates.extend([
        os.path.join(pkg_dir, "resources", "icon.ico"),
        os.path.join(pkg_dir, "resources", "icon.png"),
        os.path.join(pkg_dir, "icon.png"),
        os.path.join(os.path.dirname(os.path.dirname(pkg_dir)), "resources", "icon.ico"),
        os.path.join(os.path.dirname(os.path.dirname(pkg_dir)), "resources", "icon.png"),
        os.path.join("resources", "icon.ico"),
        os.path.join("resources", "icon.png"),
    ])

    bundle = wx.IconBundle()
    for c in candidates:
        if c and os.path.isfile(c):
            try:
                if c.endswith(".ico"):
                    bundle.AddIcon(c, wx.BITMAP_TYPE_ICO)
                elif c.endswith(".png"):
                    img = wx.Image(c, wx.BITMAP_TYPE_PNG)
                    if img.IsOk():
                        for sz in [16, 24, 32, 48, 64]:
                            scaled = (
                                img.Scale(sz, sz, wx.IMAGE_QUALITY_HIGH)
                                if (img.GetWidth() != sz or img.GetHeight() != sz)
                                else img
                            )
                            ico = wx.Icon()
                            ico.CopyFromBitmap(wx.Bitmap(scaled))
                            bundle.AddIcon(ico)
                if bundle.GetIconCount() > 0:
                    return bundle
            except Exception:
                pass
    return bundle


def get_app_icon(preferred_size: tuple[int, int] | None = None) -> wx.Icon:
    """Return the primary wx.Icon for tray or window."""
    if preferred_size is None:
        sx = wx.SystemSettings.GetMetric(wx.SYS_SMALLICON_X)
        sy = wx.SystemSettings.GetMetric(wx.SYS_SMALLICON_Y)
        if sx <= 0 or sy <= 0:
            sx, sy = 16, 16
        preferred_size = (sx, sy)

    # 1. First priority: Build native 32-bit ARGB DIB icon from master PNG (guarantees full opacity and sharpness)
    candidates = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "resources", "icon.png"))
        candidates.append(os.path.join(sys._MEIPASS, "kicad_jlcimport", "icon.png"))

    pkg_dir = os.path.dirname(os.path.dirname(__file__))
    candidates.extend([
        os.path.join(pkg_dir, "resources", "icon.png"),
        os.path.join(pkg_dir, "icon.png"),
        os.path.join(os.path.dirname(os.path.dirname(pkg_dir)), "resources", "icon.png"),
        os.path.join("resources", "icon.png"),
    ])

    for p in candidates:
        if p and os.path.isfile(p):
            try:
                img = wx.Image(p, wx.BITMAP_TYPE_PNG)
                if img.IsOk():
                    if img.GetWidth() != preferred_size[0] or img.GetHeight() != preferred_size[1]:
                        img = img.Scale(preferred_size[0], preferred_size[1], wx.IMAGE_QUALITY_HIGH)
                    bmp = wx.Bitmap(img)
                    ico = wx.Icon()
                    ico.CopyFromBitmap(bmp)
                    if ico.IsOk():
                        return ico
            except Exception:
                pass

    # 2. Second priority: From IconBundle (.ico)
    bundle = get_app_icon_bundle()
    if bundle.GetIconCount() > 0:
        return bundle.GetIcon(wx.Size(*preferred_size))

    # Fallback default icon if none found
    bmp = wx.Bitmap(preferred_size[0], preferred_size[1])
    dc = wx.MemoryDC(bmp)
    dc.SetBackground(wx.Brush(wx.Colour(0, 120, 215)))
    dc.Clear()
    dc.SelectObject(wx.NullBitmap)
    icon = wx.Icon()
    icon.CopyFromBitmap(bmp)
    return icon


def promote_tray_icon_windows():
    """On Windows 11, promote JLCImport to visible in taskbar corner (IsPromoted=1).

    When the user has disabled the 'Hidden icon menu (^)', Windows 11 completely
    hides any unpromoted app icon unless IsPromoted=1 is set in the Registry.
    """
    if sys.platform != "win32":
        return
    try:
        import winreg

        base_path = r"Control Panel\NotifyIconSettings"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base_path, 0, winreg.KEY_READ | winreg.KEY_WRITE)
        i = 0
        while True:
            try:
                sub_name = winreg.EnumKey(key, i)
                sub = winreg.OpenKey(key, sub_name, 0, winreg.KEY_READ | winreg.KEY_WRITE)
                try:
                    exe, _ = winreg.QueryValueEx(sub, "ExecutablePath")
                    if "jlcimport" in exe.lower():
                        winreg.SetValueEx(sub, "IsPromoted", 0, winreg.REG_DWORD, 1)
                except Exception:
                    pass
                winreg.CloseKey(sub)
                i += 1
            except OSError:
                break
        winreg.CloseKey(key)
    except Exception:
        pass


class JLCImportTaskBarIcon(wx.adv.TaskBarIcon):
    """System tray icon for background resident JLCImport."""

    def __init__(self, frame: wx.Window):
        super().__init__()
        self._frame = frame
        self._last_click_time = 0.0
        self._setup_icon()
        # Bind only LEFT_UP for single click and LEFT_DCLICK for double click (never bind LEFT_DOWN)
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_UP, self._on_left_click)
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, self._on_dclick)
        self.Bind(wx.adv.EVT_TASKBAR_BALLOON_CLICK, self._on_balloon_click)

    def _setup_icon(self):
        icon = get_app_icon()
        if icon.IsOk():
            ok = self.SetIcon(icon, "JLCImport 2.0 (点击打开)")
            if not ok:
                # Retry with 16x16 explicit size
                icon16 = get_app_icon((16, 16))
                self.SetIcon(icon16, "JLCImport 2.0 (点击打开)")

        # Ensure it is promoted to visible on Windows 11 taskbar
        promote_tray_icon_windows()

    def _on_balloon_click(self, event):
        self._show_frame()

    def ShowBalloon(self, title: str, text: str, msec: int = 5000, flags: int = wx.ICON_INFORMATION):
        """Display a system notification balloon if supported."""
        if not self.IsIconInstalled():
            return
        try:
            super().ShowBalloon(title, text, msec, flags)
        except Exception:
            pass

    def CreatePopupMenu(self) -> wx.Menu:
        menu = wx.Menu()

        item_show = menu.Append(wx.ID_ANY, "显示主窗口")
        self.Bind(wx.EVT_MENU, self._on_show_window, id=item_show.GetId())

        item_settings = menu.Append(wx.ID_ANY, "库与环境变量设置…")
        self.Bind(wx.EVT_MENU, self._on_open_settings, id=item_settings.GetId())

        menu.AppendSeparator()

        item_exit = menu.Append(wx.ID_EXIT, "退出程序")
        self.Bind(wx.EVT_MENU, self._on_exit, id=item_exit.GetId())

        return menu

    def _on_left_click(self, event):
        import time

        now = time.time()
        if now - self._last_click_time < 0.35:
            self._show_frame()
            return
        self._last_click_time = now
        self._toggle_frame()

    def _on_dclick(self, event):
        self._show_frame()

    def _on_show_window(self, event):
        self._show_frame()

    def _on_open_settings(self, event):
        from .settings_dialog import LibrarySettingsDialog

        dlg = LibrarySettingsDialog(self._frame)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_exit(self, event):
        self.RemoveIcon()
        if hasattr(self._frame, "Destroy"):
            self._frame.Destroy()
        wx.GetApp().ExitMainLoop()

    def _toggle_frame(self):
        if self._frame.IsShown() and not self._frame.IsIconized():
            self._frame.Hide()
        else:
            self._show_frame()

    def _show_frame(self):
        if self._frame.IsIconized():
            self._frame.Restore()
        self._frame.Show()
        self._frame.Raise()
        self._frame.SetFocus()
        if sys.platform == "win32":
            try:
                import ctypes

                hwnd = self._frame.GetHandle()
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
