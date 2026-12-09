"""ATK Search window and ATK Hotkeys window (see atk_search for the logic)."""

import os

import maya.cmds as cmds

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:                     # Maya 2024 and older
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

from . import atk_icons, atk_loader, atk_search

ACCENT = "#e8b85a"

STYLE = """
QDialog { background-color: #262626; color: #d8d8d8;
          font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif; font-size: 11px; }
QLabel { color: #d8d8d8; }
QLabel#Title { color: #f2f2f2; font-size: 15px; font-weight: 600; }
QLabel#Scope { color: %(accent)s; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
QLabel#Desc { color: #c4c4c4; font-size: 11px; }
QLabel#Hotkey { color: #9a9a9a; font-size: 11px; }
QLabel#Status { color: #a8a8a8; font-size: 10px; padding: 4px 8px;
                background-color: #1f1f1f; border-top: 1px solid #333333; }
QLabel#Capture { color: #f2f2f2; font-size: 18px; font-weight: 600; padding: 10px;
                 background: #1e1e1e; border: 1px solid #3a3a3a; border-radius: 4px; }
QLabel#Warn { color: #f0b860; }
QLineEdit { background: #1e1e1e; color: #f2f2f2; border: 1px solid #3a3a3a;
            border-radius: 4px; padding: 6px 8px; font-size: 14px;
            selection-background-color: #4a5e72; }
QLineEdit:focus { border-color: %(accent)s; }
QLineEdit#Filter { font-size: 11px; padding: 3px 6px; }
QListWidget, QTableWidget { background-color: #1e1e1e; color: #e0e0e0;
    border: 1px solid #3a3a3a; border-radius: 3px; outline: 0; gridline-color: #2c2c2c; }
QListWidget::item { padding: 2px; }
QListWidget::item:selected, QTableWidget::item:selected { background-color: #4a5e72; color: #ffffff; }
QHeaderView::section { background: #2b2b2b; color: #9a9a9a; border: none;
    border-bottom: 1px solid #3a3a3a; padding: 3px 6px; font-size: 10px; }
QPushButton { background-color: #333333; color: #e6e6e6; border: 1px solid #424242;
              border-radius: 3px; padding: 4px 10px; min-height: 20px; }
QPushButton:hover { background-color: #3d3d3d; border-color: %(accent)s; }
QPushButton:pressed { background-color: #2a2a2a; }
QPushButton:disabled { color: #6a6a6a; border-color: #333333; }
QPushButton#Primary { background-color: %(accent)s; color: #1e1e1e; border-color: %(accent)s;
                      font-weight: 600; }
QPushButton#Primary:hover { background-color: #f2c977; }
QFrame#Detail { background-color: #2c2c2c; border: 1px solid #383838; border-radius: 4px; }
QToolTip { background-color: #1f1f1f; color: #e0e0e0; border: 1px solid #4a4a4a; }
""" % {"accent": ACCENT}

_ROLE_ID = QtCore.Qt.UserRole
_ROLE_HEADER = QtCore.Qt.UserRole + 1

_window = None
_hotkeys_window = None
_icon_cache = {}


def _maya_window():
    try:
        from maya import OpenMayaUI as omui
        return wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)
    except Exception:
        return None


def _no_help_button(dialog):
    # setWindowFlag keeps the close button ("flags & ~hint" drops it in PySide6)
    dialog.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)


def _keep_on_screen(widget):
    try:
        screen = widget.screen() if hasattr(widget, "screen") else None
        area = (screen.availableGeometry() if screen else
                QtWidgets.QApplication.desktop().availableGeometry(widget))
    except Exception:
        return
    frame = widget.frameGeometry()
    x = min(max(frame.left(), area.left()), area.right() - frame.width())
    y = min(max(frame.top(), area.top()), area.bottom() - frame.height())
    if (x, y) != (frame.left(), frame.top()):
        widget.move(widget.pos() + QtCore.QPoint(x - frame.left(), y - frame.top()))


# ---------------------------------------------------------------------------
# Icons
# ---------------------------------------------------------------------------

