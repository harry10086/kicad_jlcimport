"""Standalone GUI entry point for JLCImport (outside of KiCad)."""

import argparse
import os
import sys


def parse_args():
    parser = argparse.ArgumentParser(
        description="JLCImport GUI - Import JLCPCB/LCSC parts into KiCad",
    )
    parser.add_argument(
        "project",
        nargs="?",
        default=None,
        help="Path to KiCad project directory",
    )
    parser.add_argument(
        "-p",
        "--project",
        dest="project_opt",
        help="Path to KiCad project directory (alternative)",
    )
    parser.add_argument(
        "--kicad-version",
        type=int,
        choices=[7, 8, 9, 10, 11],
        default=None,
        help="KiCad major version (default: auto-detect)",
    )
    parser.add_argument(
        "--global-only",
        action="store_true",
        help="Use global library only, do not prompt for project directory",
    )
    parser.add_argument(
        "--floating",
        action="store_true",
        help="Run as a stay-on-top floating drawer docked along the screen edge",
    )
    parser.add_argument(
        "--tray",
        action="store_true",
        help="Start minimized in the system notification tray with hotkey trigger",
    )
    args = parser.parse_args()

    # Consolidate positional and optional project argument
    if args.project_opt:
        args.project = args.project_opt

    return args


def main():
    args = parse_args()

    global_lib_dir = os.environ.get("KICAD_JLC_DIR", "")
    if global_lib_dir:
        global_lib_dir = os.path.abspath(global_lib_dir)
        if not os.path.isdir(global_lib_dir):
            print(f"Error: KICAD_JLC_DIR does not exist: {global_lib_dir}")
            sys.exit(1)

    # Import wx after argument parsing to show help even without wx installed
    try:
        import wx
    except ImportError:
        print("Error: wxPython is required for the GUI.")
        print("Install it with: pip install 'kicad-jlcimport[gui]'")
        sys.exit(1)

    from kicad_jlcimport.dialog import JLCImportDialog
    from kicad_jlcimport.gui.hotkey import GlobalHotkeyManager
    from kicad_jlcimport.gui.tray import JLCImportTaskBarIcon, get_app_icon_bundle, promote_tray_icon_windows

    # Register Windows AppUserModelID so Windows Shell recognizes the application
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Harry.KiCad.JLCImport.2.0")
        except Exception:
            pass

    SINGLE_INSTANCE_PORT = 39485

    # Check if an existing instance is already running; if so, wake it up and exit immediately
    def try_wake_existing_instance() -> bool:
        import socket

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1.0)
            s.connect(("127.0.0.1", SINGLE_INSTANCE_PORT))
            s.sendall(b"WAKE\n")
            s.close()
            return True
        except Exception:
            return False

    if try_wake_existing_instance():
        sys.exit(0)

    app = wx.App()
    app.SetAppName("JLCImport")

    project_dir = None

    if args.project:
        # User specified a project directory
        project_dir = os.path.abspath(args.project)
        if not os.path.isdir(project_dir):
            wx.MessageBox(
                f"指定的工程目录不存在：\n{project_dir}",
                "错误",
                wx.OK | wx.ICON_ERROR,
            )
            sys.exit(1)
    else:
        # Check active project from KiCad IPC
        try:
            from kicad_jlcimport.ipc.connection import get_active_project_dir

            detected = get_active_project_dir()
            if detected and os.path.isdir(detected):
                project_dir = detected
        except Exception:
            pass

        # If not detected from IPC and not forced global, check if user already configured global lib
        if not project_dir and not args.global_only:
            try:
                from kicad_jlcimport.kicad.library import load_config

                cfg = load_config()
                use_global = cfg.get("use_global", False)
                global_dir = cfg.get("global_lib_dir", "")
                # Only pop up folder picker if user hasn't set up a valid global library
                if not (use_global and global_dir and os.path.isdir(global_dir)):
                    dlg = wx.DirDialog(
                        None,
                        "欢迎使用 JLCImport！\n\n"
                        "请选择当前 KiCad 工程目录（或者元器件库保存目录）：\n"
                        "• 导入的符号与封装将存入该工程的本地库中；\n"
                        "• 若您直接使用全局公共库，点击【取消】即可。",
                        style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
                    )
                    if dlg.ShowModal() == wx.ID_OK:
                        project_dir = dlg.GetPath()
                    dlg.Destroy()
            except Exception:
                pass

    # Auto-detect installed KiCad major version when not explicitly specified
    kicad_version = args.kicad_version
    if kicad_version is None:
        try:
            from kicad_jlcimport.kicad.library import _detect_kicad_version
            from kicad_jlcimport.kicad.version import SUPPORTED_VERSIONS

            detected_str = _detect_kicad_version()
            detected_major = int(float(detected_str))
            if detected_major in SUPPORTED_VERSIONS:
                kicad_version = detected_major
        except Exception:
            pass

    # Create main dialog
    main_dlg = JLCImportDialog(
        None, board=None, project_dir=project_dir, kicad_version=kicad_version, global_lib_dir=global_lib_dir
    )
    app.SetTopWindow(main_dlg)

    # Set icon bundle
    try:
        bundle = get_app_icon_bundle()
        if bundle.GetIconCount() > 0:
            main_dlg.SetIcons(bundle)
    except Exception:
        pass

    # Start single-instance wake listener socket
    import socket
    import threading

    def _start_wake_server(dlg):
        def _server_loop():
            try:
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", SINGLE_INSTANCE_PORT))
                srv.listen(2)
                while True:
                    conn, _ = srv.accept()
                    data = conn.recv(128)
                    if b"WAKE" in data:
                        def _wake():
                            if dlg.IsIconized():
                                dlg.Restore()
                            dlg.Show()
                            dlg.Raise()
                            dlg.SetFocus()
                            if sys.platform == "win32":
                                try:
                                    import ctypes

                                    hwnd = dlg.GetHandle()
                                    ctypes.windll.user32.ShowWindow(hwnd, 9)
                                    ctypes.windll.user32.ShowWindow(hwnd, 5)
                                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                                except Exception:
                                    pass

                        wx.CallAfter(_wake)
                    conn.close()
            except Exception:
                pass

        t = threading.Thread(target=_server_loop, daemon=True, name="JLCImportWakeServer")
        t.start()

    _start_wake_server(main_dlg)

    # Create system tray resident icon in standalone mode
    tray_icon = None
    try:
        tray_icon = JLCImportTaskBarIcon(main_dlg)
    except Exception as e:
        print(f"Warning: System tray icon could not be created: {e}")

    # Intercept close event: hide to system tray if tray icon is active, else exit
    def on_standalone_close(evt):
        if tray_icon:
            if not tray_icon.IsIconInstalled():
                try:
                    tray_icon._setup_icon()
                except Exception:
                    pass
            promote_tray_icon_windows()

        if tray_icon and tray_icon.IsIconInstalled() and evt.CanVeto():
            evt.Veto()
            main_dlg.Hide()
            if not getattr(main_dlg, "_has_shown_tray_tip", False):
                main_dlg._has_shown_tray_tip = True
                if hasattr(tray_icon, "ShowBalloon"):
                    tray_icon.ShowBalloon(
                        "JLCImport 已最小化到系统托盘",
                        (
                            "程序已进入后台常驻运行：\n"
                            "• 点击托盘图标或按 Ctrl+Alt+J 均可快速唤醒主窗口\n"
                            "• 再次运行本程序也会直接唤醒此窗口\n"
                            "• 右键托盘图标可彻底『退出程序』"
                        ),
                        5000,
                    )
        else:
            # If tray icon failed to install or veto not allowed, cleanly exit!
            main_dlg.Destroy()
            wx.GetApp().ExitMainLoop()

    main_dlg.Bind(wx.EVT_CLOSE, on_standalone_close)

    hotkey_mgr = None

    def on_hotkey_trigger():
        wx.CallAfter(lambda: (main_dlg.Restore() if main_dlg.IsIconized() else None, main_dlg.Show(), main_dlg.Raise(), main_dlg.SetFocus()))

    try:
        hotkey_mgr = GlobalHotkeyManager(on_hotkey_trigger)
        hotkey_mgr.start()
    except Exception:
        pass

    if args.floating:
        # Floating Drawer Mode: Stay-on-top, docked along right edge of screen
        main_dlg.SetWindowStyle(main_dlg.GetWindowStyle() | wx.STAY_ON_TOP)
        main_dlg.SetTitle("JLCImport 2.0 (悬浮吸附抽屉)")

        # Calculate docked side drawer position
        disp_rect = wx.Display(0).GetClientArea()
        drawer_w = min(780, int(disp_rect.width * 0.45))
        drawer_h = max(600, disp_rect.height - 40)
        drawer_x = disp_rect.x + disp_rect.width - drawer_w
        drawer_y = disp_rect.y + 20
        main_dlg.SetSize(drawer_x, drawer_y, drawer_w, drawer_h)
        main_dlg.Show()
        main_dlg.Raise()
        main_dlg.SetFocus()

    elif args.tray:
        # Tray Resident Mode: Start hidden in system tray
        main_dlg.SetTitle("JLCImport 2.0")
        main_dlg.Hide()

    else:
        # Normal Standard Mode
        main_dlg.SetTitle("JLCImport 2.0")
        main_dlg.CenterOnScreen()
        main_dlg.Show()
        main_dlg.Raise()
        main_dlg.SetFocus()

    try:
        app.MainLoop()
    finally:
        if hotkey_mgr:
            hotkey_mgr.stop()
        if tray_icon:
            tray_icon.RemoveIcon()
            tray_icon.Destroy()


if __name__ == "__main__":
    main()
