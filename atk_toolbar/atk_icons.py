"""ATK Icons — icon loading and QPainter-based icon generation.

Strategy
--------
1.  Try to load the tool's PNG from Maya's userBitmapsDir.
2.  If the PNG is missing or empty, draw a vector icon with QPainter.

All generated icons share a consistent visual language:
  • 32 × 32 px canvas (scalable)
  • Dark background (#2b2b2b) with a subtle rounded-rect border
  • Coloured accent line/symbol matching the tool's group colour
  • Thin white foreground strokes (2 px)
"""

import os
import math

import maya.cmds as cmds

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets

# ---------------------------------------------------------------------------
# Colour palette — one accent colour per tool group
# ---------------------------------------------------------------------------
GROUP_COLORS = {
    "timing":   QtGui.QColor("#4FC3F7"),   # light blue
    "viewport": QtGui.QColor("#81C784"),   # green
    "rigging":  QtGui.QColor("#FFB74D"),   # orange
    "pipeline": QtGui.QColor("#CE93D8"),   # purple
    "settings": QtGui.QColor("#90A4AE"),   # steel grey
}

_BG_COLOR     = QtGui.QColor("#2b2b2b")
_BORDER_COLOR = QtGui.QColor("#484848")
_FG_COLOR     = QtGui.QColor("#e0e0e0")

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def load_or_generate_icon(icon_file, icon_key, group="settings", size=32):
    """Return a QIcon for the given tool.

    Tries userBitmapsDir first; falls back to a generated vector icon.

    Parameters
    ----------
    icon_file : str
        Basename of the PNG (e.g. ``"temp-pivot.png"``).
    icon_key : str
        Key for the generated icon shape (e.g. ``"pivot"``).
    group : str
        Tool group name, determines accent colour.
    size : int
        Pixel size of the generated icon (PNG is loaded at its natural size).
    """
    # -- Try the PNG from userBitmapsDir first --------------------------------
    bitmaps_dir = cmds.internalVar(userBitmapsDir=True)
    png_path = os.path.join(bitmaps_dir, icon_file)
    if os.path.isfile(png_path):
        icon = QtGui.QIcon(png_path)
        if not icon.isNull():
            return icon

    # -- Fall back: generate from QPainter ------------------------------------
    return _generate_icon(icon_key, group, size)


def make_settings_icon(size=32):
    """Return a gear icon for the Settings button."""
    # Try to load the gearIcon.png from known locations
    icon_name = "gearIcon.png"
    pref_dir = cmds.internalVar(userPrefDir=True)
    search_paths = [
        os.path.join(pref_dir, "icons", icon_name),
        os.path.join(cmds.internalVar(userBitmapsDir=True), icon_name),
        os.path.join(os.path.dirname(__file__), "icons", icon_name),
    ]
    for path in search_paths:
        if os.path.isfile(path):
            icon = QtGui.QIcon(path)
            if not icon.isNull():
                return icon
    # Fall back to generated icon if PNG not found
    return _generate_icon("gear", "settings", size)


def make_search_icon(size=32):
    """Magnifier for the ATK Search button."""
    return _generate_icon("search", "settings", size)


def make_logo_icon(size=32):
    """Return the Animation Tool Kit logo icon for the website button."""
    icon_name = "ATK_Logo.png"
    pref_dir = cmds.internalVar(userPrefDir=True)
    search_paths = [
        os.path.join(pref_dir, "icons", icon_name),
        os.path.join(cmds.internalVar(userBitmapsDir=True), icon_name),
        os.path.join(os.path.dirname(__file__), "icons", icon_name),
    ]
    for path in search_paths:
        if os.path.isfile(path):
            icon = QtGui.QIcon(path)
            if not icon.isNull():
                return icon
    # Fall back to a generated generic icon if the PNG is missing.
    return _generate_icon("generic", "timing", size)


def make_variant_icon(tool, variant, size=32, pinned=False):
    """Icon of one of a tool's variant buttons.

    A variant with its own PNG uses it; otherwise the tool's icon is drawn
    with a small badge (``variant["badge"]``, see ``BADGES``) in its corner.
    A pinned button also gets a small white pin at the top.
    """
    if variant.get("icon_file"):
        base = load_or_generate_icon(variant["icon_file"], tool["icon_key"],
                                     tool["group"], size)
        badge = None
    else:
        base = load_or_generate_icon(tool["icon_file"], tool["icon_key"], tool["group"], size)
        badge = variant.get("badge", "dot")
    if badge is None and not pinned:
        return base
    pixmap = base.pixmap(size, size)
    if pixmap.isNull() or pixmap.width() != size:
        pixmap = pixmap.scaled(size, size, QtCore.Qt.KeepAspectRatio,
                               QtCore.Qt.SmoothTransformation)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    accent = GROUP_COLORS.get(tool["group"], GROUP_COLORS["settings"])
    if badge is not None:
        draw_badge(painter, badge, accent, size)
    if pinned:
        draw_pin(painter, size)
    painter.end()
    return QtGui.QIcon(pixmap)


def draw_pin(painter, size):
    """Small white push pin at the top of an icon (pinned buttons)."""
    s = float(size)
    cx, top = s * 0.5, s * 0.03
    head_r = s * 0.11
    outline = QtGui.QPen(QtGui.QColor("#151515"), max(1.0, s * 0.03))
    painter.save()
    painter.translate(cx, top + head_r)
    painter.rotate(30)
    painter.setPen(QtGui.QPen(QtGui.QColor("#f2f2f2"), max(1.2, s * 0.045)))
    painter.drawLine(QtCore.QPointF(0, head_r * 0.6), QtCore.QPointF(0, head_r * 2.4))
    painter.setPen(outline)
    painter.setBrush(QtGui.QColor("#ffffff"))
    painter.drawEllipse(QtCore.QPointF(0, 0), head_r, head_r)
    painter.drawRect(QtCore.QRectF(-head_r * 0.55, head_r * 0.45, head_r * 1.1, head_r * 0.6))
    painter.restore()


