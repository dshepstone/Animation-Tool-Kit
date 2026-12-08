"""1.1.37 (expansion plan phase 2): Micro Mode and the Temp Controls
object space, grab and release, the parts that need no Maya.

Behaviour against real Maya lives in check_phase2_maya.py (mayapy).
"""
import ast
import math
from pathlib import Path
import unittest

from fake_maya import FakeScene, load_tool

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "animation tool kit scripts"
MICRO = TOOLS / "Micro_Mode_1_0_0" / "micro_mode.py"
TEMP = TOOLS / "Temp_Controls_1_0_0" / "temp_controls.py"


def registry():
    tree = ast.parse((ROOT / "atk_toolbar" / "atk_loader.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "TOOL_REGISTRY":
            return ast.literal_eval(node.value)


def functions(path):
    return {n.name for n in ast.parse(path.read_text(encoding="utf-8")).body
            if isinstance(n, ast.FunctionDef)}


class MicroMathTests(unittest.TestCase):
    def setUp(self):
        self.mm = load_tool(MICRO, FakeScene())

    def test_speed_is_clamped(self):
        self.assertAlmostEqual(self.mm.speed_factor(10), 0.1)
        self.assertAlmostEqual(self.mm.speed_factor(500), 1.0)
        self.assertAlmostEqual(self.mm.speed_factor(0), 0.001)
        self.assertAlmostEqual(self.mm.speed_factor("bad"), 0.1)

    def drag(self, start, steps, factor):
        """Play a manipulator drag through slow_value: like Maya's
        manipulators, each step is added to the channel's current value."""
        state = self.mm.new_channel(start)
        value = start
        for step in steps:
            out = self.mm.slow_value(state, value + step, factor)
            if out is not None:
                value = out
            # Maya echoes the written value back: nothing more to do.
            self.assertIsNone(self.mm.slow_value(state, value, factor))
        return value

    def test_drag_is_slowed_to_the_speed(self):
        self.assertAlmostEqual(self.drag(3.0, [0.5] * 40, 0.1), 5.0)    # 20 -> 2
        self.assertAlmostEqual(self.drag(0.0, [9.0] * 5, 0.5), 22.5)

    def test_back_and_forth(self):
        self.assertAlmostEqual(self.drag(0.0, [1, 1, 1, 1, -1, -1, -1, -1, -1, -1], 0.25), -0.5)

    def test_full_speed_changes_nothing(self):
        self.assertAlmostEqual(self.drag(1.0, [2, 3, 4], 1.0), 10.0)

    def test_uneven_mouse_steps(self):
        steps = [0.1, 2.0, -0.3, 5.0, 0.01, -1.2, 3.3]
        self.assertAlmostEqual(self.drag(-4.0, steps, 0.05), -4.0 + sum(steps) * 0.05)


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

    def test_micro_mode_entry(self):
        tool = self.by_id["micro_mode"]
        self.assertEqual(tool["group"], "viewport")
        ids = [t["id"] for t in registry()]
        self.assertEqual(ids.index("micro_mode"), ids.index("micro_manipulator") + 1)
        wanted = {tool["launch_fn"]} | {a[1] for a in tool["context_actions"] if a} \
            | {v["fn"] for v in tool["variants"]}
        self.assertEqual([v["id"] for v in tool["variants"]], ["move", "rotate"])
        self.assertFalse(wanted - functions(MICRO))
        self.assertTrue((TOOLS / "Micro_Mode_1_0_0" / "micro_mode.png").exists())
        self.assertIn("Micro_Mode_1_0_0/micro_mode.py", self.mel)
        self.assertIn("Micro_Mode_1_0_0/micro_mode.png", self.mel)

    def test_micro_drag_hooks_are_python(self):
        # Contexts edited from Python run their string commands as Python:
        # a MEL python("...") wrapper raises NameError in Maya.
        mm = load_tool(MICRO, FakeScene())
        for kind in ("move", "rotate"):
            cmd, node_type = mm._hook("pre_drag", kind)
            self.assertEqual(node_type, "transform")
            self.assertNotIn('python(', cmd)
            compile(cmd, "<hook>", "exec")
            self.assertIn("micro_mode.pre_drag({!r})".format(kind), cmd)

    def test_temp_controls_phase2_actions(self):
        tool = self.by_id["temp_controls"]
        self.assertEqual(tool["version"], "1.1.0")
        fns = {v["fn"] for v in tool["variants"]} | {a[1] for a in tool["context_actions"] if a}
        self.assertTrue({"create_object", "grab", "release"} <= fns)
        self.assertFalse(fns - functions(TEMP))

    def test_badges_are_known(self):
        src = (ROOT / "atk_toolbar" / "atk_icons.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        badges = next(ast.literal_eval(n.value) for n in tree.body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "BADGES")
        for tool in registry():
            for v in tool.get("variants", []):
                if "badge" in v and len(v["badge"]) > 2:
                    self.assertIn(v["badge"], badges, (tool["id"], v["id"]))
        self.assertIn('"micro":', src)


if __name__ == "__main__":
    unittest.main()
