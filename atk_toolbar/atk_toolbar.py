"""ATK Toolbar — main dockable toolbar for the Animation Tool Kit.

Creates a Maya workspaceControl that renders as a compact strip of icon buttons,
one per tool, with a Settings button on the left side.

Docking behaviour
-----------------
The workspaceControl opens docked at the position chosen in the Workspace
settings tab: above the Time Slider (default), below the Shelf, or vertically
on the left/right edge of the viewport.  Dropping the bar in a dock area
auto-corrects its orientation to match (vertical in side areas, horizontal
in top/bottom areas).  The dotted grip handle acts as a tear-off tab — drag
it to pull the bar off its dock and float it, or click it to float in
place.  Tearing the bar off fades it in smoothly instead of popping (see
``_on_floating_change``).

Orientation detection
---------------------
When the toolbar is narrower than it is tall, buttons are stacked vertically;
otherwise they run horizontally.  The layout is rebuilt whenever the user
calls ``_rebuild_ui()`` (e.g. after docking to a different edge).

Layouts
-------
What the strip shows comes from ``atk_layout.plan_layout`` (Settings →
Layout): the Full, Most used, Custom or Grouped preset, expert mode, 1-3
rows (columns on a vertical bar) and alignment.  Group and More buttons open
a ``_FoldPopup`` strip of ordinary tool buttons.

Right-click context menu per button
------------------------------------
  • Open Tool
  • Close / Hide Tool Window   (disabled if not applicable)
  • ─────────────────────────
  • Help / About This Tool
"""

import os
import sys
import time
import importlib
import shutil

import maya.cmds as cmds
import maya.mel as mel
from maya import OpenMayaUI as omui

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
    import shiboken6 as shiboken
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance
    import shiboken2 as shiboken

from . import atk_loader
from . import atk_icons
from . import atk_layout
from . import atk_settings
from . import atk_workspace

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
WORKSPACE_NAME = "ATKToolbar"
TOOLBAR_LABEL  = "Animation Tool Kit"
VERSION        = "1.1.40"

# optionVar keys mirrored from atk_settings
_OPT_ICON_SIZE       = atk_settings.OPT_ICON_SIZE
_OPT_SHOW_TOOLTIPS   = atk_settings.OPT_SHOW_TOOLTIPS
_OPT_SHOW_SEPARATORS = atk_settings.OPT_SHOW_SEPARATORS
_OPT_ORIENTATION     = atk_settings.OPT_ORIENTATION
_OPT_ICON_ALIGNMENT  = atk_settings.OPT_ICON_ALIGNMENT
_OPT_SHOW_INLINE_SLIDER = atk_settings.OPT_SHOW_INLINE_SLIDER
_OPT_SHOW_FRAME_STEPPER = atk_settings.OPT_SHOW_FRAME_STEPPER
_OPT_DOCK_POSITION      = atk_settings.OPT_DOCK_POSITION

# Every dock position (atk_workspace.DOCK_POSITIONS): above or below the
# Time Slider, the Shelf, the Status Line or the viewport, left or right of
# the viewport, or a floating window.
DOCK_POSITIONS = atk_workspace.DOCK_POSITIONS

_DOCK_MENU_LABELS = {pos: "Dock " + label
                     for pos, label in atk_workspace.DOCK_LABELS.items()
                     if pos != "floating"}
_DOCK_MENU_LABELS["floating"] = "Float Toolbar"

# Dock positions next to one of Maya's UI-element toolbars:
# (component name for getUIComponentToolBar, side of it to dock on).
_UI_ELEMENT_DOCKS = {
    "above_timeline":    ("Time Slider", "top"),
    "below_timeline":    ("Time Slider", "bottom"),
    "above_shelf":       ("Shelf", "top"),
    "below_shelf":       ("Shelf", "bottom"),
    "above_status_line": ("Status Line", "top"),
    "below_status_line": ("Status Line", "bottom"),
}

# Fallback for the viewport top/bottom when Maya's MainPane can't take a
# docked control: the nearest UI-element position.
_VIEWPORT_FALLBACK = {"above_viewport": "below_shelf", "below_viewport": "above_timeline"}

_INB_TOOLBAR_SLIDER_WIDTH = 290
_INB_TOOLBAR_SLIDER_HEIGHT = 52
_FRAME_STEPPER_WIDTH = 118

# Vertical-bar variant of the inline Inbetweener slider: the horizontal-only
# VertexTickedSlider is embedded in a QGraphicsView rotated -90 degrees.
_INB_VSLIDER_LEN   = 220   # rotated slider length along the bar
_INB_VSLIDER_THICK = 44    # rotated slider thickness across the bar
_INB_VSLIDER_BLOCK_HEIGHT = 258   # margins + mode combo + spacing + rotated slider view

_VERTICAL_SCROLLBAR_W = 14   # width reserved for the vertical bar's scrollbar

# Variant buttons sit on a faint tint so they read as one family with the
# tool beside them.
_BTN_STYLE_VARIANT = (
    "QToolButton {"
    "  background: rgba(79,216,232,22);"
    "  border: none;"
    "  border-radius: 4px;"
    "  padding: 2px;"
    "}"
    "QToolButton:hover {"
    "  background: rgba(255,255,255,40);"
    "}"
    "QToolButton:pressed {"
    "  background: rgba(255,255,255,60);"
    "}"
)

_BTN_STYLE_NORMAL = (
    "QToolButton {"
    "  background: transparent;"
    "  border: none;"
    "  border-radius: 4px;"
    "  padding: 2px;"
    "}"
    "QToolButton:hover {"
    "  background: rgba(255,255,255,30);"
    "}"
    "QToolButton:pressed {"
    "  background: rgba(0,0,0,60);"
    "}"
)

_BTN_STYLE_SETTINGS = (
    "QToolButton {"
    "  background: transparent;"
    "  border: none;"
    "  border-radius: 4px;"
    "  padding: 2px;"
    "}"
    "QToolButton:hover {"
    "  background: rgba(144,164,174,40);"
    "}"
    "QToolButton:pressed {"
    "  background: rgba(144,164,174,80);"
    "}"
)

# Logo button: no padding so the 'A•T' mark can fill the whole button and
# read clearly at small icon sizes.
_BTN_STYLE_LOGO = (
    "QToolButton {"
    "  background: transparent;"
    "  border: none;"
    "  border-radius: 4px;"
    "  padding: 0px;"
    "}"
    "QToolButton:hover {"
    "  background: rgba(255,255,255,30);"
    "}"
    "QToolButton:pressed {"
    "  background: rgba(0,0,0,60);"
    "}"
)

# Slim, dark scrollbar for the vertical bar's scroll area.
_SCROLL_STYLE = (
    "QScrollArea { background: transparent; border: none; }"
    "QScrollArea > QWidget > QWidget { background: transparent; }"
    "QScrollBar:vertical {"
    "  background: transparent; width: 10px; margin: 0;"
    "}"
    "QScrollBar::handle:vertical {"
    "  background: #5a5a5a; border-radius: 4px; min-height: 24px;"
    "}"
    "QScrollBar::handle:vertical:hover { background: #787878; }"
    "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
    "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
)

_MENU_STYLE = (
    "QMenu { background:#3c3c3c; color:#cccccc; border:1px solid #555; }"
    "QMenu::item:selected { background:#4FC3F7; color:#000; }"
)

_POPUP_STYLE = (
    "#ATKFoldPopup { background:#333333; border:1px solid #5a5a5a; border-radius:4px; }"
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_icon_size():
    return atk_settings._get_pref_int(_OPT_ICON_SIZE, atk_layout.ICON_SIZE_DEFAULT)


def _show_tooltips():
    return bool(atk_settings._get_pref_int(_OPT_SHOW_TOOLTIPS, 1))


def _show_separators():
    return bool(atk_settings._get_pref_int(_OPT_SHOW_SEPARATORS, 1))

def _show_inline_slider():
    return bool(atk_settings._get_pref_int(_OPT_SHOW_INLINE_SLIDER, 1))


def _show_frame_stepper():
    return bool(atk_settings._get_pref_int(_OPT_SHOW_FRAME_STEPPER, 1))


def _get_alignment():
    if cmds.optionVar(exists=_OPT_ICON_ALIGNMENT):
        val = cmds.optionVar(q=_OPT_ICON_ALIGNMENT)
        if val in ("left", "center", "right"):
            return val
    return "center"


def _get_dock_position():
    if cmds.optionVar(exists=_OPT_DOCK_POSITION):
        val = cmds.optionVar(q=_OPT_DOCK_POSITION)
        if val in DOCK_POSITIONS:
            return val
    return "above_timeline"


def _maya_main_window():
    ptr = omui.MQtUtil.mainWindow()
    if ptr is None:
        return None
    return wrapInstance(int(ptr), QtWidgets.QWidget)


def _cpp_address(widget):
    """C++ address of a Qt object, or None."""
    try:
        return int(shiboken.getCppPointer(widget)[0])
    except Exception:
        return None


def _is_maya_main_window(win):
    """True when ``win`` is Maya's main window.

    Compares C++ addresses, never Python identity: PySide6 can hand back two
    different wrappers for the same window (``content.window()`` versus
    ``wrapInstance(MQtUtil.mainWindow())``), so an ``is`` test can miss it.
    When that happened the toolbar's floating-window chrome work ran on
    Maya's main window — setWindowFlags() hides it and show() brings it
    back — which froze Maya after install and made the main window flash on
    and off at the next start.
    """
    if win is None:
        return False
    try:
        ptr = omui.MQtUtil.mainWindow()
    except Exception:
        ptr = None
    if ptr is not None and _cpp_address(win) == int(ptr):
        return True
    try:
        if win.objectName() == "MayaWindow" or isinstance(win, QtWidgets.QMainWindow):
            return True
    except Exception:
        return True   # cannot tell: treat it as Maya's window and leave it alone
    return False


def _floating_toolbar_window(content):
    """The toolbar's own floating top-level window, or None.

    None whenever the toolbar is docked or the window could be Maya's
    main window: only a window that is certainly the toolbar's own may have
    its flags, size or activation changed.
    """
    try:
        if not cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True):
            return None
    except Exception:
        return None
    try:
        win = content.window()
    except Exception:
        return None
    if win is None or win is content or _is_maya_main_window(win):
        return None
    return win


def _extra_slots():
    """Extra button slots beside tools: the variant buttons of expanded
    tools (Tangent Tools' quick tangents, Arc Tracer's actions...)."""
    return atk_layout.variant_slots(atk_loader.TOOL_REGISTRY,
                                    atk_loader.get_layout_settings())


def _is_expanded(tool):
    return atk_layout.is_expanded(tool, atk_loader.get_layout_settings())


def _shown_variants(tool):
    """Variant buttons on the bar beside *tool*: all of them when it is
    expanded, only the pinned ones when it is collapsed."""
    return atk_layout.shown_variants(tool, atk_loader.get_layout_settings())


def _is_pinned(tool, variant):
    return variant["id"] in atk_layout.pinned_ids(tool, atk_loader.get_layout_settings())


def _set_variant_pinned(tool_id, variant_id, pinned):
    """Keep one action button on the bar while its tool is collapsed."""
    settings = atk_loader.get_layout_settings()
    pins = settings.setdefault("pinned_variants", {})
    tool = next((t for t in atk_loader.TOOL_REGISTRY if t["id"] == tool_id), {"id": tool_id})
    ids = [v for v in atk_layout.pinned_ids(tool, settings) if v != variant_id]
    if pinned:
        ids.append(variant_id)
    pins[tool_id] = ids
    if pinned:   # a pinned button is never hidden
        hidden = settings.setdefault("hidden_variants", {})
        hidden[tool_id] = [v for v in hidden.get(tool_id, []) if v != variant_id]
    atk_loader.save_layout_settings(settings)
    atk_settings.refresh_open_dialog()
    QtCore.QTimer.singleShot(0, rebuild_current)


def _set_tool_expanded(tool_id, expanded):
    """Show or hide a tool's variant buttons on the bar."""
    settings = atk_loader.get_layout_settings()
    settings.setdefault("expanded", {})[tool_id] = bool(expanded)
    atk_loader.save_layout_settings(settings)
    atk_settings.refresh_open_dialog()
    QtCore.QTimer.singleShot(0, rebuild_current)


def _visible_variants(tool):
    return atk_layout.visible_variants(tool, atk_loader.get_layout_settings())


def _set_variant_visible(tool_id, variant_id, visible):
    """Put one of a tool's action buttons on the bar or take it off."""
    settings = atk_loader.get_layout_settings()
    hidden_map = settings.setdefault("hidden_variants", {})
    hidden = [v for v in hidden_map.get(tool_id, []) if v != variant_id]
    if not visible:
        hidden.append(variant_id)
    hidden_map[tool_id] = hidden
    atk_loader.save_layout_settings(settings)
    atk_settings.refresh_open_dialog()
    QtCore.QTimer.singleShot(0, rebuild_current)


def _set_tool_shown(tool_id, visible):
    """Show or hide a whole tool from a right-click menu."""
    atk_loader.set_tool_visible(tool_id, visible)
    atk_settings.refresh_open_dialog()
    QtCore.QTimer.singleShot(0, rebuild_current)


def _show_all_tools():
    settings = atk_loader.get_layout_settings()
    settings["hidden"] = []
    settings["hidden_variants"] = {}
    atk_loader.save_layout_settings(settings)
    atk_settings.refresh_open_dialog()
    QtCore.QTimer.singleShot(0, rebuild_current)

# Text label of a group / More button on a horizontal bar (outside expert).
_FOLD_LABEL_MIN, _FOLD_LABEL_MAX = 48, 96
_FOLD_FONT_PX = 11
_GRIP_PX = 10


def _orientation_pref():
    if cmds.optionVar(exists=_OPT_ORIENTATION):
        val = cmds.optionVar(q=_OPT_ORIENTATION)
        if val in ("horizontal", "vertical"):
            return val
    return "horizontal"


def _layout_plan(orientation=None):
    """Ask the layout engine what to show (see atk_layout.plan_layout).

    A horizontal bar longer than the room it has gets extra rows on its own
    (the chosen number is a minimum), so buttons never overlap.
    """
    orientation = orientation or _orientation_pref()
    settings = atk_loader.get_layout_settings()
    align = _get_alignment() if orientation == "horizontal" else settings["valign"]
    fits = None
    room = _available_length(orientation)
    if room:
        fits = lambda plan: _bar_length_of(plan, orientation) <= room
    return atk_layout.plan_layout(
        atk_loader.TOOL_REGISTRY, settings, atk_loader.get_usage(), orientation,
        icon_size=_get_icon_size(), align=align, show_separators=_show_separators(),
        group_order=atk_loader.GROUP_ORDER, fits=fits)