def command_icon(entry, size=32):
    key = (entry["id"], size)
    if key in _icon_cache:
        return _icon_cache[key]
    icon = None
    try:
        if entry["kind"] == "atk":
            name = entry["id"].split(":", 1)[1]
            icon = (atk_icons.make_search_icon(size) if name in ("search", "hotkeys")
                    else atk_icons.make_settings_icon(size))
        else:
            tool = atk_loader._tool_by_id(entry["tool_id"])
            if entry["kind"] == "button":
                vid = entry["id"].split(":")[2]
                variant = next(v for v in tool.get("variants", ()) if v["id"] == vid)
                icon = atk_icons.make_variant_icon(tool, variant, size)
            else:
                icon = atk_icons.load_or_generate_icon(
                    tool.get("icon_file", ""), tool.get("icon_key", ""), tool.get("group", "settings"), size)
    except Exception:
        icon = None
    if icon is None or icon.isNull():
        icon = atk_icons.make_search_icon(size)
    _icon_cache[key] = icon
    return icon


def shelf_image(entry):
    """Save the command's icon as a PNG Maya can put on a shelf button."""
    folder = cmds.internalVar(userBitmapsDir=True)
    path = os.path.join(folder, "atk_cmd_%s.png" % atk_search.runtime_command_name(entry["id"]))
    command_icon(entry, 32).pixmap(32, 32).save(path, "PNG")
    return path.replace("\\", "/")


# ---------------------------------------------------------------------------
# Hotkey capture
# ---------------------------------------------------------------------------

_SPECIAL_KEYS = {
    QtCore.Qt.Key_Up: "Up", QtCore.Qt.Key_Down: "Down", QtCore.Qt.Key_Left: "Left",
    QtCore.Qt.Key_Right: "Right", QtCore.Qt.Key_Home: "Home", QtCore.Qt.Key_End: "End",
    QtCore.Qt.Key_PageUp: "Page_Up", QtCore.Qt.Key_PageDown: "Page_Down",
    QtCore.Qt.Key_Insert: "Insert", QtCore.Qt.Key_Delete: "Delete",
    QtCore.Qt.Key_Space: "Space",
}
_MODIFIER_KEYS = (QtCore.Qt.Key_Control, QtCore.Qt.Key_Shift, QtCore.Qt.Key_Alt,
                  QtCore.Qt.Key_Meta, QtCore.Qt.Key_AltGr)


def key_event_text(event):
    """A key press as Maya hotkey text ('Ctrl+Alt+K'), '' if not usable."""
    key = event.key()
    if key in _MODIFIER_KEYS:
        return ""
    if key in _SPECIAL_KEYS:
        name = _SPECIAL_KEYS[key]
    elif QtCore.Qt.Key_F1 <= key <= QtCore.Qt.Key_F12:
        name = "F%d" % (key - QtCore.Qt.Key_F1 + 1)
    elif QtCore.Qt.Key_A <= key <= QtCore.Qt.Key_Z:
        name = chr(key).lower()
    elif QtCore.Qt.Key_0 <= key <= QtCore.Qt.Key_9:
        name = chr(key)
    elif 33 <= key <= 126:
        name = chr(key)
    else:
        return ""
    mods = event.modifiers()
    return atk_search.hotkey_text(name, bool(mods & QtCore.Qt.ControlModifier),
                                  bool(mods & QtCore.Qt.AltModifier),
                                  bool(mods & QtCore.Qt.ShiftModifier))


