"""ATK Workspace window — set up the toolbar and keep named workspaces.

One window for everything about how the toolbar looks:

  • Workspaces: the built-in Full, Compact and Minimal setups and the
    user's own, with New, Rename, Delete, Restore Defaults, Import and
    Export.  Picking one makes it the active workspace.
  • Placement: above or below the Time Slider, the Shelf, the Status Line
    or the viewport, left or right of the viewport, or floating.
  • Arrangement: alignment, one to three rows (columns on a vertical bar),
    icon size, bar style (Full, Most used, Custom, Grouped), expert mode.
  • Contents: which groups, tools and action buttons the bar shows, which
    tools start opened out and which buttons stay pinned.

Every change shows on the toolbar straight away and is saved into the
active workspace (optionVars, so it lasts across Maya sessions).  The data
itself lives in ``atk_workspace``; open the window with :func:`show`, from
the gear button's right-click menu or from ATK Search.
"""

import json
import os

import maya.cmds as cmds
from maya import OpenMayaUI as omui

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

from . import atk_loader
from . import atk_icons
from . import atk_layout
from . import atk_settings
from . import atk_workspace

WINDOW_OBJECT_NAME = "ATKWorkspaceWindow"
WINDOW_TITLE = "Animation Tool Kit — Workspace"
OPT_WORKSPACES = "atk_toolbar_workspaces"

_LIVE_DELAY_MS = 150          # batch quick clicks into one toolbar rebuild
_MAX_IMPORT_BYTES = 2 * 1024 * 1024

_ROLE = QtCore.Qt.UserRole

_EXTRA_STYLE = """
QDialog#ATKWorkspaceWindow { background-color: #3c3c3c; }
QFrame#ws_panel {
    background-color: #343434;
    border: 1px solid #4a4a4a;
    border-radius: 6px;
}
QLabel#ws_heading {
    font-size: 10px;
    font-weight: bold;
    color: #8fd3f4;
    letter-spacing: 1px;
}
QLabel#ws_note { font-size: 11px; color: #999999; }
QLabel#ws_rowlabel { color: #bbbbbb; }
QPushButton#ws_seg, QToolButton#ws_dock {
    background-color: #474747;
    color: #cccccc;
    border: 1px solid #5a5a5a;
    border-radius: 4px;
    padding: 3px 10px;
    min-height: 22px;
    font-size: 11px;
}
QPushButton#ws_seg:hover, QToolButton#ws_dock:hover { border-color: #8a8a8a; }
QPushButton#ws_seg:checked, QToolButton#ws_dock:checked {
    background-color: #2e6da4;
    border-color: #4FC3F7;
    color: #ffffff;
}
QPushButton#ws_small { padding: 3px 8px; min-height: 22px; font-size: 11px; }
QListWidget#ws_list, QTreeWidget#ws_tree {
    background: #2e2e2e;
    color: #cccccc;
    border: 1px solid #4a4a4a;
    border-radius: 4px;
}
QListWidget#ws_list::item { padding: 5px 4px; }
QListWidget#ws_list::item:selected, QTreeWidget#ws_tree::item:selected {
    background: #2e6da4; color: #ffffff;
}
QHeaderView::section {
    background: #3a3a3a; color: #aaaaaa; border: none;
    border-bottom: 1px solid #4a4a4a; padding: 4px;
}
QComboBox, QSpinBox {
    background: #474747; color: #dddddd; border: 1px solid #5a5a5a;
    border-radius: 3px; padding: 2px 6px; min-height: 20px;
}
"""

_SHORT_DOCK = {
    "above_timeline": "Above", "below_timeline": "Below",
    "above_shelf": "Above", "below_shelf": "Below",
    "above_status_line": "Above", "below_status_line": "Below",
    "above_viewport": "Top", "below_viewport": "Bottom",
    "left": "Left", "right": "Right", "floating": "Floating",
}

_STYLE_LABELS = {
    "full": "Full: every tool on the bar",
    "most_used": "Most used: the rest under More",
    "custom": "Custom: your order and groups",
    "grouped": "Grouped: one button per group",
}


# ---------------------------------------------------------------------------
# Stored data and the live toolbar
# ---------------------------------------------------------------------------

def _reg():
    return atk_loader.TOOL_REGISTRY, atk_loader.GROUP_ORDER


def load_store():
    """Every workspace and the active one (defaults when unreadable)."""
    raw = cmds.optionVar(q=OPT_WORKSPACES) if cmds.optionVar(exists=OPT_WORKSPACES) else None
    if not isinstance(raw, str):
        raw = None
    return atk_workspace.decode_store(raw, *_reg())