def _available_length(orientation):
    """Pixels a horizontal bar may run to before it must wrap, or None.

    Docked: the width of its dock area (the whole Maya window above the
    Time Slider, the viewport's width at the top or bottom of the viewport).
    Floating: the screen.  Vertical bars scroll instead, so None.
    """
    if orientation != "horizontal":
        return None
    try:
        main = _maya_main_window()
        if main is None or main.width() <= 0:
            return None
        floating = False
        content = None
        if cmds.workspaceControl(WORKSPACE_NAME, exists=True):
            floating = bool(cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True))
            ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
            if ptr is not None:
                content = wrapInstance(int(ptr), QtWidgets.QWidget)
        if floating:
            screen = QtWidgets.QApplication.primaryScreen()
            if content is not None and content.window() is not None:
                screen = content.window().screen() or screen
            return screen.availableGeometry().width() - 40
        if content is not None and content.width() > 200:
            return content.width()
        return main.width() - 8
    except Exception:
        return None


def _fold_font():
    font = QtGui.QFont(QtWidgets.QApplication.font())
    font.setPixelSize(_FOLD_FONT_PX)
    return font


def _fold_label_px(plan, orientation):
    """Extra width a group / More button's label takes (icons only otherwise).

    Measured with the real font so labels fit on every platform; the same
    width is used by every fold button so the bar's size can be computed
    before the widgets exist.
    """
    if orientation != "horizontal" or plan.expert:
        return 0
    labels = [item.label for line in plan.lines for item in line
              if item.kind in ("group", "more")]
    if not labels:
        return 0
    try:
        metrics = QtGui.QFontMetrics(_fold_font())
        widest = max(metrics.horizontalAdvance(label) for label in labels)
    except Exception:
        return _FOLD_LABEL_MAX
    return max(_FOLD_LABEL_MIN, min(_FOLD_LABEL_MAX, widest + 12))


def _head_separator(plan):
    return _show_separators() and not plan.expert


def _inline_slider_on():
    return atk_loader.is_tool_installed("inbetweener") and _show_inline_slider()


def _frame_stepper_on():
    return atk_loader.is_tool_installed("add_remove") and _show_frame_stepper()


def _count_layout_items(plan=None):
    """Return (n_buttons, n_seps) the bar shows: tools, fold-outs, gear, search and logo."""
    plan = plan or _layout_plan()
    n_buttons, n_seps = 3, int(_head_separator(plan))
    for line in plan.lines:
        for item in line:
            if item.kind == "sep":
                n_seps += 1
            else:
                n_buttons += 1
    return n_buttons, n_seps


def _bar_length(orientation):
    """Pixel length of the bar along its strip (no window chrome)."""
    return _bar_length_of(_layout_plan(orientation), orientation)


def _bar_length_of(plan, orientation):
    """Pixel length of the bar showing ``plan`` (no window chrome)."""
    btn = plan.button_size
    parts = [_GRIP_PX, btn, btn, btn]       # grip, gear, search, logo
    if orientation == "vertical":
        if _inline_slider_on():
            parts.append(_INB_VSLIDER_BLOCK_HEIGHT)
        if _head_separator(plan):
            parts.append(1)
    else:
        if _head_separator(plan):
            parts.append(1)
        if _frame_stepper_on():
            parts.append(_FRAME_STEPPER_WIDTH)
            if _inline_slider_on():
                parts.append(1)
        if _inline_slider_on():
            parts += [_INB_TOOLBAR_SLIDER_WIDTH, 1]
    along, _across = atk_layout.measure(plan, _extra_slots(), _fold_label_px(plan, orientation))
    parts.append(along)
    return sum(parts) + max(0, len(parts) - 1) * plan.spacing + 4   # + margins


def _calc_content_height():
    """Pixel height of the vertical bar's content with no dead space.

    Mirrors ATKToolbarWidget._build() so the window can be pre-sized before
    the widget is constructed.
    """
    return _bar_length("vertical")


def _horizontal_bar_height():
    """Pixel height of the horizontal bar's content (no window chrome)."""
    plan = _layout_plan("horizontal")
    _along, across = atk_layout.measure(plan, _extra_slots())
    h = max(across, plan.button_size) + 4   # rows + layout margins
    if _inline_slider_on():
        h = max(h, _INB_TOOLBAR_SLIDER_HEIGHT + 4)
    return h


def _vertical_bar_width():
    """Pixel width of the vertical bar, including its scrollbar allowance."""
    plan = _layout_plan("vertical")
    _along, across = atk_layout.measure(plan, _extra_slots())
    w = max(across, plan.button_size) + 4   # columns + layout margins
    if _inline_slider_on():
        w = max(w, _INB_VSLIDER_THICK + 8, 60)
    return w + _VERTICAL_SCROLLBAR_W


def _calc_content_width():
    """Pixel width of the horizontal bar's content."""
    return _bar_length("horizontal")


def _get_chrome_height():
    """Return an estimate of the OS title-bar height in pixels."""
    try:
        app = QtWidgets.QApplication.instance()
        return app.style().pixelMetric(QtWidgets.QStyle.PM_TitleBarHeight) + 6
    except Exception:
        return 32


_QWIDGETSIZE_MAX = 16777215


def _pin_thin_axis(content, axis, size):
    """Docked bar: make ``axis`` ("height" or "width") exactly ``size``
    (minimum and maximum, so it can grow as well as shrink) and leave the
    other axis free."""
    if axis == "height":
        content.setMinimumWidth(0)
        content.setMaximumWidth(_QWIDGETSIZE_MAX)
        content.setMinimumHeight(size)
        content.setMaximumHeight(size)
    else:
        content.setMinimumHeight(0)
        content.setMaximumHeight(_QWIDGETSIZE_MAX)
        content.setMinimumWidth(size)
        content.setMaximumWidth(size)


_resize_warned = []


def _dock_cell(content):
    """(cell, splitter) holding the docked bar in Maya's layout, or (None, None).

    The cell is the widget right under a QSplitter (Maya's tab widget).
    """
    w = content
    while w is not None:
        parent = w.parentWidget()
        if isinstance(parent, QtWidgets.QSplitter):
            return w, parent
        if parent is None or _is_maya_main_window(parent):
            return None, None
        w = parent
    return None, None


_held_cells = []


def _release_dock_cell(keep=None):
    """Free the size limits put on a cell the bar no longer sits in (it was
    floated or docked somewhere else), so Maya can lay that space out again."""
    for cell in list(_held_cells):
        if cell is keep:
            continue
        _held_cells.remove(cell)
        try:
            cell.setMinimumSize(0, 0)
            cell.setMaximumSize(16777215, 16777215)
        except RuntimeError:
            pass             # Maya already deleted it


def _fit_dock_cell(content, axis, size):
    """Give the docked bar's splitter cell room for exactly ``size``.

    Maya's cell keeps the size it was created with: a bar that grew was
    clipped (the extra row hidden) and one that shrank left empty space
    below it, until Reload Scripts re-created the control (seen in GUI
    Maya 2027).  The cell gets the bar's size plus its own frame, and the
    splitter takes the difference from its biggest pane (the viewport).
    """
    cell, splitter = _dock_cell(content)
    _release_dock_cell(keep=cell)
    if cell is None:
        return False
    _held_cells.append(cell)
    height = axis == "height"
    # Frame the cell adds around the bar (tab widget margins).
    inner = content.parentWidget() if content.parentWidget() is not None else content
    if height:
        frame = max(0, cell.height() - inner.height())
    else:
        frame = max(0, cell.width() - inner.width())
    target = size + frame
    if height:
        cell.setMinimumHeight(target)
        cell.setMaximumHeight(target)
    else:
        cell.setMinimumWidth(target)
        cell.setMaximumWidth(target)
    vertical_split = splitter.orientation() == QtCore.Qt.Vertical
    if vertical_split != height:
        return True              # the cell's size runs across this splitter
    sizes = splitter.sizes()
    idx = splitter.indexOf(cell)
    if idx < 0 or sizes[idx] == target:
        return True
    delta = target - sizes[idx]
    others = [i for i in range(len(sizes)) if i != idx]
    if others:
        big = max(others, key=lambda i: sizes[i])
        sizes[big] = max(0, sizes[big] - delta)
    sizes[idx] = target
    splitter.setSizes(sizes)
    return True


def _warn_resize(exc):
    """Say once per session when the bar could not be sized (it used to
    fail silently, leaving the bar at its old height)."""
    if _resize_warned:
        return
    _resize_warned.append(1)
    cmds.warning("ATK Toolbar: could not size the bar to its rows: {}".format(exc))


def _docked_size_off():
    """(needed, actual) on the docked bar's thin axis when they differ, else None."""
    try:
        if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
            return None
        if cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True):
            return None
        ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
        if ptr is None:
            return None
        content = wrapInstance(int(ptr), QtWidgets.QWidget)
        # What is visible is the room the bar's parent gives it: the bar
        # itself can report its new size while being clipped by Maya's cell.
        shown = content.parentWidget() or content
        if _orientation_pref() == "vertical":
            need, have = _vertical_bar_width(), shown.width()
        else:
            need, have = _horizontal_bar_height(), shown.height()
    except Exception:
        return None
    return None if need == have else (need, have)


def _ensure_fit(tries=2):
    """After a rebuild, check the docked bar really took its new size and
    size it again when it did not (the dock can settle after the first
    resize).  Runs on a short timer from rebuild()."""
    if _docked_size_off() is None:
        return
    _resize_to_fit()
    if tries > 1:
        QtCore.QTimer.singleShot(300, lambda: _ensure_fit(tries - 1))


def _schedule_fit_check():
    QtCore.QTimer.singleShot(200, _ensure_fit)


def _resize_to_fit():
    """Fit the workspaceControl to its content.

    Floating: resize the wrapper window to hug the button strip.
    Docked:   clamp the strip's thin axis (height for a horizontal bar,
              width for a vertical one) so the dock area hugs the bar
              instead of surrounding it with dead space.
    """
    if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        return
    try:
        floating = cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True)
    except Exception:
        return

    orient = (cmds.optionVar(q=_OPT_ORIENTATION)
              if cmds.optionVar(exists=_OPT_ORIENTATION) else "horizontal")

    content = None
    try:
        ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
        if ptr is not None:
            content = wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        content = None

    if not floating:
        # Docked: pin the wrapper widget's thin axis to the exact size and
        # free the long axis, then nudge the workspaceControl to match.
        # The minimum matters as much as the maximum: a docked control with
        # a fixed height never grows from a workspaceControl edit alone, so
        # going from two rows to three (or to bigger icons) used to leave
        # the extra row cut off (checked in GUI Maya 2027).
        try:
            if orient == "vertical":
                axis, size = "width", _vertical_bar_width()
            else:
                axis, size = "height", _horizontal_bar_height()
            if content is not None:
                _pin_thin_axis(content, axis, size)
                _fit_dock_cell(content, axis, size)
        except Exception as exc:
            _warn_resize(exc)
        else:
            try:
                cmds.workspaceControl(WORKSPACE_NAME, edit=True, **{axis: size})
            except Exception:
                pass     # the Qt size above is what the dock follows
        try:
            if orient == "vertical":
                cmds.workspaceControl(WORKSPACE_NAME, edit=True,
                                      widthProperty="fixed", heightProperty="free")
            else:
                cmds.workspaceControl(WORKSPACE_NAME, edit=True,
                                      heightProperty="fixed", widthProperty="free")
        except Exception:
            pass
        return

    _release_dock_cell()
    chrome = _get_chrome_height()
    if orient == "vertical":
        new_w = _vertical_bar_width()
        new_h = _calc_content_height() + chrome
        # Cap to the screen — the scroll area shows whatever doesn't fit.
        try:
            avail = QtWidgets.QApplication.primaryScreen().availableGeometry()
            new_h = min(new_h, avail.height() - 120)
        except Exception:
            pass
    else:
        new_w = _calc_content_width() + 8
        new_h = _horizontal_bar_height() + chrome

    # Release any docked-state clamps so the floating window can be sized.
    if content is not None:
        try:
            content.setMinimumSize(0, 0)
            content.setMaximumWidth(_QWIDGETSIZE_MAX)
            content.setMaximumHeight(_QWIDGETSIZE_MAX)
        except Exception:
            pass

    try:
        cmds.workspaceControl(WORKSPACE_NAME, edit=True,
                              width=new_w, height=new_h)
    except Exception:
        pass

    # The workspaceControl edit often only sets minimums and won't shrink
    # the window in the non-primary axis.  Force the Qt window directly.
    try:
        win = _floating_toolbar_window(content) if content is not None else None
        if win is not None:
            win.resize(new_w, new_h)
    except Exception:
        pass


def _remove_min_max_buttons():
    """Strip the minimize and maximize buttons from the floating toolbar window.

    Called via QTimer.singleShot so Maya has finished constructing the panel
    before we walk the widget hierarchy.

    Key points:
    - Explicitly keep WindowCloseButtonHint so the X stays active and not greyed.
    - Call raise_() + activateWindow() so the OS draws the chrome as "active"
      (without this Windows draws the title bar in its inactive/greyed state).
    - Skip silently when the panel is docked (content.window() == Maya main window).
    """
    try:
        ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
        if ptr is None:
            return
        content  = wrapInstance(int(ptr), QtWidgets.QWidget)
        win      = _floating_toolbar_window(content)
        if win is None:
            return   # docked — title bar belongs to Maya, don't touch it
        old_flags = win.windowFlags()
        flags = old_flags
        flags &= ~QtCore.Qt.WindowMinimizeButtonHint
        flags &= ~QtCore.Qt.WindowMaximizeButtonHint
        flags |=  QtCore.Qt.WindowCloseButtonHint   # keep X active
        if flags == old_flags:
            return   # already stripped: setWindowFlags would hide/re-show it
        win.setWindowFlags(flags)
        win.show()
        # Schedule activation at 0 / 100 / 250 ms — at least one fires AFTER
        # the OS finishes its show-event processing so the title bar chrome is
        # drawn in "active" (not greyed) state.
        for _ms in (0, 100, 250):
            QtCore.QTimer.singleShot(_ms, win.raise_)
            QtCore.QTimer.singleShot(_ms, win.activateWindow)
    except Exception:
        pass


def _toolbar_is_floating():
    try:
        return bool(cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True))
    except Exception:
        return True


def _open_search():
    try:
        from . import atk_search_ui
        atk_search_ui.show()
    except Exception as exc:
        cmds.warning("ATK Toolbar: could not open ATK Search: {}".format(exc))


def _open_workspace():
    """The Workspace window: named toolbar setups, docking and contents."""
    try:
        from . import atk_workspace_ui
        atk_workspace_ui.show()
    except Exception as exc:
        cmds.warning("ATK Toolbar: could not open the Workspace window: {}".format(exc))


def _switch_workspace(name):
    """Gear menu -> Workspaces: make another workspace the active one."""
    try:
        from . import atk_workspace_ui
        atk_workspace_ui.activate(name)
    except Exception as exc:
        cmds.warning("ATK Toolbar: could not switch workspace: {}".format(exc))


def _open_search_hotkeys():
    try:
        from . import atk_search_ui
        atk_search_ui.show_hotkeys()
    except Exception as exc:
        cmds.warning("ATK Toolbar: could not open ATK Hotkeys: {}".format(exc))


def _show_whats_new():
    """Settings menu: open the What's New dialog for the installed version."""
    try:
        from . import atk_whats_new
        importlib.reload(atk_whats_new)
        atk_whats_new.show(installed=False)
    except Exception as exc:
        cmds.warning("ATK Toolbar: could not open What's New: {}".format(exc))