class HotkeyDialog(QtWidgets.QDialog):
    """Press the keys for one command; Assign / Remove / Cancel."""

    def __init__(self, entry, parent=None):
        super(HotkeyDialog, self).__init__(parent)
        self.entry = entry
        self.text = ""
        self.setWindowTitle("Set Hotkey")
        _no_help_button(self)
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(360)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        title = QtWidgets.QLabel(entry["label"])
        title.setObjectName("Title")
        lay.addWidget(title)
        lay.addWidget(QtWidgets.QLabel("Press the keys you want for this command."))
        self.cap = QtWidgets.QLabel(atk_search.hotkey_for(entry["id"]) or "…")
        self.cap.setObjectName("Capture")
        self.cap.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.cap)
        self.warn = QtWidgets.QLabel("")
        self.warn.setObjectName("Warn")
        self.warn.setWordWrap(True)
        lay.addWidget(self.warn)
        row = QtWidgets.QHBoxLayout()
        self.btn_remove = QtWidgets.QPushButton("Remove Hotkey")
        self.btn_remove.setEnabled(bool(atk_search.hotkey_for(entry["id"])))
        self.btn_remove.clicked.connect(self._remove)
        self.btn_assign = QtWidgets.QPushButton("Assign")
        self.btn_assign.setObjectName("Primary")
        self.btn_assign.setEnabled(False)
        self.btn_assign.clicked.connect(self._assign)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_remove)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.btn_assign)
        lay.addLayout(row)
        for b in (self.btn_remove, self.btn_assign, cancel):
            b.setFocusPolicy(QtCore.Qt.NoFocus)
        self.result_text = None

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape and not event.modifiers():
            self.reject()
            return
        text = key_event_text(event)
        if not text:
            return
        self.text = text
        self.cap.setText(text)
        owner = atk_search.hotkey_owner(text)
        mine = atk_search.runtime_command_name(self.entry["id"]) + "NameCommand"
        if owner and owner != mine:
            self.warn.setText("%s is used now by: %s. Assigning replaces it."
                              % (text, atk_search.describe_owner(owner)))
        else:
            self.warn.setText("")
        self.btn_assign.setEnabled(True)

    def _assign(self):
        try:
            hk_set, created = atk_search.assign_hotkey(self.entry["id"], self.text)
        except Exception as exc:
            self.warn.setText("Could not set the hotkey: %s" % exc)
            return
        self.result_text = "%s set to %s%s." % (
            self.entry["label"], self.text,
            (" (made the hotkey set %s, a copy of Maya_Default, and switched to it)" % hk_set)
            if created else "")
        self.accept()

    def _remove(self):
        atk_search.clear_hotkey(self.entry["id"])
        self.result_text = "Removed the hotkey of %s." % self.entry["label"]
        self.accept()


def ask_hotkey(entry, parent=None):
    dlg = HotkeyDialog(entry, parent)
    dlg.exec()
    return dlg.result_text


# ---------------------------------------------------------------------------
# Search window
# ---------------------------------------------------------------------------

class _SearchField(QtWidgets.QLineEdit):
    """Line edit that shows the rest of the best match in grey (Tab takes it)
    and passes Up / Down / Enter to the window."""

    navigate = QtCore.Signal(int)
    activated = QtCore.Signal(bool)          # keep the window open?

    def __init__(self, parent=None):
        super(_SearchField, self).__init__(parent)
        self.ghost = ""

    def set_ghost(self, text):
        self.ghost = text
        self.update()

    def event(self, ev):
        if ev.type() == QtCore.QEvent.KeyPress and ev.key() == QtCore.Qt.Key_Tab:
            if self.ghost:
                self.setText(self.text() + self.ghost)
            return True
        return super(_SearchField, self).event(ev)

    def keyPressEvent(self, ev):
        key = ev.key()
        if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up):
            self.navigate.emit(1 if key == QtCore.Qt.Key_Down else -1)
            return
        if key in (QtCore.Qt.Key_PageDown, QtCore.Qt.Key_PageUp):
            self.navigate.emit(8 if key == QtCore.Qt.Key_PageDown else -8)
            return
        if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.activated.emit(bool(ev.modifiers() & QtCore.Qt.ControlModifier))
            return
        if key == QtCore.Qt.Key_Right and self.ghost and self.cursorPosition() == len(self.text()):
            self.setText(self.text() + self.ghost)
            return
        super(_SearchField, self).keyPressEvent(ev)

    def paintEvent(self, ev):
        super(_SearchField, self).paintEvent(ev)
        if not self.ghost or not self.hasFocus() or self.cursorPosition() != len(self.text()):
            return
        painter = QtGui.QPainter(self)
        painter.setPen(QtGui.QColor("#6f6f6f"))
        painter.setFont(self.font())
        rect = self.cursorRect()
        fm = QtGui.QFontMetrics(self.font())
        x = rect.center().x() + 1
        r = QtCore.QRect(x, 0, self.width() - x - 8, self.height())
        painter.drawText(r, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft,
                         fm.elidedText(self.ghost, QtCore.Qt.ElideRight, r.width()))
        painter.end()


