"""JLCImport - KiCad 8/9/10 LCSC Component Import Plugin."""

try:
    import pcbnew  # noqa: F401
    import wx
except ImportError:
    pass  # pcbnew or wx not available (running outside KiCad)
else:
    # Only register action plugin when running inside an active KiCad GUI app
    if wx.GetApp() is not None:
        try:
            try:
                from .easyeda.api import use_bundled_cacerts
                from .plugin import JLCImportPlugin
            except (ImportError, ValueError):
                from easyeda.api import use_bundled_cacerts
                from plugin import JLCImportPlugin

            use_bundled_cacerts()
            JLCImportPlugin().register()
        except Exception:
            import traceback

            traceback.print_exc()