def _undock_toolbar():
    """Float the workspaceControl if it is currently docked."""
    if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        return
    if not _toolbar_is_floating():
        cmds.workspaceControl(WORKSPACE_NAME, edit=True, floating=True)


def _dock_to_preferred():
    """Recreate the toolbar docked at the position chosen in the Workspace settings.

    Scheduled via QTimer so the gear context menu finishes closing before the
    workspaceControl is torn down and rebuilt (avoids deleting the widget while
    its menu's event handler is still on the call stack).
    """
    QtCore.QTimer.singleShot(0, show)


def _dock_to_position(dock_pos):
    """Re-dock the toolbar at one of DOCK_POSITIONS and remember it as the
    preferred position (keeps the gear menu and next launch in sync with
    where the user actually dropped the bar)."""
    if dock_pos in DOCK_POSITIONS:
        cmds.optionVar(sv=(_OPT_DOCK_POSITION, dock_pos))
    QtCore.QTimer.singleShot(0, show)


# ---------------------------------------------------------------------------
# Grip-drag drop zones
# ---------------------------------------------------------------------------
# Maya only shows its own dock drop zones for a native tab drag; a window
# moved programmatically (the grip drag) never triggers them.  So the grip
# release checks the cursor against the main window's edges and re-docks the
# bar itself, mirroring the four Workspace dock positions.
_EDGE_SNAP_X   = 90    # px from the main window's left/right edge
_EDGE_SNAP_TOP = 170   # px from the top edge (status line + shelf region)
_EDGE_SNAP_BOT = 140   # px from the bottom edge (timeline region)


def _screen_available_at(gp):
    """availableGeometry of the screen containing global point gp, or None."""
    try:
        screen = QtGui.QGuiApplication.screenAt(gp)
        if screen is None:
            screen = QtGui.QGuiApplication.primaryScreen()
        if screen is not None:
            return screen.availableGeometry()
    except Exception:
        pass
    return None


def _dock_zone_at(gp):
    """Dock position for a drag released at global point gp, or None to stay floating."""
    maya_win = _maya_main_window()
    if maya_win is None:
        return None
    try:
        rect = QtCore.QRect(maya_win.mapToGlobal(QtCore.QPoint(0, 0)), maya_win.size())
    except Exception:
        return None
    if not rect.contains(gp):
        return None
    if gp.x() - rect.left() <= _EDGE_SNAP_X:
        return "left"
    if rect.right() - gp.x() <= _EDGE_SNAP_X:
        return "right"
    if rect.bottom() - gp.y() <= _EDGE_SNAP_BOT:
        return "above_timeline"
    if gp.y() - rect.top() <= _EDGE_SNAP_TOP:
        return "below_shelf"
    return None


# ---------------------------------------------------------------------------
# Smooth undock (tear-off) transition
# ---------------------------------------------------------------------------
# When Maya tears a workspaceControl off a dock it instantly re-parents the
# content into a brand-new top-level window, then our floatingChangeCommand
# handler strips the min/max buttons (setWindowFlags recreates the native
# window) and snap-resizes it.  All of that used to happen in full view,
# which read as a hard "pop".  Instead we hide the new window the moment the
# tear-off happens, do the chrome work while it is invisible, and then ease
# it in with a short fade (plus a subtle grow when the mouse is not still
# dragging it).
_release_anim = None   # keep a reference so the animation is not GC'd mid-flight
_grip_drag_active = False   # True while the grip handle is dragging the bar


def _get_floating_window():
    """Return the floating top-level window wrapping the toolbar, or None if docked."""
    try:
        ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
        if ptr is None:
            return None
        content  = wrapInstance(int(ptr), QtWidgets.QWidget)
        return _floating_toolbar_window(content)
    except Exception:
        return None


def _begin_float_release():
    """Make the freshly torn-off window invisible so the flag-stripping and
    resize that follow an undock happen off-screen instead of visibly popping."""
    if _grip_drag_active:
        return
    win = _get_floating_window()
    if win is not None:
        try:
            win.setWindowOpacity(0.0)
        except Exception:
            pass


def _finish_float_release():
    """Ease the floating toolbar window in after the chrome work is done."""
    global _release_anim
    if _grip_drag_active:
        return
    win = _get_floating_window()
    if win is None:
        return
    try:
        if _release_anim is not None:
            try:
                _release_anim.stop()
            except Exception:
                pass

        group = QtCore.QParallelAnimationGroup(win)

        fade = QtCore.QPropertyAnimation(win, b"windowOpacity", win)
        fade.setDuration(240)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        group.addAnimation(fade)

        # Only ease the geometry when the user is no longer dragging the
        # window — animating it under an active tear-off drag would fight
        # the mouse.
        if not (QtWidgets.QApplication.mouseButtons() & QtCore.Qt.LeftButton):
            end_geo = QtCore.QRect(win.geometry())
            dx = max(4, end_geo.width() // 20)
            dy = max(3, end_geo.height() // 10)
            start_geo = end_geo.adjusted(dx, dy, -dx, -dy)
            grow = QtCore.QPropertyAnimation(win, b"geometry", win)
            grow.setDuration(240)
            grow.setStartValue(start_geo)
            grow.setEndValue(end_geo)
            grow.setEasingCurve(QtCore.QEasingCurve.OutCubic)
            group.addAnimation(grow)

        def _ensure_opaque():
            try:
                win.setWindowOpacity(1.0)
            except Exception:
                pass

        group.finished.connect(_ensure_opaque)
        _release_anim = group
        group.start()
    except Exception:
        # Never leave the window stuck transparent.
        try:
            win.setWindowOpacity(1.0)
        except Exception:
            pass


def _auto_orient_docked():
    """Match the bar's layout to the dock area it was dropped into.

    Runs after a user drag docks the control (floatingChangeCommand fires on
    the transition, never on programmatic creation).  The control's CENTRE
    inside the main window identifies the dock area: side areas centre the
    bar in the left/right portion of the window, top/bottom areas centre it
    near the top/bottom edge.  This holds even right after the drop, when a
    wide horizontal bar makes a side area temporarily wider than it is tall
    (the case that fooled earlier aspect/cursor-based heuristics and left
    overlapping icons in a side dock).  Left/right areas turn the bar
    vertical, top/bottom horizontal, and the saved dock position is synced
    to the matching zone.  Rebuilds in place — never undocks the control the
    user just docked.
    """
    global _toolbar_widget
    try:
        if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
            return
        if cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True):
            return
        ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
        if ptr is None:
            return
        content = wrapInstance(int(ptr), QtWidgets.QWidget)
        w, h = content.width(), content.height()
        if w <= 0 or h <= 0:
            return

        maya_win = _maya_main_window()
        new_orient = None
        drop_zone  = None

        if maya_win is not None and maya_win.width() > 0 and maya_win.height() > 0:
            try:
                top_left = content.mapToGlobal(QtCore.QPoint(0, 0))
                origin   = maya_win.mapToGlobal(QtCore.QPoint(0, 0))
                cx = (top_left.x() - origin.x() + w / 2.0) / float(maya_win.width())
                cy = (top_left.y() - origin.y() + h / 2.0) / float(maya_win.height())
                # Whichever axis the centre is further off-centre on wins:
                # far left/right of centre → side area; near the top/bottom
                # edge → top/bottom area.
                if abs(cx - 0.5) > abs(cy - 0.5):
                    drop_zone  = "left" if cx < 0.5 else "right"
                    new_orient = "vertical"
                else:
                    drop_zone  = "below_shelf" if cy < 0.5 else "above_timeline"
                    new_orient = "horizontal"
            except Exception:
                new_orient = None
                drop_zone  = None

        if new_orient is None:
            new_orient = "vertical" if h > w else "horizontal"

        # Keep the saved dock position in sync with where the bar landed,
        # without losing a finer position in the same zone (below the Time
        # Slider, above the Status Line...).
        _sync_dock_zone(drop_zone)

        cur = (cmds.optionVar(q=_OPT_ORIENTATION)
               if cmds.optionVar(exists=_OPT_ORIENTATION) else "horizontal")
        if new_orient != cur:
            cmds.optionVar(sv=(_OPT_ORIENTATION, new_orient))
            if _toolbar_widget is not None:
                try:
                    _toolbar_widget._build()
                except RuntimeError:
                    _toolbar_widget = None
                    _rebuild_ui()
            else:
                _rebuild_ui()
        _resize_to_fit()
    except Exception:
        pass


def _sync_dock_zone(drop_zone):
    """Save the dock position for a bar found docked in ``drop_zone``."""
    stored = _get_dock_position()
    new = atk_workspace.synced_dock(stored, drop_zone)
    if new != stored:
        cmds.optionVar(sv=(_OPT_DOCK_POSITION, new))
    return new


class _DockWatcher(QtCore.QObject):
    """Watches the workspaceControl wrapper for geometry changes.

    Dragging a docked bar by its tab straight into another dock area is a
    dock-to-dock move: the floating state never toggles, so Maya's
    floatingChangeCommand never fires and the orientation fix would never
    run.  This filter catches the wrapper's Move/Resize events instead and,
    once they settle (debounced), re-runs the docked orientation/size
    correction.  Repeated runs converge: once the orientation matches the
    dock area and the size is clamped, no further geometry events fire.
    """

    def __init__(self, parent=None):
        super(_DockWatcher, self).__init__(parent)
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._on_settled)

    def eventFilter(self, obj, event):
        try:
            if event.type() in (QtCore.QEvent.Move, QtCore.QEvent.Resize):
                if not _grip_drag_active:
                    self._timer.start()
        except Exception:
            pass
        return False

    @staticmethod
    def _on_settled():
        try:
            if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
                return
            if _toolbar_is_floating():
                return
            # While Maya builds or restores its main window (start-up, or
            # the window being hidden) the geometry is not final: acting on
            # it re-orients and resizes the bar, which moves the dock again.
            maya_win = _maya_main_window()
            if maya_win is None or not maya_win.isVisible():
                return
            if not _orient_budget_ok():
                _schedule_trailing_orient()
                return
            _auto_orient_docked()
        except Exception:
            pass


# Automatic re-orientation of a docked bar is limited to a few runs in a
# short window, so a dock layout that keeps shifting can never turn into an
# endless rebuild/resize loop.
_ORIENT_WINDOW_S = 3.0
_ORIENT_MAX_RUNS = 4
_orient_runs = []


def _orient_budget_ok():
    now = time.time()
    _orient_runs[:] = [t for t in _orient_runs if now - t < _ORIENT_WINDOW_S]
    if len(_orient_runs) >= _ORIENT_MAX_RUNS:
        return False
    _orient_runs.append(now)
    return True


_trailing_orient_pending = False


def _schedule_trailing_orient():
    """Run one more settle once the budget frees up.

    A dock-to-dock move that lands while the budget is spent would otherwise
    be dropped for good (no floatingChangeCommand fires for it). One pending
    retry at a time, so this cannot pile up.
    """
    global _trailing_orient_pending
    if _trailing_orient_pending or not _orient_runs:
        return
    _trailing_orient_pending = True
    wait = max(0.0, _ORIENT_WINDOW_S - (time.time() - _orient_runs[0]))
    QtCore.QTimer.singleShot(int(wait * 1000) + 50, _run_trailing_orient)


def _run_trailing_orient():
    global _trailing_orient_pending
    _trailing_orient_pending = False
    _DockWatcher._on_settled()


def _on_floating_change():
    """Called by Maya's floatingChangeCommand whenever the panel is docked or undocked.

    Uses short timers so the new window hierarchy is fully constructed before
    we try to read it.  On an undock the chrome work runs while the window is
    hidden, then the window eases in (see _begin/_finish_float_release).
    On a dock the layout re-orients to match the dock area's axis and the
    strip is clamped to hug its content.
    """
    try:
        floating = bool(cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True))
    except Exception:
        floating = False

    if floating:
        if _grip_drag_active:
            # A grip drag tore the bar off: leave the window completely
            # alone — stripping flags or resizing would recreate/move the
            # native window under the mouse grab and send the bar flying.
            # The grip's release handler runs the deferred chrome work.
            return
        QtCore.QTimer.singleShot(0, _begin_float_release)
        QtCore.QTimer.singleShot(150, _remove_min_max_buttons)
        QtCore.QTimer.singleShot(160, _resize_to_fit)
        QtCore.QTimer.singleShot(180, _finish_float_release)
    else:
        QtCore.QTimer.singleShot(150, _remove_min_max_buttons)
        QtCore.QTimer.singleShot(150, _resize_to_fit)
        QtCore.QTimer.singleShot(280, _auto_orient_docked)
        # Second pass once the dock layout has fully settled — corrects the
        # orientation if the first measurement caught mid-transition geometry.
        QtCore.QTimer.singleShot(650, _auto_orient_docked)


# ---------------------------------------------------------------------------
# Grip handle widget
# ---------------------------------------------------------------------------

def _event_global_pos(event):
    """QPoint of a mouse event in global coordinates (PySide2/6 compatible)."""
    try:
        return event.globalPosition().toPoint()   # PySide6
    except AttributeError:
        return event.globalPos()                  # PySide2


def _event_local_pos(event):
    """QPoint of a mouse event in widget coordinates (PySide2/6 compatible)."""
    try:
        return event.position().toPoint()         # PySide6
    except AttributeError:
        return event.pos()                        # PySide2