def draw_badge(painter, badge, accent, size):
    """Small round badge in the bottom-right corner with a symbol."""
    r = size * 0.26
    c = QtCore.QPointF(size - r - 0.5, size - r - 0.5)
    painter.setPen(QtGui.QPen(QtGui.QColor("#1b1b1b"), max(1.0, size * 0.04)))
    painter.setBrush(QtGui.QBrush(accent))
    painter.drawEllipse(c, r, r)
    fg = QtGui.QColor("#151515")
    pen = _pen(fg, max(1.2, size * 0.06))
    painter.setPen(pen)
    painter.setBrush(QtCore.Qt.NoBrush)
    k = r * 0.55
    if badge == "plus":
        painter.drawLine(QtCore.QPointF(c.x() - k, c.y()), QtCore.QPointF(c.x() + k, c.y()))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() - k), QtCore.QPointF(c.x(), c.y() + k))
    elif badge == "minus":
        painter.drawLine(QtCore.QPointF(c.x() - k, c.y()), QtCore.QPointF(c.x() + k, c.y()))
    elif badge == "camera":
        body = QtCore.QRectF(c.x() - k, c.y() - k * 0.55, k * 1.35, k * 1.1)
        painter.setBrush(fg)
        painter.setPen(QtCore.Qt.NoPen)
        painter.drawRect(body)
        painter.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(body.right(), c.y()),
            QtCore.QPointF(c.x() + k, c.y() - k * 0.55),
            QtCore.QPointF(c.x() + k, c.y() + k * 0.55)]))
    elif badge == "offset":
        painter.drawLine(QtCore.QPointF(c.x() - k, c.y()), QtCore.QPointF(c.x() + k, c.y()))
        for sx in (-1, 1):
            tip = QtCore.QPointF(c.x() + sx * k, c.y())
            painter.drawLine(tip, QtCore.QPointF(tip.x() - sx * k * 0.5, c.y() - k * 0.5))
            painter.drawLine(tip, QtCore.QPointF(tip.x() - sx * k * 0.5, c.y() + k * 0.5))
    elif badge == "tracking":
        painter.drawArc(QtCore.QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k), 30 * 16, 260 * 16)
        painter.setBrush(fg)
        painter.drawEllipse(c, k * 0.3, k * 0.3)
    elif badge == "style":
        painter.setPen(QtCore.Qt.NoPen)
        for i, col in enumerate(("#151515", "#3a3a3a", "#151515")):
            painter.setBrush(QtGui.QColor(col))
            painter.drawEllipse(QtCore.QPointF(c.x() - k + i * k, c.y() + (k * 0.35 if i == 1 else 0)),
                                k * 0.3, k * 0.3)
    elif badge == "range":
        for sx in (-1, 1):
            x = c.x() + sx * k * 0.8
            painter.drawLine(QtCore.QPointF(x, c.y() - k), QtCore.QPointF(x, c.y() + k))
            painter.drawLine(QtCore.QPointF(x, c.y() - k), QtCore.QPointF(x - sx * k * 0.4, c.y() - k))
            painter.drawLine(QtCore.QPointF(x, c.y() + k), QtCore.QPointF(x - sx * k * 0.4, c.y() + k))
    elif badge == "eye":
        lid = QtGui.QPainterPath()
        lid.moveTo(c.x() - k, c.y())
        lid.quadTo(c.x(), c.y() - k * 1.1, c.x() + k, c.y())
        lid.quadTo(c.x(), c.y() + k * 1.1, c.x() - k, c.y())
        painter.drawPath(lid)
        painter.setBrush(fg)
        painter.drawEllipse(c, k * 0.32, k * 0.32)
    elif badge == "selected":
        painter.drawPolyline(QtGui.QPolygonF([
            QtCore.QPointF(c.x() - k, c.y()), QtCore.QPointF(c.x() - k * 0.2, c.y() + k * 0.7),
            QtCore.QPointF(c.x() + k, c.y() - k * 0.7)]))
    elif badge in ("bounce", "flow"):
        path = QtGui.QPainterPath(QtCore.QPointF(c.x() - k, c.y() - k * 0.7))
        if badge == "bounce":     # sharp V at the contact
            path.lineTo(QtCore.QPointF(c.x(), c.y() + k * 0.8))
            path.lineTo(QtCore.QPointF(c.x() + k, c.y() - k * 0.7))
        else:                     # smooth S
            path.cubicTo(QtCore.QPointF(c.x(), c.y() - k * 1.6),
                         QtCore.QPointF(c.x(), c.y() + k * 1.6),
                         QtCore.QPointF(c.x() + k, c.y() + k * 0.7))
        painter.drawPath(path)
    elif badge == "blend":         # ring, one half filled: a pose turning into its mirror
        ring = QtCore.QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k)
        painter.drawEllipse(ring)
        painter.setBrush(fg)
        painter.setPen(QtCore.Qt.NoPen)
        painter.drawPie(ring, 90 * 16, 180 * 16)
    elif badge == "cycle":
        painter.drawArc(QtCore.QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k), 60 * 16, 290 * 16)
        tip = QtCore.QPointF(c.x() + k * 0.5, c.y() - k * 0.87)
        painter.drawLine(tip, QtCore.QPointF(tip.x() - k * 0.55, tip.y() - k * 0.25))
        painter.drawLine(tip, QtCore.QPointF(tip.x() - k * 0.2, tip.y() + k * 0.5))
    elif badge in ("cut", "delete"):
        painter.drawLine(QtCore.QPointF(c.x() - k * 0.75, c.y() - k * 0.75),
                         QtCore.QPointF(c.x() + k * 0.75, c.y() + k * 0.75))
        painter.drawLine(QtCore.QPointF(c.x() + k * 0.75, c.y() - k * 0.75),
                         QtCore.QPointF(c.x() - k * 0.75, c.y() + k * 0.75))
        if badge == "cut":        # scissor rings
            for sx in (-1, 1):
                painter.drawEllipse(QtCore.QPointF(c.x() + sx * k * 0.75, c.y() + k * 0.75),
                                    k * 0.28, k * 0.28)
    elif badge in ("paste", "paste_rel"):
        painter.drawLine(QtCore.QPointF(c.x(), c.y() - k), QtCore.QPointF(c.x(), c.y() + k * 0.4))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() + k * 0.4),
                         QtCore.QPointF(c.x() - k * 0.5, c.y() - k * 0.1))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() + k * 0.4),
                         QtCore.QPointF(c.x() + k * 0.5, c.y() - k * 0.1))
        painter.drawLine(QtCore.QPointF(c.x() - k, c.y() + k * 0.9),
                         QtCore.QPointF(c.x() + k, c.y() + k * 0.9))
        if badge == "paste_rel":
            painter.drawLine(QtCore.QPointF(c.x() + k * 0.45, c.y() - k * 0.75),
                             QtCore.QPointF(c.x() + k, c.y() - k * 0.75))
            painter.drawLine(QtCore.QPointF(c.x() - k, c.y() - k * 0.75),
                             QtCore.QPointF(c.x() - k * 0.45, c.y() - k * 0.75))
    elif badge == "clear":
        painter.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(c.x(), c.y() - k), QtCore.QPointF(c.x() + k * 0.7, c.y()),
            QtCore.QPointF(c.x(), c.y() + k), QtCore.QPointF(c.x() - k * 0.7, c.y())]))
        painter.drawLine(QtCore.QPointF(c.x() - k, c.y() + k), QtCore.QPointF(c.x() + k, c.y() - k))
    elif badge == "all":
        for dx, dy in ((-0.5, -0.5), (0.5, -0.5), (-0.5, 0.5), (0.5, 0.5)):
            painter.setBrush(fg)
            painter.drawEllipse(QtCore.QPointF(c.x() + dx * k, c.y() + dy * k), k * 0.22, k * 0.22)
    elif badge == "character":
        painter.drawEllipse(QtCore.QPointF(c.x(), c.y() - k * 0.55), k * 0.32, k * 0.32)
        painter.drawLine(QtCore.QPointF(c.x(), c.y() - k * 0.2), QtCore.QPointF(c.x(), c.y() + k * 0.4))
        painter.drawLine(QtCore.QPointF(c.x() - k * 0.7, c.y() - k * 0.05),
                         QtCore.QPointF(c.x() + k * 0.7, c.y() - k * 0.05))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() + k * 0.4), QtCore.QPointF(c.x() - k * 0.5, c.y() + k))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() + k * 0.4), QtCore.QPointF(c.x() + k * 0.5, c.y() + k))
    elif badge == "relative":     # two linked rings
        painter.drawEllipse(QtCore.QPointF(c.x() - k * 0.45, c.y()), k * 0.5, k * 0.5)
        painter.drawEllipse(QtCore.QPointF(c.x() + k * 0.45, c.y()), k * 0.5, k * 0.5)
    elif badge == "group":        # square holding three dots
        painter.drawRect(QtCore.QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k))
        painter.setBrush(fg)
        for dx, dy in ((-0.4, 0.35), (0.4, 0.35), (0, -0.4)):
            painter.drawEllipse(QtCore.QPointF(c.x() + dx * k, c.y() + dy * k), k * 0.2, k * 0.2)
    elif badge == "bake":         # arrow down onto a key line
        painter.drawLine(QtCore.QPointF(c.x(), c.y() - k), QtCore.QPointF(c.x(), c.y() + k * 0.3))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() + k * 0.3),
                         QtCore.QPointF(c.x() - k * 0.5, c.y() - k * 0.2))
        painter.drawLine(QtCore.QPointF(c.x(), c.y() + k * 0.3),
                         QtCore.QPointF(c.x() + k * 0.5, c.y() - k * 0.2))
        painter.setBrush(fg)
        painter.drawRect(QtCore.QRectF(c.x() - k, c.y() + k * 0.7, 2 * k, k * 0.3))
    elif badge == "cancel":       # back arrow
        painter.drawArc(QtCore.QRectF(c.x() - k * 0.8, c.y() - k * 0.6, k * 1.8, k * 1.6),
                        -90 * 16, 220 * 16)
        tip = QtCore.QPointF(c.x() - k * 0.55, c.y() - k * 0.45)
        painter.drawLine(tip, QtCore.QPointF(tip.x() + k * 0.5, tip.y() - k * 0.4))
        painter.drawLine(tip, QtCore.QPointF(tip.x() + k * 0.5, tip.y() + k * 0.4))
    elif badge == "object":       # axis tripod (the control's own axes)
        for angle in (90, 210, 330):
            a = math.radians(angle)
            painter.drawLine(c, QtCore.QPointF(c.x() + math.cos(a) * k * 1.15,
                                               c.y() - math.sin(a) * k * 1.15))
    elif badge == "grab":         # hook closing on a dot
        painter.drawArc(QtCore.QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k), 90 * 16, 250 * 16)
        painter.setBrush(fg)
        painter.drawEllipse(c, k * 0.32, k * 0.32)
    elif badge == "release":      # dot with an arrow leaving it
        painter.setBrush(fg)
        painter.drawEllipse(QtCore.QPointF(c.x() - k * 0.55, c.y() + k * 0.55), k * 0.3, k * 0.3)
        painter.setBrush(QtCore.Qt.NoBrush)
        tip = QtCore.QPointF(c.x() + k * 0.8, c.y() - k * 0.8)
        painter.drawLine(QtCore.QPointF(c.x() - k * 0.2, c.y() + k * 0.2), tip)
        painter.drawLine(tip, QtCore.QPointF(tip.x() - k * 0.6, tip.y()))
        painter.drawLine(tip, QtCore.QPointF(tip.x(), tip.y() + k * 0.6))
    elif isinstance(badge, str) and len(badge) <= 2:
        font = QtGui.QFont()
        font.setPixelSize(max(6, int(r * 1.5)))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r),
                         QtCore.Qt.AlignCenter, badge)
    else:
        painter.setBrush(fg)
        painter.drawEllipse(c, k * 0.35, k * 0.35)


