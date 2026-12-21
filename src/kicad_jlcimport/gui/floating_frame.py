"""Floating drawer window for JLCImport 2.0."""

from __future__ import annotations

import logging

import wx

from .hotkey import GlobalHotkeyManager
from .tray import JLCImportTaskBarIcon

logger = logging.getLogger(__name__)


class JLCFloatingFrame(wx.Frame):
    """Floating tool window that can stay on top, dock to screen edges, or collapse as a drawer."""

    DRAWER_COLLAPSED_WIDTH = 36
    EXPANDED_DEFAULT_WIDTH = 1180
    EXPANDED_DEFAULT_HEIGHT = 760

    def __init__(self, parent=None, title="JLCImport", project_dir=None, kicad_version=None, global_lib_dir=""):
        style = wx.DEFAULT_FRAME_STYLE | wx.STAY_ON_TOP
        super().__init__(
            parent, title=title, size=(self.EXPANDED_DEFAULT_WIDTH, self.EXPANDED_DEFAULT_HEIGHT), style=style
        )

        self._is_collapsed = False
        self._last_expanded_width = self.EXPANDED_DEFAULT_WIDTH
        self._last_expanded_height = self.EXPANDED_DEFAULT_HEIGHT

        # Initialize Tray and Hotkey
        self._tray_icon = JLCImportTaskBarIcon(self)
        self._hotkey_mgr = GlobalHotkeyManager(self._on_hotkey_triggered)
        self._hotkey_mgr.start()

        self.Bind(wx.EVT_CLOSE, self._on_frame_close)

    def _on_hotkey_triggered(self):
        """Called when user presses global hotkey (Alt+Shift+J)."""
        wx.CallAfter(self.wake_and_focus)

    def wake_and_focus(self):
        """Restore, show and focus the window, activating search input."""
        if self._is_collapsed:
            self.expand_drawer()
        if self.IsIconized():
            self.Restore()
        self.Show()
        self.Raise()
        self.SetFocus()
        if hasattr(self, "search_input") and self.search_input:
            self.search_input.SetFocus()
            self.search_input.SelectAll()

    def toggle_drawer(self):
        """Toggle between expanded full view and collapsed edge drawer."""
        if self._is_collapsed:
            self.expand_drawer()
        else:
            self.collapse_drawer()

    def collapse_drawer(self):
        """Collapse into a slim vertical handle on screen edge."""
        if self._is_collapsed:
            return
        w, h = self.GetSize()
        self._last_expanded_width = max(w, 600)
        self._last_expanded_height = max(h, 400)

        # Move to right screen edge
        display = wx.Display.GetFromWindow(self)
        screen_rect = wx.Display(display).GetClientArea() if display != wx.NOT_FOUND else wx.GetClientDisplayRect()
        x = screen_rect.x + screen_rect.width - self.DRAWER_COLLAPSED_WIDTH
        y = self.GetPosition().y

        self._is_collapsed = True
        self.SetSize(x, y, self.DRAWER_COLLAPSED_WIDTH, self._last_expanded_height)
        if hasattr(self, "_drawer_bar"):
            self._drawer_bar.Show()
        if hasattr(self, "_content_panel"):
            self._content_panel.Hide()
        self.Layout()

    def expand_drawer(self):
        """Expand back to full window."""
        if not self._is_collapsed:
            return
        display = wx.Display.GetFromWindow(self)
        screen_rect = wx.Display(display).GetClientArea() if display != wx.NOT_FOUND else wx.GetClientDisplayRect()
        x = max(screen_rect.x, screen_rect.x + screen_rect.width - self._last_expanded_width)
        y = self.GetPosition().y

        self._is_collapsed = False
        self.SetSize(x, y, self._last_expanded_width, self._last_expanded_height)
        if hasattr(self, "_drawer_bar"):
            self._drawer_bar.Hide()
        if hasattr(self, "_content_panel"):
            self._content_panel.Show()
        self.Layout()

    def _on_frame_close(self, event):
        """Close gallery preview first if open; otherwise minimize to tray."""
        if (
            event.CanVeto()
            and hasattr(self, "_content_panel")
            and hasattr(self._content_panel, "_gallery_panel")
            and self._content_panel._gallery_panel.IsShown()
        ):
            event.Veto()
            self._content_panel._exit_gallery()
            return
        if event.CanVeto():
            event.Veto()
            self.Hide()
        else:
            self._cleanup()
            event.Skip()

    def _cleanup(self):
        if self._hotkey_mgr:
            self._hotkey_mgr.stop()
        if self._tray_icon:
            self._tray_icon.RemoveIcon()
            self._tray_icon.Destroy()