class _GripHandle(QtWidgets.QWidget):
    """Dotted grip tab shown at the leading edge of the toolbar.

    Dragging it tears the toolbar off its dock — the bar floats and follows
    the mouse until release, like dragging a workspaceControl tab.  A simple
    click (no drag) floats the bar in place.  The cursor changes to an open
    hand on hover to communicate the affordance.

    In horizontal mode the grip is a narrow vertical strip of dots on the
    left side of the bar.  In vertical mode it is a short horizontal strip
    of dots at the top.
    """

    _DOT_NORMAL = QtGui.QColor("#707070")
    _DOT_HOVER  = QtGui.QColor("#b8b8b8")
    _DOT_SIZE   = 2
    _DOT_GAP    = 4   # centre-to-centre distance between dots

    def __init__(self, orientation="horizontal", parent=None):
        super(_GripHandle, self).__init__(parent)
        self._orientation = orientation
        self._hovered = False
        self._press_global = None   # global pos of the press starting a drag
        self._dragging = False
        self._win_offset = None     # grab point inside the floating window frame

        if orientation == "horizontal":
            self.setFixedWidth(10)
            self.setSizePolicy(
                QtWidgets.QSizePolicy.Fixed,
                QtWidgets.QSizePolicy.Expanding,
            )
        else:
            self.setFixedHeight(10)
            self.setSizePolicy(
                QtWidgets.QSizePolicy.Expanding,
                QtWidgets.QSizePolicy.Fixed,
            )

        self.setCursor(QtCore.Qt.OpenHandCursor)
        self.setToolTip("Drag to tear off the toolbar — click to float it in place")
        self.setAttribute(QtCore.Qt.WA_Hover, True)

    def event(self, ev):
        if ev.type() == QtCore.QEvent.HoverEnter:
            self._hovered = True
            self.update()
        elif ev.type() == QtCore.QEvent.HoverLeave:
            self._hovered = False
            self.update()
        return super(_GripHandle, self).event(ev)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        color = self._DOT_HOVER if self._hovered else self._DOT_NORMAL
        ds  = self._DOT_SIZE
        gap = self._DOT_GAP
        w, h = self.width(), self.height()

        if self._orientation == "horizontal":
            # Two columns of dots running vertically down the strip
            cx = w // 2
            y = gap
            while y + ds <= h - gap:
                painter.fillRect(cx - 2, y, ds, ds, color)
                painter.fillRect(cx + 2, y, ds, ds, color)
                y += gap
        else:
            # Two rows of dots running horizontally across the strip
            cy = h // 2
            x = gap
            while x + ds <= w - gap:
                painter.fillRect(x, cy - 2, ds, ds, color)
                painter.fillRect(x, cy + 2, ds, ds, color)
                x += gap

    # ── Drag-to-tear-off ─────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._press_global = _event_global_pos(event)
            self._dragging = False
            self._win_offset = None
            self.setCursor(QtCore.Qt.ClosedHandCursor)
            event.accept()
            return
        super(_GripHandle, self).mousePressEvent(event)

    def mouseMoveEvent(self, event):
        global _grip_drag_active
        if self._press_global is None:
            super(_GripHandle, self).mouseMoveEvent(event)
            return
        gp = _event_global_pos(event)

        if not self._dragging:
            drag_dist = QtWidgets.QApplication.startDragDistance()
            if (gp - self._press_global).manhattanLength() < drag_dist:
                return
            # Threshold crossed: tear the bar off its dock and let the
            # floating window follow the mouse until release.  The flag
            # makes _on_floating_change leave the window alone — its
            # chrome work (setWindowFlags/resize) would recreate the
            # native window under the grab and send the bar flying.
            self._dragging = True
            _grip_drag_active = True
            if not _toolbar_is_floating():
                _undock_toolbar()
                # Maya re-parents the content into a new top-level window;
                # re-grab so this grip keeps receiving the drag.
                try:
                    self.grabMouse()
                except Exception:
                    pass

        win = self.window()
        if win is None or _is_maya_main_window(win):
            event.accept()
            return

        if self._win_offset is None:
            # First move after the tear-off: grab the window by the grip.
            # Include the frame offset (title bar) so win.move() — which
            # positions the frame, not the client area — keeps the grip
            # under the cursor instead of sagging the bar downwards.
            try:
                local = self.mapTo(win, _event_local_pos(event))
                frame_delta = win.geometry().topLeft() - win.frameGeometry().topLeft()
                self._win_offset = local + frame_delta
            except Exception:
                self._win_offset = QtCore.QPoint(24, 16)

        target = gp - self._win_offset
        avail = _screen_available_at(gp)
        if avail is not None:
            # Never let the bar leave the screen.
            min_x = avail.left() - win.width() + 60
            max_x = avail.right() - 60
            min_y = avail.top()
            max_y = avail.bottom() - 40
            target.setX(min(max(target.x(), min_x), max_x))
            target.setY(min(max(target.y(), min_y), max_y))
        win.move(target)
        event.accept()

    def mouseReleaseEvent(self, event):
        global _grip_drag_active
        if event.button() == QtCore.Qt.LeftButton:
            try:
                self.releaseMouse()
            except Exception:
                pass
            was_dragging = self._dragging
            had_press    = self._press_global is not None
            self._press_global = None
            self._dragging = False
            self._win_offset = None
            _grip_drag_active = False
            self.setCursor(QtCore.Qt.OpenHandCursor)

            if was_dragging:
                # Dropped near a main-window edge: snap-dock there (the
                # orientation auto-corrects via the dock transition).
                zone = _dock_zone_at(_event_global_pos(event))
                if zone:
                    _dock_to_position(zone)
                else:
                    # Stays floating — run the chrome work deferred during
                    # the drag (strip min/max buttons, fit to content).
                    QtCore.QTimer.singleShot(0, _remove_min_max_buttons)
                    QtCore.QTimer.singleShot(60, _resize_to_fit)
            elif had_press:
                _undock_toolbar()   # plain click: float in place
            event.accept()
            return
        super(_GripHandle, self).mouseReleaseEvent(event)


# ---------------------------------------------------------------------------
# Toolbar Qt widget
# ---------------------------------------------------------------------------

def _set_layout_field(key, value):
    """Change one layout setting and rebuild the bar (from menus)."""
    settings = atk_loader.get_layout_settings()
    settings[key] = value
    atk_loader.save_layout_settings(settings)
    atk_settings.refresh_open_dialog()
    # Deferred: the menu that asked is still on the call stack.
    QtCore.QTimer.singleShot(0, rebuild_current)


def _set_fold_open(item, is_open):
    """Unfold (or fold) a built-in or custom group on the bar."""
    settings = atk_loader.get_layout_settings()
    if item.id.startswith("group:"):
        settings["group_open"][item.id.split(":", 1)[1]] = bool(is_open)
    elif item.id.startswith("custom:"):
        try:
            settings["custom_groups"][int(item.id.split(":", 1)[1])]["open"] = bool(is_open)
        except (ValueError, IndexError):
            return
    atk_loader.save_layout_settings(settings)
    atk_settings.refresh_open_dialog()
    QtCore.QTimer.singleShot(0, rebuild_current)


