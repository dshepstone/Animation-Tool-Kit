"""Tangent Tools - Qt window.

One compact panel for every operation in :mod:`tangent_tools.core`:
tangent types, shaped tangents (bounce, flow, cycle match), handles
(break, unify, weighted), pre / post infinity and Graph Editor display.

Descriptions live in tooltips so the panel stays small; a status line at
the bottom says what the last click changed.
"""
from __future__ import absolute_import, division, print_function

import os

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:                                     # Maya 2022-2024
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

import maya.OpenMayaUI as omui

from . import core


WINDOW_OBJECT_NAME = "TangentToolsPanel"
WINDOW_TITLE       = "Tangent Tools"

ACCENT = "#e8b85a"
SCOPE_TIP = ("Works on the highlighted Time Slider range, else the keys "
             "selected in the Graph Editor, else the key on the current frame.")


# ---------------------------------------------------------------------------
# Stylesheet
# ---------------------------------------------------------------------------

STYLE_SHEET = """
QWidget#TangentToolsPanel {
    background-color: #262626;
    color: #d8d8d8;
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    font-size: 11px;
}
QLabel#Title { color: #f2f2f2; font-size: 14px; font-weight: 600; }
QLabel#Scope { color: #8c8c8c; font-size: 10px; }
QLabel#SectionHeader {
    color: %(accent)s;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}
QFrame#SectionRule { background-color: #3a3a3a; max-height: 1px; min-height: 1px; }
QLabel#RowLabel { color: #9a9a9a; font-size: 10px; }
QLabel#Status {
    color: #a8a8a8;
    font-size: 10px;
    padding: 4px 6px;
    background-color: #1f1f1f;
    border-top: 1px solid #333333;
}
QToolButton, QPushButton {
    background-color: #333333;
    color: #e6e6e6;
    border: 1px solid #424242;
    border-radius: 3px;
    padding: 3px 8px;
    min-height: 20px;
}
QToolButton:hover, QPushButton:hover { background-color: #3d3d3d; border-color: %(accent)s; }
QToolButton:pressed, QPushButton:pressed { background-color: #2a2a2a; }
QToolButton:checked, QPushButton:checked {
    background-color: #4a5e72; border-color: #6d88a3; color: #ffffff;
}
QToolButton#Tile {
    padding: 6px 4px 4px 4px;
    font-size: 10px;
}
QComboBox {
    background-color: #333333;
    border: 1px solid #424242;
    border-radius: 3px;
    padding: 2px 6px;
    min-height: 20px;
}
QComboBox:hover { border-color: %(accent)s; }
QToolTip {
    background-color: #1b1b1b;
    color: #f0f0f0;
    border: 1px solid #555555;
    padding: 4px;
}
""" % {"accent": ACCENT}


def _maya_main_window():
    """Return Maya's main window as a ``QWidget``."""
    ptr = omui.MQtUtil.mainWindow()
    if ptr is None:
        return None
    return wrapInstance(int(ptr), QtWidgets.QWidget)


def _icons_dir():
    """Resolve the repo-level ``tangent_icons`` directory."""
    here = os.path.dirname(os.path.abspath(__file__))
    # src/tangent_tools/ui.py -> <repo>/tangent_icons
    repo_root = os.path.abspath(os.path.join(here, "..", ".."))
    return os.path.join(repo_root, "tangent_icons")


# ---------------------------------------------------------------------------
# Curve pictograms (drawn, so every button has a matching icon)
# ---------------------------------------------------------------------------

ICON_W, ICON_H = 34, 22


