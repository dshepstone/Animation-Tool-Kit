"""Build the real toolbar widget offscreen in every layout (PySide6, fake Maya).

Maya is replaced by small in-memory stand-ins for ``maya.cmds``,
``maya.mel`` and ``maya.OpenMayaUI``, so the toolbar package imports and
``ATKToolbarWidget`` renders the layout engine's plan with real Qt widgets.
"""
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

try:
    from PySide6 import QtCore, QtWidgets
    import shiboken6 as shiboken
except ImportError:  # pragma: no cover
    QtWidgets = None


def QtTestClick(widget, pos):
    """Left-click a widget at a point (press + release)."""
    from PySide6 import QtTest
    QtTest.QTest.mouseClick(widget, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, pos)


def _gone(widget):
    """True once a popup is closed (it deletes itself)."""
    return widget is None or not shiboken.isValid(widget) or not widget.isVisible()


class FakeCmds(types.ModuleType):
    """The few maya.cmds calls the toolbar makes, backed by a dict."""

    def __init__(self, temp_dir):
        super(FakeCmds, self).__init__("maya.cmds")
        self.vars = {}
        self.temp_dir = temp_dir
        self.warnings = []

    def optionVar(self, *args, **kw):
        if "exists" in kw:
            return kw["exists"] in self.vars
        if "q" in kw:
            return self.vars.get(kw["q"], 0)
        for flag in ("sv", "iv", "fv"):
            if flag in kw:
                key, value = kw[flag]
                self.vars[key] = value
                return None
        if "remove" in kw:
            self.vars.pop(kw["remove"], None)
        return None

    def internalVar(self, **kw):
        return self.temp_dir + os.sep

    def warning(self, msg):
        self.warnings.append(msg)

    def workspaceControl(self, *args, **kw):
        if kw.get("exists"):
            return False
        if kw.get("q"):
            return True if kw.get("floating") else 0
        return None

    def workspaceControlState(self, *args, **kw):
        return False

    def pluginInfo(self, *args, **kw):
        return False

    def loadPlugin(self, *args, **kw):
        return None

    def scriptJob(self, *args, **kw):
        return []

    def inViewMessage(self, *args, **kw):
        return None

    def __getattr__(self, name):
        return lambda *a, **k: None


def _install_fake_maya(temp_dir):
    cmds = FakeCmds(temp_dir)
    maya = types.ModuleType("maya")
    mel = types.ModuleType("maya.mel")
    mel.eval = lambda *a, **k: ""
    omui = types.ModuleType("maya.OpenMayaUI")
    omui.MQtUtil = types.SimpleNamespace(mainWindow=lambda: None,
                                         findControl=lambda name: None)
    maya.cmds, maya.mel, maya.OpenMayaUI = cmds, mel, omui
    modules = {"maya": maya, "maya.cmds": cmds, "maya.mel": mel, "maya.OpenMayaUI": omui}
    return cmds, modules


class _FakeMayaCase(unittest.TestCase):
    """Imports the toolbar package against the fake Maya modules."""

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.temp = tempfile.TemporaryDirectory()
        cls.cmds, fakes = _install_fake_maya(cls.temp.name)
        cls.saved = {n: sys.modules.get(n) for n in list(fakes) + ["atk_toolbar"]}
        for name in [n for n in sys.modules if n == "atk_toolbar" or n.startswith("atk_toolbar.")]:
            del sys.modules[name]
        sys.modules.update(fakes)
        sys.path.insert(0, str(ROOT))
        cls.tb = importlib.import_module("atk_toolbar.atk_toolbar")
        cls.loader = cls.tb.atk_loader
        cls.layout = cls.tb.atk_layout
        cls.registry = cls.loader.TOOL_REGISTRY
        cls.patches = [
            mock.patch.object(cls.loader, "start_tool_services", lambda: None),
            mock.patch.object(cls.loader, "is_tool_installed",
                              lambda tid: tid not in ("inbetweener", "add_remove")),
        ]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()
        sys.path.remove(str(ROOT))
        for name in [n for n in sys.modules if n == "atk_toolbar" or n.startswith("atk_toolbar.")]:
            del sys.modules[name]
        for name, module in cls.saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        cls.temp.cleanup()

    def setUp(self):
        self.cmds.vars.clear()
        self.cmds.warnings[:] = []
        self.widgets = []

    def tearDown(self):
        for w in self.widgets:
            w.close()
            w.deleteLater()
        self.app.processEvents()

    # -- helpers ----------------------------------------------------------
    def configure(self, orientation="horizontal", icon_size=32, **layout):
        # The geometry checks below are written for Medium (32 px) icons.
        self.cmds.vars["atk_toolbar_orientation"] = orientation
        self.cmds.vars["atk_toolbar_icon_size"] = icon_size
        settings = self.layout.default_settings(self.registry, self.loader.GROUP_ORDER)
        settings.update(layout)
        self.loader.save_layout_settings(settings)

    def build(self, orientation="horizontal", **layout):
        self.configure(orientation, **layout)
        w = self.tb.ATKToolbarWidget()
        self.widgets.append(w)
        w.show()
        self.app.processEvents()
        return w

    def tool_buttons(self, w):
        return dict(w._button_map)

    def lines_block(self, w):
        return w.findChild(QtWidgets.QWidget, "atk_tool_lines")