BADGES = ("plus", "minus", "camera", "offset", "tracking", "style", "range",
          "eye", "selected", "bounce", "flow", "cycle", "cut", "delete", "paste",
          "paste_rel", "clear", "all", "character", "relative", "group", "bake",
          "cancel", "object", "grab", "release", "blend", "dot")


def draw_expand_arrow(painter, rect, expanded, vertical=False, color=None):
    """Tiny triangle on an expandable tool button: points to where the
    variant buttons appear (or back, when they are showing)."""
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(color or QtGui.QColor("#d8d8d8"))
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    if vertical:
        pts = ((x, y), (x + w, y), (x + w / 2.0, y + h)) if not expanded else \
              ((x, y + h), (x + w, y + h), (x + w / 2.0, y))
    else:
        pts = ((x, y), (x, y + h), (x + w, y + h / 2.0)) if not expanded else \
              ((x + w, y), (x + w, y + h), (x, y + h / 2.0))
    painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(px, py) for px, py in pts]))


def make_warning_icon(size=32):
    """Return a warning ⚠ icon used when a tool is not installed."""
    return _generate_icon("warning", "settings", size)


def make_group_icon(group, size=32):
    """Fold-out group button: four tiles in the group colour and a small arrow."""
    accent = GROUP_COLORS.get(group, GROUP_COLORS["settings"])
    pixmap, painter = _begin_pixmap(size)
    _draw_background(painter, size)
    m, gap = size * 0.2, size * 0.08
    tile = (size - 2 * m - gap) / 2.0
    painter.setPen(QtCore.Qt.NoPen)
    for row in range(2):
        for col in range(2):
            color = QtGui.QColor(accent)
            if (row + col) % 2:
                color.setAlpha(150)
            painter.setBrush(color)
            painter.drawRoundedRect(QtCore.QRectF(m + col * (tile + gap), m * 0.85 + row * (tile + gap),
                                                  tile, tile), size * 0.04, size * 0.04)
    _draw_fold_arrow(painter, size)
    painter.end()
    return QtGui.QIcon(pixmap)


def make_more_icon(size=32):
    """The More button: three dots and a small arrow."""
    pixmap, painter = _begin_pixmap(size)
    _draw_background(painter, size)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(_FG_COLOR)
    r = size * 0.075
    for i in (-1, 0, 1):
        painter.drawEllipse(QtCore.QPointF(size / 2.0 + i * size * 0.22, size * 0.44), r, r)
    _draw_fold_arrow(painter, size)
    painter.end()
    return QtGui.QIcon(pixmap)


# Bands of the little Maya window drawn by make_dock_icon, as fractions of
# the icon height: (top, height).
_DOCK_BANDS = {
    "status_line": (0.14, 0.07),
    "shelf":       (0.25, 0.09),
    "viewport":    (0.38, 0.34),
    "timeline":    (0.78, 0.07),
}


