"""Compact, scene-persistent coloured timeline annotations for Maya 2022+.

Run ``import timeline_ticks; timeline_ticks.show()`` inside Maya.
Annotations identify an animation curve UUID and a time in seconds. The runtime
tracker follows exact key edits, removes deleted labels and supports Undo/Redo.
"""
import json
from functools import partial

TYPES = {
    "Key": ("K", "#ef6464"),
    "Extreme": ("E", "#f5cf58"),
    "Breakdown": ("B", "#60a5fa"),
    "Secondary Breakdown": ("SB", "#b896ff"),
    "Inbetween": ("I", "#78cc95"),
}
PALETTE = (("Yellow", "#f5cf58"), ("Red", "#ef6464"),
           ("Blue", "#60a5fa"), ("Green", "#78cc95"),
           ("Violet", "#b896ff"), ("Orange", "#ff994d"),
           ("Cyan", "#45e1e1"), ("Pink", "#ff85bd"))
ATTR = "atkTimelineTicks"
_window = None
_tracker = None
_marks_visible = True
_sync_breakdowns = True
_keep_overlay = False


def time_token(seconds):
    """Stable subframe identity independent of Maya's display time unit."""
    return "%.9f" % seconds


def decode(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Unsupported Timeline Ticks scene data")
    marks = data.get("marks")
    if not isinstance(marks, dict):
        raise ValueError("Invalid Timeline Ticks scene data")
    for identity, mark in marks.items():
        if not isinstance(identity, str) or not isinstance(mark, dict):
            raise ValueError("Invalid tick annotation")
        if mark.get("kind") not in TYPES or mark.get("color") not in dict(PALETTE).values():
            raise ValueError("Invalid tick style")
    return marks


def frame_x(frame, start, end, width):
    """Native tick position: frame-cell start inside Maya's 8px end gutters.

    The current-time highlight occupies a whole cell, but its key tick is at
    the leading edge. Using the cell centre puts annotations half a frame late.
    Qt widget coordinates are logical pixels, including on high-DPI displays.
    """
    gutter = min(8.0, width / 2.0)
    span = max(end - start + 1.0, 1.0)
    return gutter + (frame - start) * max(width - 2 * gutter, 0.0) / span


class SceneStore:
    def __init__(self, cmds):
        self.cmds = cmds

    def nodes(self):
        return sorted(self.cmds.ls("*." + ATTR, objectsOnly=True, type="network") or [])

    def node(self):
        nodes = self.nodes()
        if len(nodes) > 1:
            raise ValueError("Multiple Timeline Ticks stores. Inspect with timeline_ticks.merge_stores()")
        return nodes[0] if nodes else None

    def read(self):
        node = self.node()
        return decode(self.cmds.getAttr(node + "." + ATTR)) if node else {}

    def check_writable(self):
        node = self.node()
        if node and not self.cmds.getAttr(node + "." + ATTR, settable=True):
            raise RuntimeError("Timeline Ticks storage is locked or connected.")

    def write(self, marks):
        node = self.node()
        created = node is None
        raw = json.dumps({"version": 1, "marks": marks}, sort_keys=True)
        if created:
            node = self.cmds.createNode("network", name="ATK_TimelineTicks", skipSelect=True)
        try:
            if created:
                self.cmds.addAttr(node, longName=ATTR, dataType="string")
            self.cmds.setAttr(node + "." + ATTR, raw, type="string")
        except Exception:
            if created:
                self.cmds.delete(node)
            raise

    def clear_all(self):
        """Remove every saved annotation, regardless of selection or range."""
        count = len(self.read())
        if not count:
            return 0
        self.cmds.undoInfo(openChunk=True, chunkName="Clear All Timeline Marks")
        try:
            self.write({})
        finally:
            self.cmds.undoInfo(closeChunk=True)
        if _tracker is not None:
            _tracker.capture()
        return count


class Controller:
    def __init__(self, cmds, slider, seconds):
        self.cmds, self.slider, self.seconds = cmds, slider, seconds
        self.store = SceneStore(cmds)

    def curves(self):
        # Use the Time Slider's actual curve list (including animation layers).
        curves = self.cmds.timeControl(self.slider, q=True, animCurveNames=True) or []
        return sorted(set(c for c in curves
                          if self.cmds.nodeType(c) in ("animCurveTA", "animCurveTL", "animCurveTT", "animCurveTU")))

    def identity(self, curve, frame):
        return (self.cmds.ls(curve, uuid=True)[0] + "@" +
                time_token(self.seconds(frame)))

    def targets(self, scope):
        cmds = self.cmds
        curves = self.curves()
        if scope == "Auto":
            scope = "Highlighted range" if cmds.timeControl(
                self.slider, q=True, rangeVisible=True) else "Current frame"
        if scope == "Selected keys":
            return [(c, t) for c in curves for t in
                    (cmds.keyframe(c, q=True, selected=True, timeChange=True) or [])]
        if scope == "Highlighted range":
            if not cmds.timeControl(self.slider, q=True, rangeVisible=True):
                return []
            start, end = cmds.timeControl(self.slider, q=True, rangeArray=True)
            # Maya returns an exclusive upper bound; preserve subframe keys.
            return [(c, t) for c in curves for t in
                    (cmds.keyframe(c, q=True, timeChange=True, time=(start, end)) or [])
                    if start <= t < end]
        now = cmds.currentTime(q=True)
        return [(c, t) for c in curves for t in
                (cmds.keyframe(c, q=True, timeChange=True, time=(now, now)) or [])]

    def apply(self, scope, kind=None, color=None, clear=False):
        if _tracker is not None:
            _tracker.flush()
        targets = self.targets(scope)
        if not targets:
            return 0
        marks = self.store.read()  # Validate before changing animation.
        cmds = self.cmds
        edits = []
        count = 0
        uuids = {}
        native = kind in ("Breakdown", "Secondary Breakdown")
        for curve, frame in targets:
            if curve not in uuids:
                uuids[curve] = cmds.ls(curve, uuid=True)[0]
            identity = uuids[curve] + "@" + time_token(self.seconds(frame))
            if clear:
                count += int(marks.pop(identity, None) is not None)
                continue
            style = kind or marks.get(identity, {}).get("kind", "Key")
            marks[identity] = {"kind": style, "color": color or TYPES[style][1]}
            count += 1
            if kind and _sync_breakdowns:
                edits.append((curve, frame))
        if not count:
            return 0
        self.store.check_writable()
        breakdowns = {}
        for curve, frame in edits:
            if curve not in breakdowns:
                if cmds.lockNode(curve, q=True, lock=True)[0]:
                    raise RuntimeError("Locked animation curve " + curve)
                breakdowns[curve] = set(cmds.keyframe(curve, q=True, breakdown=True) or [])

        changed = []
        cmds.undoInfo(openChunk=True, chunkName="Timeline Ticks")
        try:
            for curve, frame in edits:
                if (frame in breakdowns[curve]) != native:
                    cmds.keyframe(curve, edit=True, time=(frame, frame), breakdown=native)
                    changed.append((curve, frame))
            self.store.write(marks)
        except Exception:
            # Explicit compensation also works inside another tool's undo chunk.
            for curve, frame in reversed(changed):
                try:
                    cmds.keyframe(curve, edit=True, time=(frame, frame), breakdown=not native)
                except Exception as exc:
                    cmds.warning("Could not restore %s at %s: %s" % (curve, frame, exc))
            raise
        finally:
            cmds.undoInfo(closeChunk=True)
        if _tracker is not None:
            _tracker.capture()
        return count

    def visible_marks(self):
        marks = self.store.read()
        result = {}
        if not marks:
            return result
        annotated = {key.split("@", 1)[0] for key in marks}
        for curve in self.curves():
            uuid = self.cmds.ls(curve, uuid=True)[0]
            if uuid not in annotated:
                continue
            for frame in self.cmds.keyframe(curve, q=True, timeChange=True) or []:
                mark = marks.get(uuid + "@" + time_token(self.seconds(frame)))
                if mark:
                    result.setdefault(frame, set()).add((mark["kind"], mark["color"]))
        return result


def _ui_classes():
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
        import shiboken6 as shiboken
    except ImportError:
        from PySide2 import QtCore, QtGui, QtWidgets
        import shiboken2 as shiboken

    class Overlay(QtWidgets.QWidget):
        def __init__(self, parent):
            super().__init__(parent)
            self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
            self.setAttribute(QtCore.Qt.WA_NoSystemBackground)
            self.marks = {}
            self.frame_range = (1, 120)
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())
            self.show()

        def eventFilter(self, obj, event):
            if event.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Show):
                self.setGeometry(self.parentWidget().rect())
                self.raise_()
            return False

        def paintEvent(self, event):
            painter = QtGui.QPainter(self)
            try:
                font = painter.font()
                font.setPixelSize(9)
                font.setBold(True)
                painter.setFont(font)
                start, end = self.frame_range
                for frame, styles in sorted(self.marks.items()):
                    if not start <= frame < end + 1:
                        continue
                    x = round(frame_x(frame, start, end, self.width()))
                    # Keep every colour on the tick; mixed channel styles
                    # share vertical segments rather than shifting sideways.
                    top = 8
                    tick_height = max(1, self.height() - 16)
                    for index, (kind, color) in enumerate(sorted(styles)):
                        y1 = top + round(index * tick_height / len(styles))
                        y2 = top + round((index + 1) * tick_height / len(styles))
                        painter.fillRect(x - 1, y1, 3, max(1, y2 - y1),
                                         QtGui.QColor(color))
                    # One readable letter; mixed channel classifications use '+'.
                    label = TYPES[next(iter(styles))[0]][0] if len(styles) == 1 else "+"
                    painter.setPen(QtGui.QColor(sorted(styles)[0][1]))
                    painter.drawText(int(x) - painter.fontMetrics().horizontalAdvance(label) // 2, 8, label)
            finally:
                painter.end()

    class TickBar(QtWidgets.QDialog):
        def __init__(self, parent, timeline, controller):
            super().__init__(parent)
            self.setObjectName("ATKTimelineTicksBar")
            self.setWindowTitle("Timeline Ticks")
            self.setWindowFlags(self.windowFlags() | QtCore.Qt.Tool)
            self.controller = controller
            self.overlay = Overlay(timeline)
            self._last_state = None
            self._last_error = None
            layout = QtWidgets.QVBoxLayout(self)
            layout.setContentsMargins(8, 8, 8, 6)
            layout.setSpacing(5)
            types = QtWidgets.QHBoxLayout()
            for kind, (letter, color) in TYPES.items():
                button = QtWidgets.QPushButton(kind)
                button.setMinimumHeight(25)
                button.setStyleSheet("QPushButton {border-bottom: 3px solid %s;}" % color)
                button.setToolTip("Label existing keys as %s and apply its default colour" % kind)
                button.clicked.connect(partial(self.apply, kind=kind))
                types.addWidget(button)
            layout.addLayout(types)
            row = QtWidgets.QHBoxLayout()
            self.scope = QtWidgets.QComboBox()
            self.scope.addItems(["Current frame", "Highlighted range", "Selected keys", "Auto"])
            self.scope.setToolTip("Affects only existing keys on curves shown in the Time Slider")
            row.addWidget(self.scope)
            self.swatches = {}
            for name, color in PALETTE:
                button = QtWidgets.QPushButton()
                button.setFixedSize(23, 23)
                self.swatches[color] = button
                button.setAccessibleName(name)
                button.setToolTip("Colour %s; keep the existing classification" % name.lower())
                button.setStyleSheet("background-color: %s; border: 1px solid #888; border-radius: 3px;" % color)
                button.clicked.connect(partial(self.apply, color=color))
                row.addWidget(button)
            clear = QtWidgets.QPushButton("Clear")
            clear.setToolTip("Remove annotations in the chosen scope; keep animation and native breakdown state")
            clear.clicked.connect(partial(self.apply, clear=True))
            row.addWidget(clear)
            layout.addLayout(row)
            controls = QtWidgets.QHBoxLayout()
            self.show_marks_checkbox = QtWidgets.QCheckBox("Show coloured marks")
            self.show_marks_checkbox.setChecked(_marks_visible)
            self.show_marks_checkbox.toggled.connect(self.set_marks_visible)
            self.show_marks_checkbox.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            self.show_marks_checkbox.customContextMenuRequested.connect(self.describe_marks)
            self.show_marks_checkbox.setToolTip("Right-click for classifications at the current frame")
            controls.addWidget(self.show_marks_checkbox)
            clear_all = QtWidgets.QPushButton("Clear All Marks")
            clear_all.setToolTip("Remove every tick annotation in the scene, including unselected controls. Undo supported.")
            clear_all.clicked.connect(self.clear_all_marks)
            controls.addWidget(clear_all)
            layout.addLayout(controls)
            options = QtWidgets.QHBoxLayout()
            sync = QtWidgets.QCheckBox("Sync Maya breakdowns")
            sync.setChecked(_sync_breakdowns)
            sync.setToolTip("Both breakdown types set the native flag. Other types clear it.")
            sync.toggled.connect(self.set_sync)
            options.addWidget(sync)
            keep = QtWidgets.QCheckBox("Keep marks on close")
            keep.setChecked(_keep_overlay)
            keep.toggled.connect(self.set_keep)
            options.addWidget(keep)
            layout.addLayout(options)
            self.status = QtWidgets.QLabel("Select controls, choose scope, then a type or colour.")
            self.status.setStyleSheet("color: #ddd; font-size: 11px;")
            self.status.setToolTip("Labels follow moved keys and disappear with deleted keys.\n"
                                   "Sync controls whether types change native breakdowns.\n"
                                   "Session options also apply to toolbar actions.")
            layout.addWidget(self.status)
            self.timer = QtCore.QTimer(self)
            self._revision = None
            self._polls = 0
            self.timer.timeout.connect(self.poll)
            self.timer.start(200)
            self.refresh()
            self.adjustSize()

        def describe_marks(self, pos):
            self.refresh()
            frame = self.controller.cmds.currentTime(q=True)
            styles = self.overlay.marks.get(frame, ()) if _marks_visible else self.controller.visible_marks().get(frame, ())
            names = {color: name for name, color in PALETTE}
            text = "\n".join("%s (%s)" % (kind, names[color]) for kind, color in sorted(styles))
            QtWidgets.QToolTip.showText(self.show_marks_checkbox.mapToGlobal(pos), text or "No marks here")

        def set_sync(self, enabled):
            global _sync_breakdowns
            _sync_breakdowns = enabled

        def set_keep(self, enabled):
            global _keep_overlay
            _keep_overlay = enabled

        def poll(self):
            if not _marks_visible:
                return
            self._polls += 1
            # Coalesce callback bursts. Periodic fallback for custom sliders.
            if self._polls >= 10 or self._revision != getattr(_tracker, "revision", None):
                self.refresh()

        def apply(self, checked=False, **options):
            try:
                count = self.controller.apply(self.scope.currentText(), **options)
                self.status.setStyleSheet("color: #a0dfaf; font-size: 11px;")
                if options.get("clear"):
                    self.status.setText("Cleared %d marks." % count if count else "No marks in this scope.")
                else:
                    self.status.setText("Updated %d curve keys." % count if count else "No keys in this scope.")
                if count:
                    selected = options.get("color") or TYPES.get(options.get("kind"), (None, None))[1]
                    for color, button in self.swatches.items():
                        border = "2px solid white" if color == selected else "1px solid #888"
                        button.setStyleSheet("background: %s; border: %s; border-radius: 3px;" % (color, border))
                self.refresh()
            except Exception as exc:
                self.status.setStyleSheet("color: #ff9999;")
                self.status.setText("Could not update ticks. See Script Editor.")
                self.controller.cmds.warning("Timeline Ticks: " + str(exc))
                self.refresh()

        def clear_all_marks(self, checked=False):
            try:
                if _tracker is not None:
                    _tracker.flush()
                if not _confirm_clear(self.controller.store):
                    return
                count = self.controller.store.clear_all()
                self.status.setStyleSheet("color: #a0dfaf; font-size: 11px;")
                self.status.setText("Cleared %d annotations across the scene. Undo supported." % count)
                self.refresh()
            except Exception as exc:
                self.status.setStyleSheet("color: #ff9999;")
                self.status.setText("Clear failed. See Script Editor.")
                self.controller.cmds.warning("Timeline Ticks: " + str(exc))

        def set_marks_visible(self, visible):
            _set_marks_visible(visible, create_overlay=False)
            self.refresh()

        def refresh(self):
            self._polls = 0
            self._revision = getattr(_tracker, "revision", None)
            try:
                self.overlay.setVisible(_marks_visible)
                previous = self.show_marks_checkbox.blockSignals(True)
                self.show_marks_checkbox.setChecked(_marks_visible)
                self.show_marks_checkbox.blockSignals(previous)
                if not _marks_visible:
                    return
                cmds = self.controller.cmds
                # No scene writes or undo changes in this refresh path.
                marks = self.controller.visible_marks()
                frame_range = (cmds.playbackOptions(q=True, minTime=True),
                               cmds.playbackOptions(q=True, maxTime=True))
                state = (marks, frame_range)
                if state != self._last_state:
                    self.overlay.marks, self.overlay.frame_range = state
                    self.overlay.update()
                    self._last_state = state
                self._last_error = None
            except Exception as exc:
                # Never leave misleading ticks from another scene on screen.
                self._last_state = None
                self.overlay.marks = {}
                self.overlay.update()
                if str(exc) != self._last_error:
                    self.controller.cmds.warning("Timeline Ticks: " + str(exc))
                    self._last_error = str(exc)

        def closeEvent(self, event):
            if _keep_overlay and _window is self:
                event.ignore()
                self.hide()
                return
            self.timer.stop()
            self.overlay.close()
            self.overlay.deleteLater()
            super().closeEvent(event)

    return TickBar, QtWidgets, shiboken


def _quick_apply(**options):
    """Toolbar/menu action without opening the floating settings bar."""
    global _window
    window = _active_window()
    if window is None:
        window = show()
        window.hide()  # Keep the transparent overlay and refresh active.
    controller = window.controller
    scope = ("Highlighted range" if controller.cmds.timeControl(
        controller.slider, q=True, rangeVisible=True) else "Current frame")
    count = controller.apply(scope, **options)
    window.refresh()
    if not count:
        missing = "marks" if options.get("clear") else "existing keys"
        controller.cmds.warning("Timeline Ticks: no %s on visible curves in %s" % (missing, scope.lower()))
    return count


def apply_yellow():
    return _quick_apply(color="#f5cf58")


def apply_red():
    return _quick_apply(color="#ef6464")


def apply_blue():
    return _quick_apply(color="#60a5fa")


def mark_key():
    return _quick_apply(kind="Key")


def mark_extreme():
    return _quick_apply(kind="Extreme")


def mark_breakdown():
    return _quick_apply(kind="Breakdown")


def mark_secondary_breakdown():
    return _quick_apply(kind="Secondary Breakdown")


def apply_green():
    return _quick_apply(color="#78cc95")


def apply_violet():
    return _quick_apply(color="#b896ff")


def apply_orange():
    return _quick_apply(color="#ff994d")


def apply_cyan():
    return _quick_apply(color="#45e1e1")


def apply_pink():
    return _quick_apply(color="#ff85bd")


def mark_inbetween():
    return _quick_apply(kind="Inbetween")


def clear_ticks():
    return _quick_apply(clear=True)


def merge_stores(apply=False):
    """Inspect duplicate local stores. Explicit opt-in keeps source data as backups."""
    import maya.cmds as cmds
    if _tracker is not None:
        _tracker.flush()
    store = SceneStore(cmds)
    nodes = store.nodes()
    merged, counts = {}, {}
    for node in nodes:
        marks = decode(cmds.getAttr(node + "." + ATTR))
        counts[node] = len(marks)
        for key, mark in marks.items():
            if key in merged and merged[key] != mark:
                raise ValueError("Conflicting Timeline Ticks annotations for " + key)
            merged[key] = mark
    if not apply or len(nodes) < 2:
        return counts
    backup = ATTR + "Backup"
    for node in nodes:
        if (cmds.referenceQuery(node, isNodeReferenced=True) or cmds.lockNode(node, q=True, lock=True)[0]
                or not cmds.getAttr(node + "." + ATTR, settable=True)
                or cmds.objExists(node + "." + backup)):
            raise ValueError("Cannot safely merge Timeline Ticks store " + node)
    renamed = []
    cmds.undoInfo(openChunk=True, chunkName="Merge Timeline Ticks")
    try:
        for node in nodes[1:]:
            cmds.renameAttr(node + "." + ATTR, backup)
            renamed.append(node)
        store.write(merged)
    except Exception:
        for node in reversed(renamed):
            cmds.renameAttr(node + "." + backup, ATTR)
        raise
    finally:
        cmds.undoInfo(closeChunk=True)
    start_tracking().capture()
    return counts


def _confirm_clear(store):
    count = len(store.read())
    return not count or store.cmds.about(batch=True) or store.cmds.confirmDialog(
        title="Clear All Marks", message="Clear all %d annotations in this scene?" % count,
        button=["Clear", "Cancel"], defaultButton="Cancel", cancelButton="Cancel",
        dismissString="Cancel") == "Clear"


def clear_all_marks():
    """Clear all scene annotations; preserve keyframes and breakdown flags."""
    import maya.cmds as cmds
    if _tracker is not None:
        _tracker.flush()
    store = SceneStore(cmds)
    if not _confirm_clear(store):
        return 0
    count = store.clear_all()
    window = _active_window()
    if window is not None:
        window.refresh()
    return count


def _set_marks_visible(visible, create_overlay=True):
    global _marks_visible
    _marks_visible = bool(visible)
    window = _active_window()
    if _marks_visible and create_overlay and window is None:
        window = show()
        window.hide()  # Show marks without opening the settings window.
    elif window is not None:
        window.refresh()
    return _marks_visible


def hide_marks():
    return _set_marks_visible(False)


def show_marks():
    return _set_marks_visible(True)


def toggle_marks():
    return _set_marks_visible(not _marks_visible)


def _active_window():
    global _window
    if _window is not None:
        try:
            return _window if _window.timer.isActive() else None
        except RuntimeError:
            _window = None  # Maya may have destroyed its parent workspace.
    return None


def _close_window(now=False):
    """Close the bar and its overlay.

    ``now`` destroys the Qt objects immediately instead of with deleteLater.
    Maya stops running Qt's event loop once it starts quitting, so a
    deleteLater never happens then: the overlay and its event filter on
    Maya's Time Slider survived until Python shut down, and PySide's exit
    clean-up crashed Maya in shiboken6.abi3.dll.
    """
    global _window
    window, _window = _window, None
    if window is None:
        return
    try:
        window.timer.stop()
        overlay = getattr(window, "overlay", None)
        if overlay is not None:
            timeline = overlay.parentWidget()
            if timeline is not None:
                timeline.removeEventFilter(overlay)
        window.close()
        if not now:
            window.deleteLater()
            return
        _QtWidgets, shiboken = _ui_classes()[1:]
        for obj in (overlay, window):
            if obj is not None and shiboken.isValid(obj):
                shiboken.delete(obj)
    except RuntimeError:
        pass  # The Maya workspace already destroyed the Qt object.


def start_tracking():
    """Track even hidden/unselected curves, independently of the floating UI."""
    global _tracker
    if _tracker is None:
        import maya.cmds as cmds
        from timeline_ticks_tracking import KeyTracker
        tracker = KeyTracker(SceneStore(cmds), cmds)
        tracker.start()
        _tracker = tracker
    return _tracker


def shutdown():
    """Release every Maya callback and Qt object this tool created.

    Called before Reload Scripts purges the module and when Maya quits, so
    nothing Python-owned is left for the interpreter's exit clean-up.
    """
    global _window, _tracker
    tracker, _tracker = _tracker, None
    if tracker is not None:
        try:
            tracker.stop()
        except Exception:
            pass
    _close_window(now=True)


def show():
    """Open one compact bar, parented to Maya; no scene scripts installed."""
    global _window
    import maya.cmds as cmds
    import maya.mel as mel
    import maya.api.OpenMaya as om
    from maya.OpenMayaUI import MQtUtil

    if cmds.about(batch=True):
        raise RuntimeError("Timeline Ticks requires interactive Maya")
    start_tracking()
    _close_window()
    TickBar, QtWidgets, shiboken = _ui_classes()
    slider = mel.eval("$atkTicksSlider = $gPlayBackSlider")
    ptr = MQtUtil.findControl(slider)
    if not ptr:
        raise RuntimeError("Show Maya's Time Slider before opening Timeline Ticks")
    parent = shiboken.wrapInstance(int(MQtUtil.mainWindow()), QtWidgets.QWidget)
    timeline = shiboken.wrapInstance(int(ptr), QtWidgets.QWidget)
    seconds = lambda frame: om.MTime(frame, om.MTime.uiUnit()).asUnits(om.MTime.kSeconds)
    _window = TickBar(parent, timeline, Controller(cmds, slider, seconds))
    _window.show()
    _window.raise_()
    return _window