@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class ToolbarLayoutWidgetTests(_FakeMayaCase):
    def test_full_default_shows_every_tool_like_1_1_16(self):
        self.cmds.vars["atk_toolbar_orientation"] = "horizontal"
        w = self.tb.ATKToolbarWidget()   # no layout data stored at all
        self.widgets.append(w)
        self.assertEqual(list(w._button_map), [t["id"] for t in self.registry])
        self.assertEqual(w._fold_buttons, {})
        self.assertEqual(w._plan.preset, "full")
        # A fresh install starts with Small (24 px) icons.
        self.assertEqual(w._plan.icon_size, 24)
        self.assertEqual(w.findChild(QtWidgets.QToolButton, "atk_tool_anim_snap").width(), 32)

    def test_every_preset_builds_on_both_orientations_and_line_counts(self):
        for orientation in ("horizontal", "vertical"):
            for preset in self.layout.PRESETS:
                for lines in (1, 2, 3):
                    for expert in (False, True):
                        with self.subTest(o=orientation, p=preset, n=lines, e=expert):
                            w = self.build(orientation, preset=preset, lines=lines,
                                           expert=expert, most_used_count=5)
                            shown = set(w._button_map)
                            folded = set()
                            for item_id, btn in w._fold_buttons.items():
                                self.assertTrue(btn.isVisible())
                            for line in w._plan.lines:
                                for item in line:
                                    folded.update(item.tools)
                            all_ids = {t["id"] for t in self.registry}
                            self.assertEqual(shown | folded, all_ids)
                            block = self.lines_block(w)
                            self.assertEqual(block.layout().count(), len(w._plan.lines))
                            if expert:
                                self.assertEqual(w._plan.icon_size, 24)

    def test_rows_make_the_horizontal_bar_taller(self):
        heights = []
        for lines in (1, 2, 3):
            self.configure("horizontal", lines=lines)
            heights.append(self.tb._horizontal_bar_height())
        self.assertEqual(heights, [44, 86, 128])
        w = self.build("horizontal", lines=3)
        self.assertEqual(w.maximumHeight(), 128)

    def test_columns_make_the_vertical_bar_wider(self):
        widths = []
        for lines in (1, 2):
            self.configure("vertical", lines=lines)
            widths.append(self.tb._vertical_bar_width())
        self.assertEqual(widths[1] - widths[0], 42)
        w = self.build("vertical", lines=2)
        self.assertEqual(w.width(), widths[1])

    def test_fewer_tools_make_a_shorter_bar(self):
        self.configure("horizontal")
        full = self.tb._calc_content_width()
        self.configure("horizontal", preset="most_used", most_used_count=5)
        most = self.tb._calc_content_width()
        self.configure("horizontal", preset="grouped", expert=True)
        grouped = self.tb._calc_content_width()
        self.assertLess(most, full / 2)
        self.assertLess(grouped, most)

    def test_measured_width_matches_the_built_widget(self):
        for preset in self.layout.PRESETS:
            with self.subTest(preset=preset):
                w = self.build("horizontal", preset=preset, most_used_count=6)
                hint = self.lines_block(w).sizeHint().width()
                along, _ = self.layout.measure(w._plan, self.tb._extra_slots(),
                                               self.tb._fold_label_px(w._plan, "horizontal"))
                self.assertEqual(hint, along)

    def test_grouped_popup_holds_the_group_tools_with_their_actions(self):
        w = self.build("horizontal", preset="grouped")
        btn = w._fold_buttons["group:viewport"]
        # The label space is measured with the real font, so built-in group
        # names fit whole on every platform.
        self.assertEqual(btn.accessibleName(), "Viewport")
        self.assertEqual(btn.text(), "Viewport")
        self.assertIn("Viewport", btn.toolTip())
        btn.click()
        self.app.processEvents()
        popup = w._popup
        self.assertIsNotNone(popup)
        self.assertTrue(popup.isVisible())
        all_names = [b.objectName() for b in popup.buttons]
        expected = ["atk_tool_" + t["id"] for t in self.registry if t["group"] == "viewport"]
        # Expanded tools (Arc Tracer) bring their variant buttons along.
        names = [n for n in all_names if not n.startswith("atk_variant_")]
        self.assertEqual(names, expected)
        snap = popup.buttons[all_names.index("atk_tool_anim_snap")]
        self.assertIn("AnimSnap", snap.toolTip())
        self.assertEqual(snap.contextMenuPolicy(), QtCore.Qt.CustomContextMenu)
        # Left-click runs the quick action, counts a use and closes the strip.
        with mock.patch.object(self.loader, "launch_tool_fn") as launch:
            snap.click()
        quick = next(t for t in self.registry if t["id"] == "anim_snap")["quick_fn"]
        launch.assert_called_once_with("anim_snap", quick)
        self.app.processEvents()
        self.assertTrue(_gone(popup))

    def test_more_button_holds_the_rest_in_registry_order(self):
        self.cmds.vars["atk_toolbar_usage"] = json.dumps(
            {"version": 1, "counts": {"saveplus": 5, "anim_snap": 3}})
        w = self.build("horizontal", preset="most_used", most_used_count=3)
        self.assertEqual(list(w._button_map), ["timeline_ticks", "anim_snap", "saveplus"])
        w._fold_buttons["more"].click()
        self.app.processEvents()
        names = [b.objectName() for b in w._popup.buttons]
        rest = [t["id"] for t in self.registry
                if t["id"] not in ("timeline_ticks", "anim_snap", "saveplus")]
        # Every tool starts collapsed (1.1.36); only the basic tangents are
        # pinned by default.
        self.assertEqual([n for n in names if not n.startswith("atk_variant_")],
                         ["atk_tool_" + r for r in rest])
        self.assertEqual(sum(n.startswith("atk_variant_tangent_tools_") for n in names), 3)
        self.assertEqual(sum(n.startswith("atk_variant_arc_tracer_") for n in names), 0)

    def test_folded_timeline_ticks_palette_keeps_its_strips(self):
        w = self.build("horizontal", preset="grouped")
        w._fold_buttons["group:timing"].click()
        self.app.processEvents()
        palette = w._popup.findChild(QtWidgets.QWidget, "timeline_ticks_palette")
        self.assertIsNotNone(palette)
        yellow = palette.findChild(QtWidgets.QToolButton, "timeline_ticks_yellow")
        with mock.patch.object(self.loader, "launch_tool_fn") as launch:
            yellow.click()
        launch.assert_called_once_with("timeline_ticks", "apply_yellow")

    def test_clicking_the_open_group_again_does_not_reopen(self):
        w = self.build("horizontal", preset="grouped")
        btn = w._fold_buttons["group:rigging"]
        btn.click()
        self.app.processEvents()
        w._popup.close()          # the outside click that closes it...
        btn.click()               # ...also reaches the button
        self.app.processEvents()
        self.assertTrue(_gone(w._popup))

    def test_open_group_is_inline(self):
        w = self.build("horizontal", preset="grouped", group_open={"timing": True})
        self.assertIn("timeline_ticks", w._button_map)
        self.assertNotIn("group:timing", w._fold_buttons)
        self.assertIn("group:pipeline", w._fold_buttons)

    def test_custom_order_hidden_and_custom_group(self):
        order = ["saveplus", "anim_snap"] + [t["id"] for t in self.registry
                                             if t["id"] not in ("saveplus", "anim_snap")]
        w = self.build("horizontal", preset="custom", order=order, hidden=["noise"],
                       custom_groups=[{"name": "Keys", "tools": ["tween_machine", "overlap"],
                                       "open": False}])
        ids = list(w._button_map)
        self.assertEqual(ids[:2], ["saveplus", "anim_snap"])
        self.assertNotIn("noise", ids)
        self.assertNotIn("tween_machine", ids)
        self.assertIn("custom:0", w._fold_buttons)

    def test_expert_fold_buttons_are_icons_only(self):
        w = self.build("horizontal", preset="grouped", expert=True)
        btn = w._fold_buttons["group:timing"]
        self.assertEqual(btn.text(), "")
        self.assertEqual(btn.width(), 28)

    def test_vertical_fold_buttons_are_icons_only(self):
        w = self.build("vertical", preset="grouped")
        self.assertEqual(w._fold_buttons["group:timing"].text(), "")

    def test_usage_is_counted_for_clicks_menus_and_tangents(self):
        w = self.build("horizontal", pinned_variants={"tangent_tools": ["linear"]})
        w._button_map["overlap"].click()          # launches the window
        w._button_map["anim_snap"].click()        # quick_fn
        tool = next(t for t in self.registry if t["id"] == "anim_snap")
        menu = w._tool_menu(tool, True)
        next(a for a in menu.actions() if a.text() == tool["context_actions"][0][0]).trigger()
        w.findChild(QtWidgets.QToolButton, "atk_variant_tangent_tools_linear").click()
        counts = self.loader.get_usage()
        self.assertEqual(counts, {"overlap": 1, "anim_snap": 2, "tangent_tools": 1})

    def test_expanded_tools_show_their_variant_buttons(self):
        w = self.build("horizontal")
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        arc = [n for n in names if n.startswith("atk_variant_arc_tracer_")]
        self.assertEqual(len(arc), 0)                     # collapsed by default
        self.assertEqual([n for n in names if n.startswith("atk_variant_")],
                         ["atk_variant_tangent_tools_" + v for v in
                          ("auto_legacy", "linear", "stepped")])   # pinned by default
        w = self.build("horizontal", expanded={"arc_tracer": True, "tangent_tools": True,
                                               "key_edit": True})
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        self.assertEqual(len([n for n in names
                              if n.startswith("atk_variant_tangent_tools_")]), 6)
        self.assertEqual(len([n for n in names
                              if n.startswith("atk_variant_key_edit_")]), 5)
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        self.assertEqual(len([n for n in names
                              if n.startswith("atk_variant_arc_tracer_")]), 8)
        self.assertFalse([n for n in names if n.startswith("atk_variant_reset_")])
        self.assertIsInstance(w._button_map["arc_tracer"], self.tb._ExpandableToolButton)

    def test_collapsing_and_expanding_change_the_bar(self):
        w = self.build("horizontal", expanded={"arc_tracer": False, "reset": True,
                                               "tangent_tools": True, "mirror_pose": False})
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        self.assertFalse([n for n in names if n.startswith("atk_variant_arc_tracer_")])
        self.assertEqual(len([n for n in names if n.startswith("atk_variant_reset_")]), 5)
        hint = self.lines_block(w).sizeHint().width()
        along, _ = self.layout.measure(w._plan, self.tb._extra_slots(),
                                       self.tb._fold_label_px(w._plan, "horizontal"))
        self.assertEqual(hint, along)

    def test_hidden_buttons_leave_the_bar_and_the_width(self):
        w = self.build("horizontal", expanded={"tangent_tools": True},
                       hidden_variants={"tangent_tools": ["linear", "flow"]})
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        tangent = [n for n in names if n.startswith("atk_variant_tangent_tools_")]
        self.assertEqual(len(tangent), 4)
        self.assertNotIn("atk_variant_tangent_tools_flow", tangent)
        self.assertEqual(self.tb._extra_slots()["tangent_tools"], 4)
        hint = self.lines_block(w).sizeHint().width()
        along, _ = self.layout.measure(w._plan, self.tb._extra_slots(),
                                       self.tb._fold_label_px(w._plan, "horizontal"))
        self.assertEqual(hint, along)

    def test_pinned_buttons_stay_when_collapsed(self):
        w = self.build("horizontal", pinned_variants={"reset": ["translate"]})
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        self.assertEqual([n for n in names if n.startswith("atk_variant_reset_")],
                         ["atk_variant_reset_translate"])
        self.assertEqual(self.tb._extra_slots()["reset"], 1)
        self.assertFalse(self.tb._is_expanded(next(t for t in self.registry
                                                    if t["id"] == "reset")))
        hint = self.lines_block(w).sizeHint().width()
        along, _ = self.layout.measure(w._plan, self.tb._extra_slots(),
                                       self.tb._fold_label_px(w._plan, "horizontal"))
        self.assertEqual(hint, along)
        # Expanded, every button shows; pinning comes from the menu.
        tool = next(t for t in self.registry if t["id"] == "reset")
        menu = w._tool_menu(tool, True, variant=tool["variants"][1])
        pin = next(a for a in menu.actions() if a.text() == 'Pin "Reset Rotate" to Toolbar')
        with mock.patch.object(self.tb, "rebuild_current"):
            pin.trigger()
        self.assertEqual(self.loader.get_layout_settings()["pinned_variants"]["reset"],
                         ["translate", "rotate"])
        w = self.build("horizontal", expanded={"reset": True},
                       pinned_variants={"reset": ["translate"]})
        names = [b.objectName() for b in w.findChildren(QtWidgets.QToolButton)]
        self.assertEqual(len([n for n in names if n.startswith("atk_variant_reset_")]), 5)

    def test_menus_hide_tools_and_buttons(self):
        w = self.build("horizontal")
        tool = next(t for t in self.registry if t["id"] == "key_edit")
        variant = tool["variants"][0]
        menu = w._tool_menu(tool, True, variant=variant)
        labels = [a.text() for a in menu.actions()]
        self.assertIn("Hide Key Edit From Toolbar", labels)
        self.assertIn('Hide "Cut Keys" Button', labels)
        with mock.patch.object(self.tb, "rebuild_current"):
            next(a for a in menu.actions() if a.text() == 'Hide "Cut Keys" Button').trigger()
            self.assertEqual(self.loader.get_layout_settings()["hidden_variants"],
                             {"key_edit": ["cut"]})
            next(a for a in menu.actions()
                 if a.text() == "Hide Key Edit From Toolbar").trigger()
            self.assertIn("key_edit", self.loader.get_layout_settings()["hidden"])
            top = QtWidgets.QMenu()
            tools = w._add_tools_menu(top)
            ticks = {a.text(): a.isChecked() for a in tools.actions() if a.isCheckable()}
            self.assertFalse(ticks["Key Edit"])
            self.assertTrue(ticks["Arc Tracer"])
            next(a for a in tools.actions() if a.text() == "Show All Tools and Buttons").trigger()
        settings = self.loader.get_layout_settings()
        self.assertEqual(settings["hidden"], [])
        self.assertEqual(settings["hidden_variants"], {})

    def test_arrow_corner_toggles_and_body_click_runs_the_tool(self):
        w = self.build("horizontal")
        btn = w._button_map["arc_tracer"]
        corner = btn._hit_rect().center()
        with mock.patch.object(self.tb, "rebuild_current"):
            QtTestClick(btn, corner)
            self.app.processEvents()
        self.assertTrue(self.loader.get_layout_settings()["expanded"]["arc_tracer"])
        with mock.patch.object(self.loader, "launch_tool_fn") as launch:
            QtTestClick(btn, QtCore.QPoint(3, 3))
        launch.assert_called_once_with("arc_tracer", "click")

    def test_variant_button_runs_its_action(self):
        w = self.build("horizontal", expanded={"arc_tracer": True})
        btn = w.findChild(QtWidgets.QToolButton, "atk_variant_arc_tracer_camera")
        with mock.patch.object(self.loader, "launch_variant") as run:
            btn.click()
        run.assert_called_once_with("arc_tracer", "camera")

    def test_menu_offers_expand_and_collapse(self):
        w = self.build("horizontal")
        tool = next(t for t in self.registry if t["id"] == "reset")
        texts = [a.text() for a in w._tool_menu(tool, True).actions()]
        self.assertIn("Expand Reset Tool Buttons", texts)
        tool = next(t for t in self.registry if t["id"] == "arc_tracer")
        texts = [a.text() for a in w._tool_menu(tool, True).actions()]
        self.assertIn("Expand Arc Tracer Buttons", texts)

    def test_startup_services_are_not_counted(self):
        self.loader.launch_tool_fn("timeline_ticks", "start_tracking", track=False)
        self.assertEqual(self.loader.get_usage(), {})

    def test_old_hidden_prefs_still_hide_tools(self):
        self.cmds.vars["atk_toolbar_orientation"] = "horizontal"
        self.cmds.vars["atk_hidden_noise"] = 1
        self.cmds.vars["atk_hidden_reset"] = 0
        w = self.tb.ATKToolbarWidget()
        self.widgets.append(w)
        self.assertNotIn("noise", w._button_map)
        self.assertIn("reset", w._button_map)
        self.assertFalse(self.loader.is_tool_visible("noise"))

    def test_hiding_writes_the_old_prefs_too(self):
        self.loader.set_tool_visible("onion_skin", False)
        self.assertEqual(self.cmds.vars["atk_hidden_onion_skin"], 1)
        self.assertEqual(self.loader.get_layout_settings()["hidden"], ["onion_skin"])
        self.loader.set_tool_visible("onion_skin", True)
        self.assertEqual(self.cmds.vars["atk_hidden_onion_skin"], 0)

    def test_broken_stored_layout_falls_back_to_full(self):
        self.cmds.vars["atk_toolbar_orientation"] = "horizontal"
        self.cmds.vars["atk_toolbar_layout"] = "{not json"
        self.cmds.vars["atk_toolbar_usage"] = "[]"
        w = self.tb.ATKToolbarWidget()
        self.widgets.append(w)
        self.assertEqual(w._plan.preset, "full")
        self.assertEqual(len(w._button_map), len(self.registry))

    def test_rebuild_switches_layout_in_place(self):
        w = self.build("horizontal")
        self.configure("horizontal", preset="grouped")
        w._build()
        self.app.processEvents()
        self.assertEqual(w._button_map, {})
        self.assertEqual(len(w._fold_buttons), 4)

    def test_gear_menu_has_layout_presets(self):
        w = self.build("horizontal")
        menu = QtWidgets.QMenu()
        sub = w._add_layout_menu(menu)
        labels = [a.text() for a in sub.actions() if a.text()]
        self.assertEqual(labels[:4], ["Full", "Most used", "Custom", "Grouped"])
        self.assertIn("Expert Mode", labels)
        with mock.patch.object(self.tb.QtCore.QTimer, "singleShot"):
            next(a for a in sub.actions() if a.text() == "Grouped").trigger()
        self.assertEqual(self.loader.get_layout_settings()["preset"], "grouped")

    def test_alignment_stretches(self):
        for align, before, after in (("left", False, True), ("center", True, True),
                                     ("right", True, False)):
            self.cmds.vars["atk_toolbar_icon_alignment"] = align
            w = self.build("horizontal")
            lay = w.layout()
            first, last = lay.itemAt(5), lay.itemAt(lay.count() - 1)   # grip, gear, search, logo, sep
            self.assertEqual(first.spacerItem() is not None, before, align)
            self.assertEqual(last.spacerItem() is not None, after, align)