class _ExpandableToolButton(QtWidgets.QToolButton):
    """Tool button with a small arrow in its corner that expands or
    collapses the tool's variant buttons beside it.

    A click on the arrow corner toggles; anywhere else is a normal click.
    """

    def __init__(self, tool, expanded, vertical=False, parent=None):
        super(_ExpandableToolButton, self).__init__(parent)
        self._tool_id = tool["id"]
        self._expanded = bool(expanded)
        self._vertical = bool(vertical)
        self._in_arrow = False

    def arrow_rect(self):
        side = max(6, int(min(self.width(), self.height()) * 0.24))
        if self._vertical:
            return QtCore.QRect(self.width() - side - 1, self.height() - side // 2 - 2,
                                side, side // 2 + 1)
        return QtCore.QRect(self.width() - side // 2 - 2, self.height() - side - 1,
                            side // 2 + 1, side)

    def _hit_rect(self):
        side = max(10, int(min(self.width(), self.height()) * 0.38))
        return QtCore.QRect(self.width() - side, self.height() - side, side, side)

    def toggle_expanded(self):
        _set_tool_expanded(self._tool_id, not self._expanded)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and \
                self._hit_rect().contains(_event_local_pos(event)):
            self._in_arrow = True
            event.accept()
            return
        self._in_arrow = False
        super(_ExpandableToolButton, self).mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._in_arrow and event.button() == QtCore.Qt.LeftButton:
            self._in_arrow = False
            event.accept()
            if self._hit_rect().contains(_event_local_pos(event)):
                self.toggle_expanded()
            return
        super(_ExpandableToolButton, self).mouseReleaseEvent(event)

    def paintEvent(self, event):
        super(_ExpandableToolButton, self).paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        color = QtGui.QColor("#4fd8e8") if self._expanded else QtGui.QColor("#d8d8d8")
        atk_icons.draw_expand_arrow(painter, QtCore.QRectF(self.arrow_rect()),
                                    self._expanded, self._vertical, color)
        painter.end()


class _FoldPopup(QtWidgets.QFrame):
    """Small frameless strip of tool buttons opened from a group / More button.

    A ``Qt.Popup`` window, so a click anywhere outside closes it.  Its buttons
    are built by the toolbar's own ``_make_tool_btn``: same icon, tooltip,
    left-click action and right-click menu as on the bar.  Using a tool
    closes the strip.
    """

    MAX_PER_LINE = 8

    def __init__(self, toolbar, item, plan, orientation, show_tips, anchor):
        super(_FoldPopup, self).__init__(
            anchor, QtCore.Qt.Popup | QtCore.Qt.FramelessWindowHint)
        self.setObjectName("ATKFoldPopup")
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
        self.setStyleSheet(_POPUP_STYLE)
        self._toolbar = toolbar
        self._item_id = item.id
        self._orientation = orientation

        widgets = []
        for tool_id in item.tools:
            tool = atk_loader._tool_by_id(tool_id)
            if tool is None:
                continue
            widgets.append(toolbar._make_tool_btn(tool, plan.icon_size, show_tips,
                                                  on_done=self.close, orientation=orientation))
            if _shown_variants(tool):
                widgets.extend(toolbar._make_variant_buttons(
                    tool, plan.icon_size, show_tips, on_done=self.close))

        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(4, 4, 4, 4)
        grid.setSpacing(max(plan.spacing, 2))
        per_line = max(1, min(len(widgets), self.MAX_PER_LINE))
        for n, widget in enumerate(widgets):
            line, pos = divmod(n, per_line)
            if orientation == "vertical":
                grid.addWidget(widget, pos, line)
            else:
                grid.addWidget(widget, line, pos)
        self.buttons = widgets
        self.adjustSize()

    def show_beside(self, anchor):
        """Open away from the nearest screen edge: above a bar at the bottom,
        below one at the top, right of one on the left, left of one on the right."""
        size = self.sizeHint()
        top_left = anchor.mapToGlobal(QtCore.QPoint(0, 0))
        centre = anchor.mapToGlobal(anchor.rect().center())
        avail = _screen_available_at(centre)
        x, y = top_left.x(), top_left.y()
        if self._orientation == "vertical":
            if avail is not None and centre.x() > avail.center().x():
                x = top_left.x() - size.width() - 2
            else:
                x = top_left.x() + anchor.width() + 2
        else:
            if avail is not None and centre.y() > avail.center().y():
                y = top_left.y() - size.height() - 2
            else:
                y = top_left.y() + anchor.height() + 2
        if avail is not None:
            x = min(max(x, avail.left()), avail.right() - size.width())
            y = min(max(y, avail.top()), avail.bottom() - size.height())
        self.move(x, y)
        self.show()

    def hideEvent(self, event):
        try:
            self._toolbar._popup_hidden(self._item_id)
        except Exception:
            pass
        super(_FoldPopup, self).hideEvent(event)


_services_pending = False


def _run_tool_services():
    global _services_pending
    _services_pending = False
    try:
        atk_loader.start_tool_services()
    except Exception as exc:
        try:
            cmds.warning("ATK Toolbar: could not start tool services: {}".format(exc))
        except Exception:
            pass


def _schedule_tool_services():
    """Load the tools' plug-ins and start their services once Maya is idle.

    The toolbar is built from Maya's workspace uiScript while Maya is still
    restoring its UI at start-up, and from the drag-and-drop installer.
    Loading a plug-in (Playblast Creator registers a viewport draw override)
    or installing Time Slider callbacks from inside either of those made
    Maya hang. Deferring to the event loop runs them once Maya is ready;
    repeated rebuilds share one pending run.
    """
    global _services_pending
    if _services_pending:
        return
    _services_pending = True
    try:
        QtCore.QTimer.singleShot(0, _run_tool_services)
    except Exception:
        _run_tool_services()


class ATKToolbarWidget(QtWidgets.QWidget):
    """The actual button-strip widget embedded inside the workspaceControl.

    What shows on the strip comes from the layout engine
    (``atk_layout.plan_layout``); this class only renders that plan.
    """

    # Button side = icon size + _button_pad (smaller in expert mode).  A class
    # default so helpers also work on a widget built without _build().
    _button_pad = atk_layout.BUTTON_PAD

    def __init__(self, parent=None):
        super(ATKToolbarWidget, self).__init__(parent)
        self._button_map = {}   # tool_id -> QToolButton (inline buttons)
        self._fold_buttons = {}  # fold item id -> QToolButton
        self._current_orientation = None
        self._plan = None
        self._popup = None
        self._popup_closed = (None, 0.0)   # (item id, time) of the last close
        self._build()

    # ── Construction ────────────────────────────────────────────────────────

    def _build(self):
        _schedule_tool_services()
        self._close_popup()
        # Clear any previous children
        old_layout = self.layout()
        if old_layout is not None:
            while old_layout.count():
                item = old_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            QtWidgets.QWidget().setLayout(old_layout)

        orientation = self._detect_orientation()
        self._current_orientation = orientation
        plan = _layout_plan(orientation)
        self._plan = plan
        self._button_pad = plan.button_pad
        icon_sz = plan.icon_size
        show_tips = _show_tooltips()
        head_sep = _head_separator(plan)
        self._button_map = {}
        self._fold_buttons = {}

        if orientation == "vertical":
            # The button column lives inside a scroll area so every icon
            # stays reachable when the bar is taller than the dock area.
            outer = QtWidgets.QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)

            scroll = QtWidgets.QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
            scroll.setStyleSheet(_SCROLL_STYLE)
            outer.addWidget(scroll)

            body = QtWidgets.QWidget()
            scroll.setWidget(body)
            layout = QtWidgets.QVBoxLayout(body)
            layout.setContentsMargins(2, 2, 2, 2)
            layout.setSpacing(plan.spacing)

            # Grip handle at the very top for tear-off undocking
            layout.addWidget(_GripHandle("vertical", parent=body))

            # Settings gear always at the top, ATK logo button just below it
            self._add_settings_btn(layout, icon_sz, show_tips, orientation)
            self._add_search_btn(layout, icon_sz, show_tips, orientation)
            self._add_logo_btn(layout, icon_sz, show_tips, orientation)
            self._add_inbetweener_slider(layout, orientation)
            if head_sep:
                self._add_sep(layout, orientation)

            # Tools: one column per line, aligned top / centre / bottom.
            if plan.align in ("center", "end"):
                layout.addStretch()
            layout.addWidget(self._build_lines(plan, orientation, show_tips, body),
                             0, QtCore.Qt.AlignHCenter)
            if plan.align in ("start", "center"):
                layout.addStretch()

            # Hug the bar: fixed width across, free along the column.
            self.setMinimumSize(0, 0)
            self.setMaximumHeight(_QWIDGETSIZE_MAX)
            self.setFixedWidth(_vertical_bar_width())

        else:  # horizontal
            layout = QtWidgets.QHBoxLayout(self)
            layout.setContentsMargins(2, 2, 2, 2)
            layout.setSpacing(plan.spacing)

            # Grip handle at the far left for tear-off undocking
            layout.addWidget(_GripHandle("horizontal", parent=self))

            # Settings gear always anchored to the far left, ATK logo to its right
            self._add_settings_btn(layout, icon_sz, show_tips, orientation)
            self._add_search_btn(layout, icon_sz, show_tips, orientation)
            self._add_logo_btn(layout, icon_sz, show_tips, orientation)
            if head_sep:
                self._add_sep(layout, orientation)

            # The inline widgets, then the tool rows.
            tool_widgets = []
            if _frame_stepper_on():
                tool_widgets.append(_FrameStepperToolbarWidget(parent=self))
                if _inline_slider_on():
                    tool_widgets.append(self._make_sep_widget(orientation))
            if _inline_slider_on():
                # Keep the inline slider directly beside the TW button cluster.
                tool_widgets.append(_InbetweenerToolbarSlider(parent=self, orientation=orientation))
                # Visual divider between the inline slider and the TW tool button.
                tool_widgets.append(self._make_sep_widget(orientation))
            tool_widgets.append(self._build_lines(plan, orientation, show_tips, self))

            # Respect the alignment preference while keeping the slider
            # adjacent to the TW tool cluster.
            if plan.align in ("center", "end"):
                layout.addStretch()
            for w in tool_widgets:
                layout.addWidget(w)
            if plan.align in ("start", "center"):
                layout.addStretch()

            # Hug the bar: fixed-ish height across, free along the row.
            self.setMinimumSize(0, 0)
            self.setMaximumWidth(_QWIDGETSIZE_MAX)
            self.setMaximumHeight(_horizontal_bar_height())

    def _build_lines(self, plan, orientation, show_tips, parent):
        """The tool area: rows on a horizontal bar, columns on a vertical one."""
        block = QtWidgets.QWidget(parent)
        block.setObjectName("atk_tool_lines")
        block.setSizePolicy(QtWidgets.QSizePolicy.Maximum, QtWidgets.QSizePolicy.Maximum)
        horizontal = orientation != "vertical"
        outer = QtWidgets.QVBoxLayout(block) if horizontal else QtWidgets.QHBoxLayout(block)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(plan.spacing)
        multi = len(plan.lines) > 1
        for line in plan.lines:
            row = QtWidgets.QHBoxLayout() if horizontal else QtWidgets.QVBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(plan.spacing)
            if multi and plan.align in ("center", "end"):
                row.addStretch()
            for item in line:
                for w in self._item_widgets(item, plan, orientation, show_tips):
                    if horizontal:
                        row.addWidget(w)
                    else:
                        row.addWidget(w, 0, QtCore.Qt.AlignHCenter)
            if multi and plan.align in ("start", "center"):
                row.addStretch()
            outer.addLayout(row)
        return block

    def _item_widgets(self, item, plan, orientation, show_tips):
        """Widgets for one plan item."""
        if item.kind == "sep":
            return [self._make_sep_widget(orientation)]
        if item.kind in ("group", "more"):
            return [self._make_fold_btn(item, plan, orientation, show_tips)]
        tool = atk_loader._tool_by_id(item.id)
        if tool is None:
            return []
        btn = self._make_tool_btn(tool, plan.icon_size, show_tips, orientation=orientation)
        self._button_map[tool["id"]] = btn
        widgets = [btn]
        if _shown_variants(tool):
            widgets.extend(self._make_variant_buttons(tool, plan.icon_size, show_tips))
        return widgets

    # ── Fold-out group / More buttons ────────────────────────────────────────

    def _make_fold_btn(self, item, plan, orientation, show_tips):
        icon_sz = plan.icon_size
        size = plan.button_size
        btn = QtWidgets.QToolButton()
        btn.setObjectName("atk_fold_" + item.id.replace(":", "_"))
        btn.setAccessibleName(item.label)
        if item.kind == "more":
            btn.setIcon(atk_icons.make_more_icon(icon_sz))
        else:
            btn.setIcon(atk_icons.make_group_icon(item.group or "settings", icon_sz))
        btn.setIconSize(QtCore.QSize(icon_sz, icon_sz))
        label_px = _fold_label_px(plan, orientation)
        if label_px:
            btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
            btn.setFont(_fold_font())
            btn.setText(QtGui.QFontMetrics(_fold_font()).elidedText(
                item.label, QtCore.Qt.ElideRight, label_px - 8))
        btn.setFixedSize(size + label_px, size)
        btn.setStyleSheet(_BTN_STYLE_NORMAL
                          + "QToolButton { color: #cccccc; text-align: left; }")
        if show_tips:
            btn.setToolTip("<b>{}</b><br>{} tools. Click to show them.".format(
                item.label, len(item.tools)))
        btn.clicked.connect(lambda checked=False, b=btn, it=item: self._toggle_popup(b, it))
        btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(
            lambda pos, b=btn, it=item: self._fold_context_menu(b, it, pos))
        self._fold_buttons[item.id] = btn
        return btn

    def _toggle_popup(self, btn, item):
        """Open the fold-out for a group / More button (a second click closes it)."""
        last_id, last_time = self._popup_closed
        # The click that closed the popup also reaches the button: don't
        # reopen straight away.
        if last_id == item.id and time.monotonic() - last_time < 0.3:
            self._popup_closed = (None, 0.0)
            return
        self._close_popup()
        popup = _FoldPopup(self, item, self._plan, self._current_orientation,
                           _show_tooltips(), btn)
        self._popup = popup
        popup.show_beside(btn)

    def _popup_hidden(self, item_id):
        self._popup_closed = (item_id, time.monotonic())

    def _close_popup(self):
        popup, self._popup = self._popup, None
        if popup is None:
            return
        try:
            if shiboken.isValid(popup):
                popup.close()
        except Exception:
            pass

    def _fold_context_menu(self, btn, item, pos):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(_MENU_STYLE)
        menu.addAction("Show Tools", lambda: self._toggle_popup(btn, item))
        if item.kind == "group":
            menu.addAction("Unfold on the Bar", lambda: _set_fold_open(item, True))
        menu.addSeparator()
        menu.addAction("Layout Settings...", self._open_layout_settings)
        menu.exec(btn.mapToGlobal(pos))
        menu.deleteLater()

    def _open_layout_settings(self):
        atk_settings.show(rebuild_callback=self.rebuild, tab="Layout")

    def _add_settings_btn(self, layout, icon_sz, show_tips, orientation):
        btn = QtWidgets.QToolButton()
        btn.setFixedSize(icon_sz + self._button_pad, icon_sz + self._button_pad)
        btn.setIcon(atk_icons.make_settings_icon(icon_sz))
        btn.setIconSize(QtCore.QSize(icon_sz, icon_sz))
        btn.setStyleSheet(_BTN_STYLE_SETTINGS)
        btn.setToolTip("Settings" if show_tips else "")
        btn.clicked.connect(lambda: atk_settings.show(rebuild_callback=self.rebuild))

        # Right-click menu
        btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(
            lambda pos, b=btn: self._settings_context_menu(b, pos)
        )
        if orientation == "vertical":
            layout.addWidget(btn, 0, QtCore.Qt.AlignHCenter)
        else:
            layout.addWidget(btn)

    def _add_search_btn(self, layout, icon_sz, show_tips, orientation):
        """ATK Search: find and run any tool or action by name."""
        btn = QtWidgets.QToolButton()
        btn.setObjectName("atkSearchButton")
        btn.setFixedSize(icon_sz + self._button_pad, icon_sz + self._button_pad)
        btn.setIcon(atk_icons.make_search_icon(icon_sz))
        btn.setIconSize(QtCore.QSize(icon_sz, icon_sz))
        btn.setStyleSheet(_BTN_STYLE_SETTINGS)
        if show_tips:
            btn.setToolTip("<b>ATK Search</b><br>Find and run any ATK tool or action by "
                           "name, and give it a hotkey or a shelf button.<br>"
                           "Right-click: ATK Hotkeys")
        btn.clicked.connect(_open_search)
        btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(lambda pos: _open_search_hotkeys())
        if orientation == "vertical":
            layout.addWidget(btn, 0, QtCore.Qt.AlignHCenter)
        else:
            layout.addWidget(btn)

    def _add_logo_btn(self, layout, icon_sz, show_tips, orientation):
        """ATK 'A•T' logo button — opens the Shepstone website."""
        btn = QtWidgets.QToolButton()
        btn.setFixedSize(icon_sz + self._button_pad, icon_sz + self._button_pad)
        # Render the logo larger than the tool glyphs: fill the whole button
        # footprint (no padding) so the mark is clearly visible.
        logo_px = icon_sz + self._button_pad
        btn.setIcon(atk_icons.make_logo_icon(logo_px))
        btn.setIconSize(QtCore.QSize(logo_px, logo_px))
        btn.setStyleSheet(_BTN_STYLE_LOGO)
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        if show_tips:
            btn.setToolTip(
                "<b>Animation Tool Kit</b><br>Visit shepstone.ca"
            )
        btn.clicked.connect(self._open_website)
        if orientation == "vertical":
            layout.addWidget(btn, 0, QtCore.Qt.AlignHCenter)
        else:
            layout.addWidget(btn)

    @staticmethod
    def _open_website():
        url = "https://shepstone.ca/"
        try:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
        except Exception as exc:
            cmds.warning("ATK Toolbar: could not open {}: {}".format(url, exc))

    def _add_inbetweener_slider(self, layout, orientation):
        if not atk_loader.is_tool_installed("inbetweener") or not _show_inline_slider():
            return
        slider = _InbetweenerToolbarSlider(parent=self, orientation=orientation)
        if orientation == "vertical":
            layout.addWidget(slider, 0, QtCore.Qt.AlignHCenter)
        else:
            layout.addWidget(slider)

    def _make_tick_palette(self, tool, icon_sz, show_tips, on_done=None):
        """Three direct colour strips and a menu arrow in one icon-sized slot.

        ``on_done`` runs after a strip click or a menu choice (fold-outs use
        it to close themselves).
        """
        palette = QtWidgets.QWidget(self)
        palette.setObjectName("timeline_ticks_palette")
        palette.setFixedSize(icon_sz + self._button_pad, icon_sz + self._button_pad)
        row = QtWidgets.QHBoxLayout(palette)
        row.setContentsMargins(2, 3, 2, 3)
        row.setSpacing(2)
        colors = QtWidgets.QVBoxLayout()
        colors.setSpacing(2)
        row.addLayout(colors, 1)
        installed = atk_loader.is_tool_installed(tool["id"])
        for label, color, fn_name in tool["palette_colors"]:
            btn = QtWidgets.QToolButton(palette)
            btn.setObjectName(tool["id"] + "_" + label.lower())
            btn.setAccessibleName(tool["label"] + " " + label)
            btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
            btn.setMinimumSize(0, 0)
            btn.setStyleSheet("QToolButton {background:%s; border:1px solid #555; border-radius:2px;}"
                             "QToolButton:hover {border:1px solid white;}" % color)
            btn.setEnabled(installed)
            if show_tips:
                btn.setToolTip("<b>Timeline Ticks: {}</b><br>Colour existing keys in the highlighted "
                               "Time Slider range, or at the current frame.<br>"
                               "Right-click for colours, classifications and the full tool.".format(label))
            btn.clicked.connect(
                lambda checked=False, tid=tool["id"], fn=fn_name:
                    atk_loader.launch_tool_fn(tid, fn))
            if on_done is not None:
                btn.clicked.connect(lambda checked=False: on_done())
            btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, t=tool, b=btn, ok=installed:
                    self._tool_context_menu(t, b, pos, ok, on_done))
            colors.addWidget(btn, 1)
        arrow = QtWidgets.QToolButton(palette)
        arrow.setObjectName("timeline_ticks_menu")
        arrow.setAccessibleName("Timeline Ticks menu")
        arrow.setArrowType(QtCore.Qt.DownArrow)
        arrow.setFixedWidth(10)
        arrow.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Expanding)
        arrow.setStyleSheet(_BTN_STYLE_NORMAL + "QToolButton::menu-indicator {image:none;}")
        arrow.setToolTip("Timeline Ticks: colours, key classifications and full window")
        arrow.setMenu(self._tool_menu(tool, installed, on_done))
        arrow.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        row.addWidget(arrow)
        return palette

    def _make_tool_btn(self, tool, icon_sz, show_tips, on_done=None, orientation="horizontal"):
        """One tool's button: icon, tooltip, left-click and right-click menu.

        ``on_done`` runs after a left-click or a right-click menu choice.
        Tools with variant buttons get a small arrow in the corner that
        shows or hides them.
        """
        if tool.get("palette_colors"):
            return self._make_tick_palette(tool, icon_sz, show_tips, on_done)
        if tool.get("variants"):
            btn = _ExpandableToolButton(tool, _is_expanded(tool), orientation == "vertical")
        else:
            btn = QtWidgets.QToolButton()
        btn.setObjectName("atk_tool_" + tool["id"])
        btn.setAccessibleName(tool["label"])
        btn.setFixedSize(icon_sz + self._button_pad, icon_sz + self._button_pad)

        installed = atk_loader.is_tool_installed(tool["id"])
        if installed:
            icon = atk_icons.load_or_generate_icon(
                tool["icon_file"], tool["icon_key"], tool["group"], icon_sz
            )
            btn.setStyleSheet(_BTN_STYLE_NORMAL)
        else:
            icon = atk_icons.make_warning_icon(icon_sz)
            btn.setStyleSheet(_BTN_STYLE_NORMAL + "QToolButton { opacity: 0.5; }")

        btn.setIcon(icon)
        btn.setIconSize(QtCore.QSize(icon_sz, icon_sz))

        if show_tips:
            tip = "<b>{}</b><br>{}".format(tool["label"], tool["tooltip"])
            if installed and tool.get("quick_tip"):
                tip += "<br><i style='color:#999;'>{}</i>".format(tool["quick_tip"])
            if not installed:
                tip += "<br><i style='color:#ff6666;'>Not installed</i>"
            if tool.get("variants"):
                tip += ("<br><i style='color:#999;'>Small arrow in the corner: "
                        "{} its {} action buttons</i>").format(
                            "hide" if _is_expanded(tool) else "show", len(tool["variants"]))
            btn.setToolTip(tip)

        if installed:
            # Tools with a quick_fn run it on left-click (e.g. AnimSnap snaps
            # immediately); the window launcher stays in the right-click menu.
            quick_fn = tool.get("quick_fn")
            if quick_fn:
                btn.clicked.connect(
                    lambda checked=False, tid=tool["id"], fn=quick_fn:
                        atk_loader.launch_tool_fn(tid, fn)
                )
            else:
                btn.clicked.connect(lambda checked=False, tid=tool["id"]: atk_loader.launch_tool(tid))
            if on_done is not None:
                btn.clicked.connect(lambda checked=False: on_done())

        # Right-click context menu
        btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(
            lambda pos, t=tool, b=btn, inst=installed:
                self._tool_context_menu(t, b, pos, inst, on_done)
        )
        return btn

    def _make_variant_buttons(self, tool, icon_sz, show_tips, on_done=None):
        """The variant buttons of an expanded tool (registry ``variants``)."""
        installed = atk_loader.is_tool_installed(tool["id"])
        buttons = []
        for variant in _shown_variants(tool):
            pinned = _is_pinned(tool, variant)
            btn = QtWidgets.QToolButton()
            btn.setObjectName("atk_variant_{}_{}".format(tool["id"], variant["id"]))
            btn.setAccessibleName(variant["label"])
            btn.setFixedSize(icon_sz + self._button_pad, icon_sz + self._button_pad)
            if installed:
                icon = atk_icons.make_variant_icon(tool, variant, icon_sz, pinned=pinned)
                btn.setStyleSheet(_BTN_STYLE_VARIANT)
                btn.clicked.connect(
                    lambda checked=False, tid=tool["id"], vid=variant["id"]:
                        atk_loader.launch_variant(tid, vid))
                if on_done is not None:
                    btn.clicked.connect(lambda checked=False: on_done())
            else:
                icon = atk_icons.make_warning_icon(icon_sz)
                btn.setStyleSheet(_BTN_STYLE_VARIANT + "QToolButton { opacity: 0.5; }")
                btn.setEnabled(False)
            btn.setIcon(icon)
            btn.setIconSize(QtCore.QSize(icon_sz, icon_sz))
            if show_tips:
                tip = "<b>{}</b><br>{}".format(variant["label"], variant.get("tip", ""))
                if pinned:
                    tip += ("<br><i style='color:#999;'>Pinned: stays on the bar when "
                            "{} is collapsed</i>").format(tool["label"])
                if not installed:
                    tip += "<br><i style='color:#ff6666;'>{} not installed</i>".format(tool["label"])
                btn.setToolTip(tip)
            btn.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, t=tool, b=btn, inst=installed, v=variant:
                    self._tool_context_menu(t, b, pos, inst, on_done, variant=v))
            buttons.append(btn)
        return buttons

    @staticmethod
    def _make_sep_widget(orientation):
        sep = QtWidgets.QFrame()
        if orientation == "vertical":
            sep.setFrameShape(QtWidgets.QFrame.HLine)
            sep.setFixedHeight(1)
        else:
            sep.setFrameShape(QtWidgets.QFrame.VLine)
            sep.setFixedWidth(1)
        sep.setStyleSheet("background-color: #555555; border: none;")
        return sep

    @staticmethod
    def _add_sep(layout, orientation):
        layout.addWidget(ATKToolbarWidget._make_sep_widget(orientation))

    # ── Orientation detection ────────────────────────────────────────────────

    def _detect_orientation(self):
        """Return orientation from the saved preference."""
        if cmds.optionVar(exists=_OPT_ORIENTATION):
            val = cmds.optionVar(q=_OPT_ORIENTATION)
            if val in ("horizontal", "vertical"):
                return val
        return "horizontal"

    # ── Context menus ────────────────────────────────────────────────────────

    def _settings_context_menu(self, btn, pos):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(_MENU_STYLE)
        menu.addAction("Open Settings", lambda: atk_settings.show(rebuild_callback=self.rebuild))
        menu.addAction("Workspace...", _open_workspace)
        self._add_workspaces_menu(menu)
        menu.addAction("ATK Search...", _open_search)
        menu.addAction("ATK Hotkeys...", _open_search_hotkeys)
        self._add_layout_menu(menu)
        self._add_tools_menu(menu)
        menu.addSeparator()

        # Dock / float toggle — grey out the option that already matches current state
        try:
            is_floating = bool(cmds.workspaceControl(WORKSPACE_NAME, q=True, floating=True))
        except Exception:
            is_floating = True

        float_act = menu.addAction("Float / Undock Toolbar")
        float_act.triggered.connect(_undock_toolbar)
        float_act.setEnabled(not is_floating)

        dock_pos = _get_dock_position()
        dock_label = _DOCK_MENU_LABELS.get(dock_pos, "Dock Toolbar")
        if dock_pos == "floating":
            dock_label = "Dock Above Timeline"
        dock_act = menu.addAction(dock_label)
        if dock_pos == "floating":
            dock_act.triggered.connect(lambda: _dock_to_position("above_timeline"))
        else:
            dock_act.triggered.connect(_dock_to_preferred)
        dock_act.setEnabled(is_floating)

        menu.addSeparator()
        menu.addAction("What's New in ATK {}".format(VERSION), _show_whats_new)
        menu.addAction("About Animation Tool Kit", self._show_about)
        menu.exec(btn.mapToGlobal(pos))

    def _add_workspaces_menu(self, menu):
        """Workspaces submenu: switch to any saved workspace in one click."""
        try:
            from . import atk_workspace_ui
            store = atk_workspace_ui.load_store()
        except Exception:
            return None
        sub = menu.addMenu("Workspaces")
        sub.setStyleSheet(_MENU_STYLE)
        group = QtGui.QActionGroup(sub) if hasattr(QtGui, "QActionGroup") \
            else QtWidgets.QActionGroup(sub)
        reg, order = atk_loader.TOOL_REGISTRY, atk_loader.GROUP_ORDER
        for name in atk_workspace.names(store):
            act = sub.addAction(atk_workspace.display_name(store, name, reg, order))
            act.setCheckable(True)
            act.setChecked(name == store["active"])
            group.addAction(act)
            act.triggered.connect(lambda checked=False, n=name: QtCore.QTimer.singleShot(
                0, lambda: _switch_workspace(n)))
        sub.addSeparator()
        sub.addAction("Workspace Window...", _open_workspace)
        return sub

    def _add_layout_menu(self, menu):
        """Layout submenu: quick preset and expert switches."""
        settings = atk_loader.get_layout_settings()
        sub = menu.addMenu("Layout")
        sub.setStyleSheet(_MENU_STYLE)
        group = QtGui.QActionGroup(sub) if hasattr(QtGui, "QActionGroup") \
            else QtWidgets.QActionGroup(sub)
        for preset in atk_layout.PRESETS:
            act = sub.addAction(atk_layout.PRESET_LABELS[preset])
            act.setCheckable(True)
            act.setChecked(settings["preset"] == preset)
            group.addAction(act)
            act.triggered.connect(lambda checked=False, p=preset: _set_layout_field("preset", p))
        sub.addSeparator()
        expert = sub.addAction("Expert Mode")
        expert.setCheckable(True)
        expert.setChecked(settings["expert"])
        expert.triggered.connect(lambda checked=False: _set_layout_field("expert", checked))
        sub.addSeparator()
        sub.addAction("Layout Settings...", self._open_layout_settings)
        return sub

    def _add_tools_menu(self, menu):
        """Tools submenu: a tick per tool to add it to or remove it from the
        bar, grouped like the bar, and each expandable tool's buttons."""
        settings = atk_loader.get_layout_settings()
        hidden = set(settings["hidden"])
        sub = menu.addMenu("Tools")
        sub.setStyleSheet(_MENU_STYLE)
        sub.setToolTipsVisible(True)
        for group in atk_layout.registry_groups(atk_loader.TOOL_REGISTRY, atk_loader.GROUP_ORDER):
            section = sub.addSection(atk_layout.group_label(group)) \
                if hasattr(sub, "addSection") else sub.addSeparator()
            for tool in atk_loader.TOOL_REGISTRY:
                if tool["group"] != group:
                    continue
                act = sub.addAction(tool["label"])
                act.setCheckable(True)
                act.setChecked(tool["id"] not in hidden)
                act.setToolTip(tool["tooltip"])
                act.triggered.connect(
                    lambda checked=False, tid=tool["id"]: _set_tool_shown(tid, checked))
        sub.addSeparator()
        buttons = sub.addMenu("Tool Buttons")
        buttons.setStyleSheet(_MENU_STYLE)
        for tool in atk_loader.TOOL_REGISTRY:
            if tool.get("variants"):
                self._add_buttons_menu(buttons, tool, title=tool["label"])
        sub.addSeparator()
        sub.addAction("Show All Tools and Buttons", _show_all_tools)
        return sub

    def _add_pins_menu(self, menu, tool):
        """A tick per action button: pinned buttons stay on the bar while
        the tool is collapsed."""
        pinned = set(atk_layout.pinned_ids(tool, atk_loader.get_layout_settings()))
        sub = menu.addMenu("Pinned Buttons")
        sub.setStyleSheet(_MENU_STYLE)
        for v in tool["variants"]:
            act = sub.addAction(v["label"])
            act.setCheckable(True)
            act.setChecked(v["id"] in pinned)
            act.triggered.connect(
                lambda checked=False, tid=tool["id"], vid=v["id"]:
                    _set_variant_pinned(tid, vid, checked))
        return sub

    def _add_buttons_menu(self, menu, tool, title="Buttons"):
        """A tick per action button of an expandable tool."""
        settings = atk_loader.get_layout_settings()
        hidden = set((settings.get("hidden_variants") or {}).get(tool["id"], ()))
        sub = menu.addMenu(title)
        sub.setStyleSheet(_MENU_STYLE)
        for v in tool["variants"]:
            act = sub.addAction(v["label"])
            act.setCheckable(True)
            act.setChecked(v["id"] not in hidden)
            act.triggered.connect(
                lambda checked=False, tid=tool["id"], vid=v["id"]:
                    _set_variant_visible(tid, vid, checked))
        return sub

    def _tool_context_menu(self, tool, btn, pos, installed, on_done=None, variant=None):
        menu = self._tool_menu(tool, installed, variant=variant)
        chosen = menu.exec(btn.mapToGlobal(pos))
        menu.deleteLater()
        if chosen is not None and on_done is not None:
            on_done()

    def _tool_menu(self, tool, installed, on_done=None, variant=None):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(_MENU_STYLE)
        if on_done is not None:
            menu.triggered.connect(lambda action: on_done())
        open_act = menu.addAction("Open {}".format(tool["label"]))
        if installed:
            open_act.triggered.connect(lambda: atk_loader.launch_tool(tool["id"]))
        else:
            open_act.setEnabled(False)

        # Tool-specific quick actions (e.g. AnimSnap's snap variants)
        if installed and tool.get("context_actions"):
            menu.addSeparator()
            for entry in tool["context_actions"]:
                if entry is None:
                    menu.addSeparator()
                    continue
                label, fn_name = entry
                act = menu.addAction(label)
                act.triggered.connect(
                    lambda checked=False, tid=tool["id"], fn=fn_name:
                        atk_loader.launch_tool_fn(tid, fn)
                )

        if tool.get("variants"):
            menu.addSeparator()
            expanded = _is_expanded(tool)
            toggle_act = menu.addAction(
                ("Collapse {} Buttons" if expanded else "Expand {} Buttons").format(tool["label"]))
            toggle_act.triggered.connect(
                lambda checked=False, tid=tool["id"], e=expanded: _set_tool_expanded(tid, not e))
            self._add_buttons_menu(menu, tool)
            self._add_pins_menu(menu, tool)
            if variant is not None:
                pinned = _is_pinned(tool, variant)
                pin_act = menu.addAction(
                    ("Unpin \"{}\"" if pinned else "Pin \"{}\" to Toolbar").format(variant["label"]))
                pin_act.setToolTip("A pinned button stays on the bar when the tool is collapsed.")
                pin_act.triggered.connect(
                    lambda checked=False, tid=tool["id"], vid=variant["id"], p=pinned:
                        _set_variant_pinned(tid, vid, not p))
                hide_btn = menu.addAction("Hide \"{}\" Button".format(variant["label"]))
                hide_btn.triggered.connect(
                    lambda checked=False, tid=tool["id"], vid=variant["id"]:
                        _set_variant_visible(tid, vid, False))

        menu.addSeparator()
        hide_act = menu.addAction("Hide {} From Toolbar".format(tool["label"]))
        hide_act.triggered.connect(
            lambda checked=False, tid=tool["id"]: _set_tool_shown(tid, False))

        menu.addSeparator()
        about_act = menu.addAction("About This Tool")
        about_act.triggered.connect(lambda: self._show_tool_about(tool))
        return menu

    @staticmethod
    def _show_about():
        msg = QtWidgets.QMessageBox()
        msg.setWindowTitle("About Animation Tool Kit")
        lines = ["<b>Animation Tool Kit Toolbar</b> v{}<br>".format(VERSION)]
        for t in atk_loader.TOOL_REGISTRY:
            lines.append("• {} v{}".format(t["label"], t["version"]))
        msg.setText("<br>".join(lines))
        msg.setIcon(QtWidgets.QMessageBox.Information)
        msg.exec()

    @staticmethod
    def _show_tool_about(tool):
        msg = QtWidgets.QMessageBox()
        msg.setWindowTitle("About — {}".format(tool["label"]))
        text = (
            "<b>{}</b> v{}<br><br>"
            "{}<br><br>"
            "<i>Module: {}</i>"
        ).format(tool["label"], tool["version"], tool["tooltip"], tool["module"])
        msg.setText(text)
        msg.setIcon(QtWidgets.QMessageBox.Information)
        msg.exec()

    # ── Rebuild ──────────────────────────────────────────────────────────────

    def rebuild(self):
        """Re-build the button strip (called after settings change)."""
        old_orient = self._current_orientation
        self._build()

        new_orient = self._current_orientation
        if old_orient != new_orient:
            _undock_toolbar()
            # Give Maya time to process the undock before resizing
            QtCore.QTimer.singleShot(150, _resize_to_fit)
            QtCore.QTimer.singleShot(200, _remove_min_max_buttons)
        else:
            _resize_to_fit()
            QtCore.QTimer.singleShot(50, _remove_min_max_buttons)
            _schedule_fit_check()


