"""Run with mayapy. Checks which keys the quick tangent buttons change.

Uses real Maya curves, keyTangent, key selection and undo.  Only the
interactive Time Slider (``timeControl``) is substituted in standalone Maya.
"""
import sys
from pathlib import Path

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "animation tool kit scripts/tangent_tools/src"))
from tangent_tools import core

FRAMES = (1, 5, 10, 15, 20)


class Slider(object):
    """Stand-in Time Slider: a highlight range and Channel Box narrowing."""
    range = None
    attrs = None

    def timeControl(self, slider, **flags):
        if flags.get("rangeVisible"):
            return self.range is not None
        if flags.get("rangeArray"):
            return list(self.range)
        if flags.get("animCurveNames"):
            sel = cmds.ls(selection=True) or []
            if not sel:
                return []
            kw = {"attribute": self.attrs} if self.attrs else {}
            return cmds.keyframe(sel, query=True, name=True, **kw) or []
        raise RuntimeError("unexpected timeControl flags %r" % flags)


class Cmds(object):
    def __init__(self, slider):
        self.slider = slider

    def __getattr__(self, name):
        if name == "timeControl":
            return self.slider.timeControl
        return getattr(cmds, name)


SLIDER = Slider()
core.cmds = Cmds(SLIDER)
core.mel.eval = lambda *a, **k: "timeControl1"


def reset():
    cmds.file(new=True, force=True)
    cmds.undoInfo(state=True)
    cmds.keyTangent(g=True, itt="clamped", ott="clamped")
    SLIDER.range = None
    SLIDER.attrs = None
    for node in ("ball", "box"):
        cmds.createNode("transform", name=node)
        for attr in ("tx", "ty"):
            for f in FRAMES:
                cmds.setKeyframe(node, attribute=attr, time=f, value=f * 2,
                                 itt="clamped", ott="clamped")
    cmds.select("ball")
    cmds.selectKey(clear=True)
    cmds.currentTime(1)


def tangents():
    """{(node.attr, frame): (in, out)} for every key in the scene."""
    out = {}
    for node in ("ball", "box"):
        for attr in ("tx", "ty"):
            plug = "%s.%s" % (node, attr)
            for f in FRAMES:
                itt = cmds.keyTangent(plug, q=True, time=(f, f), itt=True)[0]
                ott = cmds.keyTangent(plug, q=True, time=(f, f), ott=True)[0]
                out[(plug, f)] = (itt, ott)
    return out


def changed(before):
    after = tangents()
    return {k: after[k] for k in after if after[k] != before[k]}


def check(name, setup, kind, expect_keys, expect_value):
    reset()
    setup()
    before = tangents()
    core.set_tangent_type(kind)
    diff = changed(before)
    assert set(diff) == set(expect_keys), "%s: changed %s, expected %s" % (
        name, sorted(diff), sorted(expect_keys))
    for k, v in diff.items():
        assert v == expect_value, "%s: %s became %s, expected %s" % (name, k, v, expect_value)
    cmds.undo()
    assert not changed(before), "%s: one undo did not restore every key" % name
    print("PASS: " + name)


