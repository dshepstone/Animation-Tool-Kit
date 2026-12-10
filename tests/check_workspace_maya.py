"""The Workspace window and two-row Full layout inside Maya (mayapy; CI has no Maya).

    set MAYA_APP_DIR=%TEMP%\\atk_maya_app
    "C:\\Program Files\\Autodesk\\Maya2027\\bin\\mayapy.exe" tests/check_workspace_maya.py

Works with Maya 2025, 2026 and 2027. The toolbar package is copied into a
throwaway scripts folder and run with Maya's real optionVars, icons and Qt:
the new-install Full bar on two rows, the Workspace window's placement,
arrangement and contents controls, switching, New / Rename / Delete,
Restore Defaults, Export / Import, persistence through the real optionVar,
broken stored data, the gear menu and ATK Search entries. The ATK optionVars
it touches are saved first and put back at the end. Prints PASS or stops at
the first failed check with an AssertionError.

mayapy has no main window, so docking itself (workspaceControl) is not run
here; check each dock position by hand from the window's Placement grid.
"""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtWidgets
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
import maya.standalone
maya.standalone.initialize(name="python")
from maya import cmds

STEPS = []
SAVED = {}


def step(text):
    STEPS.append(text)
    print("  ok: " + text)


def _atk_vars():
    return [v for v in (cmds.optionVar(list=True) or []) if v.startswith("atk_")]


def backup_vars():
    for name in _atk_vars():
        SAVED[name] = cmds.optionVar(q=name)


def restore_vars():
    for name in _atk_vars():
        cmds.optionVar(remove=name)
    for name, value in SAVED.items():
        if isinstance(value, str):
            cmds.optionVar(sv=(name, value))
        elif isinstance(value, float):
            cmds.optionVar(fv=(name, value))
        elif isinstance(value, int):
            cmds.optionVar(iv=(name, value))


def clear_vars():
    for name in _atk_vars():
        cmds.optionVar(remove=name)