def _curve_icon(kind):
    """A small drawing of what the button does to a key."""
    pix = QtGui.QPixmap(ICON_W * 2, ICON_H * 2)
    pix.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pix)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.scale(2, 2)
    curve = QtGui.QPen(QtGui.QColor("#d9d9d9"), 1.6)
    curve.setCapStyle(QtCore.Qt.RoundCap)
    handle = QtGui.QPen(QtGui.QColor(ACCENT), 1.3)
    key_brush = QtGui.QBrush(QtGui.QColor(ACCENT))
    path = QtGui.QPainterPath()
    keys = []
    handles = []
    if kind == "spline":
        path.moveTo(3, 18)
        path.cubicTo(11, 18, 11, 4, 17, 4)
        path.cubicTo(23, 4, 23, 18, 31, 18)
        keys = [(17, 4)]
        handles = [((11, 4), (23, 4))]
    elif kind == "linear":
        path.moveTo(3, 18)
        path.lineTo(17, 4)
        path.lineTo(31, 18)
        keys = [(17, 4)]
    elif kind == "stepped":
        path.moveTo(3, 18)
        path.lineTo(13, 18)
        path.lineTo(13, 8)
        path.lineTo(24, 8)
        path.lineTo(24, 14)
        path.lineTo(31, 14)
        keys = [(13, 8), (24, 14)]
    elif kind in ("bounce", "bounce_in", "bounce_out"):
        # The key at the bottom: a sharp side comes straight in (its handle
        # points along the curve), an eased side flattens out.
        left_sharp = kind in ("bounce", "bounce_in")
        right_sharp = kind in ("bounce", "bounce_out")
        path.moveTo(3, 4)
        if left_sharp:
            path.lineTo(17, 18)
            handles.append(((12, 13), (17, 18)))
        else:
            path.cubicTo(10, 4, 10, 18, 17, 18)
            handles.append(((11, 18), (17, 18)))
        if right_sharp:
            path.lineTo(31, 4)
            handles.append(((17, 18), (22, 13)))
        else:
            path.cubicTo(24, 18, 24, 4, 31, 4)
            handles.append(((17, 18), (23, 18)))
        keys = [(17, 18)]
    elif kind == "flow":
        path.moveTo(3, 18)
        path.cubicTo(10, 18, 12, 6, 17, 11)
        path.cubicTo(22, 16, 24, 4, 31, 4)
        keys = [(17, 11)]
        handles = [((12, 6), (22, 16))]
    elif kind in ("cycle", "cycle_first"):
        path.moveTo(3, 12)
        path.cubicTo(8, 4, 12, 4, 17, 12)
        path.cubicTo(22, 20, 26, 20, 31, 12)
        keys = [(3, 12), (31, 12)]
        a, b = ((31, 12), (3, 12)) if kind == "cycle" else ((3, 12), (31, 12))
        p.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 1.0, QtCore.Qt.DotLine))
        p.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))
    elif kind == "break":
        path.moveTo(3, 18)
        path.cubicTo(9, 18, 12, 8, 17, 8)
        path.moveTo(17, 8)
        path.cubicTo(22, 8, 25, 18, 31, 16)
        keys = [(17, 8)]
        handles = [((11, 3), (17, 8)), ((17, 8), (23, 15))]
    elif kind == "unify_default":
        path.moveTo(3, 18)
        path.cubicTo(9, 18, 11, 8, 17, 8)
        path.cubicTo(23, 8, 25, 18, 31, 18)
        keys = [(17, 8)]
        handles = [((10, 8), (24, 8))]
        p.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 1.2))
        reset = QtGui.QPainterPath()
        reset.arcMoveTo(QtCore.QRectF(25, 1, 7, 7), 90)
        reset.arcTo(QtCore.QRectF(25, 1, 7, 7), 90, 270)
        p.drawPath(reset)
    elif kind == "unify":
        path.moveTo(3, 18)
        path.cubicTo(9, 18, 11, 8, 17, 8)
        path.cubicTo(23, 8, 25, 18, 31, 18)
        keys = [(17, 8)]
        handles = [((10, 8), (24, 8))]
    elif kind in ("weighted", "unweighted"):
        path.moveTo(3, 18)
        path.cubicTo(13, 18, 11, 6, 17, 6)
        path.cubicTo(23, 6, 21, 18, 31, 18)
        keys = [(17, 6)]
        span = 10 if kind == "weighted" else 5
        handles = [((17 - span, 6), (17 + span, 6))]
    p.setPen(curve)
    p.setBrush(QtCore.Qt.NoBrush)
    p.drawPath(path)
    for a, b in handles:
        p.setPen(handle)
        p.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))
        p.setBrush(key_brush)
        for x, y in (a, b):
            p.drawEllipse(QtCore.QPointF(x, y), 1.4, 1.4)
    p.setPen(QtGui.QPen(QtGui.QColor("#1a1a1a"), 0.8))
    p.setBrush(key_brush)
    for x, y in keys:
        p.drawRect(QtCore.QRectF(x - 2.2, y - 2.2, 4.4, 4.4))
    p.end()
    return QtGui.QIcon(pix)


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