@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class LayoutTabTests(_FakeMayaCase):
    """Settings → Layout: every change is saved and rebuilds the toolbar."""

    def dialog(self):
        rebuilds = []
        d = self.tb.atk_settings.ATKSettingsDialog(rebuild_callback=lambda: rebuilds.append(1))
        self.widgets.append(d)
        return d, rebuilds

    def settle(self, d):
        """Fire the live-preview timer now."""
        if d._live_timer.isActive():
            d._live_timer.stop()
            d._request_rebuild()

    def test_layout_tab_is_first_and_selectable(self):
        d, _ = self.dialog()
        self.assertEqual(d._tabs.tabText(0), "Layout")
        d.select_tab("About")
        self.assertEqual(d._tabs.tabText(d._tabs.currentIndex()), "About")

    def test_preset_change_is_live(self):
        d, rebuilds = self.dialog()
        d._preset_combo.setCurrentIndex(d._preset_combo.findData("grouped"))
        self.assertEqual(self.loader.get_layout_settings()["preset"], "grouped")
        self.settle(d)
        self.assertEqual(rebuilds, [1])
        self.assertFalse(d._most_used_spin.isEnabled())
        self.assertTrue(d._groups_box.isEnabled())

    def test_quick_clicks_give_one_rebuild(self):
        d, rebuilds = self.dialog()
        d._expert_cb.setChecked(True)
        d._lines_spin.setValue(2)
        d._icon_size_combo.setCurrentIndex(d._icon_size_combo.findData(48))
        self.settle(d)
        self.assertEqual(rebuilds, [1])
        s = self.loader.get_layout_settings()
        self.assertTrue(s["expert"])
        self.assertEqual(s["lines"], 2)
        self.assertEqual(self.cmds.vars["atk_toolbar_icon_size"], 48)

    def test_untick_and_reorder_tools(self):
        d, _ = self.dialog()
        first = d._tool_list.item(0)
        first.setCheckState(QtCore.Qt.Unchecked)
        self.assertEqual(self.loader.get_layout_settings()["hidden"], ["timeline_ticks"])
        self.assertEqual(self.cmds.vars["atk_hidden_timeline_ticks"], 1)
        d._tool_list.setCurrentRow(2)
        d._move_tool(-1)
        order = self.loader.get_layout_settings()["order"]
        self.assertEqual(order[:3], ["timeline_ticks", "add_remove", "inbetweener"])
        d._show_all_tools()
        self.assertEqual(self.loader.get_layout_settings()["hidden"], [])

    def test_apply_keeps_layout_changes(self):
        d, _ = self.dialog()
        d._icon_size_combo.setCurrentIndex(d._icon_size_combo.findData(24))
        d._halign_combo.setCurrentIndex(d._halign_combo.findData("right"))
        d._apply()
        self.assertEqual(self.cmds.vars["atk_toolbar_icon_size"], 24)
        self.assertEqual(self.cmds.vars["atk_toolbar_icon_alignment"], "right")

    def test_custom_group_new_and_open(self):
        d, _ = self.dialog()
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("Keys", True)), \
                mock.patch.object(d, "_pick_tools", return_value=["overlap", "noise"]):
            d._new_custom_group()
        groups = self.loader.get_layout_settings()["custom_groups"]
        self.assertEqual(groups, [{"name": "Keys", "tools": ["overlap", "noise"], "open": False}])
        d._custom_open_cb.setChecked(True)
        self.assertTrue(self.loader.get_layout_settings()["custom_groups"][0]["open"])
        d._delete_custom_group()
        self.assertEqual(self.loader.get_layout_settings()["custom_groups"], [])

    def test_export_then_import(self):
        d, rebuilds = self.dialog()
        d._preset_combo.setCurrentIndex(d._preset_combo.findData("most_used"))
        d._most_used_spin.setValue(7)
        path = os.path.join(self.temp.name, "layout.json")
        with mock.patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=(path, "")):
            d._export_layout()
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["layout"]["most_used_count"], 7)
        self.loader.reset_layout_settings()
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(path, "")):
            d._import_layout()
        s = self.loader.get_layout_settings()
        self.assertEqual((s["preset"], s["most_used_count"]), ("most_used", 7))
        self.assertEqual(d._most_used_spin.value(), 7)

    def test_import_rejects_other_files(self):
        d, _ = self.dialog()
        path = os.path.join(self.temp.name, "other.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"hello": 1}')
        with mock.patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(path, "")), \
                mock.patch.object(QtWidgets.QMessageBox, "warning") as warn:
            d._import_layout()
        warn.assert_called_once()
        self.assertEqual(self.loader.get_layout_settings()["preset"], "full")

    def test_menu_changes_refresh_the_open_dialog(self):
        d, _ = self.dialog()
        d.show()
        self.tb.atk_settings._dialog_instance = d
        try:
            with mock.patch.object(self.tb.QtCore.QTimer, "singleShot"):
                self.tb._set_layout_field("preset", "grouped")
                self.tb._set_layout_field("expert", True)
                item = self.layout.Item("group", "group:timing", "Timing", "timing", ())
                self.tb._set_fold_open(item, True)
            self.assertEqual(d._preset_combo.currentData(), "grouped")
            self.assertTrue(d._expert_cb.isChecked())
            self.assertTrue(d._group_open_checks["timing"].isChecked())
            # Apply must not put the old values back.
            d._apply()
            s = self.loader.get_layout_settings()
            self.assertEqual((s["preset"], s["expert"], s["group_open"]["timing"]),
                             ("grouped", True, True))
        finally:
            self.tb.atk_settings._dialog_instance = None

    def test_reset_layout_and_usage(self):
        self.loader.record_usage("anim_snap")
        d, _ = self.dialog()
        d._preset_combo.setCurrentIndex(d._preset_combo.findData("custom"))
        with mock.patch.object(QtWidgets.QMessageBox, "question",
                               return_value=QtWidgets.QMessageBox.Yes):
            d._reset_layout()
            d._reset_usage()
        self.assertEqual(self.loader.get_layout_settings()["preset"], "full")
        self.assertEqual(d._preset_combo.currentData(), "full")
        self.assertEqual(self.loader.get_usage(), {})