class _ResultDelegate(QtWidgets.QStyledItemDelegate):
    """Name on the left, tool (grey) on the right; header rows in accent."""

    def paint(self, painter, option, index):
        header = index.data(_ROLE_HEADER)
        if header:
            painter.save()
            painter.setPen(QtGui.QColor(ACCENT))
            f = QtGui.QFont(option.font)
            f.setPointSizeF(max(6.5, f.pointSizeF() - 1.5))
            f.setBold(True)
            painter.setFont(f)
            painter.drawText(option.rect.adjusted(6, 0, -6, 0),
                             QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, header)
            painter.restore()
            return
        super(_ResultDelegate, self).paint(painter, option, index)
        extra = index.data(QtCore.Qt.UserRole + 2)
        if extra:
            painter.save()
            selected = option.state & QtWidgets.QStyle.State_Selected
            painter.setPen(QtGui.QColor("#dfe6ee" if selected else "#7c7c7c"))
            f = QtGui.QFont(option.font)
            f.setPointSizeF(max(6.5, f.pointSizeF() - 1))
            painter.setFont(f)
            painter.drawText(option.rect.adjusted(0, 0, -8, 0),
                             QtCore.Qt.AlignVCenter | QtCore.Qt.AlignRight, extra)
            painter.restore()

    def sizeHint(self, option, index):
        s = super(_ResultDelegate, self).sizeHint(option, index)
        return QtCore.QSize(s.width(), 20 if index.data(_ROLE_HEADER) else max(s.height(), 24))