def make_dock_icon(position, size=32):
    """Where the toolbar docks: a small Maya window with the bar in it.

    ``position`` is one of ``atk_workspace.DOCK_POSITIONS``.  The Maya
    parts are grey bands (the one the bar docks against is lighter) and
    the toolbar is a bright strip beside it.
    """
    pixmap, painter = _begin_pixmap(size)
    s = float(size)
    m = s * 0.06
    frame = QtCore.QRectF(m, m * 1.4, s - 2 * m, s - 2.8 * m)
    painter.setPen(QtGui.QPen(_BORDER_COLOR, max(1.0, s * 0.03)))
    painter.setBrush(_BG_COLOR)
    painter.drawRoundedRect(frame, s * 0.06, s * 0.06)

    anchor = position.replace("above_", "").replace("below_", "")
    if position in ("left", "right"):
        anchor = "viewport"
    inner_l, inner_w = frame.left() + s * 0.06, frame.width() - s * 0.12
    painter.setPen(QtCore.Qt.NoPen)
    for band, (top, height) in _DOCK_BANDS.items():
        lit = band == anchor and position != "floating"
        painter.setBrush(QtGui.QColor("#8a8a8a" if lit else "#4a4a4a"))
        painter.drawRect(QtCore.QRectF(inner_l, s * top, inner_w, s * height))

    bar = QtGui.QColor("#4FC3F7")
    thick = s * 0.07
    if position == "floating":
        rect = QtCore.QRectF(s * 0.30, s * 0.47, s * 0.48, thick * 1.3)
        painter.setBrush(QtGui.QColor(0, 0, 0, 120))
        painter.drawRect(rect.translated(s * 0.03, s * 0.03))
    elif position in ("left", "right"):
        top, height = _DOCK_BANDS["viewport"]
        x = inner_l if position == "left" else inner_l + inner_w - thick
        rect = QtCore.QRectF(x, s * top, thick, s * height)
    else:
        top, height = _DOCK_BANDS.get(anchor, _DOCK_BANDS["timeline"])
        if position.startswith("above_"):
            y = s * top - thick * 0.6 if anchor != "viewport" else s * top
        else:
            y = s * (top + height) - thick * 0.4 if anchor != "viewport" \
                else s * (top + height) - thick
        rect = QtCore.QRectF(inner_l, y, inner_w, thick)
    painter.setBrush(bar)
    painter.drawRect(rect)
    painter.end()
    return QtGui.QIcon(pixmap)


def _begin_pixmap(size):
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    return pixmap, painter


def _draw_fold_arrow(painter, size):
    """Small down-pointing triangle in the bottom-right corner."""
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(_FG_COLOR)
    s = size * 0.16
    x, y = size * 0.82, size * 0.84
    painter.drawPolygon(QtGui.QPolygonF([
        QtCore.QPointF(x - s / 2.0, y - s / 3.0),
        QtCore.QPointF(x + s / 2.0, y - s / 3.0),
        QtCore.QPointF(x, y + s / 3.0),
    ]))


# ---------------------------------------------------------------------------
# Internal — icon generation
# ---------------------------------------------------------------------------

def _generate_icon(icon_key, group, size):
    """Create a QIcon by painting onto a QPixmap."""
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.transparent)

    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)

    accent = GROUP_COLORS.get(group, GROUP_COLORS["settings"])

    _draw_background(painter, size)
    _draw_symbol(painter, icon_key, accent, size)

    painter.end()
    return QtGui.QIcon(pixmap)


def _draw_background(painter, size):
    """Rounded-rect dark background with a subtle border."""
    r = size * 0.15
    rect = QtCore.QRectF(0.5, 0.5, size - 1, size - 1)

    painter.setBrush(QtGui.QBrush(_BG_COLOR))
    painter.setPen(QtGui.QPen(_BORDER_COLOR, 1.0))
    painter.drawRoundedRect(rect, r, r)


def _pen(color, width=1.8):
    p = QtGui.QPen(color, width)
    p.setCapStyle(QtCore.Qt.RoundCap)
    p.setJoinStyle(QtCore.Qt.RoundJoin)
    return p


def _draw_symbol(painter, icon_key, accent, size):
    """Dispatch to the appropriate drawing function."""
    s = size
    m = s * 0.18   # margin from edge
    painter.setPen(_pen(accent, s * 0.06))
    painter.setBrush(QtCore.Qt.NoBrush)

    dispatch = {
        "gear":    _draw_gear,
        "tween":   _draw_tween,
        "frames":  _draw_frames,
        "noise":   _draw_noise,
        "overlap": _draw_overlap,
        "pivot":   _draw_pivot,
        "onion":   _draw_onion,
        "snap":    _draw_snap,
        "wire":    _draw_wire,
        "reset":   _draw_reset,
        "mirror":  _draw_mirror,
        "mirror_pose": _draw_mirror_pose,
        "arc_trail": _draw_arc_trail,
        "save":     _draw_save,
        "library":  _draw_library,
        "user_dir": _draw_user_dir,
        "bookmark": _draw_bookmark,
        "warning":  _draw_warning,
        "stagger":  _draw_stagger,
        "cleanup":  _draw_cleanup,
        "tweaker":  _draw_tweaker,
        "key_edit": _draw_key_edit,
        "tumble":   _draw_tumble,
        "temp_ctrl": _draw_temp_ctrl,
        "search":   _draw_search,
    }

    fn = dispatch.get(icon_key, _draw_generic)
    fn(painter, accent, s, m)


# ── Individual symbol painters ──────────────────────────────────────────────


def _draw_overlap(painter, accent, s, m):
    """Three pendulum poses; visible even when the installed PNG is missing."""
    pivot = QtCore.QPointF(s * .5, s * .2)
    for x, y, color in ((.23, .68, accent.darker(190)),
                        (.5, .79, accent.darker(135)),
                        (.79, .66, accent)):
        point = QtCore.QPointF(s * x, s * y)
        painter.setPen(_pen(color, s * .055))
        painter.drawLine(pivot, point)
        painter.setBrush(color)
        painter.drawEllipse(point, s * .09, s * .09)
    painter.setBrush(_FG_COLOR)
    painter.setPen(QtCore.Qt.NoPen)
    painter.drawEllipse(pivot, s * .055, s * .055)

def _draw_search(painter, accent, s, m):
    """Magnifier with a short spark of text lines inside the lens."""
    c = QtCore.QPointF(s * .43, s * .43)
    r = s * .21
    painter.setPen(_pen(_FG_COLOR, s * .075))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawEllipse(c, r, r)
    painter.setPen(_pen(accent, s * .11))
    painter.drawLine(QtCore.QPointF(s * .59, s * .59), QtCore.QPointF(s * .79, s * .79))
    painter.setPen(_pen(accent, s * .05))
    painter.drawLine(QtCore.QPointF(s * .35, s * .39), QtCore.QPointF(s * .51, s * .39))
    painter.drawLine(QtCore.QPointF(s * .35, s * .48), QtCore.QPointF(s * .46, s * .48))


