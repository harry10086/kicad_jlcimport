"""Render an EasyEDA SVG string as a wx.Bitmap for the detail panel preview."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

try:
    import wx

    _has_wx = True
except (ImportError, ModuleNotFoundError):
    wx = None
    _has_wx = False

try:
    if _has_wx:
        import wx.svg

        _has_svg = True
    else:
        _has_svg = False
except (ImportError, ModuleNotFoundError):
    _has_svg = False

# Pattern to extract layerid CSS rules from EasyEDA's <style> block.
# Example: *[layerid="1"] {stroke:#FF0000;fill:#FF0000;}
_CSS_RULE_RE = re.compile(
    r'\*\[layerid="(\d+)"\]\s*\{([^}]+)\}',
)


# Default EasyEDA layer colors fallback if <style> block is missing
_DEFAULT_LAYER_COLORS: dict[str, dict[str, str]] = {
    "1": {"stroke": "#FF0000", "fill": "#FF0000"},  # TopLayer (red)
    "2": {"stroke": "#0000FF", "fill": "#0000FF"},  # BottomLayer (blue)
    "3": {"stroke": "#FFCC00", "fill": "#FFCC00"},  # TopSilkLayer (yellow)
    "4": {"stroke": "#66CC33", "fill": "#66CC33"},  # BottomSilkLayer (green)
    "5": {"stroke": "#808080", "fill": "#808080"},  # TopPaste
    "6": {"stroke": "#800000", "fill": "#800000"},  # BottomPaste
    "7": {"stroke": "#800080", "fill": "#800080", "stroke-opacity": "0.7", "fill-opacity": "0.7"},  # TopSolder
    "8": {"stroke": "#AA00FF", "fill": "#AA00FF", "stroke-opacity": "0.7", "fill-opacity": "0.7"},  # BottomSolder
    "11": {"stroke": "#C0C0C0", "fill": "#C0C0C0"},  # Hole
    "12": {"stroke": "#FFFFFF", "fill": "#FFFFFF"},  # Multi-Layer
    "15": {"stroke": "#F022F0", "fill": "#F022F0"},  # TopAssembly
    "21": {"stroke": "#999966", "fill": "#999966"},  # TopAssembly / Fab
    "99": {"stroke": "#00CCCC", "fill": "#00CCCC", "stroke-opacity": "0.6", "fill-opacity": "0.6"},
    "100": {"stroke": "#CC9999", "fill": "#CC9999"},
    "101": {"stroke": "#66FFCC", "fill": "#66FFCC"},
}


def _parse_css_declarations(css_text: str) -> dict[str, str]:
    """Parse 'stroke:#FF0000; fill:#FF0000' into a dictionary of properties."""
    props: dict[str, str] = {}
    for part in css_text.split(";"):
        part = part.strip()
        if ":" in part:
            k, v = part.split(":", 1)
            props[k.strip().lower()] = v.strip()
    return props


def _inline_layer_styles(svg: str) -> str:
    """Inline EasyEDA's CSS layerid rules and cascade group layer colors down to shape elements.

    nanosvg (used by wx.svg) doesn't support <style> blocks or group CSS inheritance,
    so we extract the CSS rules, cascade parent layer IDs down to child shapes (like
    copper pad polygons inside <g layerid="1">), and apply colors directly to all elements.
    """
    if not svg:
        return svg

    try:
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        root = ET.fromstring(svg)
    except ET.ParseError:
        return svg

    # 1. Extract CSS rules from <style> blocks
    rules: dict[str, dict[str, str]] = {}
    style_elements = list(root.iter("{http://www.w3.org/2000/svg}style")) + list(root.iter("style"))
    for style_elem in style_elements:
        if style_elem.text:
            for m in _CSS_RULE_RE.finditer(style_elem.text):
                rules[m.group(1)] = _parse_css_declarations(m.group(2))

    if not rules and not any(elem.get("layerid") for elem in root.iter()):
        return svg

    # 2. Walk the tree, inheriting parent layerid and inlining styles
    def _process_element(elem, parent_lid=None):
        lid = elem.get("layerid") or parent_lid
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag

        if elem.get("c_padhole") == "1":
            try:
                r = float(elem.get("r", "0"))
            except ValueError:
                r = 0.0
            if r > 0:
                elem.set("fill", "#151515")
                elem.set("stroke", "#C0C0C0")
                elem.set("stroke-width", "0.2")
                elem.set("style", "fill:#151515;stroke:#C0C0C0;stroke-width:0.2")
            else:
                elem.set("fill", "none")
                elem.set("stroke", "none")
                elem.set("style", "fill:none;stroke:none")
        elif lid and (lid in rules or lid in _DEFAULT_LAYER_COLORS):
            layer_style = dict(rules.get(lid, _DEFAULT_LAYER_COLORS.get(lid, {})))

            if elem.get("fill") == "none":
                layer_style["fill"] = "none"
            if elem.get("stroke") == "none":
                layer_style["stroke"] = "none"

            # Outlines (lines / polylines without explicit fill) default to fill="none"
            if tag in ("line", "polyline") and "fill" not in elem.attrib:
                layer_style["fill"] = "none"

            # Set direct attributes for fallback renderer and nanosvg
            for prop, val in layer_style.items():
                if prop in ("fill", "stroke", "stroke-width", "stroke-opacity", "fill-opacity", "opacity"):
                    elem.set(prop, val)

            style_str = ";".join(f"{k}:{v}" for k, v in layer_style.items())
            if "style" in elem.attrib:
                elem.set("style", f"{elem.attrib['style']};{style_str}")
            else:
                elem.set("style", style_str)

        for child in elem:
            _process_element(child, lid)

    _process_element(root)

    # 3. Remove <style> blocks so nanosvg doesn't choke on them
    for style_elem in style_elements:
        for parent in root.iter():
            if style_elem in list(parent):
                parent.remove(style_elem)

    return ET.tostring(root, encoding="utf-8").decode("utf-8")


def has_svg_support() -> bool:
    """Return True if the platform can render SVG via wx.svg."""
    return True  # Always True now — we have fallback renderer


def render_svg_bitmap(svg_string: str, size: int = 160) -> wx.Bitmap | None:
    """Render an SVG string to a centered *size* x *size* wx.Bitmap.

    Uses wx.svg if available, otherwise falls back to a custom DC-based
    renderer that handles EasyEDA's SVG subset.
    """
    if not svg_string:
        return None

    processed = _inline_layer_styles(svg_string)
    if _has_svg:
        try:
            img = wx.svg.SVGimage.CreateFromBytes(processed.encode("utf-8"))
        except Exception:
            return _render_svg_fallback(processed, size)
        if img.width <= 0 or img.height <= 0:
            return _render_svg_fallback(processed, size)
        pad = max(6, size // 24)
        avail = max(size - 2 * pad, 1)
        scale = min(avail / img.width, avail / img.height)
        draw_w = max(int(round(img.width * scale)), 1)
        draw_h = max(int(round(img.height * scale)), 1)
        scaled = img.ConvertToScaledBitmap(wx.Size(draw_w, draw_h))
        # Composite onto a square size x size canvas so non-square SVGs are centered
        canvas = wx.Bitmap(size, size)
        dc = wx.MemoryDC(canvas)
        dc.SetBackground(wx.Brush(wx.Colour(255, 255, 255)))
        dc.Clear()
        ox = (size - scaled.GetWidth()) // 2
        oy = (size - scaled.GetHeight()) // 2
        dc.DrawBitmap(scaled, ox, oy, True)
        dc.SelectObject(wx.NullBitmap)
        return canvas

    return _render_svg_fallback(processed, size)


# ---------------------------------------------------------------------------
# Fallback SVG renderer — handles EasyEDA's SVG subset using wx.DC
# ---------------------------------------------------------------------------

_SVG_NS = {"svg": "http://www.w3.org/2000/svg"}

_HEX3_RE = re.compile(r"^#([0-9a-fA-F]{3})$")
_HEX6_RE = re.compile(r"^#([0-9a-fA-F]{6})$")


def _parse_colour(raw: str | None, default: wx.Colour = None) -> wx.Colour | None:
    """Parse CSS/SVG colour value to wx.Colour."""
    if not raw or raw.strip().lower() == "none":
        return None
    raw = raw.strip()
    m6 = _HEX6_RE.match(raw)
    if m6:
        h = m6.group(1)
        return wx.Colour(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    m3 = _HEX3_RE.match(raw)
    if m3:
        h = m3.group(1)
        return wx.Colour(int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16))
    # Named colours
    named = {
        "black": wx.BLACK,
        "white": wx.WHITE,
        "red": wx.RED,
        "blue": wx.BLUE,
        "green": wx.Colour(0, 128, 0),
        "yellow": wx.YELLOW,
        "gray": wx.Colour(128, 128, 128),
        "grey": wx.Colour(128, 128, 128),
    }
    c = named.get(raw.lower())
    if c:
        return wx.Colour(c) if isinstance(c, wx.Colour) else wx.Colour(c)
    return default


def _css_val(style_str: str | None, key: str) -> str | None:
    """Extract a value from an inline CSS style string, e.g. 'fill:#FF0000;stroke:none'."""
    if not style_str:
        return None
    for part in style_str.split(";"):
        part = part.strip()
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip() == key:
                return v.strip()
    return None


def _get_style_attr(elem, key: str, default=None):
    """Get an SVG attribute, falling back to inline style."""
    val = elem.get(key)
    if val is not None:
        return val
    return _css_val(elem.get("style"), key) or default


def _flt(val: str | None, default: float = 0.0) -> float:
    """Parse float from SVG attribute."""
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


def _parse_path_commands(d: str):
    """Very simple SVG path tokenizer — yields (command, [args])."""
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?[\d.]+(?:[eE][-+]?\d+)?", d)
    cmd = None
    args = []
    for tok in tokens:
        if tok.isalpha() and len(tok) == 1:
            if cmd is not None:
                yield cmd, args
            cmd = tok
            args = []
        else:
            try:
                args.append(float(tok))
            except ValueError:
                pass
    if cmd is not None:
        yield cmd, args


def _render_svg_fallback(svg_string: str, size: int) -> wx.Bitmap | None:
    """Render EasyEDA SVG by parsing XML and drawing with wx.DC."""
    try:
        root = ET.fromstring(svg_string)
    except ET.ParseError:
        return None

    # Get viewBox for coordinate mapping
    vb = root.get("viewBox")
    if vb:
        parts = vb.replace(",", " ").split()
        if len(parts) == 4:
            vb_x, vb_y, vb_w, vb_h = (float(p) for p in parts)
        else:
            return None
    else:
        vb_x = _flt(root.get("x"), 0)
        vb_y = _flt(root.get("y"), 0)
        vb_w = _flt(root.get("width"), size)
        vb_h = _flt(root.get("height"), size)

    if vb_w <= 0 or vb_h <= 0:
        return None

    # Scale to fit
    padding = 8
    draw_size = size - 2 * padding
    scale = min(draw_size / vb_w, draw_size / vb_h)
    offset_x = padding + (draw_size - vb_w * scale) / 2 - vb_x * scale
    offset_y = padding + (draw_size - vb_h * scale) / 2 - vb_y * scale

    def tx(x: float) -> int:
        return int(x * scale + offset_x)

    def ty(y: float) -> int:
        return int(y * scale + offset_y)

    def ts(v: float) -> int:
        return max(1, int(v * scale))

    bmp = wx.Bitmap(size, size)
    dc = wx.MemoryDC(bmp)
    dc.SetBackground(wx.Brush(wx.Colour(255, 255, 255)))
    dc.Clear()

    def _set_pen_brush(elem, dc):
        """Set pen and brush from element attributes."""
        stroke_str = _get_style_attr(elem, "stroke", "#000000")
        fill_str = _get_style_attr(elem, "fill", "none")
        stroke_width = _flt(_get_style_attr(elem, "stroke-width", "1"))

        stroke_c = _parse_colour(stroke_str)
        fill_c = _parse_colour(fill_str)

        if stroke_c:
            dc.SetPen(wx.Pen(stroke_c, max(1, int(stroke_width * scale))))
        else:
            dc.SetPen(wx.TRANSPARENT_PEN)

        if fill_c:
            dc.SetBrush(wx.Brush(fill_c))
        else:
            dc.SetBrush(wx.TRANSPARENT_BRUSH)

    def _draw_element(elem):
        """Draw a single SVG element."""
        # Strip namespace for tag comparison
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag

        if tag == "rect":
            _set_pen_brush(elem, dc)
            x = _flt(elem.get("x"))
            y = _flt(elem.get("y"))
            w = _flt(elem.get("width"))
            h = _flt(elem.get("height"))
            rx = _flt(elem.get("rx"))
            ry = _flt(elem.get("ry"))
            if w > 0 and h > 0:
                if rx > 0 or ry > 0:
                    dc.DrawRoundedRectangle(tx(x), ty(y), ts(w), ts(h), max(1, int(max(rx, ry) * scale)))
                else:
                    dc.DrawRectangle(tx(x), ty(y), ts(w), ts(h))

        elif tag == "circle":
            _set_pen_brush(elem, dc)
            cx = _flt(elem.get("cx"))
            cy = _flt(elem.get("cy"))
            r = _flt(elem.get("r"))
            if r > 0:
                dc.DrawCircle(tx(cx), ty(cy), max(1, int(r * scale)))

        elif tag == "ellipse":
            _set_pen_brush(elem, dc)
            cx = _flt(elem.get("cx"))
            cy = _flt(elem.get("cy"))
            rx = _flt(elem.get("rx"))
            ry = _flt(elem.get("ry"))
            if rx > 0 and ry > 0:
                dc.DrawEllipse(tx(cx - rx), ty(cy - ry), ts(2 * rx), ts(2 * ry))

        elif tag == "line":
            _set_pen_brush(elem, dc)
            x1 = _flt(elem.get("x1"))
            y1 = _flt(elem.get("y1"))
            x2 = _flt(elem.get("x2"))
            y2 = _flt(elem.get("y2"))
            dc.DrawLine(tx(x1), ty(y1), tx(x2), ty(y2))

        elif tag == "polyline" or tag == "polygon":
            _set_pen_brush(elem, dc)
            pts_str = elem.get("points", "")
            nums = re.findall(r"[-+]?[\d.]+(?:[eE][-+]?\d+)?", pts_str)
            points = []
            for i in range(0, len(nums) - 1, 2):
                points.append(wx.Point(tx(float(nums[i])), ty(float(nums[i + 1]))))
            if len(points) >= 2:
                if tag == "polygon":
                    dc.DrawPolygon(points)
                else:
                    dc.DrawLines(points)

        elif tag == "path":
            _set_pen_brush(elem, dc)
            d = elem.get("d", "")
            if d:
                _draw_path(dc, d, tx, ty, scale)

        elif tag == "text":
            text = "".join(elem.itertext()).strip()
            if text:
                fill_str = _get_style_attr(elem, "fill", "#000000")
                fill_c = _parse_colour(fill_str, wx.Colour(0, 0, 0))
                if fill_c:
                    dc.SetTextForeground(fill_c)
                x = _flt(elem.get("x"))
                y = _flt(elem.get("y"))
                font_size = _flt(_get_style_attr(elem, "font-size", "7pt").replace("pt", ""), 7)
                font = dc.GetFont()
                font.SetPointSize(max(5, int(font_size * scale * 0.8)))
                dc.SetFont(font)
                dc.DrawText(text, tx(x), ty(y) - int(font_size * scale * 0.8))

        # Recursively draw children (handles <g> groups)
        for child in elem:
            _draw_element(child)

    _draw_element(root)

    dc.SelectObject(wx.NullBitmap)
    return bmp


def _draw_path(dc, d: str, tx, ty, scale):
    """Draw SVG path commands using wx.DC lines and curves."""
    cx, cy = 0.0, 0.0  # current position
    sx, sy = 0.0, 0.0  # subpath start

    for cmd, args in _parse_path_commands(d):
        if cmd == "M":
            # Absolute moveto
            if len(args) >= 2:
                cx, cy = args[0], args[1]
                sx, sy = cx, cy
                # Additional coordinate pairs are implicit lineto
                for i in range(2, len(args) - 1, 2):
                    nx, ny = args[i], args[i + 1]
                    dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(ny))
                    cx, cy = nx, ny

        elif cmd == "m":
            # Relative moveto
            if len(args) >= 2:
                cx += args[0]
                cy += args[1]
                sx, sy = cx, cy
                for i in range(2, len(args) - 1, 2):
                    nx, ny = cx + args[i], cy + args[i + 1]
                    dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(ny))
                    cx, cy = nx, ny

        elif cmd == "L":
            for i in range(0, len(args) - 1, 2):
                nx, ny = args[i], args[i + 1]
                dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(ny))
                cx, cy = nx, ny

        elif cmd == "l":
            for i in range(0, len(args) - 1, 2):
                nx, ny = cx + args[i], cy + args[i + 1]
                dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(ny))
                cx, cy = nx, ny

        elif cmd == "H":
            for a in args:
                dc.DrawLine(tx(cx), ty(cy), tx(a), ty(cy))
                cx = a

        elif cmd == "h":
            for a in args:
                nx = cx + a
                dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(cy))
                cx = nx

        elif cmd == "V":
            for a in args:
                dc.DrawLine(tx(cx), ty(cy), tx(cx), ty(a))
                cy = a

        elif cmd == "v":
            for a in args:
                ny = cy + a
                dc.DrawLine(tx(cx), ty(cy), tx(cx), ty(ny))
                cy = ny

        elif cmd in ("Z", "z"):
            dc.DrawLine(tx(cx), ty(cy), tx(sx), ty(sy))
            cx, cy = sx, sy

        elif cmd == "C":
            # Absolute cubic bezier — approximate with line segments
            for i in range(0, len(args) - 5, 6):
                x1, y1 = args[i], args[i + 1]
                x2, y2 = args[i + 2], args[i + 3]
                x3, y3 = args[i + 4], args[i + 5]
                _draw_cubic(dc, cx, cy, x1, y1, x2, y2, x3, y3, tx, ty)
                cx, cy = x3, y3

        elif cmd == "c":
            for i in range(0, len(args) - 5, 6):
                x1, y1 = cx + args[i], cy + args[i + 1]
                x2, y2 = cx + args[i + 2], cy + args[i + 3]
                x3, y3 = cx + args[i + 4], cy + args[i + 5]
                _draw_cubic(dc, cx, cy, x1, y1, x2, y2, x3, y3, tx, ty)
                cx, cy = x3, y3

        elif cmd == "Q":
            for i in range(0, len(args) - 3, 4):
                x1, y1 = args[i], args[i + 1]
                x2, y2 = args[i + 2], args[i + 3]
                _draw_quadratic(dc, cx, cy, x1, y1, x2, y2, tx, ty)
                cx, cy = x2, y2

        elif cmd == "q":
            for i in range(0, len(args) - 3, 4):
                x1, y1 = cx + args[i], cy + args[i + 1]
                x2, y2 = cx + args[i + 2], cy + args[i + 3]
                _draw_quadratic(dc, cx, cy, x1, y1, x2, y2, tx, ty)
                cx, cy = x2, y2

        elif cmd == "A":
            # Elliptical arc — approximate with line to endpoint
            for i in range(0, len(args) - 6, 7):
                nx, ny = args[i + 5], args[i + 6]
                dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(ny))
                cx, cy = nx, ny

        elif cmd == "a":
            for i in range(0, len(args) - 6, 7):
                nx, ny = cx + args[i + 5], cy + args[i + 6]
                dc.DrawLine(tx(cx), ty(cy), tx(nx), ty(ny))
                cx, cy = nx, ny


def _draw_cubic(dc, x0, y0, x1, y1, x2, y2, x3, y3, tx, ty, segments=12):
    """Approximate cubic bezier with line segments."""
    px, py = x0, y0
    for i in range(1, segments + 1):
        t = i / segments
        u = 1 - t
        x = u**3 * x0 + 3 * u**2 * t * x1 + 3 * u * t**2 * x2 + t**3 * x3
        y = u**3 * y0 + 3 * u**2 * t * y1 + 3 * u * t**2 * y2 + t**3 * y3
        dc.DrawLine(tx(px), ty(py), tx(x), ty(y))
        px, py = x, y


def _draw_quadratic(dc, x0, y0, x1, y1, x2, y2, tx, ty, segments=10):
    """Approximate quadratic bezier with line segments."""
    px, py = x0, y0
    for i in range(1, segments + 1):
        t = i / segments
        u = 1 - t
        x = u**2 * x0 + 2 * u * t * x1 + t**2 * x2
        y = u**2 * y0 + 2 * u * t * y1 + t**2 * y2
        dc.DrawLine(tx(px), ty(py), tx(x), ty(y))
        px, py = x, y
