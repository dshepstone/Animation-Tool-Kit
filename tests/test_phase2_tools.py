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

    def test_units_per_pixel(self):
        # 90 degree lens, 10 units away: the view is 20 units wide.
        self.assertAlmostEqual(self.mm.units_per_pixel(10, 1000, 90), 0.02)
        # Twice as far covers twice as much.
        self.assertAlmostEqual(self.mm.units_per_pixel(20, 1000, 90), 0.04)
        # Orthographic: the ortho width over the port width.
        self.assertAlmostEqual(self.mm.units_per_pixel(5, 500, ortho_width=50), 0.1)
        # Never zero, even at the camera.
        self.assertGreater(self.mm.units_per_pixel(0, 1000, 90), 0)

    def test_view_plane_delta(self):
        d = self.mm.view_plane_delta((1, 0, 0), (0, 1, 0), 10, -5, 0.02, 0.1)
        for got, want in zip(d, (0.02, -0.01, 0.0)):
            self.assertAlmostEqual(got, want)
        # A tilted camera moves along its own axes.
        r = (math.sqrt(.5), 0, -math.sqrt(.5))
        d = self.mm.view_plane_delta(r, (0, 1, 0), 100, 0, 0.01, 1.0)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in d)), 1.0)

    def test_channel_steps(self):
        self.assertEqual(self.mm.channel_step("rotateX", "doubleAngle"), self.mm.STEP_ANGLE)
        self.assertEqual(self.mm.channel_step("scaleY", "double"), self.mm.STEP_SCALE)
        self.assertEqual(self.mm.channel_step("footRoll", "double"), self.mm.STEP_LINEAR)

    def test_modifiers(self):
        self.assertEqual(self.mm.modifier_name(0), "none")
        self.assertEqual(self.mm.modifier_name(1), "shift")
        self.assertEqual(self.mm.modifier_name(4), "ctrl")
        self.assertEqual(self.mm.modifier_name(5), "ctrl")
        self.assertEqual(self.mm.modifier_name(8), "none")   # Alt: Maya's camera

    def test_shift_lock(self):
        self.assertIsNone(self.mm.lock_axis(1, 2))
        self.assertEqual(self.mm.lock_axis(8, 3), "x")
        self.assertEqual(self.mm.lock_axis(-2, -9), "y")
        self.assertEqual(self.mm.lock_axis(50, 0, "y"), "y")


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
        wanted = {tool["launch_fn"]} | {a[1] for a in tool["context_actions"] if a}
        self.assertFalse(wanted - functions(MICRO))
        self.assertTrue((TOOLS / "Micro_Mode_1_0_0" / "micro_mode.png").exists())
        self.assertIn("Micro_Mode_1_0_0/micro_mode.py", self.mel)
        self.assertIn("Micro_Mode_1_0_0/micro_mode.png", self.mel)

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
