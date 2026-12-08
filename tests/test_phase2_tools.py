"""1.1.37 (expansion plan phase 2): the Temp Controls object space, grab
and release, the parts that need no Maya. (Micro Move / Rotate was taken
out of 1.1.37: it did not work well enough.)

Behaviour against real Maya lives in check_phase2_maya.py (mayapy).
"""
import ast
import math
from pathlib import Path
import unittest

from fake_maya import FakeScene, load_tool

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "animation tool kit scripts"
TEMP = TOOLS / "Temp_Controls_1_0_0" / "temp_controls.py"


def registry():
    tree = ast.parse((ROOT / "atk_toolbar" / "atk_loader.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "TOOL_REGISTRY":
            return ast.literal_eval(node.value)


def functions(path):
    return {n.name for n in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(n, ast.FunctionDef)}


class TempControlsSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tc = load_tool(TEMP, FakeScene())

    def test_switch_samples_only_after_the_frame(self):
        self.assertEqual(self.tc.switch_times([0.0, 5.0, 10.0, 20.0], 10.0), [20.0])
        self.assertEqual(self.tc.switch_times([0.0, 5.0], 10.0), [])

    def test_new_spaces_have_colours(self):
        self.assertIn("object", self.tc.COLORS)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.by_id = {t["id"]: t for t in registry()}
        self.mel = (ROOT / "install_atk_toolbar.mel").read_text(encoding="utf-8")

    def test_micro_mode_is_gone(self):
        self.assertNotIn("micro_mode", self.by_id)
        self.assertNotIn("Micro_Mode_1_0_0", self.mel)
        self.assertFalse((TOOLS / "Micro_Mode_1_0_0").exists())
        self.assertIn("micro_manipulator", self.by_id)    # the old window stays

    def test_temp_controls_phase2_actions(self):
        tool = self.by_id["temp_controls"]
        self.assertEqual(tool["version"], "1.1.0")
        fns = {v["fn"] for v in tool["variants"]} | {a[1] for a in tool["context_actions"] if a}
        self.assertTrue({"create_object", "grab", "release"} <= fns)
        self.assertFalse(fns - functions(TEMP))

    def test_tangent_tools_break_and_unify(self):
        src = TOOLS / "tangent_tools" / "src" / "tangent_tools"
        tool = self.by_id["tangent_tools"]
        fns = {a[1] for a in tool["context_actions"] if a}
        self.assertTrue({"break_tangents", "unify_tangents",
                         "unify_tangents_to_default"} <= fns)
        self.assertFalse(fns - functions(src / "core.py"))
        main = (src / "main.py").read_text(encoding="utf-8")
        ui = (src / "ui.py").read_text(encoding="utf-8")
        for fn in fns:
            self.assertIn(fn, main)        # the toolbar calls them on main
        for fn in ("bounce_tangent", "flow_tangent", "cycle_match_tangent",
                   "cycle_match_first", "break_tangents", "unify_tangents",
                   "unify_tangents_to_default"):
            self.assertIn("core." + fn, ui)    # and the window has them all

    def test_badges_are_known(self):
        src = (ROOT / "atk_toolbar" / "atk_icons.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        badges = next(ast.literal_eval(n.value) for n in tree.body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "BADGES")
        for tool in registry():
            for v in tool.get("variants", []):
                if "badge" in v and len(v["badge"]) > 2:
                    self.assertIn(v["badge"], badges, (tool["id"], v["id"]))


class TempControlsHelpTests(unittest.TestCase):
    HELP = TEMP.parent / "atk_temp_controls_help"

    def setUp(self):
        self.html = (self.HELP / "help.html").read_text(encoding="utf-8")

    def test_pictures_are_there(self):
        import re
        pics = re.findall(r'<img src="([^"]+)"', self.html)
        self.assertGreaterEqual(len(pics), 3)
        for pic in pics:
            self.assertTrue((self.HELP / pic).is_file(), pic)

    def test_menu_topics_have_anchors(self):
        tc = load_tool(TEMP, FakeScene())
        self.assertIn("grab", [a for _l, a in tc.HELP_TOPICS])
        for _label, anchor in tc.HELP_TOPICS:
            self.assertIn('<a name="%s">' % anchor, self.html)
        self.assertEqual(Path(tc.help_path()), self.HELP / "help.html")

    def test_window_has_a_help_menu(self):
        src = TEMP.read_text(encoding="utf-8")
        self.assertIn("menuBar=True", src)
        self.assertIn('cmds.menu(label="Help"', src)

    def test_installer_copies_the_help(self):
        mel = (ROOT / "install_atk_toolbar.mel").read_text(encoding="utf-8")
        self.assertIn('"Temp_Controls_1_0_0/atk_temp_controls_help"', mel)
        self.assertIn("'atk_temp_controls_help'", mel)

    def test_toolbar_menu_opens_the_grab_help(self):
        tool = {t["id"]: t for t in registry()}["temp_controls"]
        self.assertIn("show_grab_help", [a[1] for a in tool["context_actions"] if a])


if __name__ == "__main__":
    unittest.main()