@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class MainWindowGuardTests(_FakeMayaCase):
    """The floating-window chrome code must never touch Maya's main window.

    PySide6 can return a different wrapper for the same main window, so the
    toolbar used to miss it with ``is`` and call setWindowFlags() on it:
    Maya froze after install and the main window flashed at the next start.
    """

    def _pointers(self, main, content):
        mq = self.tb.omui.MQtUtil
        return [
            mock.patch.object(mq, "mainWindow",
                              lambda: shiboken.getCppPointer(main)[0], create=True),
            mock.patch.object(mq, "findControl",
                              lambda name: shiboken.getCppPointer(content)[0], create=True),
        ]

    def _run(self, main, content):
        patches = self._pointers(main, content)
        for p in patches:
            p.start()
        try:
            self.tb._remove_min_max_buttons()
            self.tb._resize_to_fit()
            return self.tb._get_floating_window()
        finally:
            for p in patches:
                p.stop()

    def test_docked_toolbar_leaves_main_window_alone(self):
        main = QtWidgets.QMainWindow()
        main.setObjectName("MayaWindow")
        content = QtWidgets.QWidget()
        main.setCentralWidget(content)
        main.resize(800, 600)
        main.show()
        flags = main.windowFlags()
        size = main.size()
        # The fake workspaceControl even reports floating=True: the guard
        # must still recognise Maya's main window by its C++ address.
        self.assertIsNone(self._run(main, content))
        self.assertEqual(main.windowFlags(), flags)
        self.assertEqual(main.size(), size)
        self.assertTrue(main.isVisible())
        self.assertTrue(self.tb._is_maya_main_window(content.window()))
        main.close()

    def test_floating_toolbar_window_is_stripped(self):
        main = QtWidgets.QMainWindow()
        win = QtWidgets.QWidget()
        win.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.WindowMinimizeButtonHint
                           | QtCore.Qt.WindowMaximizeButtonHint)
        content = QtWidgets.QWidget(win)
        win.show()
        self.assertEqual(self._run(main, content), win)
        self.assertFalse(win.windowFlags() & QtCore.Qt.WindowMaximizeButtonHint)
        win.close()

    def test_spent_orient_budget_schedules_one_trailing_run(self):
        tb = self.tb
        main = QtWidgets.QMainWindow()
        main.show()
        runs = []
        with mock.patch.object(tb, "_maya_main_window", lambda: main), \
                mock.patch.object(tb, "_toolbar_is_floating", lambda: False), \
                mock.patch.object(tb, "_auto_orient_docked", lambda: runs.append(1)), \
                mock.patch.object(tb.cmds, "workspaceControl", lambda *a, **k: True), \
                mock.patch.object(tb, "_ORIENT_WINDOW_S", 0.2):
            tb._orient_runs[:] = []
            for _ in range(tb._ORIENT_MAX_RUNS + 3):
                tb._DockWatcher._on_settled()
            self.assertEqual(len(runs), tb._ORIENT_MAX_RUNS)
            self.assertTrue(tb._trailing_orient_pending)
            deadline = time.time() + 2
            while tb._trailing_orient_pending and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
        self.assertEqual(len(runs), tb._ORIENT_MAX_RUNS + 1)
        tb._orient_runs[:] = []
        main.close()

    def test_tool_services_are_deferred_and_shared(self):
        calls = []
        with mock.patch.object(self.loader, "start_tool_services", lambda: calls.append(1)):
            self.tb._schedule_tool_services()
            self.tb._schedule_tool_services()
            self.assertEqual(calls, [])       # never inside the caller
            self.app.processEvents()
        self.assertEqual(calls, [1])