def _draw_gear(painter, accent, s, m):
    """8-tooth gear."""
    cx, cy = s / 2, s / 2
    outer_r = s * 0.36
    inner_r = s * 0.24
    hole_r  = s * 0.10
    teeth   = 8

    path = QtGui.QPainterPath()
    for i in range(teeth * 2):
        angle = math.radians(i * 360 / (teeth * 2))
        r = outer_r if i % 2 == 0 else inner_r
        x = cx + r * math.cos(angle)
        y = cy + r * math.sin(angle)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()

    painter.setPen(_pen(accent, s * 0.05))
    painter.setBrush(QtGui.QBrush(accent.darker(200)))
    painter.drawPath(path)

    # Centre hole
    painter.setBrush(QtGui.QBrush(_BG_COLOR))
    painter.setPen(_pen(accent, s * 0.04))
    painter.drawEllipse(QtCore.QPointF(cx, cy), hole_r, hole_r)


def _draw_tween(painter, accent, s, m):
    """Three vertical bars — left/right dimmed, centre highlighted."""
    bar_w = s * 0.13
    gap   = s * 0.07
    total = bar_w * 3 + gap * 2
    x0    = (s - total) / 2
    bar_h_side   = s * 0.45
    bar_h_center = s * 0.60
    cy = s / 2

    dim = accent.darker(180)

    for i, (bh, col) in enumerate([(bar_h_side, dim), (bar_h_center, accent), (bar_h_side, dim)]):
        x = x0 + i * (bar_w + gap)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QBrush(col))
        painter.drawRoundedRect(
            QtCore.QRectF(x, cy - bh / 2, bar_w, bh),
            bar_w * 0.3, bar_w * 0.3
        )


def _draw_frames(painter, accent, s, m):
    """Up arrow above, down arrow below — add/remove frames."""
    cx = s / 2
    aw = s * 0.30   # arrow width (half)
    ah = s * 0.22   # arrow height
    gap = s * 0.06
    shaft_w = s * 0.10

    painter.setPen(QtCore.Qt.NoPen)

    # Up arrow
    up_tip = s * 0.12
    up_base = up_tip + ah
    tri_up = QtGui.QPolygonF([
        QtCore.QPointF(cx, up_tip),
        QtCore.QPointF(cx - aw, up_base),
        QtCore.QPointF(cx + aw, up_base),
    ])
    painter.setBrush(QtGui.QBrush(accent))
    painter.drawPolygon(tri_up)
    # shaft
    painter.drawRect(QtCore.QRectF(cx - shaft_w / 2, up_base, shaft_w, s * 0.12))

    # Down arrow
    dn_tip = s * 0.88
    dn_base = dn_tip - ah
    tri_dn = QtGui.QPolygonF([
        QtCore.QPointF(cx, dn_tip),
        QtCore.QPointF(cx - aw, dn_base),
        QtCore.QPointF(cx + aw, dn_base),
    ])
    painter.setBrush(QtGui.QBrush(accent.darker(140)))
    painter.drawPolygon(tri_dn)
    painter.drawRect(QtCore.QRectF(cx - shaft_w / 2, dn_base - s * 0.12, shaft_w, s * 0.12))


def _draw_noise(painter, accent, s, m):
    """Jagged zigzag wave across the middle."""
    painter.setPen(_pen(accent, s * 0.07))
    painter.setBrush(QtCore.Qt.NoBrush)

    path = QtGui.QPainterPath()
    n = 6
    y_amp = s * 0.25
    cy = s / 2
    xs = [m + (s - 2 * m) * i / n for i in range(n + 1)]

    path.moveTo(xs[0], cy)
    for i, x in enumerate(xs[1:], 1):
        y = cy - y_amp if i % 2 == 1 else cy + y_amp
        path.lineTo(x, y)

    painter.drawPath(path)


def _draw_pivot(painter, accent, s, m):
    """Circle with crosshair + offset smaller dot representing a pivot."""
    cx, cy = s / 2, s / 2
    r = s * 0.28
    dot_r = s * 0.08
    offset = s * 0.22

    # Main circle
    painter.setPen(_pen(accent, s * 0.055))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)

    # Cross
    painter.drawLine(QtCore.QPointF(cx, cy - r), QtCore.QPointF(cx, cy + r))
    painter.drawLine(QtCore.QPointF(cx - r, cy), QtCore.QPointF(cx + r, cy))

    # Offset pivot dot
    painter.setBrush(QtGui.QBrush(accent))
    painter.setPen(QtCore.Qt.NoPen)
    painter.drawEllipse(QtCore.QPointF(cx + offset, cy - offset), dot_r, dot_r)


def _draw_onion(painter, accent, s, m):
    """Three overlapping circles with decreasing opacity."""
    cx, cy = s / 2, s / 2
    r = s * 0.22
    shift = s * 0.16

    for i, (dx, alpha) in enumerate([(-shift, 80), (0, 160), (shift, 80)]):
        col = QtGui.QColor(accent)
        col.setAlpha(alpha)
        painter.setPen(_pen(col, s * 0.055))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawEllipse(QtCore.QPointF(cx + dx, cy), r, r)


def _draw_snap(painter, accent, s, m):
    """Two overlapping circles with an arrow — snap/align symbol."""
    cx, cy = s / 2, s / 2
    r = s * 0.18
    offset = s * 0.16

    # Source circle (left)
    painter.setPen(_pen(accent.darker(160), s * 0.055))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawEllipse(QtCore.QPointF(cx - offset, cy), r, r)

    # Target circle (right)
    painter.setPen(_pen(accent, s * 0.055))
    painter.drawEllipse(QtCore.QPointF(cx + offset, cy), r, r)

    # Arrow from source to target
    arrow_y = cy
    arrow_x0 = cx - offset + r + s * 0.04
    arrow_x1 = cx + offset - r - s * 0.04
    painter.setPen(_pen(accent, s * 0.06))
    painter.drawLine(QtCore.QPointF(arrow_x0, arrow_y),
                     QtCore.QPointF(arrow_x1, arrow_y))

    # Arrowhead
    ah = s * 0.08
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QBrush(accent))
    arrow_head = QtGui.QPolygonF([
        QtCore.QPointF(arrow_x1, arrow_y),
        QtCore.QPointF(arrow_x1 - ah, arrow_y - ah * 0.7),
        QtCore.QPointF(arrow_x1 - ah, arrow_y + ah * 0.7),
    ])
    painter.drawPolygon(arrow_head)