def save_store(store):
    cmds.optionVar(sv=(OPT_WORKSPACES, atk_workspace.encode_store(store)))


def _stored_dock():
    if cmds.optionVar(exists=atk_settings.OPT_DOCK_POSITION):
        val = cmds.optionVar(q=atk_settings.OPT_DOCK_POSITION)
        if val in atk_workspace.DOCK_POSITIONS:
            return val
    return atk_workspace.DOCK_DEFAULT


def live_workspace(name):
    """The toolbar as it is now, as a workspace called ``name``."""
    align = (cmds.optionVar(q=atk_settings.OPT_ICON_ALIGNMENT)
             if cmds.optionVar(exists=atk_settings.OPT_ICON_ALIGNMENT) else "center")
    icon = atk_settings._get_pref_int(atk_settings.OPT_ICON_SIZE, atk_layout.ICON_SIZE_DEFAULT)
    ws = atk_workspace.make_workspace(name, atk_loader.get_layout_settings(),
                                      _stored_dock(), align, icon)
    return atk_workspace.normalize_workspace(ws, *_reg())


def sync_active(store=None):
    """Save the toolbar as it is now into the active workspace.

    Changes made outside this window (the gear menu, Settings) belong to
    the active workspace too; this keeps them before switching away.
    """
    store = store if store is not None else load_store()
    store = atk_workspace.put_workspace(store, live_workspace(store["active"]), *_reg())
    save_store(store)
    return store


def write_live(ws):
    """Make the toolbar settings match ``ws``.  True when the dock moved."""
    old_dock = _stored_dock()
    atk_loader.save_layout_settings(ws["layout"])
    cmds.optionVar(iv=(atk_settings.OPT_ICON_SIZE, int(ws["icon_size"])))
    cmds.optionVar(sv=(atk_settings.OPT_ICON_ALIGNMENT, ws["align"]))
    cmds.optionVar(sv=(atk_settings.OPT_DOCK_POSITION, ws["dock"]))
    if ws["dock"] != old_dock:
        cmds.optionVar(sv=(atk_settings.OPT_ORIENTATION,
                           atk_workspace.dock_orientation(ws["dock"])))
        return True
    return False


def _bar_out_of_place(dock):
    """True when the open toolbar is not docked the way ``dock`` says:
    floating while it should be docked, or docked while it should float."""
    if not _toolbar_exists():
        return False
    try:
        from . import atk_toolbar
        floating = bool(cmds.workspaceControl(atk_toolbar.WORKSPACE_NAME, q=True,
                                              floating=True))
    except Exception:
        return False
    return floating != (dock == "floating")


def _toolbar_exists():
    try:
        from . import atk_toolbar
        return bool(cmds.workspaceControl(atk_toolbar.WORKSPACE_NAME, exists=True))
    except Exception:
        return False


def refresh_toolbar(redock=False):
    """Show the stored settings on the toolbar (re-docking when asked).

    Deferred: the click that asked may come from a widget the rebuild
    replaces.  A toolbar that is not open stays closed.
    """
    atk_settings.refresh_open_dialog()
    try:
        from . import atk_toolbar
    except Exception as exc:
        cmds.warning("ATK Workspace: could not update the toolbar: {}".format(exc))
        return
    if redock and _toolbar_exists():
        QtCore.QTimer.singleShot(0, atk_toolbar.show)
    else:
        QtCore.QTimer.singleShot(0, atk_toolbar.rebuild_current)


def apply_live(ws):
    """Write ``ws`` to the toolbar settings and show it, re-docking when the
    dock position changed or the bar is not docked the way ``ws`` says."""
    refresh_toolbar(write_live(ws) or _bar_out_of_place(ws["dock"]))


def activate(name):
    """Make ``name`` the active workspace and show it on the toolbar."""
    store = sync_active()
    store = atk_workspace.set_active(store, name)
    save_store(store)
    ws = atk_workspace.active_workspace(store, *_reg())
    apply_live(ws)
    if _window is not None:
        try:
            if not _window.isHidden():
                _window.reload()
        except RuntimeError:
            pass
    return ws


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

def _maya_main_window():
    try:
        ptr = omui.MQtUtil.mainWindow()
    except Exception:
        ptr = None
    if ptr is None:
        return None
    return wrapInstance(int(ptr), QtWidgets.QWidget)


def _heading(text):
    label = QtWidgets.QLabel(text.upper())
    label.setObjectName("ws_heading")
    return label


def _note(text=""):
    label = QtWidgets.QLabel(text)
    label.setObjectName("ws_note")
    label.setWordWrap(True)
    return label