class _InbetweenerToolbarSlider(QtWidgets.QFrame):
    """Inline Inbetweener slider embedded in the toolbar.

    A thin wrapper around ``vertex_tweener.SliderSession`` so the toolbar
    shares the exact press/drag/release behavior of the full Inbetweener
    window (cache on press, tween on drag, re-apply + key + close the undo
    chunk on release) instead of duplicating that logic here.
    """

    SLIDER_TYPES = ("LT", "WT", "BN", "BD", "BE", "PP")

    def __init__(self, parent=None, orientation="horizontal"):
        super(_InbetweenerToolbarSlider, self).__init__(parent)
        self._orientation = orientation
        self._vt = None
        self._config = {}
        self._neutral = 50
        self._session = None
        self._build_failed = False
        self._load_inbetweener()
        self._build_ui()

    def _load_inbetweener(self):
        try:
            self._vt = importlib.import_module("vertex_tweener")
            self._config = dict(self._vt.SliderPopOut.CONFIGS)
            # SliderSession carries all of the corrected press/drag/release
            # behavior; older tool versions lack it and must be updated.
            if not hasattr(self._vt, "SliderSession"):
                raise RuntimeError("vertex_tweener 2.2.1+ required")
        except Exception:
            self._build_failed = True

    def _build_ui(self):
        self.setObjectName("ATKInbetweenerSlider")
        self.setStyleSheet("#ATKInbetweenerSlider { background: transparent; border: none; }")
        vertical = (self._orientation == "vertical")

        if vertical:
            main = QtWidgets.QVBoxLayout(self)
            main.setContentsMargins(0, 4, 0, 4)
        else:
            main = QtWidgets.QHBoxLayout(self)
            main.setContentsMargins(4, 0, 4, 0)
        main.setSpacing(4)

        if self._build_failed:
            unavailable = QtWidgets.QLabel("Inbetweener slider unavailable — update the Inbetweener tool")
            unavailable.setStyleSheet("color:#999; font-size:10px;")
            unavailable.setWordWrap(vertical)
            main.addWidget(unavailable)
            return

        mode_names = {
            "LT": "Local Tweener",
            "WT": "World Tweener (ONE controller at a time)",
            "BN": "Blend to Neighbor",
            "BD": "Blend to Default",
            "BE": "Blend to Ease",
            "PP": "Pull / Push (soften or strengthen the motion)",
        }
        self.slider_type_combo = QtWidgets.QComboBox()
        types = [k for k in self.SLIDER_TYPES if k in self._config]
        for idx, key in enumerate(types):
            self.slider_type_combo.addItem(key)
            self.slider_type_combo.setItemData(
                idx, mode_names.get(key, key), QtCore.Qt.ToolTipRole)
        self.slider_type_combo.setToolTip(
            "Choose Inbetweener slider mode\n"
            "LT: Local Tweener\n"
            "WT: World Tweener (ONE controller at a time)\n"
            "BN: Blend to Neighbor\n"
            "BD: Blend to Default\n"
            "BE: Blend to Ease\n"
            "PP: Pull / Push"
        )
        self.slider_type_combo.setFixedWidth(52 if vertical else 56)
        self.slider_type_combo.setFixedHeight(24)
        self.slider_type_combo.setStyleSheet(self._combo_style(
            self._config.get("LT", {}).get("color", "#6BB5FF")))
        if vertical:
            main.addWidget(self.slider_type_combo, 0, QtCore.Qt.AlignHCenter)
        else:
            main.addWidget(self.slider_type_combo)

        self.slider = self._vt.VertexTickedSlider(QtCore.Qt.Horizontal, label_text="LT")
        self.slider.setTracking(True)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        if vertical:
            # VertexTickedSlider paints and maps the mouse horizontally only,
            # so a vertical bar shows it through a QGraphicsView rotated -90°
            # (min at the bottom, max at the top).  The proxy widget maps
            # mouse events back into the slider's own coordinates, keeping
            # the press/drag/release tween session intact.
            self.slider.setFixedSize(_INB_VSLIDER_LEN, _INB_VSLIDER_THICK)
            main.addWidget(self._make_rotated_slider_view(), 0, QtCore.Qt.AlignHCenter)
            self.setFixedWidth(max(_INB_VSLIDER_THICK + 4, 56))
            self.setFixedHeight(_INB_VSLIDER_BLOCK_HEIGHT)
        else:
            self.slider.setMinimumHeight(40)
            self.setFixedWidth(_INB_TOOLBAR_SLIDER_WIDTH)
            self.setFixedHeight(_INB_TOOLBAR_SLIDER_HEIGHT)
            main.addWidget(self.slider, 1)

        self.slider_type_combo.currentTextChanged.connect(self._on_type_changed)
        self.slider.sliderPressed.connect(self._on_pressed)
        self.slider.valueChanged.connect(self._on_changed)
        self.slider.sliderReleased.connect(self._on_released)
        try:
            self._on_type_changed("LT")
        except Exception as exc:
            cmds.warning("ATK Toolbar: failed to initialize Inbetweener slider defaults: {}".format(exc))

    def _make_rotated_slider_view(self):
        """Embed the horizontal slider in a QGraphicsView rotated -90°."""
        scene = QtWidgets.QGraphicsScene(self)
        proxy = scene.addWidget(self.slider)
        proxy.setRotation(-90)
        view = QtWidgets.QGraphicsView(scene, self)
        view.setFrameShape(QtWidgets.QFrame.NoFrame)
        view.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        view.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        view.setStyleSheet("background: transparent; border: none;")
        view.viewport().setAutoFillBackground(False)
        try:
            view.setRenderHints(QtGui.QPainter.Antialiasing
                                | QtGui.QPainter.SmoothPixmapTransform)
        except Exception:
            pass
        rect = proxy.sceneBoundingRect()
        scene.setSceneRect(rect)
        view.setFixedSize(int(rect.width()) + 2, int(rect.height()) + 2)
        return view

    @staticmethod
    def _combo_style(accent):
        """Dark, rounded combo styling; the selected mode reads in its
        accent color and the popup list matches the toolbar's dark theme."""
        return (
            "QComboBox {"
            "  background: #3a3a3a; color: ACCENT; border: 1px solid #555;"
            "  border-radius: 4px; padding: 2px 2px 2px 8px;"
            "  font-weight: bold; font-size: 11px;"
            "}"
            "QComboBox:hover { background: #444444; border-color: #777; }"
            "QComboBox:on { background: #333333; border-color: ACCENT; }"
            "QComboBox::drop-down { border: none; width: 16px; }"
            "QComboBox QAbstractItemView {"
            "  background: #2f2f2f; color: #dddddd; border: 1px solid #555;"
            "  selection-background-color: ACCENT; selection-color: #000000;"
            "  outline: none; padding: 2px;"
            "}"
        ).replace("ACCENT", accent)

    def _on_type_changed(self, key):
        try:
            if key not in self._config:
                return
            cfg = self._config[key]
            self._neutral = cfg["neutral"]
            self.slider.is_tw = cfg["is_tw"]
            self.slider.is_world = cfg["is_world"]
            self.slider.label_text = cfg["label"]
            self.slider_type_combo.setStyleSheet(
                self._combo_style(cfg.get("color", "#6BB5FF")))
            overshoot_key = getattr(self._vt, "PREF_OVERSHOOT_MODE", "vertexTweener_overshootMode")
            overshoot = self._pref_bool(overshoot_key, False)
            # Block signals so the reset never fires _on_changed and applies
            # values to the scene while merely switching modes.
            self.slider.blockSignals(True)
            if key == "LT" and overshoot:
                self.slider.setRange(-50, 150)
            else:
                self.slider.setRange(0, 100)
            self.slider.setValue(self._neutral)
            self.slider.blockSignals(False)
            self.slider.keyed_value = None
            self.slider.update()
        except Exception as exc:
            cmds.warning("ATK Toolbar: Inbetweener slider mode switch failed ({}): {}".format(key, exc))

    def _on_pressed(self):
        try:
            key = self.slider_type_combo.currentText()
            self.slider.keyed_value = None
            self.slider.update()
            self._session = self._vt.SliderSession(
                key, chunk_name="ATK_Inbetweener_{}".format(key))
            count = self._session.begin()
            if not count:
                # When the session blocked the selection (e.g. World Tweener
                # with multiple controllers) it already showed its own popup.
                if not getattr(self._session, "block_message", None):
                    self._show_message(self._vt._no_target_message(key))
        except Exception as exc:
            if self._session is not None:
                self._session.cancel()
                self._session = None
            cmds.warning("ATK Toolbar: Inbetweener slider press failed: {}".format(exc))

    def _on_changed(self, value):
        if self._session is None or not getattr(self._session, "active", False):
            return
        try:
            self._session.update(value)
        except Exception as exc:
            cmds.warning("ATK Toolbar: Inbetweener slider drag failed: {}".format(exc))

    def _on_released(self):
        final_val = self.slider.value()
        applied = 0
        if self._session is not None:
            try:
                applied = self._session.end(final_val)
            except Exception as exc:
                cmds.warning("ATK Toolbar: Inbetweener slider release failed: {}".format(exc))
            self._session = None

        # Show the keyed-position tick, then snap back to neutral.
        # blockSignals stops the reset from re-applying the neutral value
        # on top of the freshly keyed pose (the old snap-back bug).
        self.slider.keyed_value = final_val if applied else None
        self.slider.blockSignals(True)
        self.slider.setValue(self._neutral)
        self.slider.blockSignals(False)
        self.slider.update()

    @staticmethod
    def _show_message(text):
        try:
            cmds.inViewMessage(
                amg="Inbetweener: {}".format(text),
                pos="botCenter", fade=True, fadeStayTime=1500)
        except Exception:
            cmds.warning("Inbetweener: {}".format(text))

    def _pref_bool(self, pref_name, default):
        try:
            if cmds.optionVar(exists=pref_name):
                return bool(cmds.optionVar(q=pref_name))
        except Exception:
            pass
        return bool(default)


