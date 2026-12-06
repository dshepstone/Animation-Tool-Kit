"""Arc Tracer: the trail maths and rules (no Maya), and the toolbar wiring."""
import ast
import importlib.util
import math
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "animation tool kit scripts" / "Arc_Tracer_1_0_0"
spec = importlib.util.spec_from_file_location("arc_tracer_core", TOOL / "arc_tracer_core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


def translate(x, y, z):
    m = list(core.IDENTITY)
    m[12:15] = [x, y, z]
    return m


def rotate_y(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]


class ModifierTests(unittest.TestCase):
    def test_every_modifier_combination_has_one_action(self):
        seen = set()
        for shift in (False, True):
            for ctrl in (False, True):
                for alt in (False, True):
                    seen.add(core.action_for_modifiers(shift, ctrl, alt))
        self.assertEqual(seen, {a[0] for a in core.ACTIONS})

    def test_documented_shortcuts(self):
        self.assertEqual(core.action_for_modifiers(), "toggle")
        self.assertEqual(core.action_for_modifiers(shift=True), "create")
        self.assertEqual(core.action_for_modifiers(ctrl=True), "remove")
        self.assertEqual(core.action_for_modifiers(shift=True, ctrl=True), "camera")
        self.assertEqual(core.action_for_modifiers(alt=True), "offset")
        self.assertEqual(core.action_for_modifiers(shift=True, alt=True), "tracking")
        self.assertEqual(core.action_for_modifiers(ctrl=True, alt=True), "range")
        self.assertEqual(core.action_for_modifiers(True, True, True), "style")


class RangeTests(unittest.TestCase):
    def test_playback(self):
        self.assertEqual(core.trail_frames("playback", (1, 5), 3), [1, 2, 3, 4, 5])

    def test_around_follows_the_current_frame(self):
        self.assertEqual(core.trail_frames("around", (1, 100), 50, around=2), [48, 49, 50, 51, 52])

    def test_custom_reversed_and_step(self):
        self.assertEqual(core.trail_frames("custom", (1, 100), 1, custom=(10, 8)), [8, 9, 10])
        self.assertEqual(core.trail_frames("playback", (1, 2), 1, step=0.5), [1, 1.5, 2])

    def test_bad_values_are_clamped(self):
        self.assertEqual(len(core.trail_frames("around", (1, 2), 0, around=0)), 3)
        self.assertLessEqual(len(core.trail_frames("playback", (0, 1e9), 0)), 5000)


class MatrixTests(unittest.TestCase):
    def test_inverse_round_trip(self):
        m = core.mat_mult(rotate_y(30), translate(1, 2, 3))
        ident = core.mat_mult(m, core.mat_inverse(m))
        for a, b in zip(ident, core.IDENTITY):
            self.assertAlmostEqual(a, b)

    def test_still_camera_leaves_trail_unchanged(self):
        pts = [(0, 0, 0), (1, 2, 3), (4, 5, 6)]
        cams = [translate(0, 0, 10)] * 3
        out = core.camera_space_points(pts, cams, translate(0, 0, 10))
        for a, b in zip(out, pts):
            for x, y in zip(a, b):
                self.assertAlmostEqual(x, y)

    def test_camera_following_the_object_gives_a_still_trail(self):
        # Camera tracks the object: in camera space it never moves.
        pts = [(f, 0, 0) for f in range(5)]
        cams = [translate(f, 0, 10) for f in range(5)]
        out = core.camera_space_points(pts, cams, translate(4, 0, 10))
        for p in out:
            self.assertAlmostEqual(p[0], 4)

    def test_tracking_point_swings_with_rotation(self):
        mats = [rotate_y(0), rotate_y(90)]
        a, b = core.track_point((0, 0, 1), mats)
        self.assertAlmostEqual(a[2], 1)
        self.assertAlmostEqual(b[0], 1)

    def test_default_tracking_offset(self):
        self.assertEqual(core.default_tracking_offset(4, "x"), (3.0, 0.0, 0.0))
        self.assertEqual(core.default_tracking_offset(0), (0.0, 0.0, 10.0))


class StyleTests(unittest.TestCase):
    def test_cycle_wraps(self):
        name = core.STYLE_NAMES[0]
        for _ in core.STYLE_NAMES:
            name = core.next_style(name)
        self.assertEqual(name, core.STYLE_NAMES[0])
        self.assertEqual(core.next_style("nonsense"), core.STYLE_NAMES[0])

    def test_colors_past_now_future_and_fade(self):
        cols = core.frame_colors([1, 2, 3], 2, (1, 0, 0), (0, 0, 1))
        self.assertEqual(cols[0][:3], (1, 0, 0))
        self.assertEqual(cols[1][:3], (1.0, 1.0, 1.0))
        self.assertEqual(cols[2][:3], (0, 0, 1))
        faded = core.frame_colors([0, 5, 10], 0, (1, 0, 0), (0, 0, 1), fade=True)
        self.assertGreater(faded[0][3], faded[1][3])
        self.assertGreater(faded[1][3], faded[2][3])


class WiringTests(unittest.TestCase):
    def test_every_action_has_a_function(self):
        tree = ast.parse((TOOL / "arc_tracer.py").read_text(encoding="utf-8"))
        funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        for name in ("click", "show", "shutdown", "remove_all_trails", "action_create",
                     "action_remove", "action_camera", "action_offset", "action_tracking",
                     "action_range", "action_style"):
            self.assertIn(name, funcs)
        actions = next(n for n in tree.body if isinstance(n, ast.Assign)
                       and getattr(n.targets[0], "id", "") == "_ACTIONS")
        keys = {k.value for k in actions.value.keys}
        self.assertEqual(keys, {a[0] for a in core.ACTIONS} | {a[0] for a in core.EXTRA_ACTIONS})
        self.assertIn("action_visibility", funcs)
        self.assertEqual(core.action_label("visibility"), "Hide / Show Arc Trails")

    def test_undo_refreshes_once_and_redraws(self):
        text = (TOOL / "arc_tracer.py").read_text(encoding="utf-8")
        # The Undo/Redo events go through the de-duplicating handler, and
        # every update asks the viewports to redraw.
        self.assertIn('scriptJob(event=[event, _on_undo_redo])', text)
        self.assertIn("scheduleRefreshAllViews", text)
        self.assertIn("if trails_hidden():", text)

    def test_plugin_registers_the_node(self):
        text = (TOOL / "arc_tracer_node.py").read_text(encoding="utf-8")
        for needed in ("def initializePlugin", "def uninitializePlugin", "maya_useNewAPI",
                       "registerDrawOverrideCreator", '"atkArcTrail"'):
            self.assertIn(needed, text)

    def test_plugin_keeps_array_data_alive(self):
        # MFn*ArrayData.array() references the data object; reading it from
        # a temporary asMObject() gave an empty trail (nothing drawn).
        text = (TOOL / "arc_tracer_node.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"ArrayData\([^)]*asMObject\(\)\)\.array\(\)")
        self.assertIn("om.MPointArray(values)", text)


if __name__ == "__main__":
    unittest.main()
