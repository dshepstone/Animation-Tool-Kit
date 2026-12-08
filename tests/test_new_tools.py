"""1.1.36 tools, the parts that need no Maya: flow tangent maths, the
layout's hidden buttons, and the registry wiring of the new tools.

Behaviour against real Maya lives in check_new_tools_maya.py (mayapy).
"""
import ast
import importlib.util
import math
from pathlib import Path
import unittest

from fake_maya import FakeScene, load_tool

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "animation tool kit scripts"
CORE = TOOLS / "tangent_tools" / "src" / "tangent_tools" / "core.py"

spec = importlib.util.spec_from_file_location("atk_layout", ROOT / "atk_toolbar" / "atk_layout.py")
layout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layout)


def registry():
    tree = ast.parse((ROOT / "atk_toolbar" / "atk_loader.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "TOOL_REGISTRY":
            return ast.literal_eval(node.value)


class FlowTangentTests(unittest.TestCase):
    def setUp(self):
        self.core = load_tool(CORE, FakeScene())

    def test_slope_follows_the_neighbours(self):
        self.assertEqual(self.core.flow_slopes([0, 10, 20], [0, 10, 30]), [1.0, 1.5, 2.0])
        self.assertEqual(self.core.flow_slopes([5], [3]), [0.0])

    def test_peak_keeps_momentum(self):
        # A peak between a lower and a higher key is not flattened.
        self.assertGreater(self.core.flow_slopes([0, 10, 20], [0, 10, 12])[1], 0)

    def test_angle_is_degrees_per_frame(self):
        self.assertAlmostEqual(self.core.slope_to_angle(1.0), 45.0)
        self.assertAlmostEqual(self.core.slope_to_angle(-math.sqrt(3)), -60.0)


class HiddenButtonTests(unittest.TestCase):
    def setUp(self):
        self.reg = registry()

    def test_hidden_buttons_are_kept_and_cleaned(self):
        s = layout.normalize_settings({"hidden_variants": {
            "key_edit": ["cut", "nonsense", "cut"], "no_such_tool": ["x"], "reset": "bad"}},
            self.reg)
        self.assertEqual(s["hidden_variants"], {"key_edit": ["cut"]})

    def test_hidden_buttons_take_no_slot(self):
        s = layout.normalize_settings({"hidden_variants": {"key_edit": ["cut", "clear"]},
                                       "expanded": {"key_edit": True},
                                       "layout_rev": layout.LAYOUT_REV}, self.reg)
        tool = next(t for t in self.reg if t["id"] == "key_edit")
        self.assertEqual([v["id"] for v in layout.visible_variants(tool, s)],
                         ["paste", "paste_relative", "delete"])
        self.assertEqual(layout.variant_slots(self.reg, s)["key_edit"], 3)
        s["hidden_variants"]["key_edit"] = [v["id"] for v in tool["variants"]]
        self.assertNotIn("key_edit", layout.variant_slots(self.reg, s))


class PinAndCollapseTests(unittest.TestCase):
    def setUp(self):
        self.reg = registry()

    def test_old_layouts_start_collapsed_once(self):
        old = layout.normalize_settings({"expanded": {"tangent_tools": True}}, self.reg)
        self.assertFalse(any(old["expanded"].values()))
        new = layout.normalize_settings({"expanded": {"tangent_tools": True},
                                         "layout_rev": layout.LAYOUT_REV}, self.reg)
        self.assertTrue(new["expanded"]["tangent_tools"])

    def test_pinned_buttons_show_while_collapsed(self):
        s = layout.normalize_settings({"pinned_variants": {"reset": ["rotate", "bogus"]},
                                       "layout_rev": layout.LAYOUT_REV}, self.reg)
        self.assertEqual(s["pinned_variants"], {"reset": ["rotate"]})
        reset = next(t for t in self.reg if t["id"] == "reset")
        self.assertEqual([v["id"] for v in layout.shown_variants(reset, s)], ["rotate"])
        self.assertEqual(layout.variant_slots(self.reg, s), {"reset": 1, "tangent_tools": 3})
        s["hidden_variants"] = {"reset": ["rotate"]}
        self.assertEqual(layout.variant_slots(self.reg, s), {"tangent_tools": 3})

    def test_basic_tangents_pinned_by_default(self):
        tangents = next(t for t in self.reg if t["id"] == "tangent_tools")
        fresh = layout.normalize_settings({}, self.reg)
        self.assertEqual([v["id"] for v in layout.shown_variants(tangents, fresh)],
                         ["auto_legacy", "linear", "stepped"])
        # Unpinning every default sticks after a save / load round trip.
        cleared = layout.normalize_settings({"pinned_variants": {"tangent_tools": []},
                                             "layout_rev": layout.LAYOUT_REV}, self.reg)
        self.assertEqual(layout.shown_variants(tangents, cleared), [])


class RegistryTests(unittest.TestCase):
    def test_new_tools_and_defaults(self):
        by_id = {t["id"]: t for t in registry()}
        self.assertFalse(any(t.get("expanded_default") for t in by_id.values()))
        self.assertEqual(len(by_id["key_edit"]["variants"]), 5)
        self.assertFalse(by_id["reset"]["expanded_default"])
        self.assertEqual([v["id"] for v in by_id["reset"]["variants"]][-2:],
                         ["channels", "character"])
        self.assertEqual([v["id"] for v in by_id["tangent_tools"]["variants"]][-3:],
                         ["bounce", "flow", "cycle"])
        self.assertEqual(by_id["tumble_selection"]["startup_fn"], "restore_saved_state")

    def test_temp_controls_entry(self):
        import ast
        tool = {t["id"]: t for t in registry()}["temp_controls"]
        self.assertEqual(tool["group"], "viewport")
        self.assertEqual([v["id"] for v in tool["variants"]],
                         ["relative", "group", "object", "grab", "release", "bake", "cancel", "select"])
        src = TOOLS / "Temp_Controls_1_0_0" / "temp_controls.py"
        defined = {n.name for n in ast.parse(src.read_text(encoding="utf-8")).body
                   if isinstance(n, ast.FunctionDef)}
        wanted = {tool["launch_fn"], tool["quick_fn"]} | {v["fn"] for v in tool["variants"]} \
            | {a[1] for a in tool["context_actions"] if a}
        self.assertFalse(wanted - defined)
        self.assertTrue((TOOLS / "Temp_Controls_1_0_0" / "temp_controls.png").exists())
        mel = (ROOT / "install_atk_toolbar.mel").read_text(encoding="utf-8")
        self.assertIn("Temp_Controls_1_0_0/temp_controls.py", mel)
        self.assertIn("Temp_Controls_1_0_0/temp_controls.png", mel)

    def test_inbetweener_has_pull_push(self):
        text = (TOOLS / "inbetweener_2_0_2" / "vertex_tweener.py").read_text(encoding="utf-8")
        self.assertIn("'PP': 50", text)
        self.assertIn("'PP': {'name': 'Pull / Push'", text)
        toolbar = (ROOT / "atk_toolbar" / "atk_toolbar.py").read_text(encoding="utf-8")
        self.assertIn('"BE", "PP")', toolbar)


if __name__ == "__main__":
    unittest.main()