@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class TwoRowFullWidgetTests(_FakeMayaCase):
    def test_new_install_full_bar_has_two_rows_in_group_order(self):
        self.cmds.vars["atk_toolbar_orientation"] = "horizontal"
        w = self.tb.ATKToolbarWidget()   # no layout data stored at all
        self.widgets.append(w)
        self.assertEqual(len(w._plan.lines), 2)
        self.assertEqual(self.lines_block(w).layout().count(), 2)
        order = [i.id for line in w._plan.lines for i in line if i.kind == "tool"]
        self.assertEqual(order, [t["id"] for t in self.registry])
        first, second = w._plan.lines[0], w._plan.lines[1]
        # The rows break between two groups, and groups keep GROUP_ORDER.
        self.assertNotEqual(first[-1].group, second[0].group)
        rank = [self.loader.GROUP_ORDER.index(i.group)
                for line in w._plan.lines for i in line if i.kind == "tool"]
        self.assertEqual(rank, sorted(rank))

    def test_two_rows_make_a_shorter_taller_bar(self):
        self.configure("horizontal", lines=1)
        one_w, one_h = self.tb._calc_content_width(), self.tb._horizontal_bar_height()
        self.configure("horizontal", lines=2)
        two_w, two_h = self.tb._calc_content_width(), self.tb._horizontal_bar_height()
        self.assertLess(two_w, one_w * 0.7)
        self.assertGreater(two_h, one_h)

    def fit_docked(self, orientation, floating=False, **layout):
        """Run _resize_to_fit on a fake docked control; returns its widget."""
        self.configure(orientation, **layout)
        tb = self.tb
        if not hasattr(self, "_content"):
            self._content = QtWidgets.QWidget()
            self.widgets.append(self._content)
        edits = []

        def wc(*args, **kw):
            if kw.get("exists"):
                return True
            if kw.get("q"):
                return floating if kw.get("floating") else 0
            edits.append(kw)
            return None

        with mock.patch.object(tb.cmds, "workspaceControl", wc), \
                mock.patch.object(tb.omui.MQtUtil, "findControl", lambda n: 1), \
                mock.patch.object(tb, "wrapInstance", lambda ptr, cls: self._content), \
                mock.patch.object(tb, "_floating_toolbar_window", lambda c: None):
            tb._resize_to_fit()
        self.edits = edits
        return self._content

    def test_docked_bar_grows_and_shrinks_with_rows_and_icons(self):
        # GUI Maya 2027: two rows -> three rows left the third row cut off,
        # because the docked control only had a maximum height.
        sizes = []
        for layout in ({"lines": 2}, {"lines": 3}, {"lines": 3, "icon": 48},
                       {"lines": 1}, {"lines": 2}):
            icon = layout.pop("icon", 24)
            c = self.fit_docked("horizontal", icon_size=icon, **layout)
            need = self.tb._horizontal_bar_height()
            self.assertEqual((c.minimumHeight(), c.maximumHeight()), (need, need), layout)
            self.assertEqual(c.minimumWidth(), 0)
            self.assertIn({"edit": True, "height": need}, self.edits)
            sizes.append(need)
        self.assertLess(sizes[0], sizes[1])
        self.assertLess(sizes[1], sizes[2])
        self.assertLess(sizes[3], sizes[0])

    def test_docked_vertical_bar_pins_its_width(self):
        c = self.fit_docked("vertical", lines=1)
        one = self.tb._vertical_bar_width()
        self.assertEqual((c.minimumWidth(), c.maximumWidth()), (one, one))
        c = self.fit_docked("vertical", lines=3)
        three = self.tb._vertical_bar_width()
        self.assertGreater(three, one)
        self.assertEqual((c.minimumWidth(), c.maximumWidth()), (three, three))
        self.assertEqual(c.minimumHeight(), 0)

    def test_floating_bar_drops_the_docked_size_pins(self):
        self.fit_docked("horizontal", lines=3)
        c = self.fit_docked("horizontal", floating=True, lines=3)
        self.assertEqual((c.minimumWidth(), c.minimumHeight()), (0, 0))
        self.assertEqual(c.maximumHeight(), self.tb._QWIDGETSIZE_MAX)

    def _overlaps(self, w):
        block = self.lines_block(w)
        rects = [QtCore.QRect(b.mapTo(block, QtCore.QPoint(0, 0)), b.size())
                 for b in block.findChildren(QtWidgets.QToolButton) if b.isVisible()]
        return sum(1 for i, a in enumerate(rects) for b in rects[i + 1:]
                   if a.intersected(b).width() > 2 and a.intersected(b).height() > 2)

    def test_too_long_bar_wraps_instead_of_overlapping(self):
        # GUI Maya 2027, 1916 px wide: one row of large icons needed 2648 px
        # and 37 buttons were drawn on top of each other.
        room = 1000
        with mock.patch.object(self.tb, "_available_length",
                               lambda o: room if o == "horizontal" else None):
            for icon, lines in ((48, 1), (48, 2), (32, 1), (24, 1)):
                with self.subTest(icon=icon, lines=lines):
                    w = self.build("horizontal", icon_size=icon, lines=lines)
                    self.assertGreaterEqual(len(w._plan.lines), lines)
                    self.assertLessEqual(self.tb._calc_content_width() - 8, room)
                    w.resize(room, self.tb._horizontal_bar_height())
                    self.app.processEvents()
                    self.assertEqual(self._overlaps(w), 0)
                    self.assertEqual(w.height(), self.tb._horizontal_bar_height())
            big = self.build("horizontal", icon_size=48, lines=1)
            self.assertGreater(len(big._plan.lines), 1)
        # With room to spare the chosen row count is kept.
        with mock.patch.object(self.tb, "_available_length", lambda o: 100000):
            self.assertEqual(len(self.build("horizontal", icon_size=48, lines=1)._plan.lines), 1)

    def test_vertical_bar_never_auto_wraps(self):
        self.configure("vertical", lines=1)
        self.assertIsNone(self.tb._available_length("vertical"))

    def docked_env(self, content):
        tb = self.tb

        def wc(*args, **kw):
            if kw.get("exists"):
                return True
            if kw.get("q"):
                return False if kw.get("floating") else 0
            return None
        return [mock.patch.object(tb.cmds, "workspaceControl", wc),
                mock.patch.object(tb.omui.MQtUtil, "findControl", lambda n: 1),
                mock.patch.object(tb, "wrapInstance", lambda ptr, cls: content),
                mock.patch.object(tb, "_floating_toolbar_window", lambda c: None)]

    def test_fit_check_resizes_a_bar_left_at_its_old_height(self):
        # User report: after changing rows the bar kept its old height until
        # Reload Scripts.  The check after each rebuild sizes it again.
        self.configure("horizontal", lines=2)
        content = QtWidgets.QWidget()
        self.widgets.append(content)
        content.setFixedHeight(176)              # left over from 3 large rows
        content.show()
        patches = self.docked_env(content)
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        need = self.tb._horizontal_bar_height()
        self.assertEqual(self.tb._docked_size_off(), (need, 176))
        self.tb._ensure_fit(tries=1)
        self.app.processEvents()
        self.assertEqual(content.height(), need)
        self.assertIsNone(self.tb._docked_size_off())

    def test_rebuild_current_always_checks_the_size(self):
        tb = self.tb
        calls = []

        class Broken(object):
            def rebuild(self):
                raise ValueError("tool widget failed")
        with mock.patch.object(tb, "_toolbar_widget", Broken()), \
                mock.patch.object(tb, "_ensure_fit", lambda tries=2: calls.append(1)):
            with self.assertRaises(ValueError):
                tb.rebuild_current()
            deadline = time.time() + 1
            while not calls and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
        self.assertEqual(calls, [1])

    def test_resize_failure_is_reported_not_hidden(self):
        tb = self.tb
        content = QtWidgets.QWidget()
        self.widgets.append(content)
        self.configure("horizontal")
        patches = self.docked_env(content)
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        tb._resize_warned[:] = []
        with mock.patch.object(tb, "_horizontal_bar_height",
                               side_effect=RuntimeError("boom")):
            tb._resize_to_fit()
            tb._resize_to_fit()
        self.assertEqual(len([w for w in self.cmds.warnings if "size the bar" in w]), 1)

    def test_dock_cell_follows_the_bar_both_ways(self):
        # GUI Maya: the bar grew but Maya's splitter cell kept its height, so
        # the extra row was cut off until Reload Scripts.  The cell (a tab
        # widget under a vertical splitter) must grow and shrink with it.
        tb = self.tb
        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.widgets.append(splitter)
        viewport = QtWidgets.QWidget()
        cell = QtWidgets.QTabWidget()
        content = QtWidgets.QWidget()
        cell.addTab(content, "ATK")
        splitter.addWidget(viewport)
        splitter.addWidget(cell)
        splitter.resize(800, 900)
        splitter.setSizes([826, 74])
        splitter.show()
        self.app.processEvents()
        for size in (176, 118, 56):
            tb._pin_thin_axis(content, "height", size)
            self.assertTrue(tb._fit_dock_cell(content, "height", size))
            self.app.processEvents()
            frame = cell.height() - content.parentWidget().height()
            self.assertEqual(content.parentWidget().height(), size)
            self.assertEqual(splitter.sizes()[1], size + frame)
        tb._release_dock_cell()
        self.assertEqual(cell.maximumHeight(), 16777215)

    def test_old_single_row_full_layout_opens_on_two_rows(self):
        old = {"version": 1, "preset": "full", "lines": 1, "layout_rev": 2}
        self.cmds.vars[self.loader.OPT_LAYOUT] = json.dumps(old)
        self.assertEqual(self.loader.get_layout_settings()["lines"], 2)