def _draw_wire(painter, accent, s, m):
    """Star/asterisk-like polygon outline representing a rig control."""
    cx, cy = s / 2, s / 2
    outer_r = s * 0.36
    inner_r = s * 0.16
    points = 5
    path = QtGui.QPainterPath()

    for i in range(points * 2):
        angle = math.radians(i * 360 / (points * 2) - 90)
        r = outer_r if i % 2 == 0 else inner_r
        x = cx + r * math.cos(angle)
        y = cy + r * math.sin(angle)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()

    painter.setPen(_pen(accent, s * 0.055))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawPath(path)


def _draw_reset(painter, accent, s, m):
    """Circular arrow (↺) — reset / undo symbol."""
    cx, cy = s / 2, s / 2
    r = s * 0.29
    gap_angle = 70   # degrees of the circle that are open

    rect = QtCore.QRectF(cx - r, cy - r, r * 2, r * 2)
    painter.setPen(_pen(accent, s * 0.07))
    painter.setBrush(QtCore.Qt.NoBrush)
    # Arc going most of the way around (anticlockwise gap at top-right)
    painter.drawArc(rect, int((90 + gap_angle / 2) * 16), int((360 - gap_angle) * 16))

    # Arrowhead at the end of the arc
    end_angle = math.radians(90 - gap_angle / 2)
    ax = cx + r * math.cos(end_angle)
    ay = cy - r * math.sin(end_angle)
    aw = s * 0.12
    ah = s * 0.14
    # Rotate arrowhead tangent to the circle at that point
    tangent = end_angle + math.pi / 2
    tip_x = ax + aw * math.cos(tangent - 0.4)
    tip_y = ay - aw * math.sin(tangent - 0.4)

    arrow = QtGui.QPolygonF([
        QtCore.QPointF(ax, ay),
        QtCore.QPointF(ax - ah * math.cos(tangent + 0.9),
                       ay + ah * math.sin(tangent + 0.9)),
        QtCore.QPointF(tip_x, tip_y),
    ])
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QBrush(accent))
    painter.drawPolygon(arrow)


def _draw_save(painter, accent, s, m):
    """Floppy-disk silhouette with a small + badge."""
    x0, y0 = m, m
    w = s - 2 * m
    h = s - 2 * m
    notch = w * 0.25
    corner = w * 0.10

    # Floppy body
    path = QtGui.QPainterPath()
    path.moveTo(x0, y0 + notch)
    path.lineTo(x0, y0 + h - corner)
    path.quadTo(x0, y0 + h, x0 + corner, y0 + h)
    path.lineTo(x0 + w - corner, y0 + h)
    path.quadTo(x0 + w, y0 + h, x0 + w, y0 + h - corner)
    path.lineTo(x0 + w, y0)
    path.lineTo(x0 + notch, y0)
    path.closeSubpath()

    painter.setPen(_pen(accent, s * 0.055))
    painter.setBrush(QtGui.QBrush(accent.darker(220)))
    painter.drawPath(path)

    # Label area (lower portion)
    label_h = h * 0.38
    painter.setBrush(QtGui.QBrush(accent.darker(160)))
    painter.setPen(QtCore.Qt.NoPen)
    painter.drawRect(QtCore.QRectF(x0 + w * 0.10, y0 + h - label_h, w * 0.80, label_h * 0.85))

    # Top slot (shutter)
    shutter_w = w * 0.45
    shutter_h = h * 0.22
    painter.setBrush(QtGui.QBrush(accent.darker(180)))
    painter.drawRect(QtCore.QRectF(x0 + w * 0.30, y0, shutter_w, shutter_h))

    # + badge (bottom-right)
    bx = x0 + w * 0.72
    by = y0 + h * 0.68
    br = s * 0.12
    painter.setBrush(QtGui.QBrush(accent))
    painter.setPen(QtCore.Qt.NoPen)
    painter.drawEllipse(QtCore.QPointF(bx, by), br, br)
    pw = s * 0.055
    painter.setPen(_pen(_BG_COLOR, pw))
    painter.drawLine(QtCore.QPointF(bx - br * 0.6, by), QtCore.QPointF(bx + br * 0.6, by))
    painter.drawLine(QtCore.QPointF(bx, by - br * 0.6), QtCore.QPointF(bx, by + br * 0.6))


def _draw_mirror(painter, accent, s, m):
    """Two mirrored arrows around a vertical center line."""
    cx = s / 2.0

    painter.setPen(_pen(accent, s * 0.05))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawLine(QtCore.QPointF(cx, m), QtCore.QPointF(cx, s - m))

    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QBrush(accent))

    left = QtGui.QPolygonF([
        QtCore.QPointF(cx - s * 0.08, s * 0.30),
        QtCore.QPointF(cx - s * 0.30, s * 0.30),
        QtCore.QPointF(cx - s * 0.22, s * 0.20),
        QtCore.QPointF(cx - s * 0.40, s * 0.38),
        QtCore.QPointF(cx - s * 0.22, s * 0.56),
        QtCore.QPointF(cx - s * 0.30, s * 0.46),
        QtCore.QPointF(cx - s * 0.08, s * 0.46),
    ])
    right = QtGui.QPolygonF([
        QtCore.QPointF(cx + s * 0.08, s * 0.54),
        QtCore.QPointF(cx + s * 0.30, s * 0.54),
        QtCore.QPointF(cx + s * 0.22, s * 0.64),
        QtCore.QPointF(cx + s * 0.40, s * 0.46),
        QtCore.QPointF(cx + s * 0.22, s * 0.28),
        QtCore.QPointF(cx + s * 0.30, s * 0.38),
        QtCore.QPointF(cx + s * 0.08, s * 0.38),
    ])
    painter.drawPolygon(left)
    painter.drawPolygon(right)


def _draw_mirror_pose(painter, accent, s, m):
    """A running figure and its mirror image either side of a dashed line."""
    cx = s / 2.0
    dash = QtGui.QPen(accent, max(1.0, s * 0.03))
    dash.setStyle(QtCore.Qt.DashLine)
    painter.setPen(dash)
    painter.drawLine(QtCore.QPointF(cx, m), QtCore.QPointF(cx, s - m))

    # (x, y) in 0..1 of the left half; mirrored for the right figure.
    head = (0.27, 0.20)
    limbs = [((0.27, 0.28), (0.31, 0.55)),
             ((0.28, 0.34), (0.14, 0.42)), ((0.14, 0.42), (0.10, 0.31)),
             ((0.28, 0.34), (0.41, 0.39)), ((0.41, 0.39), (0.45, 0.28)),
             ((0.31, 0.55), (0.44, 0.66)), ((0.44, 0.66), (0.41, 0.83)),
             ((0.31, 0.55), (0.20, 0.69)), ((0.20, 0.69), (0.09, 0.72))]
    for colour, flip in ((accent, False), (accent.lighter(160), True)):
        def pt(p):
            x = (1.0 - p[0]) if flip else p[0]
            return QtCore.QPointF(x * s, p[1] * s)
        pen = _pen(colour, s * 0.06)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        for a, b in limbs:
            painter.drawLine(pt(a), pt(b))
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QBrush(colour))
        painter.drawEllipse(pt(head), s * 0.075, s * 0.075)