def main():
    lin = ("linear", "linear")

    # 1. Timeline cursor on a key, nothing highlighted.
    check("timeline: only the key on the current frame",
          lambda: cmds.currentTime(10), "linear",
          [("ball.tx", 10), ("ball.ty", 10)], lin)

    # 1b. Channel Box narrowing on the current frame.
    def cb():
        cmds.currentTime(10)
        SLIDER.attrs = ["ty"]
    check("timeline: Channel Box channel narrows it",
          cb, "linear", [("ball.ty", 10)], lin)

    # 1c. Cursor between keys changes nothing.
    check("timeline: no key on the current frame changes nothing",
          lambda: cmds.currentTime(7), "linear", [], lin)

    # 2. Shift-dragged range 5-15 (rangeArray reports [5, 16]).
    def rng():
        SLIDER.range = (5, 16)
    check("timeline: highlighted range only",
          rng, "auto_legacy",
          [(p, f) for p in ("ball.tx", "ball.ty") for f in (5, 10, 15)],
          ("spline", "spline"))

    # 3. Keys selected in the Graph Editor (any object).
    def sel():
        cmds.currentTime(1)
        cmds.selectKey("ball.tx", time=(5, 5))
        cmds.selectKey("box.ty", time=(20, 20), add=True)
    check("graph editor: only the selected keys",
          sel, "linear", [("ball.tx", 5), ("box.ty", 20)], lin)

    # 3b. Stepped changes only the out tangent of selected keys.
    def sel2():
        cmds.selectKey("ball.tx", time=(5, 10))
    check("graph editor: stepped on selected keys",
          sel2, "stepped", [("ball.tx", 5), ("ball.tx", 10)],
          ("clamped", "step"))

    # 4. Graph Editor with nothing selected: key under the current frame.
    def ge():
        cmds.currentTime(15)
        cmds.selectKey(clear=True)
    check("graph editor: nothing selected, key on current frame",
          ge, "linear", [("ball.tx", 15), ("ball.ty", 15)], lin)

    # 5. Break / Unify on several selected keys, one undo each.
    reset()
    lock = lambda f: cmds.keyTangent("ball.tx", q=True, time=(f, f), lock=True)[0]
    angles = lambda f: (cmds.keyTangent("ball.tx", q=True, time=(f, f), inAngle=True)[0],
                        cmds.keyTangent("ball.tx", q=True, time=(f, f), outAngle=True)[0])
    cmds.selectKey("ball.tx", time=(5, 10))
    assert core.break_tangents() == 2
    assert not lock(5) and not lock(10) and lock(1) and lock(15), "break: wrong keys"
    cmds.undo()
    assert lock(5) and lock(10), "break: one undo did not relock"
    core.break_tangents()
    cmds.keyTangent("ball.tx", edit=True, time=(5, 5), inAngle=40)
    cmds.keyTangent("ball.tx", edit=True, time=(5, 5), outAngle=-30)
    assert core.unify_tangents() == 2
    a_in, a_out = angles(5)
    assert lock(5) and lock(10), "unify: not locked"
    assert abs(a_in - 40) < 1e-3 and abs(a_out + 30) < 1e-3, ("unify moved handles", angles(5))
    cmds.undo()
    assert not lock(5), "unify: one undo did not unlock"
    assert core.unify_tangents_to_default() == 2
    a_in, a_out = angles(5)
    itt, ott = core.default_tangent_types()
    assert lock(5) and abs(a_in - a_out) < 1e-3, ("unify to default", angles(5))
    assert cmds.keyTangent("ball.tx", q=True, time=(5, 5), itt=True)[0] == itt
    assert cmds.keyTangent("ball.tx", q=True, time=(5, 5), ott=True)[0] == ott
    print("PASS: break / unify (keep handles) / unify to default on selected keys")

    reset()
    cmds.selectKey("ball.tx", time=(5, 5))
    cmds.selectKey("ball.tx", time=(15, 15), add=True)
    before = tangents()
    assert core.flow_tangent() == 2
    assert set(changed(before)) == {("ball.tx", 5), ("ball.tx", 15)}
    cmds.undo()
    assert tangents() == before
    print("PASS: sparse Flow preserves gaps and supports undo")

    reset()
    cmds.selectKey("ball.tx", time=(5, 5))
    cmds.selectKey("box.ty", time=(10, 10), add=True)
    def weighted(plug):
        return cmds.keyTangent(plug, q=True, weightedTangents=True)[0]
    assert not weighted("ball.tx") and not weighted("box.ty")
    core.set_weighted(True)
    assert weighted("ball.tx") and weighted("box.ty") and not weighted("ball.ty")
    cmds.undo()
    assert not weighted("ball.tx") and not weighted("box.ty")
    print("PASS: weighted tangents affect only target curves in one undo step")

    reset()
    cmds.keyTangent("ball.tx", edit=True, time=(20, 20), lock=False)
    cmds.keyTangent("ball.tx", edit=True, time=(20, 20), inAngle=27, outAngle=-12)
    cmds.selectKey("ball.tx", time=(1, 1))
    assert core.cycle_match_tangent(reverse=False) == 1
    first = cmds.keyTangent("ball.tx", q=True, time=(1, 1), inAngle=True, outAngle=True)
    assert abs(first[0]-27) < .001 and abs(first[1]+12) < .001, first
    print("PASS: reverse Cycle Match copies asymmetric handles")
    for action in (core.break_tangents, core.unify_tangents, core.unify_tangents_to_default):
        reset()
        cmds.keyTangent("ball.tx", edit=True, time=(5, 10), lock=False)
        cmds.selectKey("ball.tx", time=(1, 5))
        cmds.selectKey("ball.tx", time=(15, 20), add=True)
        locks = lambda: cmds.keyTangent("ball.tx", q=True, lock=True)
        original = locks()
        action()
        desired = action is not core.break_tangents
        assert locks() == [desired, desired, False, desired, desired], locks()
        cmds.undo()
        assert locks() == original, (action, locks())
    print("PASS: mixed handle locks and sparse selections undo exactly")

    # Compare the large-selection path to Maya's native commands. Exercise
    # undo/redo and ensure the tracker reconnects for the next real key move.
    import math
    from unittest.mock import patch
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                           "animation tool kit scripts/Timeline_Ticks_1_0_0"))
    import timeline_ticks as ticks
    reset()
    tracker = ticks.start_tracking()
    try:
        curve = cmds.keyframe("ball.tx", q=True, name=True)[0]
        for i in range(21, 190):
            cmds.setKeyframe("ball.tx", time=i, value=math.sin(i/5.0))
        cmds.keyTangent(curve, edit=True, weightedTangents=True)
        cmds.keyTangent(curve, edit=True, lock=False)
        cmds.keyTangent(curve, edit=True, time=(35, 35), inAngle=12, outAngle=-19)
        cmds.keyTangent(curve, edit=True, time=(65, 80), lock=True)
        SLIDER.attrs = ["tx"]
        SLIDER.range = (22, 188)
        control = ticks.Controller(core.cmds, "slider", lambda frame: frame / 24.0)
        cmds.currentTime(55)
        assert control.apply("Current frame", kind="Breakdown") == 1

        def handles():
            return {f: cmds.keyTangent(curve, q=True, **{f: True})
                    for f in ("ia", "oa", "iw", "ow", "lock", "itt", "ott")}

        before = handles()
        with patch.object(core, "_flow_command", return_value=None):
            assert core.flow_tangent() == 166
        expected = handles()
        cmds.undo()
        assert handles()["lock"] == before["lock"], "Native undo failed to restore locks"
        assert core.flow_tangent() == 166
        assert cmds.pluginInfo("atk_flow_command.py", q=True, loaded=True)
        assert tracker.key_callback is not None

        def compare(reference):
            result = handles()
            for flag, values in reference.items():
                for i, value in enumerate(values):
                    actual = result[flag][i]
                    if flag in ("ia", "oa", "iw", "ow"):
                        assert abs(value - actual) < .001, (i, flag, value, actual)
                    else:
                        assert value == actual, (i, flag, value, actual)

        compare(expected)
        cmds.undo()
        compare(before)
        cmds.redo()
        compare(expected)
        cmds.keyframe(curve, edit=True, time=(55, 55), timeChange=55.5)
        tracker.flush()
        assert 55.5 in control.visible_marks()
        print("PASS: dense weighted Flow matches native commands, undo, redo and label tracking")
    finally:
        ticks.shutdown()
    print("ALL PASS")


if __name__ == "__main__":
    try:
        main()
    finally:
        maya.standalone.uninitialize()