class _FrameStepperToolbarWidget(QtWidgets.QFrame):
    """Compact insert/remove frame control based on Add-Remove-Inbetweens logic."""

    def __init__(self, parent=None):
        super(_FrameStepperToolbarWidget, self).__init__(parent)
        self._mod = None
        try:
            self._mod = importlib.import_module("insert_remove_frames_tool")
        except Exception:
            self._mod = None
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet("QFrame { background: transparent; border: none; }")
        self.setFixedWidth(_FRAME_STEPPER_WIDTH)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(4)

        self._ensure_retime_icons_installed()

        self.left_btn = QtWidgets.QToolButton()
        self.left_btn.setToolTip("Remove frames on selected curves")
        self.left_btn.setFixedSize(26, 22)
        self.left_btn.setIcon(self._retime_icon("ReTimeArrowLeft.png"))
        self.left_btn.setIconSize(QtCore.QSize(18, 18))
        self.left_btn.setText("" if not self.left_btn.icon().isNull() else "◀")
        layout.addWidget(self.left_btn)

        self.right_btn = QtWidgets.QToolButton()
        self.right_btn.setToolTip("Insert frames on selected curves")
        self.right_btn.setFixedSize(26, 22)
        self.right_btn.setIcon(self._retime_icon("ReTimeArrowRight.png"))
        self.right_btn.setIconSize(QtCore.QSize(18, 18))
        self.right_btn.setText("" if not self.right_btn.icon().isNull() else "▶")
        layout.addWidget(self.right_btn)

        self.frames_spin = QtWidgets.QSpinBox()
        self.frames_spin.setRange(1, 1000)
        self.frames_spin.setValue(1)
        self.frames_spin.setFixedWidth(48)
        self.frames_spin.setToolTip("Number of frames to insert/remove")
        layout.addWidget(self.frames_spin)

        self.left_btn.clicked.connect(lambda: self._apply(-1))
        self.right_btn.clicked.connect(lambda: self._apply(1))

    def _retime_icon(self, icon_name):
        """Return a QIcon for the retime arrow buttons from Maya prefs icon folders."""
        candidate_paths = [
            os.path.join(cmds.internalVar(userBitmapsDir=True), icon_name),
            os.path.join(cmds.internalVar(userPrefDir=True), "icons", icon_name),
        ]

        for icon_path in candidate_paths:
            if not os.path.exists(icon_path):
                continue
            pixmap = QtGui.QPixmap(icon_path)
            if pixmap.isNull():
                continue
            icon = QtGui.QIcon(pixmap)
            if not icon.isNull():
                return icon

        for icon_ref in (icon_name, ":/{}".format(icon_name), "icons/{}".format(icon_name)):
            icon = QtGui.QIcon(icon_ref)
            if not icon.isNull():
                return icon

        return QtGui.QIcon()

    def _ensure_retime_icons_installed(self):
        """Copy re-time arrow PNGs into Maya user prefs icon folders when available."""
        module_dir = os.path.dirname(__file__)
        add_remove_dir = None
        if self._mod is not None:
            add_remove_dir = os.path.dirname(getattr(self._mod, "__file__", "") or "")

        source_roots = [
            add_remove_dir,
            os.path.join(module_dir, "icons"),
            os.path.normpath(os.path.join(module_dir, "..", "icon")),
            os.path.normpath(os.path.join(module_dir, "..", "..", "icon")),
            os.path.normpath(os.path.join(module_dir, "..", "animation tool kit scripts", "Add-Remove-Inbetweens_1_0_1")),
            os.path.join(os.getcwd(), "animation tool kit scripts", "Add-Remove-Inbetweens_1_0_1"),
            os.path.join(os.getcwd(), "icon"),
        ]
        for entry in sys.path:
            if not entry:
                continue
            source_roots.append(
                os.path.join(entry, "animation tool kit scripts", "Add-Remove-Inbetweens_1_0_1")
            )
            source_roots.append(os.path.join(entry, "icon"))

        target_dirs = [
            cmds.internalVar(userBitmapsDir=True),
            os.path.join(cmds.internalVar(userPrefDir=True), "icons"),
        ]

        for icon_name in ("ReTimeArrowLeft.png", "ReTimeArrowRight.png"):
            src_path = None
            for root in source_roots:
                candidate = os.path.join(root, icon_name)
                if os.path.exists(candidate):
                    src_path = candidate
                    break
            if not src_path:
                continue

            for target_dir in target_dirs:
                try:
                    if not target_dir:
                        continue
                    os.makedirs(target_dir, exist_ok=True)
                    dst_path = os.path.join(target_dir, icon_name)
                    shutil.copy2(src_path, dst_path)
                except Exception:
                    pass

    def _apply(self, direction):
        if self._mod is None:
            cmds.warning("ATK Toolbar: Add/Remove Frames tool module is not installed.")
            return
        frames = self.frames_spin.value()
        curves = self._mod.gather_anim_curves("selected")
        if not curves:
            self._mod._show_headsup("<span style='color:#ffaf00'>No keyed objects selected.</span>")
            return
        changed = self._mod.shift_keys(curves, frames * direction, False)
        if not changed:
            self._mod._show_headsup(
                "<span style='color:#ffaf00'>{}</span>".format(
                    "No blank frames to remove." if direction < 0
                    else "No keys in the chosen scope."))
            return
        action = "Inserted" if direction > 0 else "Removed"
        # shift_keys returns the frames actually moved (older copies of the
        # tool return True); removal stops before keys would collide.
        moved = frames if changed is True else abs(int(changed))
        self._mod._show_headsup(
            "<span style='color:#a0ff7a'>{} {} frame(s).</span>".format(action, moved)
        )


# ---------------------------------------------------------------------------
# workspaceControl management
# ---------------------------------------------------------------------------
_toolbar_widget = None
_dock_watcher   = None
# Never keep a wrapInstance() wrapper of a Maya-owned widget in a module
# global.  shiboken cannot tell when Maya deletes such a widget (workspace
# switches, deleteUI), so a stored wrapper silently dangles and calling into
# it -- or wrapInstance handing the stale wrapper back for a new widget at the
# same address -- locks up / crashes Maya.  Look the control up fresh instead.

# Marker used to find our quitApplication scriptJob (survives module reloads).
_QUIT_JOB_MARKER = "_atk._shutdown_cleanup()"


def _shutdown_cleanup():
    """Detach and destroy Python-owned Qt objects before Maya quits.

    _DockWatcher is an unparented, Python-owned QObject installed as an event
    filter on Maya's workspaceControl widget.  If it is still alive when the
    Python interpreter finalizes, shiboken tears it down after Qt/Maya have
    already started destroying their widgets, which crashes Maya on exit
    (access violation in shiboken6.abi3.dll).  Runs on quitApplication, while
    both Python and Qt are still fully alive.
    """
    global _dock_watcher, _toolbar_widget, _release_anim

    # Tools first: Timeline Ticks (started with every toolbar) and Bookmarks
    # put overlays and event filters on Maya's Time Slider and Maya callbacks
    # into Python. Left alive, they crash PySide's exit clean-up just like
    # the dock watcher did in 1.1.11.
    try:
        atk_loader.shutdown_tool_modules()
    except Exception:
        pass
    _delete_tool_windows()
    try:
        from . import atk_window
        atk_window.shutdown()
    except Exception:
        pass

    watcher = _dock_watcher
    _dock_watcher = None

    if watcher is not None:
        try:
            if shiboken.isValid(watcher):
                watcher._timer.stop()
                target = _live_control_widget()
                if target is not None:
                    target.removeEventFilter(watcher)
                shiboken.delete(watcher)
        except Exception:
            pass

    if _release_anim is not None:
        try:
            if shiboken.isValid(_release_anim):
                _release_anim.stop()
        except Exception:
            pass
        _release_anim = None

    # The toolbar widget and its buttons are Python subclasses. Maya only
    # destroys its workspaceControl after Python has shut down, and
    # shiboken's own exit clean-up then crashes on them (access violation
    # in pyside6 / shiboken6 at quit), so delete them now.
    target = _live_control_widget()
    if target is not None:
        for child in target.findChildren(ATKToolbarWidget):
            try:
                if shiboken.isValid(child):
                    shiboken.delete(child)
            except Exception:
                pass
    _toolbar_widget = None
    _delete_python_qobjects()


