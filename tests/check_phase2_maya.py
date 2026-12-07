"""Run with mayapy. Temp Controls 1.1.0 against real Maya: object space,
grab (keep motion and hold pose), release, bake down, cancel and undo.

Micro Mode is a viewport drag tool: check it by hand in Maya (see the
1.1.37 release notes); its maths is covered by test_phase2_tools.py.
"""
import sys
from pathlib import Path

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "animation tool kit scripts" / "Temp_Controls_1_0_0"))
import temp_controls as tc

tc._highlighted_range = lambda: None
FAILS = []


def check(name, ok, detail=""):
    print("%s %s %s" % ("PASS" if ok else "FAIL", name, detail))
    if not ok:
        FAILS.append(name)


def wpos(node, t):
    cmds.currentTime(t, update=True)
    return cmds.xform(node, q=True, ws=True, rp=True)


def near(a, b, tol=1e-3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def plus(p, dx=0, dy=0, dz=0):
    return [p[0] + dx, p[1] + dy, p[2] + dz]


def scene():
    """An FK arm (the shoulder swings, the hand is keyed) and a prop."""
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=0, maxTime=20)
    cmds.keyTangent(g=True, inTangentType="linear", outTangentType="linear")
    shoulder = cmds.circle(name="shoulder_ctrl")[0]
    hand = cmds.circle(name="hand_ctrl")[0]
    cmds.parent(hand, shoulder)
    cmds.setAttr(hand + ".tx", 10)
    for t, ry in ((0, 0), (10, 45), (20, 90)):
        cmds.setKeyframe(shoulder, at="ry", t=t, v=ry)
    for t, tz in ((0, 0), (10, 3), (20, 0)):
        cmds.setKeyframe(hand, at="tz", t=t, v=tz)
    prop = cmds.spaceLocator(name="prop")[0]
    for t in (0, 20):
        cmds.setKeyframe(prop, at="tx", t=t, v=0)
    return "|shoulder_ctrl|hand_ctrl", "|prop"


KEYS = (0, 10, 20)

# ---- object space: the temp's axes are the control's own axes ------------
hand, prop = scene()
before = {t: wpos(hand, t) for t in KEYS + (5, 15)}
cmds.currentTime(10)
cmds.select(hand)
temp = tc.create("object")[0]
frame = cmds.listRelatives(temp, parent=True, fullPath=True)[0]
check("object create", frame.split("|")[-1].startswith("atkTempAxes_"), frame)
check("object keeps motion", all(near(wpos(hand, t), before[t]) for t in KEYS))
cmds.currentTime(10)
m = cmds.xform(hand, q=True, ws=True, matrix=True)
axis_x = m[0:3]
cmds.setAttr(temp + ".tx", cmds.getAttr(temp + ".tx") + 2)
cmds.setKeyframe(temp, at="tx", t=10)
check("object tx moves along the control's X",
      near(wpos(hand, 10), [before[10][i] + 2 * axis_x[i] for i in range(3)]), wpos(hand, 10))
tc.bake_down()
check("object bake removes setup", not cmds.objExists(tc.ROOT))

# ---- grab (keep motion) -------------------------------------------------
hand, prop = scene()
cmds.select(hand)
temp = tc.create("world")[0]
cmds.currentTime(10)
cmds.select(temp, prop)
temp = tc.grab()[0]
check("grab keeps motion", all(near(wpos(hand, t), before[t]) for t in KEYS + (5, 15)),
      [wpos(hand, t) for t in KEYS])
cmds.setKeyframe(prop, at="tx", t=20, v=4)
check("after grab: moves with the prop", near(wpos(hand, 20), plus(before[20], 4)),
      wpos(hand, 20))
check("before grab: does not", near(wpos(hand, 5), before[5]), wpos(hand, 5))
cmds.currentTime(15)
cmds.select(temp)
temp = tc.release()[0]
# The prop is now at 2 on frame 10 and 3 on 15: the hand rides it from 10.
check("release keeps motion", near(wpos(hand, 15), plus(before[15], 3))
      and near(wpos(hand, 20), plus(before[20], 4)), (wpos(hand, 15), wpos(hand, 20)))
cmds.setKeyframe(prop, at="tx", t=20, v=10)
check("after release: prop no longer carries it", near(wpos(hand, 20), plus(before[20], 4)),
      wpos(hand, 20))
cmds.select(temp)
tc.bake_down()
check("bake after grab/release", near(wpos(hand, 20), plus(before[20], 4))
      and near(wpos(hand, 5), before[5]) and not cmds.objExists(tc.ROOT))

# ---- grab (hold pose) -----------------------------------------------------
hand, prop = scene()
tc.set_option(tc.OPT_GRAB, "hold")
cmds.select(hand)
temp = tc.create("world")[0]
cmds.currentTime(10)
cmds.select(temp, prop)
temp = tc.grab()[0]
check("hold: still at the switch frame", near(wpos(hand, 10), before[10]))
check("hold: sticks to the prop", near(wpos(hand, 20), before[10]), wpos(hand, 20))
cmds.setKeyframe(prop, at="tx", t=20, v=3)
check("hold: rides the prop", near(wpos(hand, 20), plus(before[10], 3)), wpos(hand, 20))
tc.set_option(tc.OPT_GRAB, "keep")
cmds.select(temp)
tc.cancel()
check("cancel after grab restores", near(wpos(hand, 20), before[20])
      and not cmds.objExists(tc.ROOT))

# ---- undo ----------------------------------------------------------------
hand, prop = scene()
cmds.select(hand)
temp = tc.create("world")[0]
cmds.currentTime(10)
cmds.select(temp, prop)
tc.grab()
cmds.undo()
check("grab is one undo", not cmds.ls("*_spaces") and cmds.objExists(temp)
      and cmds.listRelatives(temp, parent=True)[0] == tc.ROOT)

# ---- group members can grab too ------------------------------------------
hand, prop = scene()
foot = cmds.circle(name="foot_ctrl")[0]
cmds.setKeyframe(foot, at="tx", t=0, v=2)
cmds.setKeyframe(foot, at="tx", t=20, v=6)
foot_before = {t: wpos(foot, t) for t in KEYS}
cmds.select(hand, foot)
made = tc.create("group")
cmds.currentTime(10)
cmds.select(made[1], prop)
tc.grab()
cmds.setKeyframe(prop, at="tx", t=20, v=5)
check("group member grab", near(wpos(foot, 20), plus(foot_before[20], 5))
      and near(wpos(hand, 20), before[20]), (wpos(foot, 20), wpos(hand, 20)))
tc.bake_down()
check("group bake after grab", not cmds.objExists(tc.ROOT))

print("\n%d failure(s)" % len(FAILS))
maya.standalone.uninitialize()
sys.exit(1 if FAILS else 0)