@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class WorkspaceWindowTests(_FakeMayaCase):
    @classmethod
    def setUpClass(cls):
        super(WorkspaceWindowTests, cls).setUpClass()
        cls.ui = importlib.import_module("atk_toolbar.atk_workspace_ui")
        cls.ws = cls.ui.atk_workspace

    def window(self):
        self.cmds.vars.setdefault("atk_toolbar_orientation", "horizontal")
        w = self.ui.WorkspaceWindow()
        self.widgets.append(w)
        w.show()
        self.app.processEvents()
        return w

    def names(self, w):
        return [w._list.item(i).text() for i in range(w._list.count())]

    def select(self, w, name):
        for i in range(w._list.count()):
            if w._list.item(i).data(QtCore.Qt.UserRole) == name:
                w._list.setCurrentRow(i)
                return
        raise AssertionError(name)

    def tree_item(self, w, *key):
        it = QtWidgets.QTreeWidgetItemIterator(w._tree)
        while it.value():
            if it.value().data(0, QtCore.Qt.UserRole) == key:
                return it.value()
            it += 1
        raise AssertionError(key)

    def test_window_opens_on_full_with_a_close_button(self):
        w = self.window()
        self.assertEqual(self.names(w), ["Full", "Compact", "Minimal"])
        self.assertEqual(w._list.currentItem().text(), "Full")
        flags = w.windowFlags()
        self.assertFalse(flags & QtCore.Qt.WindowContextHelpButtonHint)
        self.assertEqual(set(w._dock_buttons), set(self.ws.DOCK_POSITIONS))
        self.assertTrue(w._dock_buttons["above_timeline"].isChecked())
        self.assertEqual(w._rows.value(), 2)
        for label in ("New", "Rename", "Delete", "Restore Defaults", "Import", "Export"):
            self.assertIn(label, w._ws_buttons)
        self.assertFalse(w._ws_buttons["Delete"].isEnabled())     # built-in

    def test_placement_is_live_and_marks_the_builtin(self):
        w = self.window()
        w._dock_buttons["below_status_line"].click()
        self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], "below_status_line")
        w._dock_buttons["left"].click()
        self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], "left")
        self.assertEqual(self.cmds.vars["atk_toolbar_orientation"], "vertical")
        self.assertEqual(w._rows_label.text(), "Columns")
        self.assertEqual(w._align.buttons["start"].text(), "Top")
        self.assertIn("Full *", self.names(w))
        w._align.buttons["end"].click()
        self.assertEqual(self.loader.get_layout_settings()["valign"], "bottom")

    def test_arrangement_changes_reach_the_toolbar(self):
        w = self.window()
        w._rows.buttons[1].click()
        w._icons.buttons[48].click()
        w._align.buttons["start"].click()
        w._style.setCurrentIndex(w._style.findData("grouped"))
        w._expert.setChecked(True)
        s = self.loader.get_layout_settings()
        self.assertEqual((s["lines"], s["preset"], s["expert"]), (1, "grouped", True))
        self.assertEqual(self.cmds.vars["atk_toolbar_icon_size"], 48)
        self.assertEqual(self.cmds.vars["atk_toolbar_icon_alignment"], "left")
        bar = self.tb.ATKToolbarWidget()
        self.widgets.append(bar)
        self.assertEqual(bar._plan.preset, "grouped")
        self.assertEqual(len(bar._plan.lines), 1)

    def test_contents_tree_hides_groups_tools_and_buttons(self):
        w = self.window()
        tool = next(t for t in self.registry if t.get("variants"))
        group = self.tree_item(w, "group", "viewport")
        group.setCheckState(0, QtCore.Qt.Unchecked)
        self.tree_item(w, "tool", "reset").setCheckState(0, QtCore.Qt.Unchecked)
        variant = tool["variants"][0]
        self.tree_item(w, "variant", tool["id"], variant["id"]).setCheckState(
            0, QtCore.Qt.Unchecked)
        self.tree_item(w, "variant", tool["id"], variant["id"]).setCheckState(
            1, QtCore.Qt.Checked)
        self.tree_item(w, "tool", tool["id"]).setCheckState(1, QtCore.Qt.Checked)
        s = self.loader.get_layout_settings()
        self.assertEqual(s["hidden_groups"], ["viewport"])
        self.assertIn("reset", s["hidden"])
        self.assertIn(variant["id"], s["hidden_variants"][tool["id"]])
        self.assertIn(variant["id"], self.layout.pinned_ids(tool, s))
        last = tool["variants"][-1]
        self.tree_item(w, "variant", tool["id"], last["id"]).setCheckState(
            1, QtCore.Qt.Checked)
        self.tree_item(w, "variant", tool["id"], last["id"]).setCheckState(
            1, QtCore.Qt.Unchecked)
        s = self.loader.get_layout_settings()
        self.assertNotIn(last["id"], self.layout.pinned_ids(tool, s))
        self.assertTrue(s["expanded"][tool["id"]])
        self.assertTrue(group.child(0).isDisabled())
        bar = self.tb.ATKToolbarWidget()
        self.widgets.append(bar)
        shown = set(bar._button_map)
        for t in self.registry:
            if t["group"] == "viewport":
                self.assertNotIn(t["id"], shown)
        self.assertNotIn("reset", shown)
        w._show_everything()
        s = self.loader.get_layout_settings()
        self.assertEqual((s["hidden"], s["hidden_groups"]), ([], []))

    def test_switching_workspaces_keeps_each_ones_changes(self):
        w = self.window()
        w._dock_buttons["right"].click()
        self.select(w, "Compact")
        self.assertEqual(self.loader.get_layout_settings()["preset"], "grouped")
        self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], "above_timeline")
        self.assertEqual(w._list.currentItem().text(), "Compact")
        self.select(w, "Full")
        self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], "right")
        self.assertEqual(w._list.currentItem().text(), "Full *")

    def test_changes_made_elsewhere_belong_to_the_active_workspace(self):
        settings = self.loader.get_layout_settings()
        settings["hidden"] = ["reset"]
        self.loader.save_layout_settings(settings)       # e.g. the gear menu
        w = self.window()
        self.assertIn("Full *", self.names(w))
        self.select(w, "Minimal")
        self.select(w, "Full")
        self.assertEqual(self.loader.get_layout_settings()["hidden"], ["reset"])

    def test_new_rename_delete(self):
        w = self.window()
        w._rows.buttons[3].click()
        self.assertTrue(w._new_workspace("Blocking"))
        self.assertEqual(w._list.currentItem().text(), "Blocking")
        self.assertTrue(w._ws_buttons["Delete"].isEnabled())
        self.assertEqual(self.loader.get_layout_settings()["lines"], 3)
        with mock.patch.object(w, "_warn") as warn:
            self.assertFalse(w._new_workspace("full"))
            warn.assert_called_once()
        self.assertTrue(w._rename_workspace("Polish"))
        self.assertIn("Polish", self.names(w))
        self.assertTrue(w._delete_workspace(confirm=False))
        self.assertNotIn("Polish", self.names(w))
        self.assertEqual(w._list.currentItem().text(), "Full *")

    def test_restore_defaults(self):
        w = self.window()
        w._dock_buttons["floating"].click()
        self.assertTrue(w._restore_defaults("this"))
        self.assertEqual(self.names(w)[0], "Full")
        self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], "above_timeline")
        self.assertTrue(w._dock_buttons["above_timeline"].isChecked())

    def test_export_then_import(self):
        w = self.window()
        w._dock_buttons["below_shelf"].click()
        w._new_workspace("Shared")
        path = os.path.join(self.temp.name, "shared" + self.ws.EXPORT_EXT)
        self.assertTrue(w._export_workspace(path))
        self.assertTrue(w._import_workspace(path))
        self.assertIn("Shared 2", self.names(w))
        self.assertEqual(w._list.currentItem().text(), "Shared 2")
        self.assertTrue(w._dock_buttons["below_shelf"].isChecked())
        bad = os.path.join(self.temp.name, "bad.json")
        with open(bad, "w") as handle:
            handle.write("{not json")
        with mock.patch.object(w, "_warn") as warn:
            self.assertFalse(w._import_workspace(bad))
            warn.assert_called_once()

    def test_everything_persists_for_the_next_session(self):
        w = self.window()
        w._new_workspace("Mine")
        w._dock_buttons["above_shelf"].click()
        w.close()
        stored = dict(self.cmds.vars)
        self.cmds.vars.clear()
        self.cmds.vars.update(stored)         # what Maya keeps between sessions
        again = self.window()
        self.assertEqual(again._list.currentItem().text(), "Mine")
        self.assertTrue(again._dock_buttons["above_shelf"].isChecked())
        raw = json.loads(self.cmds.vars[self.ui.OPT_WORKSPACES])
        self.assertEqual(raw["active"], "Mine")

    def test_broken_stored_data_opens_on_defaults(self):
        self.cmds.vars[self.ui.OPT_WORKSPACES] = "{broken"
        w = self.window()
        self.assertEqual(self.names(w), ["Full", "Compact", "Minimal"])

    def test_gear_menu_and_search_open_it(self):
        bar = self.build("horizontal")
        menu = QtWidgets.QMenu()
        sub = bar._add_workspaces_menu(menu)
        labels = [a.text() for a in sub.actions() if a.text()]
        self.assertEqual(labels[:3], ["Full", "Compact", "Minimal"])
        self.assertIn("Workspace Window...", labels)
        import inspect
        self.assertIn('"Workspace..."', inspect.getsource(bar._settings_context_menu))
        search = importlib.import_module("atk_toolbar.atk_search")
        self.assertIsNotNone(search.find("atk:workspace"))
        with mock.patch.object(self.ui, "show") as show:
            search.run("atk:workspace", remember=False)
            show.assert_called_once()
        menu.deleteLater()

    def test_gear_menu_switch_activates(self):
        self.window()
        self.ui.activate("Minimal")
        s = self.loader.get_layout_settings()
        self.assertEqual(s["preset"], "most_used")
        self.assertTrue(s["expert"])

    # -- placement round trips (bug: Above the Time Slider did not move the
    #    bar back after another placement) ---------------------------------
    _ANCHORS = {"Time Slider": "TimeSliderBar", "Range Slider": "RangeSliderBar",
                "Shelf": "ShelfBar", "Status Line": "StatusLineBar"}

    def wait(self, ms=400):
        deadline = time.time() + ms / 1000.0
        while time.time() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

    def docking(self, floating=lambda: False):
        """Fake an open toolbar: record each re-dock as (dock, candidates)
        and let the dock watcher see the bar in its position's zone."""
        tb = self.tb
        docks = []

        def fake_show():
            pos = tb._get_dock_position()
            docks.append((pos, tb._dock_candidates(pos)))
            # Maya docks the bar; the watcher then re-syncs from its zone.
            tb._sync_dock_zone(self.ws.dock_zone(pos))

        patches = [
            mock.patch.object(self.ui, "_toolbar_exists", lambda: True),
            mock.patch.object(self.ui, "_bar_out_of_place",
                              lambda dock: floating() != (dock == "floating")),
            mock.patch.object(tb, "show", fake_show),
            mock.patch.object(tb, "rebuild_current", lambda: None),
            mock.patch.object(tb, "_ui_component_anchor", lambda c: self._ANCHORS.get(c)),
            mock.patch.object(tb, "_ensure_ui_component_visible", lambda c: False),
            mock.patch.object(tb, "_warn_if_time_slider_damaged", lambda: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return docks

    def test_placement_round_trip_docks_back_at_the_original_spot(self):
        docks = self.docking()
        w = self.window()
        start = self.tb._dock_candidates("above_timeline")
        self.assertEqual(start[0], {"dockToControl": ("TimeSliderBar", "top")})
        for other in self.ws.DOCK_POSITIONS:
            if other == "above_timeline":
                continue
            with self.subTest(other=other):
                del docks[:]
                w._dock_buttons[other].click()
                self.wait()
                self.assertEqual(docks[-1][0], other)
                self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], other)
                w._dock_buttons["above_timeline"].click()
                self.wait()
                self.assertEqual(len(docks), 2, docks)
                self.assertEqual(docks[-1], ("above_timeline", start))
                self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"],
                                 "above_timeline")
                self.assertEqual(self.cmds.vars["atk_toolbar_orientation"], "horizontal")
                self.assertTrue(w._dock_buttons["above_timeline"].isChecked())
                self.assertEqual(
                    self.loader.get_layout_settings()["order"],
                    [t["id"] for t in self.registry])

    def test_clicking_the_chosen_position_puts_a_moved_bar_back(self):
        docks = self.docking(floating=lambda: True)
        w = self.window()
        self.assertTrue(w._dock_buttons["above_timeline"].isChecked())
        w._dock_buttons["above_timeline"].click()       # bar was floated by hand
        self.wait()
        self.assertEqual([d[0] for d in docks], ["above_timeline"])

    def test_switching_workspace_redocks_a_floated_bar(self):
        docks = self.docking(floating=lambda: True)
        self.window()
        self.ui.activate("Compact")                     # same dock, bar floating
        self.wait()
        self.assertEqual([d[0] for d in docks], ["above_timeline"])

    def test_dock_watcher_keeps_the_finer_position(self):
        tb = self.tb
        self.cmds.vars["atk_toolbar_dock_position"] = "below_timeline"
        self.assertEqual(tb._sync_dock_zone("above_timeline"), "below_timeline")
        self.cmds.vars["atk_toolbar_dock_position"] = "above_status_line"
        self.assertEqual(tb._sync_dock_zone("below_shelf"), "above_status_line")
        # Dragged to another zone: that zone wins.
        self.assertEqual(tb._sync_dock_zone("right"), "right")
        self.assertEqual(self.cmds.vars["atk_toolbar_dock_position"], "right")

    def test_window_says_when_rows_were_added(self):
        w = self.window()
        self.assertEqual(w._fit_note.text(), "")
        with mock.patch.object(self.tb, "_available_length",
                               lambda o: 900 if o == "horizontal" else None):
            w._icons.buttons[48].click()
            w._rows.buttons[1].click()
            self.assertIn("rows so no buttons overlap", w._fit_note.text())
        with mock.patch.object(self.tb, "_available_length", lambda o: None):
            w._rows.buttons[3].click()
            self.assertEqual(w._fit_note.text(), "")

    def test_dock_icons_draw_for_every_position(self):
        for pos in self.ws.DOCK_POSITIONS:
            icon = self.tb.atk_icons.make_dock_icon(pos, 28)
            self.assertFalse(icon.pixmap(28, 28).isNull(), pos)


if __name__ == "__main__":
    unittest.main()
