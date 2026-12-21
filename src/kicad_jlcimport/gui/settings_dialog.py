"""Library path and environment variable settings dialog for JLCImport 2.0."""

from __future__ import annotations

import wx

from ..kicad.library import (
    get_configured_env_vars,
    get_global_lib_dir,
    load_config,
    save_config,
)
from ..kicad.version import DEFAULT_KICAD_VERSION


class LibrarySettingsDialog(wx.Dialog):
    """Dialog for configuring library paths, library names, and KiCad path environment variables."""

    def __init__(self, parent, kicad_version: int = DEFAULT_KICAD_VERSION):
        super().__init__(
            parent,
            title="JLCImport Library & Path Settings",
            size=(680, 520),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._kicad_version = kicad_version
        self._config = load_config()
        self._init_ui()
        self.Centre()

    def _init_ui(self):
        vbox = wx.BoxSizer(wx.VERTICAL)

        # --- Section 1: Basic Library Settings ---
        box_basic = wx.StaticBoxSizer(wx.VERTICAL, self, "General Library Configuration")
        grid_basic = wx.FlexGridSizer(cols=3, hgap=8, vgap=8)
        grid_basic.AddGrowableCol(1)

        # Lib name
        grid_basic.Add(wx.StaticText(self, label="Library Name:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.txt_lib_name = wx.TextCtrl(self, value=self._config.get("lib_name", "JLCImport"))
        grid_basic.Add(self.txt_lib_name, 1, wx.EXPAND)
        grid_basic.Add(wx.StaticText(self, label=""), 0)

        # Global lib dir
        grid_basic.Add(wx.StaticText(self, label="Global Library Path:"), 0, wx.ALIGN_CENTER_VERTICAL)
        current_global = self._config.get("global_lib_dir", "")
        if not current_global:
            try:
                current_global = get_global_lib_dir(self._kicad_version)
            except Exception:
                current_global = ""
        self.txt_global_dir = wx.TextCtrl(self, value=current_global)
        grid_basic.Add(self.txt_global_dir, 1, wx.EXPAND)
        btn_browse_global = wx.Button(self, label="Browse…", style=wx.BU_EXACTFIT)
        btn_browse_global.Bind(wx.EVT_BUTTON, self._on_browse_global)
        grid_basic.Add(btn_browse_global, 0, wx.ALIGN_CENTER_VERTICAL)

        box_basic.Add(grid_basic, 1, wx.EXPAND | wx.ALL, 6)
        vbox.Add(box_basic, 0, wx.EXPAND | wx.ALL, 10)

        # --- Section 2: KiCad Path Environment Variables ---
        box_env = wx.StaticBoxSizer(
            wx.VERTICAL,
            self,
            "Path Environment Variables (Used for portable ${VAR} 3D model references in .kicad_mod)",
        )

        desc = wx.StaticText(
            self,
            label="Configure path variables such as KICAD_JLC_DIR and KICAD_JLC_3D_DIR.\n"
            "When set, generated footprints reference models as ${KICAD_JLC_3D_DIR}/xxx.step for maximum portability.",
        )
        desc.SetForegroundColour(wx.Colour(100, 100, 100))
        box_env.Add(desc, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 6)

        # List of variables
        self.list_env = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_env.InsertColumn(0, "Variable Name", width=180)
        self.list_env.InsertColumn(1, "Path Directory", width=380)
        self.list_env.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select_var)
        box_env.Add(self.list_env, 1, wx.EXPAND | wx.ALL, 6)

        # Inputs and buttons row
        row_inputs = wx.BoxSizer(wx.HORIZONTAL)
        self.txt_var_name = wx.TextCtrl(self, size=(160, -1))
        self.txt_var_name.SetHint("e.g. KICAD_JLC_DIR")
        row_inputs.Add(self.txt_var_name, 0, wx.RIGHT, 6)

        self.txt_var_path = wx.TextCtrl(self)
        self.txt_var_path.SetHint("e.g. D:\\Libraries\\JLC")
        row_inputs.Add(self.txt_var_path, 1, wx.EXPAND | wx.RIGHT, 6)

        btn_browse_var = wx.Button(self, label="Browse…", style=wx.BU_EXACTFIT)
        btn_browse_var.Bind(wx.EVT_BUTTON, self._on_browse_var_path)
        row_inputs.Add(btn_browse_var, 0, wx.RIGHT, 6)

        self.btn_set_var = wx.Button(self, label="Add / Update", style=wx.BU_EXACTFIT)
        self.btn_set_var.Bind(wx.EVT_BUTTON, self._on_set_var)
        row_inputs.Add(self.btn_set_var, 0, wx.RIGHT, 4)

        self.btn_del_var = wx.Button(self, label="Delete", style=wx.BU_EXACTFIT)
        self.btn_del_var.Bind(wx.EVT_BUTTON, self._on_del_var)
        row_inputs.Add(self.btn_del_var, 0)

        box_env.Add(row_inputs, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        vbox.Add(box_env, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        # Standard buttons
        btn_sizer = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        vbox.Add(btn_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.SetSizer(vbox)
        self._load_env_vars()

    def _load_env_vars(self):
        self.list_env.DeleteAllItems()
        configured = get_configured_env_vars()
        # Default suggestions if not yet in config
        if "KICAD_JLC_DIR" not in configured:
            configured["KICAD_JLC_DIR"] = r"D:\Libraries\JLC"
        if "KICAD_JLC_3D_DIR" not in configured:
            configured["KICAD_JLC_3D_DIR"] = r"D:\Libraries\JLC\JLC.3dshapes"

        self._env_map = dict(configured)
        for i, (k, v) in enumerate(sorted(self._env_map.items())):
            self.list_env.InsertItem(i, k)
            self.list_env.SetItem(i, 1, v)

    def _on_select_var(self, event):
        idx = event.GetIndex()
        if idx >= 0:
            name = self.list_env.GetItemText(idx, 0)
            path = self.list_env.GetItemText(idx, 1)
            self.txt_var_name.SetValue(name)
            self.txt_var_path.SetValue(path)

    def _on_browse_global(self, event):
        dlg = wx.DirDialog(self, "Select Global Library Directory", defaultPath=self.txt_global_dir.GetValue())
        if dlg.ShowModal() == wx.ID_OK:
            self.txt_global_dir.SetValue(dlg.GetPath())
        dlg.Destroy()

    def _on_browse_var_path(self, event):
        dlg = wx.DirDialog(self, "Select Directory for Environment Variable", defaultPath=self.txt_var_path.GetValue())
        if dlg.ShowModal() == wx.ID_OK:
            self.txt_var_path.SetValue(dlg.GetPath())
        dlg.Destroy()

    def _on_set_var(self, event):
        name = self.txt_var_name.GetValue().strip()
        path = self.txt_var_path.GetValue().strip()
        if not name:
            wx.MessageBox("Please enter a variable name (e.g. KICAD_JLC_DIR).", "Error", wx.OK | wx.ICON_ERROR)
            return
        if not path:
            wx.MessageBox("Please specify a directory path.", "Error", wx.OK | wx.ICON_ERROR)
            return
        self._env_map[name] = path
        self._refresh_list()

    def _on_del_var(self, event):
        name = self.txt_var_name.GetValue().strip()
        if name in self._env_map:
            del self._env_map[name]
            self.txt_var_name.Clear()
            self.txt_var_path.Clear()
            self._refresh_list()

    def _refresh_list(self):
        self.list_env.DeleteAllItems()
        for i, (k, v) in enumerate(sorted(self._env_map.items())):
            self.list_env.InsertItem(i, k)
            self.list_env.SetItem(i, 1, v)

    def _on_ok(self, event):
        # Save config
        lib_name = self.txt_lib_name.GetValue().strip() or "JLCImport"
        global_dir = self.txt_global_dir.GetValue().strip()

        self._config["lib_name"] = lib_name
        self._config["global_lib_dir"] = global_dir
        self._config["env_vars"] = dict(self._env_map)
        save_config(self._config)

        event.Skip()
