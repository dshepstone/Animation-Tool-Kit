"""Run with mayapy. Uses real Maya curves/storage/undo and real offscreen Qt."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "animation tool kit scripts/Timeline_Ticks_1_0_0"))
import timeline_ticks as ticks
TickBar, QtWidgets, shiboken = ticks._ui_classes()
# Create a QApplication before standalone can create a QCoreApplication.
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds
import maya.api.OpenMaya as om


class SliderCommands:
    """Only interactive timeControl is substituted in standalone Maya."""
    def __getattr__(self, name):
        return getattr(cmds, name)

    def timeControl(self, slider, **flags):
        if flags.get("animCurveNames"):
            return cmds.keyframe("tickTest", q=True, name=True) or []
        if flags.get("rangeVisible"):
            return True
        if flags.get("rangeArray"):
            return [1, 12]


def main():
    cmds.file(new=True, force=True)
    cmds.undoInfo(state=True)
    cmds.createNode("transform", name="tickTest")
    for frame in (1, 5, 10.5, 12):
        cmds.setKeyframe("tickTest", attribute="translateX", time=frame, value=frame)
    cmds.currentTime(5)
    c = ticks.Controller(SliderCommands(), "slider",
                         lambda frame: om.MTime(frame, om.MTime.uiUnit()).asUnits(om.MTime.kSeconds))
    curve = c.curves()[0]
    assert c.apply("Current frame", kind="Breakdown") == 1
    assert not cmds.keyframe(curve, q=True, breakdown=True)
    assert c.store.read()[c.identity(curve, 5)]["kind"] == "Breakdown"
    assert len(c.store.read()) == 1
    cmds.undo()
    assert c.store.read() == {}
    assert not cmds.keyframe(curve, q=True, time=(5, 5), breakdown=True)
    cmds.redo()
    assert len(c.store.read()) == 1
    # Mix one animator-created native breakdown with ordinary keys.
    cmds.keyframe(curve, edit=True, time=(10.5, 10.5), breakdown=True)
    for kind in ("Breakdown", "Secondary Breakdown", "Key", "Inbetween", "Extreme"):
        assert c.apply("Highlighted range", kind=kind) == 3
        assert cmds.keyframe(curve, q=True, breakdown=True) == [10.5]
        assert cmds.keyframe(curve, q=True, timeChange=True) == [1, 5, 10.5, 12]
        assert all(mark["kind"] == kind for mark in c.store.read().values())
    c.apply("Current frame", color="#60a5fa")
    identity = c.identity(curve, 5)
    assert c.store.read()[identity] == {"kind": "Extreme", "color": "#60a5fa"}
    count = cmds.keyframe(curve, q=True, keyframeCount=True)
    with tempfile.TemporaryDirectory(prefix="atk_ticks_") as folder:
        scene = str(Path(folder) / "ticks.ma")
        cmds.file(rename=scene)
        cmds.file(save=True, type="mayaAscii")
        before = c.store.read()
        cmds.file(new=True, force=True)
        cmds.file(scene, open=True, force=True)
        assert c.store.read() == before
        assert cmds.keyframe(curve, q=True, keyframeCount=True) == count
    cmds.currentUnit(time="ntsc")
    assert len(c.visible_marks()) == 3, "Changing FPS lost annotation identities"
    cmds.currentUnit(time="film")
    cmds.currentTime(5)
    assert c.apply("Current frame", clear=True) == 1
    assert identity not in c.store.read()
    cmds.undo()
    assert identity in c.store.read()
    print("PASS: visual labels preserve native breakdowns and regular keys, undo/redo, subframes, save/reopen, FPS, clear")

    TickBar, QtWidgets, shiboken = ticks._ui_classes()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    try:
        from PySide6 import QtGui
    except ImportError:
        from PySide2 import QtGui
    # Standalone Maya may not populate Qt's system font database.
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/segoeui.ttf"
    if font_path.exists():
        QtGui.QFontDatabase.addApplicationFont(str(font_path))
        app.setFont(QtGui.QFont("Segoe UI", 9))
    app.setStyle("Fusion")
    palette = app.palette()
    palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#303030"))
    palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#dedede"))
    palette.setColor(QtGui.QPalette.Button, QtGui.QColor("#454545"))
    palette.setColor(QtGui.QPalette.ButtonText, QtGui.QColor("#dedede"))
    palette.setColor(QtGui.QPalette.Base, QtGui.QColor("#292929"))
    palette.setColor(QtGui.QPalette.Text, QtGui.QColor("#dedede"))
    app.setPalette(palette)
    parent = QtWidgets.QWidget()
    parent.resize(720, 90)
    timeline = QtWidgets.QWidget(parent)
    timeline.setGeometry(0, 30, 720, 56)
    cmds.playbackOptions(minTime=1, maxTime=24)
    bar = TickBar(parent, timeline, c)
    parent.show()
    bar.show()
    app.processEvents()
    # Exercise a real Qt click and transparent tick rendering.
    next(b for b in bar.findChildren(QtWidgets.QPushButton) if b.text() == "Key").click()
    app.processEvents()
    assert c.store.read()[identity]["kind"] == "Key"
    assert bar.overlay.marks
    with patch.object(c, "visible_marks", side_effect=RuntimeError("temporary failure")):
        bar.refresh()
        assert not bar.overlay.marks
    bar.refresh()
    assert bar.overlay.marks
    image = bar.overlay.grab().toImage()
    tick_x = round(ticks.frame_x(5, 1, 24, bar.overlay.width()))
    assert image.pixelColor(tick_x, 20).name() == "#ef6464"
    old_centre_x = round(4.5 * bar.overlay.width() / 24)
    assert image.pixelColor(old_centre_x, 20).name() != "#ef6464"
    # Mixed classifications share the same x coordinate on the native tick.
    bar.overlay.marks = {5: {("Key", "#ef6464"), ("Extreme", "#f5cf58")}}
    mixed = bar.overlay.grab().toImage()
    assert mixed.pixelColor(tick_x, 10).name() == "#f5cf58"
    assert mixed.pixelColor(tick_x, bar.overlay.height() - 10).name() == "#ef6464"
    bar.refresh()
    timeline.resize(900, 60)
    app.processEvents()
    assert bar.overlay.size() == timeline.size()
    if len(sys.argv) > 1:
        assert bar.grab().save(sys.argv[1])
    ticks._window = bar
    tracker = ticks.start_tracking()
    modal = QtWidgets.QDialog(parent)
    modal.setModal(True)
    modal.show()
    app.processEvents()
    with patch.object(c, "visible_marks") as scan:
        bar._polls = 10
        bar.poll()
        scan.assert_not_called()
        modal.close()
        app.processEvents()
        with patch.object(tracker, "suspended", True):
            bar.poll()
            scan.assert_not_called()
    bar.poll()
    assert bar._polls == 0
    before_marks = c.store.read()
    ticks.hide_marks()
    assert bar.overlay.isHidden() and not bar.show_marks_checkbox.isChecked()
    assert bar.timer.isActive() and tracker.callbacks
    assert c.store.read() == before_marks
    cmds.keyframe(curve, edit=True, time=(5, 5), timeChange=6)
    tracker.flush()
    ticks.show_marks()
    assert not bar.overlay.isHidden() and bar.show_marks_checkbox.isChecked()
    assert 6 in bar.overlay.marks and 5 not in bar.overlay.marks
    bar.show_marks_checkbox.setChecked(False)
    assert bar.overlay.isHidden()
    bar.show_marks_checkbox.setChecked(True)
    assert not bar.overlay.isHidden()
    with patch.object(ticks, "_confirm_clear", return_value=True):
        next(b for b in bar.findChildren(QtWidgets.QPushButton) if b.text() == "Clear All Marks").click()
    assert c.store.read() == {} and bar.overlay.marks == {}
    cmds.undo()
    bar.refresh()
    assert 6 in bar.overlay.marks
    before_close = c.store.read()
    bar.close()
    app.processEvents()
    assert not bar.isVisible() and bar.overlay.isVisible()
    assert ticks._active_window() is bar and c.store.read() == before_close
    cmds.keyframe(curve, edit=True, time=(6, 6), timeChange=7)
    tracker.flush()
    bar.poll()
    assert 7 in bar.overlay.marks and 6 not in bar.overlay.marks
    x = round(ticks.frame_x(7, 1, 24, bar.overlay.width()))
    assert bar.overlay.grab().toImage().pixelColor(x, 20).name() == "#ef6464"
    assert ticks.clear_all_marks() > 0
    assert not bar.overlay.marks and not bar.isVisible()
    ticks._close_window()
    assert not bar.timer.isActive() and not bar.overlay.isVisible()
    app.processEvents()
    print("PASS: colours persist and move after close, clear works, shutdown stops refresh")

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from atk_toolbar import atk_toolbar as toolbar
    tool = next(t for t in toolbar.atk_loader.TOOL_REGISTRY if t["id"] == "timeline_ticks")
    widget = toolbar.ATKToolbarWidget.__new__(toolbar.ATKToolbarWidget)
    QtWidgets.QWidget.__init__(widget)
    with patch.object(toolbar.atk_loader, "is_tool_installed", return_value=True), \
            patch.object(toolbar.atk_loader, "launch_tool_fn") as launch:
        palette_widget = widget._make_tool_btn(tool, 28, True)
        buttons = [palette_widget.findChild(QtWidgets.QToolButton, "timeline_ticks_" + name.lower())
                   for name, _, _ in tool["palette_colors"]]
        assert len(buttons) == 3
        assert palette_widget.width() == 36 and palette_widget.height() == 36
        for button, (_, _, function) in zip(buttons, tool["palette_colors"]):
            button.click()
            launch.assert_called_with("timeline_ticks", function)
        layout = QtWidgets.QHBoxLayout(widget)
        layout.addWidget(palette_widget)
        widget.show()
        app.processEvents()
        if len(sys.argv) > 1:
            assert palette_widget.grab().save(str(Path(sys.argv[1]).with_name("timeline_ticks_main_bar.png")))
        arrow = palette_widget.findChild(QtWidgets.QToolButton, "timeline_ticks_menu")
        assert arrow.popupMode() == QtWidgets.QToolButton.InstantPopup
        actions = {a.text(): a for a in arrow.menu().actions()}
        for label in ("Colour Yellow", "Colour Red", "Colour Blue", "Mark as Key", "Mark as Extreme",
                      "Mark as Breakdown", "Mark as Secondary Breakdown", "Colour Cyan", "Mark as Inbetween", "Clear Tick Annotations",
                      "Clear All Marks", "Hide Coloured Marks", "Show Coloured Marks"):
            assert label in actions
        actions["Colour Blue"].trigger()
        launch.assert_called_with("timeline_ticks", "apply_blue")
    only_ticks = toolbar.atk_layout.default_settings(toolbar.atk_loader.TOOL_REGISTRY)
    only_ticks["hidden"] = [t["id"] for t in toolbar.atk_loader.TOOL_REGISTRY if t is not tool]
    with patch.object(toolbar.atk_loader, "get_layout_settings", return_value=only_ticks):
        assert toolbar._count_layout_items()[0] == 4  # one palette slot, gear, search, logo
    # Rebuild the same slot at each supported icon size (also used vertically).
    for size in (24, 32, 48):
        small = widget._make_tool_btn(tool, size, True)
        assert small.width() == size + 8 and small.height() == size + 8
    widget.close()
    print("PASS: single-slot three-colour palette, click dispatch, menu, sizes and layout count")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        raise
    finally:
        ticks.shutdown()
        maya.standalone.uninitialize()