def _draw_arc_trail(painter, accent, s, m):
    """A bouncing path: frame dots bunch up at the top of the arc (ease),
    spread out on the way down, and a ball sits on the current frame."""
    pts = []
    n = 9
    for i in range(n):
        u = i / float(n - 1)
        # time -> position along a parabola, eased toward the apex
        x = m + (s - 2 * m) * u
        y = s - m - (s - 2.4 * m) * (1 - (2 * u - 1) ** 2)
        pts.append(QtCore.QPointF(x, y))
    path = QtGui.QPainterPath(pts[0])
    for p in pts[1:]:
        path.lineTo(p)
    painter.setPen(_pen(accent.darker(150), s * 0.045))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawPath(path)
    painter.setPen(QtCore.Qt.NoPen)
    for i, p in enumerate(pts):
        painter.setBrush(_FG_COLOR if i in (0, 4) else accent)
        r = s * (0.055 if i in (0, 4) else 0.035)
        if i in (0, 4):
            painter.drawRect(QtCore.QRectF(p.x() - r, p.y() - r, 2 * r, 2 * r))
        else:
            painter.drawEllipse(p, r, r)
    painter.setBrush(_FG_COLOR)
    painter.drawEllipse(pts[6], s * 0.09, s * 0.09)


def _draw_key_edit(painter, accent, s, m):
    """Two stacked key diamonds (a copied key) over a timeline."""
    y = s * 0.72
    painter.setPen(_pen(accent.darker(150), s * 0.045))
    painter.drawLine(QtCore.QPointF(m, y), QtCore.QPointF(s - m, y))
    for i in range(5):
        x = m + (s - 2 * m) * i / 4.0
        painter.drawLine(QtCore.QPointF(x, y - s * 0.04), QtCore.QPointF(x, y + s * 0.04))

    def diamond(cx, cy, r, fill):
        painter.setPen(_pen(accent, s * 0.05))
        painter.setBrush(fill)
        painter.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(cx, cy - r), QtCore.QPointF(cx + r, cy),
            QtCore.QPointF(cx, cy + r), QtCore.QPointF(cx - r, cy)]))

    r = s * 0.16
    diamond(s * 0.40, s * 0.40, r, QtGui.QBrush(_BG_COLOR))
    diamond(s * 0.58, s * 0.50, r, QtGui.QBrush(accent))


def _draw_tumble(painter, accent, s, m):
    """An orbit around a selected object: tilted ellipse with an arrow."""
    cx, cy = s / 2.0, s / 2.0
    painter.setPen(_pen(accent, s * 0.06))
    painter.setBrush(QtCore.Qt.NoBrush)
    rect = QtCore.QRectF(m, cy - s * 0.17, s - 2 * m, s * 0.34)
    painter.drawArc(rect, 200 * 16, 300 * 16)
    tip = QtCore.QPointF(m + s * 0.05, cy + s * 0.06)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(accent)
    painter.drawPolygon(QtGui.QPolygonF([
        tip, QtCore.QPointF(tip.x() + s * 0.15, tip.y() - s * 0.02),
        QtCore.QPointF(tip.x() + s * 0.04, tip.y() - s * 0.14)]))
    painter.setBrush(_FG_COLOR)
    box = s * 0.11
    painter.drawRect(QtCore.QRectF(cx - box, cy - box, 2 * box, 2 * box))


def _draw_temp_ctrl(painter, accent, s, m):
    """An orb (three rings) over a small rig control square: a temporary
    control that drives the rig."""
    c = QtCore.QPointF(s * 0.44, s * 0.42)
    r = s * 0.3
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.setPen(_pen(accent, s * 0.055))
    painter.drawEllipse(c, r, r)
    painter.drawEllipse(c, r, r * 0.38)
    painter.drawEllipse(c, r * 0.38, r)
    painter.setPen(_pen(_FG_COLOR, s * 0.05))
    box = s * 0.12
    painter.drawRect(QtCore.QRectF(s * 0.78 - box, s * 0.8 - box, 2 * box, 2 * box))
    painter.drawLine(QtCore.QPointF(c.x() + r * 0.72, c.y() + r * 0.72),
                     QtCore.QPointF(s * 0.78 - box, s * 0.8 - box))


def _draw_library(painter, accent, s, m):
    """Open book — pose/animation library symbol."""
    cx, cy = s / 2, s / 2
    bw = s * 0.32  # half-width of book
    bh = s * 0.30  # half-height of book

    # Left page
    painter.setPen(_pen(accent, s * 0.055))
    painter.setBrush(QtGui.QBrush(accent.darker(220)))
    left = QtGui.QPainterPath()
    left.moveTo(cx, cy - bh)
    left.quadTo(cx - bw * 0.5, cy - bh, cx - bw, cy - bh * 0.7)
    left.lineTo(cx - bw, cy + bh * 0.7)
    left.quadTo(cx - bw * 0.5, cy + bh, cx, cy + bh)
    left.closeSubpath()
    painter.drawPath(left)

    # Right page
    right = QtGui.QPainterPath()
    right.moveTo(cx, cy - bh)
    right.quadTo(cx + bw * 0.5, cy - bh, cx + bw, cy - bh * 0.7)
    right.lineTo(cx + bw, cy + bh * 0.7)
    right.quadTo(cx + bw * 0.5, cy + bh, cx, cy + bh)
    right.closeSubpath()
    painter.drawPath(right)

    # Spine
    painter.setPen(_pen(accent, s * 0.06))
    painter.drawLine(QtCore.QPointF(cx, cy - bh), QtCore.QPointF(cx, cy + bh))

    # Text lines on left page
    painter.setPen(_pen(accent.lighter(130), s * 0.03))
    for dy in [-bh * 0.3, 0, bh * 0.3]:
        painter.drawLine(
            QtCore.QPointF(cx - bw * 0.75, cy + dy),
            QtCore.QPointF(cx - bw * 0.15, cy + dy),
        )


def _draw_user_dir(painter, accent, s, m):
    """User + folder glyph for directory checks."""
    # Folder base
    fx = m * 0.75
    fy = s * 0.47
    fw = s - (m * 1.5)
    fh = s * 0.33
    painter.setPen(_pen(accent, s * 0.05))
    painter.setBrush(QtGui.QBrush(accent.darker(220)))
    painter.drawRoundedRect(QtCore.QRectF(fx, fy, fw, fh), s * 0.07, s * 0.07)

    # Folder tab
    tab = QtGui.QPainterPath()
    tab.moveTo(fx + fw * 0.05, fy)
    tab.lineTo(fx + fw * 0.28, fy)
    tab.lineTo(fx + fw * 0.36, fy - s * 0.10)
    tab.lineTo(fx + fw * 0.62, fy - s * 0.10)
    tab.lineTo(fx + fw * 0.72, fy)
    painter.drawPath(tab)

    # User bust
    head_r = s * 0.11
    head_cx = s * 0.30
    head_cy = s * 0.24
    painter.setPen(_pen(_FG_COLOR, s * 0.045))
    painter.setBrush(QtGui.QBrush(_BG_COLOR))
    painter.drawEllipse(QtCore.QPointF(head_cx, head_cy), head_r, head_r)

    shoulders = QtGui.QPainterPath()
    shoulders.moveTo(head_cx - s * 0.18, s * 0.44)
    shoulders.quadTo(head_cx, s * 0.30, head_cx + s * 0.18, s * 0.44)
    painter.drawPath(shoulders)


