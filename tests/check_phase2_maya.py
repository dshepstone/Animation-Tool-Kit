"""Run with mayapy. Temp Controls 1.1.0 against real Maya: object space,
grab (keep motion and hold pose), release, bake down, cancel and undo.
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


FRAMES = range(0, 21)
KEEP_TOL = 0.06      # temp_controls.TOL_POS plus rounding


def motion(node):
    return {t: wpos(node, t) for t in FRAMES}


def kept(a, b):
    """Frames where motion *b* is not *a* (within the keep-motion tolerance)."""
    return [t for t in a if not near(a[t], b[t], KEEP_TOL)]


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
# "Keeps motion" means nothing moves on any frame compared with the motion
# the temp control gave before the grab (between the rig's keys a world
# space temp control moves on its own curves, so that is the reference).
hand, prop = scene()
cmds.select(hand)
temp = tc.create("world")[0]
driven = motion(hand)
check("temp control keeps the keyed poses", all(near(driven[t], before[t]) for t in KEYS))
cmds.currentTime(10)
cmds.select(temp, prop)
temp = tc.grab()[0]
check("grab keeps motion", not kept(driven, motion(hand)), kept(driven, motion(hand)))
cmds.setKeyframe(prop, at="tx", t=20, v=4)
check("after grab: moves with the prop", near(wpos(hand, 20), plus(before[20], 4)),
      wpos(hand, 20))
check("before grab: does not", near(wpos(hand, 5), driven[5]), wpos(hand, 5))
cmds.currentTime(15)
cmds.select(temp)
temp = tc.release()[0]
# The prop is now at 2 on frame 10 and 3 on 15: the hand rides it from 10.
check("release keeps motion", near(wpos(hand, 15), plus(driven[15], 3), KEEP_TOL)
      and near(wpos(hand, 20), plus(driven[20], 4), KEEP_TOL), (wpos(hand, 15), wpos(hand, 20)))
cmds.setKeyframe(prop, at="tx", t=20, v=10)
check("after release: prop no longer carries it", near(wpos(hand, 20), plus(before[20], 4)),
      wpos(hand, 20))
pre_bake = motion(hand)
cmds.select(temp)
tc.bake_down()
# Bake Down keys the rig control on the bake frames; between them the rig's
# own curves interpolate in its parent space.
baked = sorted(set(cmds.keyframe(hand, q=True, tc=True) or []))
check("bake after grab/release keeps the keyed poses",
      all(near(wpos(hand, t), pre_bake[t], KEEP_TOL) for t in baked if t in pre_bake)
      and near(wpos(hand, 20), plus(before[20], 4), KEEP_TOL)
      and not cmds.objExists(tc.ROOT), baked)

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
cmds.select(clear=True)            # nothing selected: bake them all
tc.bake_down()
check("group bake after grab", not cmds.objExists(tc.ROOT))

# ---- a carried prop: keep motion on every frame, with few keys -------------
hand, prop = scene()
for t, x, ry in ((0, 0, 0), (7, 6, 30), (13, 2, 90), (20, 8, 120)):
    cmds.setKeyframe(prop, at="tx", t=t, v=x)
    cmds.setKeyframe(prop, at="ry", t=t, v=ry)
cmds.select(hand)
temp = tc.create("world")[0]
driven = motion(hand)
cmds.currentTime(5)
cmds.select(temp, prop)
temp = tc.grab()[0]
check("grab a moving prop keeps motion", not kept(driven, motion(hand)),
      kept(driven, motion(hand)))
keys = cmds.keyframe(temp + ".tx", q=True, tc=True) or []
check("... with fewer keys than frames", len(keys) < len(FRAMES), len(keys))
cmds.currentTime(15)
cmds.select(temp)
temp = tc.release()[0]
check("release from a moving prop keeps motion", not kept(driven, motion(hand)),
      kept(driven, motion(hand)))
cmds.setKeyframe(prop, at="tz", t=20, v=9)
check("released: the prop no longer carries it", near(wpos(hand, 20), driven[20], KEEP_TOL),
      wpos(hand, 20))
tc.cancel()

# ---- create follows the rig on every frame ------------------------------
# The rig's parent group is animated on other frames than the control and
# is mirrored (negative scale), like an IK hand control on the right side.
cmds.file(new=True, force=True)
cmds.playbackOptions(minTime=0, maxTime=20)
grp = cmds.group(empty=True, name="R_ik_grp")
cmds.setAttr(grp + ".sz", -1)
cmds.setAttr(grp + ".ry", 180)
ik = cmds.circle(name="R_ik_ctrl")[0]
ik = cmds.parent(ik, grp)[0]
for t, v in ((0, 0), (8, 4)):
    cmds.setKeyframe(ik, at="tx", t=t, v=v)
    cmds.setKeyframe(ik, at="rx", t=t, v=v * 10)
for t, v in ((0, 0), (12, 0), (16, -6), (20, 3)):
    cmds.setKeyframe(grp, at="ty", t=t, v=v)
cmds.keyTangent(grp, at="ty", t=(16, 16), outTangentType="step")
ik = cmds.ls(ik, long=True)[0]
rig = motion(ik)
cmds.select(ik)
temp = tc.create("world")[0]
check("create follows an animated, mirrored parent on every frame",
      not kept(rig, motion(ik)), kept(rig, motion(ik)))
tc.cancel()
check("cancel puts it back", not kept(rig, motion(ik)), kept(rig, motion(ik)))

print("\n%d failure(s)" % len(FAILS))
maya.standalone.uninitialize()
sys.exit(1 if FAILS else 0)
