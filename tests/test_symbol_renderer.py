"""Tests for gui/symbol_renderer.py — SVG-to-bitmap rendering."""

import pytest


class TestRenderSvgBitmap:
    """render_svg_bitmap requires wx.App."""

    @pytest.fixture(autouse=True)
    def _needs_wx(self):
        try:
            import wx

            if not wx.App.Get():
                self._app = wx.App()
        except (Exception, SystemExit):
            pytest.skip("wx not available")

    def test_valid_svg(self):
        from kicad_jlcimport.gui.symbol_renderer import render_svg_bitmap

        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20"/></svg>'
        bmp = render_svg_bitmap(svg, size=160)
        assert bmp is not None
        assert bmp.GetWidth() == 160
        assert bmp.GetHeight() == 160

    def test_empty_string(self):
        from kicad_jlcimport.gui.symbol_renderer import render_svg_bitmap

        assert render_svg_bitmap("", size=100) is None

    def test_invalid_svg(self):
        from kicad_jlcimport.gui.symbol_renderer import render_svg_bitmap

        assert render_svg_bitmap("not svg at all", size=100) is None

    def test_custom_size(self):
        from kicad_jlcimport.gui.symbol_renderer import render_svg_bitmap

        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle r="5"/></svg>'
        bmp = render_svg_bitmap(svg, size=200)
        assert bmp is not None
        assert bmp.GetWidth() == 200
        assert bmp.GetHeight() == 200


class TestInlineLayerStyles:
    """Test _inline_layer_styles CSS extraction and group layer inheritance."""

    def test_inline_layer_styles_basic(self):
        from kicad_jlcimport.gui.symbol_renderer import _inline_layer_styles

        svg = """<svg xmlns="http://www.w3.org/2000/svg">
<style type="text/css">
*[layerid="1"] {stroke:#FF0000;fill:#FF0000;}
*[layerid="3"] {stroke:#FFCC00;fill:#FFCC00;}
</style>
<rect layerid="1" x="0" y="0" width="10" height="10"/>
<polyline layerid="3" fill="none" points="0,0 10,10"/>
</svg>"""
        result = _inline_layer_styles(svg)
        assert "<style" not in result
        assert 'fill="#FF0000"' in result
        assert 'stroke="#FF0000"' in result
        assert 'fill="none"' in result
        assert 'stroke="#FFCC00"' in result

    def test_group_layer_inheritance(self):
        from kicad_jlcimport.gui.symbol_renderer import _inline_layer_styles

        svg = """<svg xmlns="http://www.w3.org/2000/svg">
<style type="text/css">
*[layerid="1"] {stroke:#FF0000;fill:#FF0000;}
*[layerid="7"] {stroke:#800080;fill:#800080;fill-opacity:0.7;}
</style>
<g layerid="1" id="pad1">
  <polygon points="0,0 10,0 10,10 0,10"/>
  <polygon layerid="7" points="0,0 10,0 10,10 0,10"/>
  <circle c_padhole="1" cx="5" cy="5" r="2"/>
  <circle c_padhole="1" cx="5" cy="5" r="0"/>
</g>
</svg>"""
        result = _inline_layer_styles(svg)
        assert "<style" not in result
        # Child polygon without layerid inherits layerid="1" (red)
        assert 'fill="#FF0000"' in result
        # Child polygon with layerid="7" gets mask color (purple)
        assert 'fill="#800080"' in result
        # Hole with r=2 gets dark hole fill
        assert 'fill="#151515"' in result
        # SMD dummy hole with r=0 gets fill="none"
        assert 'fill="none"' in result