class TangentToolsWindow(QtWidgets.QWidget):
    """Main Tangent Tools panel."""

    def __init__(self, parent=None):
        super(TangentToolsWindow, self).__init__(parent or _maya_main_window())
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowFlags(QtCore.Qt.Window)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setStyleSheet(STYLE_SHEET)
        self.setMinimumWidth(330)
        self._build_ui()

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build_ui(self):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(body)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        title = QtWidgets.QLabel(WINDOW_TITLE)
        title.setObjectName("Title")
        scope = QtWidgets.QLabel("Keys: highlighted range › selected keys › current frame")
        scope.setObjectName("Scope")
        scope.setToolTip(SCOPE_TIP)
        root.addWidget(title)
        root.addWidget(scope)

        self._section(root, "TANGENT TYPE")
        root.addLayout(self._tiles([
            ("Auto Spline", "AutoSpline.png", "spline",
             "Auto Spline (Legacy): Maya's classic smooth tangent.",
             lambda: core.set_tangent_type("auto_legacy")),
            ("Linear", "Linear.png", "linear",
             "Linear: straight lines between keys.",
             lambda: core.set_tangent_type("linear")),
            ("Stepped", "stepped.png", "stepped",
             "Stepped: hold each value until the next key.",
             lambda: core.set_tangent_type("stepped")),
        ]))

        self._section(root, "SHAPED")
        root.addLayout(self._tiles([
            ("Bounce", None, "bounce",
             "Bounce: sharp tangents on both sides with no ease, for contacts "
             "that hit hard.", lambda: core.bounce_tangent("both")),
            ("Bounce In", None, "bounce_in",
             "Bounce In (shark fin): sharp arrival, eased departure.",
             lambda: core.bounce_tangent("in")),
            ("Bounce Out", None, "bounce_out",
             "Bounce Out: eased arrival, sharp departure.",
             lambda: core.bounce_tangent("out")),
        ]))
        root.addLayout(self._tiles([
            ("Flow", None, "flow",
             "Flow: each key's tangent follows the keys either side, so motion "
             "carries through (small overshoots allowed). Tails, hair, "
             "follow-through.", core.flow_tangent),
            ("Cycle: Last ← First", None, "cycle",
             "Cycle Match: the last key takes the first key's tangent so a cycle "
             "loops without a hitch. Works on the selected curves.",
             lambda: core.cycle_match_tangent(reverse=False)),
            ("Cycle: First ← Last", None, "cycle_first",
             "Cycle Match: the first key takes the last key's tangent.",
             core.cycle_match_first),
        ]))

        self._section(root, "HANDLES")
        root.addLayout(self._tiles([
            ("Break", None, "break",
             "Break Tangents: the in and out handles of each key move on their "
             "own. One key or many.", core.break_tangents),
            ("Unify", None, "unify",
             "Unify Tangents: the in and out handles move together again. Each "
             "handle stays where it was set. One key or many.", core.unify_tangents),
            ("Unify to Default", None, "unify_default",
             "Unify Tangents and put them back to Maya's default tangent type: "
             "the handles are worked out afresh and the angles you set are "
             "dropped. One key or many.", core.unify_tangents_to_default),
        ]))
        root.addLayout(self._tiles([
            ("Weighted", None, "weighted",
             "Weighted: tangent handles can be lengthened. Changes whole curves "
             "(the selected curves, else the selected objects').",
             lambda: core.set_weighted(True)),
            ("Non-Weighted", None, "unweighted",
             "Non-Weighted: handles keep a fixed length. Changes whole curves.",
             lambda: core.set_weighted(False)),
        ]))

        self._section(root, "INFINITY")
        self._infinity_modes = [
            ("Cycle",             "cycle"),
            ("Cycle with Offset", "cycleRelative"),
            ("Oscillate",         "oscillate"),
            ("Linear",            "linear"),
            ("Constant",          "constant"),
        ]
        self._infinity_combo = QtWidgets.QComboBox()
        for label, _mode in self._infinity_modes:
            self._infinity_combo.addItem(label)
        self._infinity_combo.setToolTip(
            "How the curve continues before its first key and after its last:\n"
            "  Cycle - repeat the curve\n"
            "  Cycle with Offset - repeat, building on the last value\n"
            "  Oscillate - repeat back and forth\n"
            "  Linear - continue along the end tangent\n"
            "  Constant - hold the end value")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(self._infinity_combo, 2)
        for label, pre, post in (("Pre", True, False), ("Post", False, True),
                                 ("Both", True, True)):
            btn = self._button(label, "Apply the infinity mode to the {0}.".format(
                {"Pre": "start of the curve", "Post": "end of the curve",
                 "Both": "start and end"}[label]),
                lambda pre=pre, post=post: self._apply_infinity(pre, post))
            row.addWidget(btn, 1)
        root.addLayout(row)

        self._section(root, "GRAPH EDITOR")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        self._show_selected_btn = self._button(
            "Show Selected", "Show only the selected channels' curves "
            "(Show > Selected Type(s)).",
            lambda: core.toggle_show_selected_curves_only(True))
        self._show_all_btn = self._button(
            "Show All", "Clear the Graph Editor filter and show every curve.",
            core.show_all_curves)
        self._isolate_btn = self._button(
            "Isolate", "Only the curves selected in the Graph Editor are drawn. "
            "Click again to show all.", None)
        self._isolate_btn.setCheckable(True)
        self._isolate_btn.toggled.connect(core.toggle_isolate_curves)
        grid.addWidget(self._row_label("View"), 0, 0)
        grid.addWidget(self._show_selected_btn, 0, 1)
        grid.addWidget(self._show_all_btn, 0, 2)
        grid.addWidget(self._isolate_btn, 0, 3)

        grid.addWidget(self._row_label("Channels"), 1, 0)
        grid.addWidget(self._button(
            "Mute", "Mute the selected channels (or the selection's keyable "
            "channels): they ignore their animation.", core.mute_channels), 1, 1)
        grid.addWidget(self._button(
            "Un-Mute", "Remove mutes from the selection.", core.unmute_channels), 1, 2)

        grid.addWidget(self._row_label("Buffer"), 2, 0)
        self._create_buffer_btn = self._button(
            "Snapshot", "Store the current curves as buffer curves "
            "(bufferCurve -overwrite).", core.create_buffer_curves)
        self._swap_buffer_btn = self._button(
            "Swap", "Swap the curves with their buffer: a quick before / after.",
            core.swap_buffer_curves)
        self._use_ref_btn = self._button(
            "From Reference", "Set the buffer to the referenced file's curve, "
            "to compare against the original animation.",
            core.use_referenced_buffer_curve)
        grid.addWidget(self._create_buffer_btn, 2, 1)
        grid.addWidget(self._swap_buffer_btn, 2, 2)
        grid.addWidget(self._use_ref_btn, 2, 3)
        self._show_buffer_btn = self._button(
            "Show Buffer", "Draw buffer curves in the Graph Editor.",
            core.show_buffer_curves)
        self._hide_buffer_btn = self._button(
            "Hide Buffer", "Stop drawing buffer curves (they are kept).",
            core.hide_buffer_curves)
        grid.addWidget(self._show_buffer_btn, 3, 1)
        grid.addWidget(self._hide_buffer_btn, 3, 2)
        for col in (1, 2, 3):
            grid.setColumnStretch(col, 1)
        root.addLayout(grid)
        root.addStretch(1)

        outer.addWidget(body, 1)
        self._status = QtWidgets.QLabel("Ready")
        self._status.setObjectName("Status")
        outer.addWidget(self._status)

    def showEvent(self, event):
        super(TangentToolsWindow, self).showEvent(event)
        QtCore.QTimer.singleShot(0, self._keep_on_screen)

    def _keep_on_screen(self):
        """Move the panel up / left if any of it is off its screen."""
        try:
            screen = self.screen() if hasattr(self, "screen") else None
            area = (screen.availableGeometry() if screen else
                    QtWidgets.QApplication.desktop().availableGeometry(self))
        except Exception:
            return
        frame = self.frameGeometry()
        x = min(max(frame.left(), area.left()), area.right() - frame.width())
        y = min(max(frame.top(), area.top()), area.bottom() - frame.height())
        if (x, y) != (frame.left(), frame.top()):
            self.move(self.pos() + QtCore.QPoint(x - frame.left(), y - frame.top()))

    # ------------------------------------------------------------------
    # Pieces
    # ------------------------------------------------------------------

    def _section(self, layout, text):
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 6, 0, 0)
        head.setSpacing(6)
        label = QtWidgets.QLabel(text)
        label.setObjectName("SectionHeader")
        rule = QtWidgets.QFrame()
        rule.setObjectName("SectionRule")
        rule.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        head.addWidget(label)
        head.addWidget(rule, 1)
        layout.addLayout(head)

    def _row_label(self, text):
        label = QtWidgets.QLabel(text)
        label.setObjectName("RowLabel")
        return label

    def _tiles(self, specs):
        """A row of icon-over-label buttons, equal widths."""
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(4)
        for label, icon_file, drawn, tip, fn in specs:
            btn = QtWidgets.QToolButton()
            btn.setObjectName("Tile")
            btn.setText(label)
            btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
            btn.setCursor(QtCore.Qt.PointingHandCursor)
            btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                              QtWidgets.QSizePolicy.Fixed)
            btn.setMinimumHeight(50)
            icon = None
            if icon_file:
                path = os.path.join(_icons_dir(), icon_file)
                if os.path.exists(path):
                    icon = QtGui.QIcon(path)
            btn.setIcon(icon or _curve_icon(drawn))
            btn.setIconSize(QtCore.QSize(ICON_W, ICON_H))
            btn.setToolTip("<b>{0}</b><br>{1}".format(label, tip) +
                           ("" if drawn in ("weighted", "unweighted", "cycle", "cycle_first")
                            else "<br><i>{0}</i>".format(SCOPE_TIP)))
            btn.clicked.connect(lambda _c=False, f=fn, n=label: self._run(n, f))
            row.addWidget(btn, 1)
        return row

    def _button(self, label, tip, fn):
        btn = QtWidgets.QPushButton(label)
        btn.setToolTip(tip)
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        if fn is not None:
            btn.clicked.connect(lambda _c=False, f=fn, n=label: self._run(n, f))
        return btn

    def _run(self, name, fn):
        """Run an action and report what it changed on the status line."""
        try:
            result = fn()
        except Exception as exc:          # keep the panel alive on errors
            self._status.setText("{0}: {1}".format(name, exc))
            raise
        if isinstance(result, int) and not isinstance(result, bool):
            self._status.setText("{0}: {1} key(s) changed".format(name, result)
                                 if result else "{0}: nothing changed (see the "
                                 "Script Editor)".format(name))
        else:
            self._status.setText("{0}: done".format(name))

    def _apply_infinity(self, pre, post):
        idx = self._infinity_combo.currentIndex()
        if idx < 0 or idx >= len(self._infinity_modes):
            return
        _label, mode = self._infinity_modes[idx]
        core.set_infinity(mode, pre=pre, post=post)
