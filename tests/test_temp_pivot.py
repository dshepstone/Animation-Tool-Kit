"""Temp Pivot: the pivot maths, the toolbar entry and the installer.

The live handle (objects following it, finishing, undo / redo, auto-key)
needs real Maya: tests/check_temp_pivot_maya.py, run with mayapy."""
from pathlib import Path
import importlib.util
import math
import random
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "animation tool kit scripts" / "Temp_Pivot_Tool_1_0_5" / "temp_pivot.py"


def load():
    saved = {k: sys.modules.pop(k, None) for k in ("maya", "maya.cmds")}
    try:
        spec = importlib.util.spec_from_file_location("temp_pivot_test", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)          # no Maya: maths only
    finally:
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v
    return mod


def rot(axis, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    rows = {0: [[1, 0, 0], [0, c, s], [0, -s, c]],
            1: [[c, 0, -s], [0, 1, 0], [s, 0, c]],
            2: [[c, s, 0], [-s, c, 0], [0, 0, 1]]}[axis]
    return rows


def matrix(rows, t=(0, 0, 0), scale=1.0):
    out = []
    for r in rows:
        out += [v * scale for v in r] + [0.0]
    return out + list(t) + [1.0]


class MathTests(unittest.TestCase):
    def setUp(self):
        self.tp = load()

    def near(self, a, b, places=6):
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, places)

    def test_inverse(self):
        rnd = random.Random(7)
        for _ in range(30):
            m = self.tp.mat_mul(matrix(rot(0, rnd.uniform(-180, 180)), scale=rnd.uniform(.5, 3)),
                                matrix(rot(1, rnd.uniform(-180, 180)),
                                       t=[rnd.uniform(-9, 9) for _ in range(3)]))
            self.near(self.tp.mat_mul(m, self.tp.mat_inverse(m)), matrix(rot(0, 0)))

    def test_offset_round_trip(self):
        """An object keeps its place relative to a handle that turns."""
        obj = matrix(rot(2, 20), t=(4, 2, 1))
        h0 = matrix(rot(1, 30), t=(1, 1, 0))
        offset = self.tp.mat_mul(obj, self.tp.mat_inverse(h0))
        self.near(self.tp.mat_mul(offset, h0), obj)
        h1 = self.tp.mat_mul(matrix(rot(1, 90)), h0)
        moved = self.tp.mat_mul(offset, h1)
        self.near(self.tp.mat_mul(moved, self.tp.mat_inverse(h1)), offset)

    def test_point_times(self):
        m = matrix(rot(1, 90), t=(1, 2, 3))
        self.near(self.tp.point_times([1, 0, 0], m), [1, 2, 2])

    def test_axes_drop_scale_and_shear(self):
        m = matrix(rot(1, 30), scale=3.0)
        m[4] += .4                                 # shear into Y
        ax = self.tp.axes_of(m)
        for v in ax:
            self.assertAlmostEqual(sum(x * x for x in v), 1.0, 6)
        self.assertAlmostEqual(sum(a * b for a, b in zip(ax[0], ax[1])), 0.0, 6)
        self.near(ax[0], rot(1, 30)[0])

    def test_compose(self):
        self.assertEqual(self.tp.compose(self.tp.WORLD_AXES, [1, 2, 3])[12:15], [1, 2, 3])

    def test_middle_of_is_the_middle_of_the_box(self):
        pts = [(4.19, 4.17, 3.54), (2, 6.41, .51), (10, 0, 0)]
        self.near(self.tp.middle_of(pts), [6.0, 3.205, 1.77], 3)
        self.assertIsNone(self.tp.middle_of([]))


class EditModeTests(unittest.TestCase):
    def test_uses_the_toggle_because_the_flag_is_read_only(self):
        """editPivotMode on manipMoveContext can only be queried, and the
        manipulator's context is "Move", not the "moveSuperContext" tool.
        Turning it on runs Maya's ctxEditMode toggle, only when needed."""
        tp = load()
        state = {"on": False, "toggles": 0, "ctx": []}

        class Cmds(object):
            def currentCtx(self):
                return "moveSuperContext"

            def contextInfo(self, ctx, c=False):
                return "manipMove"

            def manipMoveContext(self, ctx, query=False, editPivotMode=False):
                state["ctx"].append(ctx)
                return state["on"]

        class Mel(types.ModuleType):
            def eval(self, cmd):
                self.last = cmd
                state["toggles"] += 1
                state["on"] = not state["on"]
        mel = Mel("maya.mel")
        maya = types.ModuleType("maya")
        maya.mel = mel
        saved = {k: sys.modules.get(k) for k in ("maya", "maya.mel")}
        sys.modules["maya"], sys.modules["maya.mel"] = maya, mel
        try:
            tp.cmds = Cmds()
            self.assertTrue(tp._set_edit_mode(True))
            self.assertTrue(tp._set_edit_mode(True))      # already on: no toggle
            self.assertEqual(state["toggles"], 1)
            self.assertEqual(mel.last, "ctxEditMode")
            self.assertTrue(tp._set_edit_mode(False))
            self.assertEqual(state["toggles"], 2)
            self.assertEqual(set(state["ctx"]), {"Move"})
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


class RegistryTests(unittest.TestCase):
    def test_entry_files_and_installer(self):
        loader = (ROOT / "atk_toolbar" / "atk_loader.py").read_text(encoding="utf-8")
        self.assertIn('"module":    "temp_pivot",', loader)
        self.assertIn('"extra_modules": ["temp_pivot_tool"]', loader)
        mel = (ROOT / "install_atk_toolbar.mel").read_text(encoding="utf-8")
        self.assertIn("Temp_Pivot_Tool_1_0_5/temp_pivot.py", mel)
        self.assertIn("Temp_Pivot_Tool_1_0_5/temp_pivot_tool.py", mel)
        tp = load()
        for fn in ("temp_pivot", "centered", "world_space", "to_last_object",
                   "edit_pivot", "reset", "finish", "show_rig_window"):
            self.assertTrue(callable(getattr(tp, fn)), fn)
        import re
        block = loader[loader.index('"module":    "temp_pivot",'):]
        block = block[:block.index('"id":        "onion_skin"')]
        for fn in re.findall(r'"fn": "(\w+)"', block) + re.findall(r'",\s+"(\w+)"\)', block):
            self.assertTrue(callable(getattr(tp, fn, None)), fn)


if __name__ == "__main__":
    unittest.main()