def main():
    backup_vars()
    clear_vars()
    scratch = ROOT / "work"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(scratch)) as temp:
        scripts = Path(temp) / "scripts"
        icons = Path(temp) / "icons"
        scripts.mkdir()
        icons.mkdir()
        shutil.copytree(ROOT / "atk_toolbar", scripts / "atk_toolbar",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        sys.path.insert(0, str(scripts))
        original_internal = cmds.internalVar

        def internal(**kwargs):
            if kwargs.get("userScriptDir"):
                return str(scripts) + os.sep
            if kwargs.get("userBitmapsDir"):
                return str(icons) + os.sep
            if kwargs.get("userPrefDir"):
                return str(temp) + os.sep
            return original_internal(**kwargs)

        with patch.object(cmds, "internalVar", side_effect=internal):
            run_checks(temp)
    print("PASS: Workspace window in Maya %s (%d checks)"
          % (cmds.about(version=True), len(STEPS)))


def names(w):
    return [w._list.item(i).text() for i in range(w._list.count())]


def select(w, name):
    for i in range(w._list.count()):
        if w._list.item(i).data(QtCore.Qt.UserRole) == name:
            w._list.setCurrentRow(i)
            app.processEvents()
            return
    raise AssertionError(name)


def tree_item(w, *key):
    it = QtWidgets.QTreeWidgetItemIterator(w._tree)
    while it.value():
        if it.value().data(0, QtCore.Qt.UserRole) == key:
            return it.value()
        it += 1
    raise AssertionError(key)


def toolbar(atk_toolbar):
    cmds.optionVar(sv=("atk_toolbar_orientation", "horizontal"))
    with patch.object(atk_toolbar.ATKToolbarWidget, "_add_inbetweener_slider"), \
            patch.object(atk_toolbar, "_show_frame_stepper", return_value=False):
        bar = atk_toolbar.ATKToolbarWidget()
    return bar


def run_checks(temp):
    from atk_toolbar import atk_loader, atk_toolbar, atk_workspace, atk_workspace_ui, atk_search
    registry = atk_loader.TOOL_REGISTRY

    # 1. A new install: Full on two rows, breaking between groups.
    bar = toolbar(atk_toolbar)
    plan = bar._plan
    assert plan.preset == "full" and len(plan.lines) == 2, plan.lines
    tools = [i.id for line in plan.lines for i in line if i.kind == "tool"]
    assert tools == [t["id"] for t in registry], tools
    assert plan.lines[0][-1].group != plan.lines[1][0].group
    one = dict(atk_loader.get_layout_settings(), lines=1)
    atk_loader.save_layout_settings(one)
    wide = atk_toolbar._calc_content_width()
    atk_loader.save_layout_settings(dict(one, lines=2))
    assert atk_toolbar._calc_content_width() < wide * 0.7
    bar.close()
    step("new-install Full bar: two rows in group order, much shorter than one row")

    # 2. The window opens on Full with every dock position and a close button.
    w = atk_workspace_ui.show()
    app.processEvents()
    assert w.isVisible() and names(w) == ["Full", "Compact", "Minimal"], names(w)
    assert not (w.windowFlags() & QtCore.Qt.WindowContextHelpButtonHint)
    assert w.windowFlags() & QtCore.Qt.WindowCloseButtonHint or \
        w.windowFlags() & QtCore.Qt.WindowSystemMenuHint
    assert set(w._dock_buttons) == set(atk_workspace.DOCK_POSITIONS)
    assert w._dock_buttons["above_timeline"].isChecked()
    assert atk_workspace_ui.show() is w
    step("window opens on Full with all 11 dock positions; show() reuses it")

    # 3. Placement and arrangement are live and mark the built-in.
    w._dock_buttons["below_status_line"].click()
    assert cmds.optionVar(q="atk_toolbar_dock_position") == "below_status_line"
    w._dock_buttons["right"].click()
    assert cmds.optionVar(q="atk_toolbar_orientation") == "vertical"
    assert w._rows_label.text() == "Columns" and "Full *" in names(w)
    w._dock_buttons["above_timeline"].click()
    w._rows.buttons[1].click()
    w._icons.buttons[32].click()
    w._align.buttons["end"].click()
    w._style.setCurrentIndex(w._style.findData("custom"))
    s = atk_loader.get_layout_settings()
    assert (s["lines"], s["preset"]) == (1, "custom"), s
    assert cmds.optionVar(q="atk_toolbar_icon_size") == 32
    assert cmds.optionVar(q="atk_toolbar_icon_alignment") == "right"
    app.processEvents()      # the deferred toolbar refresh runs without a toolbar
    step("placement, rows, icons, alignment and style write the real optionVars")

    # 4. Contents: groups, tools and action buttons.
    tool = next(t for t in registry if t.get("variants"))
    tree_item(w, "group", "pipeline").setCheckState(0, QtCore.Qt.Unchecked)
    tree_item(w, "tool", tool["id"]).setCheckState(1, QtCore.Qt.Checked)
    last = tool["variants"][-1]
    tree_item(w, "variant", tool["id"], last["id"]).setCheckState(0, QtCore.Qt.Unchecked)
    s = atk_loader.get_layout_settings()
    assert s["hidden_groups"] == ["pipeline"] and s["expanded"][tool["id"]]
    assert last["id"] in s["hidden_variants"][tool["id"]]
    bar = toolbar(atk_toolbar)
    shown = set(bar._button_map)
    assert not any(t["id"] in shown for t in registry if t["group"] == "pipeline")
    assert tool["id"] in shown
    bar.close()
    w._show_everything()
    step("contents tree hides a group, opens a tool out, hides one of its buttons")

    # 5. Switching keeps each workspace's own setup.
    select(w, "Compact")
    assert atk_loader.get_layout_settings()["preset"] == "grouped"
    select(w, "Full")
    s = atk_loader.get_layout_settings()
    assert s["preset"] == "custom" and s["lines"] == 1, s
    atk_toolbar.ATKToolbarWidget._settings_context_menu   # exists
    menu = QtWidgets.QMenu()
    bar = toolbar(atk_toolbar)
    sub = bar._add_workspaces_menu(menu)
    labels = [a.text() for a in sub.actions() if a.text()]
    assert labels[:3] == ["Full *", "Compact", "Minimal"], labels
    bar.close()
    atk_workspace_ui.activate("Minimal")
    assert atk_loader.get_layout_settings()["preset"] == "most_used"
    assert w._list.currentItem().text() == "Minimal"
    step("switching in the window and from the gear menu's Workspaces submenu")

    # 6. New, Rename, Delete, Restore Defaults.
    assert w._new_workspace("Blocking") and w._list.currentItem().text() == "Blocking"
    assert w._rename_workspace("Polish") and "Polish" in names(w)
    assert w._delete_workspace(confirm=False) and "Polish" not in names(w)
    select(w, "Full")
    assert w._restore_defaults("all") and names(w)[0] == "Full"
    assert atk_loader.get_layout_settings()["preset"] == "full"
    step("New, Rename, Delete and Restore Defaults")

    # 7. Export and import through real files.
    w._dock_buttons["below_shelf"].click()
    w._new_workspace("Shared")
    path = os.path.join(temp, "shared" + atk_workspace.EXPORT_EXT)
    assert w._export_workspace(path)
    assert w._import_workspace(path) and w._list.currentItem().text() == "Shared 2"
    assert w._dock_buttons["below_shelf"].isChecked()
    bad = os.path.join(temp, "bad.json")
    with open(bad, "w") as handle:
        handle.write("{nope")
    with patch.object(w, "_warn") as warn:
        assert not w._import_workspace(bad) and warn.called
    step("export and import a workspace file; a broken file is refused")

    # 8. Persistence: a fresh window reads the real optionVar back.
    w.close()
    raw = cmds.optionVar(q=atk_workspace_ui.OPT_WORKSPACES)
    assert json.loads(raw)["active"] == "Shared 2"
    atk_workspace_ui._window = None
    w2 = atk_workspace_ui.show()
    assert w2 is not w and w2._list.currentItem().text() == "Shared 2"
    w2.close()
    cmds.optionVar(sv=(atk_workspace_ui.OPT_WORKSPACES, "{broken"))
    store = atk_workspace_ui.load_store()
    assert atk_workspace.names(store) == list(atk_workspace.BUILTIN_NAMES)
    step("workspaces persist in the optionVar; broken data falls back to defaults")

    # 9. ATK Search lists and opens it.
    entry = atk_search.find("atk:workspace")
    assert entry is not None and entry["label"] == "ATK Workspace"
    atk_workspace_ui._window = None
    atk_search.run("atk:workspace", remember=False)
    assert atk_workspace_ui._window is not None and atk_workspace_ui._window.isVisible()
    atk_workspace_ui.close()
    step("ATK Search lists ATK Workspace and opens the window")


try:
    main()
finally:
    try:
        restore_vars()
    finally:
        maya.standalone.uninitialize()