def _atk_module_roots():
    """Top-level module names whose Qt classes ATK owns."""
    roots = set(atk_loader.tool_module_roots())
    roots.add(__name__.split(".")[0])          # atk_toolbar itself
    return roots


def _delete_python_qobjects():
    """Delete every live Qt object of an ATK class that is still around:
    windows, popups, event filters, timers, overlays. Anything left would be
    torn down by shiboken after Python has finalized."""
    import gc
    roots = _atk_module_roots()

    def ours(obj):
        return (type(obj).__module__ or "").split(".")[0] in roots

    found = []
    for obj in gc.get_objects():
        try:
            if isinstance(obj, QtCore.QObject) and ours(obj):
                found.append(obj)
        except Exception:
            continue
    for obj in found:
        try:
            if not shiboken.isValid(obj):
                continue
            # A child of another ATK object goes with its parent.
            parent = obj.parent()
            if parent is not None and ours(parent) and shiboken.isValid(parent):
                continue
            if isinstance(obj, QtWidgets.QWidget):
                obj.hide()
            elif isinstance(obj, QtCore.QTimer):
                obj.stop()
            shiboken.delete(obj)
        except Exception:
            pass


def _delete_tool_windows():
    """Close and delete ATK tool windows built from Python-subclassed widgets.

    These Python-created windows (dialogs kept in module globals, and
    top-level windows with no Maya parent) would otherwise survive until the
    interpreter finalizes.
    """
    roots = _atk_module_roots()
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    for widget in list(app.topLevelWidgets()):
        try:
            module = type(widget).__module__ or ""
            if module.split(".")[0] not in roots:
                continue
            if not shiboken.isValid(widget):
                continue
            widget.close()
            shiboken.delete(widget)
        except Exception:
            pass


def _live_control_widget():
    """Fresh wrapper of the toolbar's workspaceControl widget, or None.

    Resolved through Maya on every call so it is never a stale pointer.
    """
    try:
        if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
            return None
        ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
        if ptr is None:
            return None
        return wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        return None


def _register_quit_cleanup():
    """Install a single quitApplication scriptJob that runs _shutdown_cleanup."""
    try:
        for job in cmds.scriptJob(listJobs=True) or []:
            if _QUIT_JOB_MARKER in job:
                return
        cmds.scriptJob(
            event=[
                "quitApplication",
                "import atk_toolbar.atk_toolbar as _atk; " + _QUIT_JOB_MARKER,
            ],
            protected=True,
        )
    except Exception:
        pass


def _rebuild_ui():
    """Called by Maya's workspaceControl uiScript to populate the panel.

    Also invoked directly after show() to populate on first launch.
    """
    global _toolbar_widget

    atk_loader.setup_paths()

    if not cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        return

    # Find the Qt widget that wraps the workspaceControl
    ptr = omui.MQtUtil.findControl(WORKSPACE_NAME)
    if ptr is None:
        return

    parent_widget = wrapInstance(int(ptr), QtWidgets.QWidget)

    # Watch the wrapper for dock-to-dock moves (no floating transition, so
    # floatingChangeCommand stays silent) and re-run the orientation fix.
    # Qt drops the filter by itself when Maya deletes the old control, so
    # only the current (freshly looked-up) widget is ever touched here.
    global _dock_watcher
    if _dock_watcher is None or not shiboken.isValid(_dock_watcher):
        _dock_watcher = _DockWatcher()
    try:
        parent_widget.removeEventFilter(_dock_watcher)
    except Exception:
        pass
    parent_widget.installEventFilter(_dock_watcher)
    _register_quit_cleanup()

    # Remove any existing ATKToolbarWidget immediately (setParent(None) detaches
    # from the layout right now; deleteLater() cleans up memory later).
    # This makes _rebuild_ui() safe to call multiple times without double icons,
    # which matters because uiScript fires synchronously on workspaceControl
    # creation AND show() calls _rebuild_ui() explicitly.
    for child in parent_widget.findChildren(ATKToolbarWidget):
        child.setParent(None)
        child.deleteLater()

    _toolbar_widget = ATKToolbarWidget(parent=parent_widget)

    # Insert into the workspaceControl's layout
    layout = parent_widget.layout()
    if layout is None:
        layout = QtWidgets.QVBoxLayout(parent_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

    layout.addWidget(_toolbar_widget)
    _toolbar_widget.show()

    _resize_to_fit()
    QtCore.QTimer.singleShot(50, _remove_min_max_buttons)


def _ui_component_anchor(component):
    """The visible toolbar control holding a Maya UI element, or None.

    ``component`` is a UI element name as used by Windows > UI Elements,
    such as "Time Slider", "Range Slider" or "Shelf".
    """
    try:
        anchor = mel.eval('getUIComponentToolBar("%s", false)' % component)
    except Exception:
        return None
    if not anchor:
        return None
    try:
        if not cmds.control(anchor, exists=True):
            return None
    except Exception:
        return None
    try:
        if cmds.workspaceControl(anchor, exists=True) and \
                not cmds.workspaceControl(anchor, q=True, visible=True):
            return None
    except Exception:
        pass
    return anchor


def _ensure_ui_component_visible(component):
    """Show a Maya UI element (Windows > UI Elements) if it is hidden.

    Returns True when the element had to be shown.
    """
    try:
        if mel.eval('isUIComponentVisible("%s")' % component):
            return False
        mel.eval('toggleUIComponentVisibility("%s")' % component)
    except Exception:
        return False
    print("ATK Toolbar: Maya's %s was hidden; showing it so the toolbar can "
          "dock above the timeline." % component)
    return True


def _warn_if_time_slider_damaged():
    """Warn when the Time Slider panel is shown but its slider is gone.

    Reload Scripts in ATK 1.1.24 and earlier could delete Maya's
    ``timeControl1`` along with a Timeline Ticks or Bookmarks overlay,
    leaving an empty strip that only a Maya restart rebuilds.
    """
    try:
        slider = mel.eval("$atkTbSlider = $gPlayBackSlider")
        if slider and cmds.control(slider, exists=True):
            return
    except Exception:
        return
    cmds.warning("ATK Toolbar: Maya's Time Slider widget is missing (the strip "
                 "above the Range Slider is empty). Restart Maya to rebuild it.")


def show():
    """Create or restore the ATK toolbar workspaceControl.

    Always deletes and recreates the control so the UI is fully rebuilt,
    docked at the position chosen in the Workspace settings (above the
    timeline by default).
    """
    atk_loader.setup_paths()

    if cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        cmds.deleteUI(WORKSPACE_NAME)

    # Clear retained workspace state so launch position is deterministic:
    # always docked at the position chosen in the Workspace settings.
    try:
        if cmds.workspaceControlState(WORKSPACE_NAME, exists=True):
            cmds.workspaceControlState(WORKSPACE_NAME, remove=True)
    except Exception:
        pass

    # The dock position dictates the launch orientation: the left/right
    # viewport edges need a vertical strip, the timeline/shelf positions a
    # horizontal one.
    dock_pos = _get_dock_position()
    orient = atk_workspace.dock_orientation(dock_pos)
    cmds.optionVar(sv=(_OPT_ORIENTATION, orient))

    if orient == "vertical":
        init_w = _vertical_bar_width()
        init_h = min(_calc_content_height(), 700)
    else:
        init_w = _calc_content_width() + 8
        init_h = _horizontal_bar_height()

    # floatingChangeCommand fires every time the panel is docked or undocked,
    # letting us re-strip min/max buttons and re-fit the size after each transition.
    float_cmd = (
        "import sys, maya.cmds as cmds; "
        "scripts_dir = cmds.internalVar(userScriptDir=True); "
        "sys.path.insert(0, scripts_dir) if scripts_dir not in sys.path else None; "
        "import atk_toolbar.atk_toolbar as _atk; _atk._on_floating_change()"
    )

    ui_script = (
        "import sys, maya.cmds as cmds; "
        "scripts_dir = cmds.internalVar(userScriptDir=True); "
        "sys.path.insert(0, scripts_dir) if scripts_dir not in sys.path else None; "
        "import atk_toolbar.atk_toolbar as _atk; _atk._rebuild_ui()"
    )

    # Dock at the preferred position on open.  The user can undock or move
    # the bar freely afterwards.
    dock_kw = dict(
        label=TOOLBAR_LABEL,
        retain=False,
        initialWidth=init_w,
        initialHeight=init_h,
        minimumWidth=52,
        minimumHeight=52,
        uiScript=ui_script,
    )

    # The horizontal positions behave like native Maya UI elements — slim
    # strips docked against the Time Slider / Shelf toolbars; their tear-off
    # tab is the toolbar's grip handle.  The vertical positions are regular
    # workspace controls docked into the left/right dock areas of the main
    # window (those areas do not host UI-element toolbars, so
    # actLikeMayaUIElement must stay off there); they also get Maya's
    # native drag tab.
    if dock_pos in _UI_ELEMENT_DOCKS:
        dock_kw["actLikeMayaUIElement"] = True

    # Fix the strip's thin axis so Maya docks it as a slim bar hugging its
    # content instead of handing it a huge slab of the dock area.
    if orient == "vertical":
        dock_kw["widthProperty"] = "fixed"
    else:
        dock_kw["heightProperty"] = "fixed"

    candidates = _dock_candidates(dock_pos)

    # floatingChangeCommand is only available in Maya 2024+.  If the flag is
    # not recognised we fall back without it — the toolbar still works, it just
    # won't auto-strip min/max buttons or resize after a dock/undock transition.
    created = False
    for dock_args in candidates:
        kw = dict(dock_kw)
        kw.update(dock_args)
        try:
            try:
                cmds.workspaceControl(WORKSPACE_NAME, floatingChangeCommand=float_cmd, **kw)
            except TypeError:
                # Older Maya missing floatingChangeCommand and/or the
                # width/height property flags — retry with the basics only.
                kw.pop("widthProperty", None)
                kw.pop("heightProperty", None)
                cmds.workspaceControl(WORKSPACE_NAME, **kw)
            created = True
            break
        except (RuntimeError, TypeError):
            # Dock target rejected — drop any partially created control and
            # retry with the next candidate.
            try:
                if cmds.workspaceControl(WORKSPACE_NAME, exists=True):
                    cmds.deleteUI(WORKSPACE_NAME)
            except Exception:
                pass

    if not created:
        cmds.warning("ATK Toolbar: could not create the toolbar workspaceControl.")
        return

    cmds.workspaceControl(WORKSPACE_NAME, edit=True, visible=True)
    _rebuild_ui()

    # Force exact size after a short delay — overrides any retained state from
    # a previous session, and runs after the dock layout has settled.
    QtCore.QTimer.singleShot(100, _resize_to_fit)
    QtCore.QTimer.singleShot(200, _remove_min_max_buttons)


def _dock_candidates(dock_pos):
    """workspaceControl dock arguments for ``dock_pos``, best first.

    Every list ends with a bottom-edge dock and then a floating control, so
    the toolbar always appears somewhere.
    """
    candidates = []
    if dock_pos == "floating":
        return [{"floating": True}, {}]

    if dock_pos in _VIEWPORT_FALLBACK:
        # Above / below the viewport: dock against Maya's MainPane.
        try:
            if cmds.workspaceControl("MainPane", exists=True):
                side = "top" if dock_pos == "above_viewport" else "bottom"
                candidates.append({"dockToControl": ("MainPane", side)})
        except Exception:
            pass
        dock_pos = _VIEWPORT_FALLBACK[dock_pos]

    if dock_pos in ("above_timeline", "below_timeline"):
        # A hidden Time Slider has no toolbar to dock against, which dropped
        # the bar to the very bottom of Maya (under the Help Line).  Bring the
        # Time Slider back first, then fall back to the Range Slider.
        _ensure_ui_component_visible("Time Slider")
        _warn_if_time_slider_damaged()
    if dock_pos in _UI_ELEMENT_DOCKS:
        component, side = _UI_ELEMENT_DOCKS[dock_pos]
        anchor = _ui_component_anchor(component)
        if anchor:
            candidates.append({"dockToControl": (anchor, side)})
        if component == "Time Slider":
            anchor = _ui_component_anchor("Range Slider")
            if anchor:
                candidates.append({"dockToControl": (anchor, "top")})

    # dockToMainWindow only accepts the "left", "right" and "bottom" areas.
    if dock_pos == "left":
        candidates.append({"dockToMainWindow": ("left", True)})
    elif dock_pos == "right":
        candidates.append({"dockToMainWindow": ("right", True)})
    else:
        # Bottom-edge fallback when the toolbar beside the chosen position
        # could not be resolved — there is no "top" dock area.
        candidates.append({"dockToMainWindow": ("bottom", False)})

    candidates.append({})   # last resort: create the control floating
    return candidates


def rebuild_current():
    """Rebuild the toolbar widget in place.

    Safe to call even after the workspaceControl has been recreated (e.g. a
    re-dock from the settings dialog destroyed the widget a stored callback
    still points at) — it falls back to repopulating the current control.
    """
    global _toolbar_widget
    # Whatever happens below, check the bar's size once it has settled: a
    # failed or half-done rebuild must not leave the bar at its old height.
    _schedule_fit_check()
    if _toolbar_widget is not None:
        try:
            _toolbar_widget.rebuild()
            return
        except RuntimeError:
            # Underlying C++ widget was deleted — repopulate from scratch.
            _toolbar_widget = None
    _rebuild_ui()


def close():
    """Hide the toolbar workspaceControl (does not destroy retain state)."""
    if cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        cmds.workspaceControl(WORKSPACE_NAME, edit=True, visible=False)


def is_visible():
    """Return True if the toolbar is currently shown."""
    if cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        return bool(cmds.workspaceControl(WORKSPACE_NAME, q=True, visible=True))
    return False


def toggle():
    """Toggle the toolbar visibility on or off.

    Bound to the ATK shelf button so a single click hides the toolbar when it
    is showing and restores it when it is hidden.  The underlying
    workspaceControl and all installed tool scripts remain in place — only the
    UI is shown or hidden.
    """
    if cmds.workspaceControl(WORKSPACE_NAME, exists=True):
        if bool(cmds.workspaceControl(WORKSPACE_NAME, q=True, visible=True)):
            cmds.workspaceControl(WORKSPACE_NAME, edit=True, visible=False)
        else:
            cmds.workspaceControl(WORKSPACE_NAME, edit=True, restore=True)
            cmds.workspaceControl(WORKSPACE_NAME, edit=True, visible=True)
    else:
        show()