def _draw_warning(painter, accent, s, m):
    """Warning triangle ⚠."""
    cx = s / 2
    tip_y = m + s * 0.05
    base_y = s - m
    bw = s * 0.38

    tri = QtGui.QPolygonF([
        QtCore.QPointF(cx, tip_y),
        QtCore.QPointF(cx - bw, base_y),
        QtCore.QPointF(cx + bw, base_y),
    ])
    painter.setPen(_pen(QtGui.QColor("#FFB74D"), s * 0.055))
    painter.setBrush(QtGui.QBrush(QtGui.QColor("#FFB74D").darker(220)))
    painter.drawPolygon(tri)

    # Exclamation mark
    painter.setPen(_pen(QtGui.QColor("#FFB74D"), s * 0.08))
    mid_x = cx
    painter.drawLine(QtCore.QPointF(mid_x, tip_y + s * 0.20),
                     QtCore.QPointF(mid_x, base_y - s * 0.18))
    painter.setBrush(QtGui.QBrush(QtGui.QColor("#FFB74D")))
    painter.setPen(QtCore.Qt.NoPen)
    dot_r = s * 0.06
    painter.drawEllipse(QtCore.QPointF(mid_x, base_y - s * 0.10), dot_r, dot_r)


def _draw_bookmark(painter, accent, s, m):
    """Bookmark ribbon — classic pointed-bottom ribbon shape."""
    bw = s * 0.34    # half-width of ribbon
    top = m
    bottom = s - m
    notch = s * 0.22  # depth of the V-notch at the bottom

    cx = s / 2.0
    path = QtGui.QPainterPath()
    path.moveTo(cx - bw, top)
    path.lineTo(cx + bw, top)
    path.lineTo(cx + bw, bottom - notch)
    path.lineTo(cx, bottom)
    path.lineTo(cx - bw, bottom - notch)
    path.closeSubpath()

    painter.setPen(_pen(accent, s * 0.055))
    painter.setBrush(QtGui.QBrush(accent.darker(210)))
    painter.drawPath(path)

    # Small horizontal line accent near the top
    painter.setPen(_pen(accent.lighter(130), s * 0.04))
    painter.drawLine(
        QtCore.QPointF(cx - bw * 0.55, top + s * 0.20),
        QtCore.QPointF(cx + bw * 0.55, top + s * 0.20),
    )


def _draw_stagger(painter, accent, s, m):
    """Three key bars, each starting later than the one above - staggered keys."""
    bar_h = s * 0.11
    length = s * 0.40
    painter.setPen(QtCore.Qt.NoPen)
    for row, color in enumerate((accent, accent.darker(125), accent.darker(160))):
        x = m + row * s * 0.12
        y = s * 0.24 + row * s * 0.21
        painter.setBrush(QtGui.QBrush(color))
        painter.drawRoundedRect(QtCore.QRectF(x, y, length, bar_h), bar_h / 2, bar_h / 2)
        painter.setBrush(QtGui.QBrush(_FG_COLOR))
        painter.drawEllipse(QtCore.QPointF(x + bar_h * 0.5, y + bar_h * 0.5),
                            bar_h * 0.62, bar_h * 0.62)


def _draw_cleanup(painter, accent, s, m):
    """A curve with one key kept and one key struck out - key clean-up."""
    path = QtGui.QPainterPath()
    path.moveTo(m, s * 0.66)
    path.cubicTo(s * 0.36, s * 0.66, s * 0.40, s * 0.30, s * 0.62, s * 0.30)
    path.lineTo(s - m, s * 0.30)
    painter.setPen(_pen(accent, s * 0.06))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawPath(path)

    # Kept keys
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QBrush(_FG_COLOR))
    for x, y in ((m, s * 0.66), (s * 0.62, s * 0.30)):
        painter.drawEllipse(QtCore.QPointF(x, y), s * 0.065, s * 0.065)

    # Removed (redundant) key: a small cross on the flat hold
    cx, cy, r = s * 0.80, s * 0.30, s * 0.085
    painter.setPen(_pen(QtGui.QColor("#ef6464"), s * 0.07))
    painter.drawLine(QtCore.QPointF(cx - r, cy - r), QtCore.QPointF(cx + r, cy + r))
    painter.drawLine(QtCore.QPointF(cx - r, cy + r), QtCore.QPointF(cx + r, cy - r))


def _draw_tweaker(painter, accent, s, m):
    """A surface pushed down by a brush, its old shape dashed - Animation Tweaker."""
    def surface(peak):
        path = QtGui.QPainterPath()
        path.moveTo(m, s * 0.70)
        path.cubicTo(s * 0.32, s * 0.70, s * 0.36, peak, s * 0.5, peak)
        path.cubicTo(s * 0.64, peak, s * 0.68, s * 0.70, s - m, s * 0.70)
        return path

    ghost = _pen(accent.darker(190), s * 0.045)
    ghost.setStyle(QtCore.Qt.DashLine)
    painter.setPen(ghost)
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawPath(surface(s * 0.48))
    painter.setPen(_pen(accent, s * 0.07))
    painter.drawPath(surface(s * 0.66))

    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QBrush(_FG_COLOR))
    for x, y in ((m, 0.70), (s * 0.5, 0.66), (s - m, 0.70)):
        painter.drawEllipse(QtCore.QPointF(x, s * y), s * 0.055, s * 0.055)

    # Brush ring and push arrow
    painter.setPen(_pen(_FG_COLOR, s * 0.055))
    painter.setBrush(QtCore.Qt.NoBrush)
    painter.drawEllipse(QtCore.QPointF(s * 0.5, s * 0.30), s * 0.11, s * 0.11)
    painter.drawLine(QtCore.QPointF(s * 0.5, s * 0.43), QtCore.QPointF(s * 0.5, s * 0.56))
    painter.drawLine(QtCore.QPointF(s * 0.43, s * 0.50), QtCore.QPointF(s * 0.5, s * 0.57))
    painter.drawLine(QtCore.QPointF(s * 0.57, s * 0.50), QtCore.QPointF(s * 0.5, s * 0.57))


def _draw_generic(painter, accent, s, m):
    """Fallback: simple filled circle."""
    cx, cy = s / 2, s / 2
    r = s * 0.28
    painter.setPen(_pen(accent, s * 0.06))
    painter.setBrush(QtGui.QBrush(accent.darker(200)))
    painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)