class SearchWindow(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super(SearchWindow, self).__init__(parent)
        self.setObjectName("atkSearchWindow")
        self.setWindowTitle("ATK Search")
        _no_help_button(self)
        self.setStyleSheet(STYLE)
        self.resize(700, 430)
        self.setMinimumSize(520, 320)
        self._index = []
        self._by_id = {}

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(8)
        outer.addLayout(body, 1)

        top = QtWidgets.QHBoxLayout()
        glass = QtWidgets.QLabel()
        glass.setPixmap(atk_icons.make_search_icon(28).pixmap(28, 28))
        top.addWidget(glass)
        self.field = _SearchField()
        self.field.setPlaceholderText("Type a tool or action, e.g. bounce, trail, reset…")
        self.field.textChanged.connect(self._refresh)
        self.field.navigate.connect(self._move)
        self.field.activated.connect(self._run_current)
        top.addWidget(self.field, 1)
        btn_keys = QtWidgets.QPushButton("Hotkeys…")
        btn_keys.setToolTip("Every ATK command with its hotkey.")
        btn_keys.setFocusPolicy(QtCore.Qt.NoFocus)
        btn_keys.clicked.connect(lambda: show_hotkeys(self))
        top.addWidget(btn_keys)
        body.addLayout(top)

        split = QtWidgets.QHBoxLayout()
        split.setSpacing(8)
        self.list = QtWidgets.QListWidget()
        self.list.setItemDelegate(_ResultDelegate(self.list))
        self.list.setIconSize(QtCore.QSize(20, 20))
        self.list.setFocusPolicy(QtCore.Qt.NoFocus)
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._show_detail)
        self.list.itemDoubleClicked.connect(lambda _i: self._run_current(False))
        split.addWidget(self.list, 5)

        detail = QtWidgets.QFrame()
        detail.setObjectName("Detail")
        dl = QtWidgets.QVBoxLayout(detail)
        dl.setContentsMargins(12, 12, 12, 12)
        dl.setSpacing(6)
        head = QtWidgets.QHBoxLayout()
        self.d_icon = QtWidgets.QLabel()
        self.d_icon.setFixedSize(44, 44)
        head.addWidget(self.d_icon)
        names = QtWidgets.QVBoxLayout()
        names.setSpacing(1)
        self.d_scope = QtWidgets.QLabel("")
        self.d_scope.setObjectName("Scope")
        self.d_title = QtWidgets.QLabel("")
        self.d_title.setObjectName("Title")
        self.d_title.setWordWrap(True)
        names.addWidget(self.d_scope)
        names.addWidget(self.d_title)
        head.addLayout(names, 1)
        dl.addLayout(head)
        self.d_desc = QtWidgets.QLabel("")
        self.d_desc.setObjectName("Desc")
        self.d_desc.setWordWrap(True)
        self.d_desc.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        dl.addWidget(self.d_desc, 1)
        self.d_hotkey = QtWidgets.QLabel("")
        self.d_hotkey.setObjectName("Hotkey")
        dl.addWidget(self.d_hotkey)
        row = QtWidgets.QHBoxLayout()
        self.b_run = QtWidgets.QPushButton("Run")
        self.b_run.setObjectName("Primary")
        self.b_run.setToolTip("Run the command (Enter). Ctrl+Enter runs it and keeps this window open.")
        self.b_run.clicked.connect(lambda: self._run_current(False))
        self.b_key = QtWidgets.QPushButton("Set Hotkey…")
        self.b_key.clicked.connect(self._set_hotkey)
        self.b_shelf = QtWidgets.QPushButton("Add to Shelf")
        self.b_shelf.setToolTip("Put a button for this command on the current shelf.")
        self.b_shelf.clicked.connect(self._add_to_shelf)
        for b in (self.b_run, self.b_key, self.b_shelf):
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            row.addWidget(b)
        dl.addLayout(row)
        split.addWidget(detail, 4)
        body.addLayout(split, 1)

        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("Status")
        outer.addWidget(self.status)
        self._default_status()

    # -- data ---------------------------------------------------------------
    def reload_index(self):
        self._index = atk_search.build_index(installed=atk_loader.is_tool_installed)
        self._by_id = {e["id"]: e for e in self._index}

    def _default_status(self):
        self.status.setText("Enter runs  ·  Ctrl+Enter runs and stays open  ·  "
                            "Tab completes  ·  Esc closes")

    def _add_header(self, text):
        item = QtWidgets.QListWidgetItem("")
        item.setData(_ROLE_HEADER, text)
        item.setFlags(QtCore.Qt.NoItemFlags)
        self.list.addItem(item)

    def _add_entry(self, entry):
        item = QtWidgets.QListWidgetItem(command_icon(entry, 20), entry["label"])
        item.setData(_ROLE_ID, entry["id"])
        if entry["kind"] != "tool" and entry["tool_label"] and entry["tool_label"] not in entry["label"]:
            item.setData(QtCore.Qt.UserRole + 2, entry["tool_label"])
        item.setToolTip(entry["description"])
        self.list.addItem(item)
        return item

    def _refresh(self, *args):
        query = self.field.text()
        self.list.clear()
        first = None
        if not query.strip():
            rec = [self._by_id[c] for c in atk_search.recent() if c in self._by_id]
            if rec:
                self._add_header("RECENT")
                for e in rec:
                    item = self._add_entry(e)
                    first = first or item
            self._add_header("TOOLS")
            tools = sorted((e for e in self._index if e["kind"] in ("tool", "atk")),
                           key=lambda e: (e["kind"] != "atk", e["label"].lower()))
            for e in tools:
                item = self._add_entry(e)
                first = first or item
            self.field.set_ghost("")
        else:
            results = atk_search.search(query, self._index, usage=atk_loader.get_usage())
            for e in results:
                item = self._add_entry(e)
                first = first or item
            self.field.set_ghost(atk_search.completion(query, results))
            self.status.setText("%d command%s" % (len(results), "" if len(results) == 1 else "s")
                                if results else "Nothing matches “%s”." % query)
        if first is not None:
            self.list.setCurrentItem(first)
        else:
            self._show_detail(None, None)

    def _current(self):
        item = self.list.currentItem()
        cid = item.data(_ROLE_ID) if item else None
        return self._by_id.get(cid)

    def _move(self, step):
        n = self.list.count()
        if not n:
            return
        row = self.list.currentRow()
        direction = 1 if step > 0 else -1
        target = max(0, min(n - 1, row + step))
        while 0 <= target < n and self.list.item(target).data(_ROLE_HEADER):
            target += direction
        if 0 <= target < n:
            self.list.setCurrentRow(target)

    def _show_detail(self, item, _prev=None):
        entry = self._current()
        on = entry is not None
        for b in (self.b_run, self.b_key, self.b_shelf):
            b.setEnabled(on)
        if not on:
            self.d_icon.clear()
            self.d_scope.setText("")
            self.d_title.setText("")
            self.d_desc.setText("")
            self.d_hotkey.setText("")
            return
        self.d_icon.setPixmap(command_icon(entry, 44).pixmap(44, 44))
        scope = atk_search.KIND_LABELS.get(entry["kind"], "")
        if entry["kind"] != "atk":
            scope += "  ·  " + entry["tool_label"]
        self.d_scope.setText(scope.upper())
        self.d_title.setText(entry["label"])
        self.d_desc.setText(entry["description"] or "")
        key = atk_search.hotkey_for(entry["id"])
        self.d_hotkey.setText("Hotkey:  %s" % key if key else "No hotkey yet")

    # -- actions ------------------------------------------------------------
    def _run_current(self, keep_open):
        entry = self._current()
        if entry is None:
            return
        if not keep_open:
            self.hide()
        try:
            atk_search.run(entry["id"])
        except Exception as exc:
            cmds.warning("ATK Search: %s failed: %s" % (entry["label"], exc))
        if keep_open:
            self.status.setText("Ran %s." % entry["label"])
            self.field.setFocus()

    def _set_hotkey(self):
        entry = self._current()
        if entry is None:
            return
        msg = ask_hotkey(entry, self)
        if msg:
            self.status.setText(msg)
            self._show_detail(self.list.currentItem())
            _refresh_hotkeys_window()
        self.field.setFocus()

    def _add_to_shelf(self):
        entry = self._current()
        if entry is None:
            return
        try:
            overlay = "" if entry["kind"] == "tool" else _overlay(entry["label"])
            shelf, _btn = atk_search.add_to_shelf(entry, shelf_image(entry), overlay)
            self.status.setText("Added %s to the %s shelf." % (entry["label"], shelf))
        except Exception as exc:
            self.status.setText("Could not add to the shelf: %s" % exc)

    # -- window -------------------------------------------------------------
    def open(self):
        self.reload_index()
        self.field.blockSignals(True)
        self.field.clear()
        self.field.blockSignals(False)
        self._refresh()
        self._default_status()
        if not self.isVisible():
            # centred across Maya, in its upper part (the cursor may be at
            # the bottom of the screen, e.g. in the command line)
            host = self.parentWidget()
            area = host.frameGeometry() if host is not None else QtGui.QGuiApplication.primaryScreen().availableGeometry()
            self.move(area.center().x() - self.width() // 2, area.top() + area.height() // 6)
        self.show()
        self.raise_()
        self.activateWindow()
        self.field.setFocus()
        QtCore.QTimer.singleShot(0, lambda: _keep_on_screen(self))

    def keyPressEvent(self, ev):
        if ev.key() == QtCore.Qt.Key_Escape:
            self.hide()
            return
        super(SearchWindow, self).keyPressEvent(ev)


def _overlay(label):
    words = [w for w in label.replace(":", " ").split() if w[:1].isalnum()]
    return "".join(w[0] for w in words[:3]).upper()


def show():
    """Open ATK Search."""
    global _window
    try:
        if _window is not None:
            _window.isVisible()
    except RuntimeError:
        _window = None
    if _window is None:
        _window = SearchWindow(_maya_window())
    _window.open()
    return _window


# ---------------------------------------------------------------------------
# Hotkeys window
# ---------------------------------------------------------------------------

class HotkeysWindow(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super(HotkeysWindow, self).__init__(parent)
        self.setObjectName("atkHotkeysWindow")
        self.setWindowTitle("ATK Hotkeys")
        _no_help_button(self)
        self.setStyleSheet(STYLE)
        self.resize(560, 520)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(6)
        lay.addLayout(body, 1)
        self.filter = QtWidgets.QLineEdit()
        self.filter.setObjectName("Filter")
        self.filter.setPlaceholderText("Filter commands…")
        self.filter.textChanged.connect(self.load)
        body.addWidget(self.filter)
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["COMMAND", "TOOL", "HOTKEY"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setIconSize(QtCore.QSize(18, 18))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(lambda *_a: self._set())
        body.addWidget(self.table, 1)
        row = QtWidgets.QHBoxLayout()
        self.only_set = QtWidgets.QPushButton("Show Only Commands With Hotkeys")
        self.only_set.setCheckable(True)
        self.only_set.toggled.connect(self.load)
        b_set = QtWidgets.QPushButton("Set Hotkey…")
        b_set.setObjectName("Primary")
        b_set.clicked.connect(self._set)
        b_clear = QtWidgets.QPushButton("Remove")
        b_clear.clicked.connect(self._clear)
        b_close = QtWidgets.QPushButton("Close")
        b_close.clicked.connect(self.close)
        row.addWidget(self.only_set)
        row.addStretch(1)
        for b in (b_clear, b_set, b_close):
            row.addWidget(b)
        body.addLayout(row)
        self.status = QtWidgets.QLabel("Double-click a command to set its hotkey.")
        self.status.setObjectName("Status")
        lay.addWidget(self.status)
        self.load()

    def load(self, *args):
        index = atk_search.build_index(installed=atk_loader.is_tool_installed)
        keys = atk_search.stored_hotkeys()
        query = self.filter.text()
        rows = atk_search.search(query, index, limit=10000) if query.strip() else index
        if self.only_set.isChecked():
            rows = [e for e in rows if keys.get(e["id"])]
        self.table.setRowCount(0)
        for e in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            name = QtWidgets.QTableWidgetItem(command_icon(e, 18), e["label"])
            name.setData(_ROLE_ID, e["id"])
            name.setToolTip(e["description"])
            self.table.setItem(r, 0, name)
            self.table.setItem(r, 1, QtWidgets.QTableWidgetItem(e["tool_label"] or ""))
            key = atk_search.hotkey_for(e["id"]) if keys.get(e["id"]) else ""
            k = QtWidgets.QTableWidgetItem(key)
            if key:
                k.setForeground(QtGui.QBrush(QtGui.QColor(ACCENT)))
            self.table.setItem(r, 2, k)

    def _entry(self):
        r = self.table.currentRow()
        if r < 0:
            return None
        return atk_search.find(self.table.item(r, 0).data(_ROLE_ID))

    def _set(self):
        entry = self._entry()
        if entry is None:
            self.status.setText("Pick a command first.")
            return
        msg = ask_hotkey(entry, self)
        if msg:
            self.status.setText(msg)
            self.load()

    def _clear(self):
        entry = self._entry()
        if entry is None:
            return
        atk_search.clear_hotkey(entry["id"])
        self.status.setText("Removed the hotkey of %s." % entry["label"])
        self.load()


def _refresh_hotkeys_window():
    try:
        if _hotkeys_window is not None and _hotkeys_window.isVisible():
            _hotkeys_window.load()
    except RuntimeError:
        pass


def show_hotkeys(parent=None):
    """Open ATK Hotkeys."""
    global _hotkeys_window
    try:
        if _hotkeys_window is not None:
            _hotkeys_window.isVisible()
    except RuntimeError:
        _hotkeys_window = None
    if _hotkeys_window is None:
        _hotkeys_window = HotkeysWindow(_maya_window())
    _hotkeys_window.load()
    _hotkeys_window.show()
    _hotkeys_window.raise_()
    QtCore.QTimer.singleShot(0, lambda: _keep_on_screen(_hotkeys_window))
    return _hotkeys_window