def _panel():
    frame = QtWidgets.QFrame()
    frame.setObjectName("ws_panel")
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(12, 10, 12, 12)
    layout.setSpacing(8)
    return frame, layout


class _Segmented(QtWidgets.QWidget):
    """A row of exclusive toggle buttons, one per value."""

    changed = QtCore.Signal(object)

    def __init__(self, choices, parent=None):
        super(_Segmented, self).__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons = {}
        for value, label in choices:
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("ws_seg")
            btn.setCheckable(True)
            btn.setCursor(QtCore.Qt.PointingHandCursor)
            self._group.addButton(btn)
            self.buttons[value] = btn
            row.addWidget(btn)
            btn.clicked.connect(lambda checked=False, v=value: self.changed.emit(v))
        row.addStretch()

    def set_value(self, value):
        for v, btn in self.buttons.items():
            btn.setChecked(v == value)

    def value(self):
        for v, btn in self.buttons.items():
            if btn.isChecked():
                return v
        return None

    def set_labels(self, labels):
        for v, text in labels.items():
            if v in self.buttons:
                self.buttons[v].setText(text)


class WorkspaceWindow(QtWidgets.QDialog):
    """The Workspace window (one per Maya session, see :func:`show`)."""

    def __init__(self, parent=None):
        if parent is None:
            parent = _maya_main_window()
        super(WorkspaceWindow, self).__init__(parent)
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowTitle(WINDOW_TITLE)
        # Keep the close button: never clear the help hint with flags & ~hint.
        self.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, False)
        self.setStyleSheet(atk_settings._STYLESHEET + _EXTRA_STYLE)
        self.resize(900, 640)
        self.setMinimumSize(760, 520)

        self._loading = False
        self._store = None
        self._ws = None
        self._redock_pending = False
        self._live_timer = QtCore.QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(_LIVE_DELAY_MS)
        self._live_timer.timeout.connect(self._push_live)

        self._build_ui()
        self.reload()

    # ── Construction ─────────────────────────────────────────────────────

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QtWidgets.QHBoxLayout()
        logo = QtWidgets.QLabel()
        logo.setPixmap(atk_icons.make_logo_icon(36).pixmap(36, 36))
        header.addWidget(logo)
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(0)
        title = QtWidgets.QLabel("Toolbar Workspace")
        title.setObjectName("lbl_title")
        titles.addWidget(title)
        titles.addWidget(_note("Where the toolbar docks, how it is arranged and what it "
                               "shows. Changes show on the bar as you make them and are "
                               "kept in the active workspace."))
        header.addLayout(titles, 1)
        root.addLayout(header)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(self._build_workspaces_panel())

        right = QtWidgets.QVBoxLayout()
        right.setSpacing(10)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self._build_placement_panel(), 1)
        top.addWidget(self._build_arrangement_panel(), 1)
        right.addLayout(top)
        right.addWidget(self._build_contents_panel(), 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        footer = QtWidgets.QHBoxLayout()
        self._status = _note("")
        self._status.setObjectName("ws_status")
        footer.addWidget(self._status, 1)
        settings_btn = QtWidgets.QPushButton("More Settings...")
        settings_btn.setToolTip("Tool order, custom groups, tooltips and the inline widgets.")
        settings_btn.clicked.connect(self._open_settings)
        footer.addWidget(settings_btn)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.setObjectName("btn_apply")
        close_btn.clicked.connect(self.close)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _build_workspaces_panel(self):
        frame, layout = _panel()
        frame.setFixedWidth(250)
        layout.addWidget(_heading("Workspaces"))
        self._list = QtWidgets.QListWidget()
        self._list.setObjectName("ws_list")
        self._list.setIconSize(QtCore.QSize(20, 20))
        self._list.currentRowChanged.connect(self._list_row_changed)
        layout.addWidget(self._list, 1)
        self._ws_note = _note("")
        layout.addWidget(self._ws_note)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(4)
        buttons = [
            ("New...", 0, 0, "Save the current setup as a new workspace.",
             self._new_workspace),
            ("Rename...", 0, 1, "Rename your workspace.", self._rename_workspace),
            ("Import...", 1, 0, "Add a workspace from a file.", self._import_workspace),
            ("Export...", 1, 1, "Save the selected workspace to a file to share or back up.",
             self._export_workspace),
            ("Delete", 2, 0, "Delete your workspace.", self._delete_workspace),
            ("Restore Defaults", 2, 1, "Put the built-in workspaces back as ATK ships them.",
             self._restore_defaults),
        ]
        self._ws_buttons = {}
        for label, row, col, tip, slot in buttons:
            btn = QtWidgets.QPushButton(label)
            btn.setObjectName("ws_small")
            btn.setToolTip(tip)
            btn.clicked.connect(lambda checked=False, f=slot: f())
            self._ws_buttons[label.rstrip(".")] = btn
            grid.addWidget(btn, row, col)
        layout.addLayout(grid)
        return frame

    def _build_placement_panel(self):
        frame, layout = _panel()
        layout.addWidget(_heading("Placement"))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self._dock_group = QtWidgets.QButtonGroup(self)
        self._dock_group.setExclusive(True)
        self._dock_buttons = {}
        for row, (anchor, positions) in enumerate(atk_workspace.DOCK_ANCHORS):
            label = QtWidgets.QLabel(anchor)
            label.setObjectName("ws_rowlabel")
            grid.addWidget(label, row, 0)
            for col, pos in enumerate(positions):
                btn = QtWidgets.QToolButton()
                btn.setObjectName("ws_dock")
                btn.setCheckable(True)
                btn.setCursor(QtCore.Qt.PointingHandCursor)
                btn.setIcon(atk_icons.make_dock_icon(pos, 28))
                btn.setIconSize(QtCore.QSize(28, 28))
                btn.setText(_SHORT_DOCK[pos])
                btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                btn.setToolTip(atk_workspace.DOCK_LABELS[pos])
                btn.setAccessibleName(atk_workspace.DOCK_LABELS[pos])
                btn.clicked.connect(lambda checked=False, p=pos: self._set_dock(p))
                self._dock_group.addButton(btn)
                self._dock_buttons[pos] = btn
                grid.addWidget(btn, row, col + 1)
        grid.setColumnStretch(5, 1)
        layout.addLayout(grid)
        self._dock_note = _note("")
        layout.addWidget(self._dock_note)
        layout.addStretch()
        return frame

    def _build_arrangement_panel(self):
        frame, layout = _panel()
        layout.addWidget(_heading("Arrangement"))
        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        self._align = _Segmented([("start", "Left"), ("center", "Centre"), ("end", "Right")])
        self._align.changed.connect(self._set_align)
        self._align_label = QtWidgets.QLabel("Align")
        form.addRow(self._align_label, self._align)

        self._rows = _Segmented([(1, "Single line"), (2, "Two rows"), (3, "Three rows")])
        self._rows.changed.connect(lambda v: self._set_layout(lines=v))
        self._rows_label = QtWidgets.QLabel("Rows")
        form.addRow(self._rows_label, self._rows)

        self._icons = _Segmented([(24, "Small"), (32, "Medium"), (48, "Large")])
        self._icons.changed.connect(self._set_icon_size)
        form.addRow("Icons", self._icons)

        self._style = QtWidgets.QComboBox()
        for preset in atk_layout.PRESETS:
            self._style.addItem(_STYLE_LABELS.get(preset, atk_layout.PRESET_LABELS[preset]), preset)
        self._style.currentIndexChanged.connect(
            lambda i: self._set_layout(preset=self._style.itemData(i)))
        form.addRow("Bar style", self._style)

        options = QtWidgets.QHBoxLayout()
        self._expert = QtWidgets.QCheckBox("Expert mode")
        self._expert.setToolTip("Smaller icons, tighter spacing and no separators.")
        self._expert.toggled.connect(lambda on: self._set_layout(expert=bool(on)))
        options.addWidget(self._expert)
        options.addSpacing(12)
        self._most_used_label = QtWidgets.QLabel("Most used shows")
        options.addWidget(self._most_used_label)
        self._most_used = QtWidgets.QSpinBox()
        self._most_used.setRange(atk_layout.MOST_USED_MIN, atk_layout.MOST_USED_MAX)
        self._most_used.valueChanged.connect(lambda v: self._set_layout(most_used_count=int(v)))
        options.addWidget(self._most_used)
        options.addStretch()
        form.addRow("", options)
        layout.addLayout(form)
        self._fit_note = _note("")
        self._fit_note.setObjectName("ws_fit_note")
        layout.addWidget(self._fit_note)
        layout.addStretch()
        return frame

    def _update_fit_note(self):
        """Say so when the bar needs more rows than chosen to fit."""
        text = ""
        ws = self._ws
        try:
            if atk_workspace.dock_orientation(ws["dock"]) == "horizontal":
                from . import atk_toolbar
                used = len(atk_toolbar._layout_plan("horizontal").lines)
                chosen = ws["layout"]["lines"]
                if used > chosen:
                    text = ("Too long for {} at this size: the bar uses {} rows so no "
                            "buttons overlap.").format(
                                "one row" if chosen == 1 else "%d rows" % chosen, used)
        except Exception:
            text = ""
        self._fit_note.setText(text)

    def _build_contents_panel(self):
        frame, layout = _panel()
        head = QtWidgets.QHBoxLayout()
        head.addWidget(_heading("Contents"))
        head.addStretch()
        show_all = QtWidgets.QPushButton("Show Everything")
        show_all.setObjectName("ws_small")
        show_all.setToolTip("Every group, tool and action button back on the bar.")
        show_all.clicked.connect(self._show_everything)
        head.addWidget(show_all)
        layout.addLayout(head)
        layout.addWidget(_note(
            "Tick what the bar shows. A tool's action buttons sit beside it while the "
            "tool is opened out; pinned buttons stay on the bar when it is folded. "
            "In the Grouped style an opened-out group shows its tools on the bar."))
        self._tree = QtWidgets.QTreeWidget()
        self._tree.setObjectName("ws_tree")
        self._tree.setColumnCount(2)
        self._tree.setHeaderLabels(["Group, tool or button", "Opened out / pinned"])
        self._tree.setIconSize(QtCore.QSize(20, 20))
        self._tree.setUniformRowHeights(True)
        header = self._tree.header()
        header.setStretchLastSection(False)
        try:
            header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
            header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        except AttributeError:
            pass
        self._tree.itemChanged.connect(self._tree_item_changed)
        layout.addWidget(self._tree, 1)
        return frame

    # ── Loading ──────────────────────────────────────────────────────────

    def reload(self):
        """Read the stored workspaces and fill every control."""
        self._store = sync_active()
        self._ws = atk_workspace.active_workspace(self._store, *_reg())
        self._fill_list()
        self._fill_controls()

    def _fill_list(self):
        reg, order = _reg()
        self._loading = True
        try:
            self._list.clear()
            for name in atk_workspace.names(self._store):
                item = QtWidgets.QListWidgetItem(
                    atk_workspace.display_name(self._store, name, reg, order))
                item.setData(_ROLE, name)
                builtin = atk_workspace.is_builtin(name)
                item.setIcon(atk_icons.make_logo_icon(20) if builtin
                             else atk_icons.make_settings_icon(20))
                item.setToolTip(atk_workspace.BUILTIN_NOTES.get(name, "Your workspace."))
                self._list.addItem(item)
                if name == self._store["active"]:
                    self._list.setCurrentItem(item)
        finally:
            self._loading = False
        self._update_ws_buttons()

    def _update_list_labels(self):
        reg, order = _reg()
        for row in range(self._list.count()):
            item = self._list.item(row)
            item.setText(atk_workspace.display_name(self._store, item.data(_ROLE), reg, order))

    def _update_ws_buttons(self):
        name = self._store["active"]
        builtin = atk_workspace.is_builtin(name)
        self._ws_buttons["Rename"].setEnabled(not builtin)
        self._ws_buttons["Delete"].setEnabled(not builtin)
        note = atk_workspace.BUILTIN_NOTES.get(name, "Your own workspace.")
        if atk_workspace.is_modified(self._store, name, *_reg()):
            note += " Changed (*): Restore Defaults puts it back."
        self._ws_note.setText(note)

    def _fill_controls(self):
        ws = self._ws
        layout = ws["layout"]
        vertical = atk_workspace.dock_orientation(ws["dock"]) == "vertical"
        self._loading = True
        try:
            for pos, btn in self._dock_buttons.items():
                btn.setChecked(pos == ws["dock"])
            self._dock_note.setText(
                "{}: a {} bar.".format(atk_workspace.DOCK_LABELS[ws["dock"]],
                                       "vertical" if vertical else "horizontal")
                + ("" if ws["dock"] not in ("above_viewport", "below_viewport")
                   else " Where Maya can't dock there, the bar goes beside the nearest "
                        "toolbar instead."))
            if vertical:
                self._align_label.setText("Align")
                self._align.set_labels({"start": "Top", "center": "Centre", "end": "Bottom"})
                self._align.set_value(atk_layout.normalize_align(layout["valign"]))
                self._rows_label.setText("Columns")
                self._rows.set_labels({1: "Single column", 2: "Two columns", 3: "Three columns"})
            else:
                self._align.set_labels({"start": "Left", "center": "Centre", "end": "Right"})
                self._align.set_value(atk_layout.normalize_align(ws["align"]))
                self._rows_label.setText("Rows")
                self._rows.set_labels({1: "Single line", 2: "Two rows", 3: "Three rows"})
            self._rows.set_value(layout["lines"])
            self._icons.set_value(ws["icon_size"])
            self._style.setCurrentIndex(max(0, self._style.findData(layout["preset"])))
            self._expert.setChecked(layout["expert"])
            self._most_used.setValue(layout["most_used_count"])
            most = layout["preset"] == "most_used"
            self._most_used.setEnabled(most)
            self._most_used_label.setEnabled(most)
            self._fill_tree()
        finally:
            self._loading = False
        self._update_fit_note()
        self._status.setText("Active workspace: {}".format(
            atk_workspace.display_name(self._store, ws["name"], *_reg())))

    def _fill_tree(self):
        layout = self._ws["layout"]
        reg, order = _reg()
        hidden = set(layout["hidden"])
        hidden_groups = set(layout.get("hidden_groups") or ())
        hidden_variants = layout.get("hidden_variants") or {}
        checked, unchecked = QtCore.Qt.Checked, QtCore.Qt.Unchecked
        expanded_rows = {self._tree.topLevelItem(i).data(0, _ROLE)
                         for i in range(self._tree.topLevelItemCount())
                         if self._tree.topLevelItem(i).isExpanded()}
        self._tree.clear()
        flags = (QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
                 | QtCore.Qt.ItemIsUserCheckable)
        for group in atk_layout.registry_groups(reg, order):
            g_item = QtWidgets.QTreeWidgetItem([atk_layout.group_label(group), ""])
            g_item.setData(0, _ROLE, ("group", group))
            g_item.setIcon(0, atk_icons.make_group_icon(group, 20))
            g_item.setFlags(flags)
            g_item.setCheckState(0, unchecked if group in hidden_groups else checked)
            g_item.setCheckState(1, checked if layout["group_open"].get(group) else unchecked)
            g_item.setToolTip(1, "Grouped style: show this group's tools on the bar "
                                 "instead of one group button.")
            self._tree.addTopLevelItem(g_item)
            for tool in reg:
                if tool["group"] != group:
                    continue
                t_item = QtWidgets.QTreeWidgetItem([tool["label"], ""])
                t_item.setData(0, _ROLE, ("tool", tool["id"]))
                t_item.setIcon(0, atk_icons.load_or_generate_icon(
                    tool["icon_file"], tool["icon_key"], tool["group"], 20))
                t_item.setToolTip(0, tool.get("tooltip", ""))
                t_item.setFlags(flags)
                t_item.setCheckState(0, unchecked if tool["id"] in hidden else checked)
                if tool.get("variants"):
                    t_item.setCheckState(1, checked if atk_layout.is_expanded(tool, layout)
                                         else unchecked)
                    t_item.setToolTip(1, "Opened out: every ticked action button sits "
                                         "beside the tool on the bar.")
                g_item.addChild(t_item)
                pinned = set(atk_layout.pinned_ids(tool, layout))
                off = set(hidden_variants.get(tool["id"]) or ())
                for v in tool.get("variants", ()):
                    v_item = QtWidgets.QTreeWidgetItem([v["label"], ""])
                    v_item.setData(0, _ROLE, ("variant", tool["id"], v["id"]))
                    v_item.setIcon(0, atk_icons.make_variant_icon(tool, v, 20))
                    v_item.setToolTip(0, v.get("tip", ""))
                    v_item.setFlags(flags)
                    v_item.setCheckState(0, unchecked if v["id"] in off else checked)
                    v_item.setCheckState(1, checked if v["id"] in pinned else unchecked)
                    v_item.setToolTip(1, "Pinned: stays on the bar while the tool is folded.")
                    t_item.addChild(v_item)
            g_item.setExpanded(("group", group) in expanded_rows)
            g_item.setDisabled(False)
            for i in range(g_item.childCount()):
                g_item.child(i).setDisabled(group in hidden_groups)

    # ── Changes ──────────────────────────────────────────────────────────

    def _commit(self, ws, redock=False):
        """Save ``ws`` as the active workspace and show it on the toolbar."""
        reg, order = _reg()
        ws = atk_workspace.normalize_workspace(ws, reg, order)
        self._ws = ws
        self._store = atk_workspace.put_workspace(self._store, ws, reg, order)
        save_store(self._store)
        moved = write_live(ws)
        self._redock_pending = self._redock_pending or moved or redock
        self._live_timer.start()
        self._update_list_labels()
        self._update_ws_buttons()
        self._update_fit_note()
        self._status.setText("Saved to {}".format(
            atk_workspace.display_name(self._store, ws["name"], reg, order)))

    def _push_live(self):
        redock, self._redock_pending = self._redock_pending, False
        refresh_toolbar(redock)

    def _set_dock(self, pos):
        """Placement click: dock the bar there now.

        Always re-docks, also when ``pos`` is already the chosen position:
        the bar may have been floated or dragged elsewhere since, and the
        click is how the user puts it back.
        """
        if self._loading:
            return
        ws = dict(self._ws, dock=pos)
        self._commit(ws, redock=True)
        self._fill_controls()

    def _set_align(self, value):
        if self._loading:
            return
        ws = dict(self._ws)
        if atk_workspace.dock_orientation(ws["dock"]) == "vertical":
            ws["layout"] = dict(ws["layout"], valign={"start": "top", "center": "center",
                                                      "end": "bottom"}[value])
        else:
            ws["align"] = {"start": "left", "center": "center", "end": "right"}[value]
        self._commit(ws)

    def _set_icon_size(self, size):
        if self._loading:
            return
        self._commit(dict(self._ws, icon_size=int(size)))

    def _set_layout(self, **fields):
        if self._loading:
            return
        layout = dict(self._ws["layout"])
        layout.update(fields)
        self._commit(dict(self._ws, layout=layout))
        if "preset" in fields:
            most = layout["preset"] == "most_used"
            self._most_used.setEnabled(most)
            self._most_used_label.setEnabled(most)

    def _tree_item_changed(self, item, column):
        if self._loading:
            return
        data = item.data(0, _ROLE)
        if not data:
            return
        on = item.checkState(column) == QtCore.Qt.Checked
        layout = json.loads(json.dumps(self._ws["layout"]))
        kind = data[0]
        if kind == "group":
            group = data[1]
            if column == 0:
                hg = [g for g in layout.get("hidden_groups", []) if g != group]
                layout["hidden_groups"] = hg if on else hg + [group]
                self._loading = True
                try:
                    for i in range(item.childCount()):
                        item.child(i).setDisabled(not on)
                finally:
                    self._loading = False
            else:
                layout["group_open"][group] = on
        elif kind == "tool":
            tid = data[1]
            if column == 0:
                hidden = [t for t in layout["hidden"] if t != tid]
                layout["hidden"] = hidden if on else hidden + [tid]
            else:
                layout["expanded"][tid] = on
        elif kind == "variant":
            tid, vid = data[1], data[2]
            tool = atk_loader._tool_by_id(tid)
            if tool is None:
                return
            if column == 0:
                off = [v for v in layout["hidden_variants"].get(tid, []) if v != vid]
                layout["hidden_variants"][tid] = off if on else off + [vid]
            else:
                pinned = [v for v in atk_layout.pinned_ids(tool, layout) if v != vid]
                if on:
                    pinned.append(vid)
                order = [v["id"] for v in tool["variants"]]
                layout["pinned_variants"][tid] = [v for v in order if v in pinned]
        self._commit(dict(self._ws, layout=layout))

    def _show_everything(self):
        layout = dict(self._ws["layout"], hidden=[], hidden_groups=[], hidden_variants={})
        self._commit(dict(self._ws, layout=layout))
        self._fill_controls()

    # ── Workspaces ───────────────────────────────────────────────────────

    def _list_row_changed(self, row):
        if self._loading or row < 0:
            return
        name = self._list.item(row).data(_ROLE)
        if name != self._store["active"]:
            self.switch_to(name)

    def switch_to(self, name):
        """Make ``name`` the active workspace and show it on the toolbar."""
        self._live_timer.stop()
        self._redock_pending = False
        activate(name)
        self.reload()

    def _ask_name(self, title, label, current):
        text, ok = QtWidgets.QInputDialog.getText(self, title, label,
                                                  QtWidgets.QLineEdit.Normal, current)
        return text if ok else None

    def _warn(self, text):
        QtWidgets.QMessageBox.warning(self, "ATK Workspace", text)

    def _new_workspace(self, name=None):
        if name is None:
            name = self._ask_name("New Workspace", "Name for a copy of the current setup:",
                                  atk_workspace.unique_name(self._store, "My Workspace"))
            if name is None:
                return False
        try:
            store = atk_workspace.new_workspace(self._store, name, self._ws, *_reg())
        except ValueError as exc:
            self._warn(str(exc))
            return False
        save_store(store)
        self.reload()
        return True

    def _rename_workspace(self, name=None):
        old = self._store["active"]
        if atk_workspace.is_builtin(old):
            return False
        if name is None:
            name = self._ask_name("Rename Workspace", "New name:", old)
            if name is None:
                return False
        try:
            store = atk_workspace.rename_workspace(self._store, old, name, *_reg())
        except ValueError as exc:
            self._warn(str(exc))
            return False
        save_store(store)
        self.reload()
        return True

    def _delete_workspace(self, confirm=True):
        name = self._store["active"]
        if atk_workspace.is_builtin(name):
            return False
        if confirm and QtWidgets.QMessageBox.question(
                self, "Delete Workspace",
                "Delete the workspace \"{}\"? This can't be undone.".format(name)) \
                != QtWidgets.QMessageBox.Yes:
            return False
        store = atk_workspace.delete_workspace(self._store, name)
        save_store(store)
        ws = atk_workspace.active_workspace(store, *_reg())
        apply_live(ws)
        self.reload()
        return True

    def _restore_defaults(self, scope=None):
        """Put built-ins back as ATK ships them.

        ``scope`` is "this" (the active built-in) or "all"; None asks.
        """
        name = self._store["active"]
        builtin = atk_workspace.is_builtin(name)
        if scope is None:
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Restore Defaults")
            box.setText("Put the built-in workspaces back as ATK ships them? "
                        "Your own workspaces are kept.")
            this_btn = box.addButton("Only {}".format(name), QtWidgets.QMessageBox.AcceptRole) \
                if builtin else None
            all_btn = box.addButton("All Built-ins", QtWidgets.QMessageBox.AcceptRole)
            box.addButton(QtWidgets.QMessageBox.Cancel)
            box.exec()
            clicked = box.clickedButton()
            if clicked is all_btn:
                scope = "all"
            elif this_btn is not None and clicked is this_btn:
                scope = "this"
            else:
                return False
        store = atk_workspace.restore_defaults(
            self._store, name if scope == "this" else None)
        save_store(store)
        if builtin:
            ws = atk_workspace.active_workspace(store, *_reg())
            apply_live(ws)
            # The toolbar now shows the factory setup; don't sync it back
            # over the restored data when reloading.
        self._store = store
        self._ws = atk_workspace.active_workspace(store, *_reg())
        self._fill_list()
        self._fill_controls()
        return True

    def _import_workspace(self, path=None):
        if path is None:
            path, _f = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import Workspace", os.path.expanduser("~"),
                "ATK workspace (*{} *.json);;All files (*)".format(atk_workspace.EXPORT_EXT))
            if not path:
                return False
        try:
            if os.path.getsize(path) > _MAX_IMPORT_BYTES:
                raise ValueError("The file is too big to be an ATK workspace.")
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            fallback = os.path.splitext(os.path.basename(path))[0]
            ws = atk_workspace.import_workspace(text, *_reg(), fallback_name=fallback)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            self._warn("Could not import the workspace:\n{}".format(exc))
            return False
        if ws is None:
            self._warn("Could not import the workspace.")
            return False
        name = atk_workspace.unique_name(self._store, ws["name"])
        try:
            store = atk_workspace.new_workspace(self._store, name, ws, *_reg())
        except ValueError as exc:
            self._warn(str(exc))
            return False
        save_store(store)
        new_ws = atk_workspace.active_workspace(store, *_reg())
        apply_live(new_ws)
        self.reload()
        return True

    def _export_workspace(self, path=None):
        if path is None:
            default = os.path.join(os.path.expanduser("~"),
                                   self._ws["name"].replace(" ", "_") + atk_workspace.EXPORT_EXT)
            path, _f = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export Workspace", default,
                "ATK workspace (*{})".format(atk_workspace.EXPORT_EXT))
            if not path:
                return False
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(atk_workspace.export_workspace(self._ws))
        except OSError as exc:
            self._warn("Could not export the workspace:\n{}".format(exc))
            return False
        self._status.setText("Exported {} to {}".format(self._ws["name"], path))
        return True

    def _open_settings(self):
        try:
            from . import atk_toolbar
            atk_settings.show(rebuild_callback=atk_toolbar.rebuild_current, tab="Layout")
        except Exception as exc:
            cmds.warning("ATK Workspace: could not open Settings: {}".format(exc))

    # ── Qt ───────────────────────────────────────────────────────────────

    def closeEvent(self, event):
        if self._live_timer.isActive():
            self._live_timer.stop()
            self._push_live()
        super(WorkspaceWindow, self).closeEvent(event)


_window = None


def show():
    """Show (or raise) the Workspace window."""
    global _window
    try:
        if _window is not None and not _window.isHidden():
            _window.reload()
            _window.raise_()
            _window.activateWindow()
            return _window
    except RuntimeError:
        _window = None
    if _window is None:
        _window = WorkspaceWindow()
    else:
        try:
            _window.reload()
        except RuntimeError:
            _window = WorkspaceWindow()
    _window.show()
    _window.raise_()
    return _window


def close():
    global _window
    try:
        if _window is not None:
            _window.close()
    except RuntimeError:
        pass
