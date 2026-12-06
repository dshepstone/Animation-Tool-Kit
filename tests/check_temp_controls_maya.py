"""Run with mayapy. Temp Controls against real Maya: create in world,
relative and group space, edit, bake down, cancel and undo."""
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


def scene():
    """An FK arm: the shoulder swings, the hand ctrl is keyed locally."""
    cmds.file(new=True, force=True)
    cmds.playbackOptions(minTime=0, maxTime=20)
    shoulder = cmds.circle(name="shoulder_ctrl")[0]
    hand = cmds.circle(name="hand_ctrl")[0]
    cmds.parent(hand, shoulder)
    cmds.setAttr(hand + ".tx", 10)
    for t, ry in ((0, 0), (10, 45), (20, 90)):
        cmds.setKeyframe(shoulder, at="ry", t=t, v=ry)
    for t, tz in ((0, 0), (10, 3), (20, 0), (30, 7)):
        cmds.setKeyframe(hand, at="tz", t=t, v=tz)
    for t in (0, 10, 20):
        cmds.setKeyframe(hand, at="rx", t=t, v=t)
    return shoulder, "|shoulder_ctrl|hand_ctrl"


# ---- world: create keeps the motion, edit, bake -------------------------
shoulder, hand = scene()
before = {t: wpos(hand, t) for t in (0, 5, 10, 20)}
cmds.select(hand)
temps = tc.create("world")
check("world create", len(temps) == 1 and cmds.objExists(tc.ROOT))
check("motion unchanged at keys", all(near(wpos(hand, t), before[t]) for t in (0, 10, 20)),
      [wpos(hand, t) for t in (0, 10, 20)])
temp = temps[0]
cmds.currentTime(10)
cmds.setAttr(temp + ".ty", cmds.getAttr(temp + ".ty") + 5)
cmds.setKeyframe(temp, at="ty", t=10)
moved = wpos(hand, 10)
check("hand follows temp", near(moved, [before[10][0], before[10][1] + 5, before[10][2]]), moved)
cmds.select(temp)
tc.bake_down()
# (currentTime is undoable in mayapy, so undo before any time change.)
cmds.undo()
check("bake is one undo", cmds.objExists(tc.ROOT) and cmds.objExists(temp))
cmds.redo()
check("setup removed", not cmds.objExists(tc.ROOT)
      and not cmds.listConnections(hand, type="parentConstraint")
      and not cmds.listConnections(hand, type="pairBlend"))
check("baked edit kept", near(wpos(hand, 10), moved), wpos(hand, 10))
check("baked ends kept", near(wpos(hand, 0), before[0]) and near(wpos(hand, 20), before[20]))
check("keys outside range kept", 30.0 in (cmds.keyframe(hand, at="tz", q=True, tc=True) or []))
check("no blend attrs left", not [a for a in cmds.listAttr(hand, ud=True) or []
                                  if a.startswith("blend")])

# ---- cancel restores the original curves -------------------------------
shoulder, hand = scene()
orig = cmds.keyframe(hand, at="tz", q=True, vc=True)
cmds.select(hand)
temp = tc.create("world")[0]
cmds.setAttr(temp + ".tx", 50)
cmds.setKeyframe(temp, at="tx", t=10)
tc.cancel()
check("cancel restores curves", cmds.keyframe(hand, at="tz", q=True, vc=True) == orig
      and near(wpos(hand, 10), before[10]), wpos(hand, 10))
check("cancel removes setup", not cmds.objExists(tc.ROOT)
      and not cmds.listConnections(hand, type="pairBlend"))

# ---- undo of create ----------------------------------------------------
cmds.select(hand)
tc.create("world")
cmds.undo()
check("create is one undo", not cmds.objExists(tc.ROOT)
      and not cmds.listConnections(hand, type="parentConstraint"))

# ---- relative: the carrier moves, the hand rides along -----------------
shoulder, hand = scene()
prop = cmds.spaceLocator(name="prop")[0]
cmds.select(hand, prop)
temp = tc.create("relative")[0]
check("relative create keeps motion", near(wpos(hand, 10), before[10]))
cmds.setKeyframe(prop, at="tx", t=0, v=0)
cmds.setKeyframe(prop, at="tx", t=20, v=0)
cmds.setKeyframe(prop, at="tx", t=10, v=4)
check("relative follows carrier", near(wpos(hand, 10), [before[10][0] + 4, before[10][1],
                                                         before[10][2]]), wpos(hand, 10))
tc.bake_down()
check("relative bake", near(wpos(hand, 10), [before[10][0] + 4, before[10][1],
                                             before[10][2]]) and not cmds.objExists(tc.ROOT))

# ---- group: one control moves several ----------------------------------
shoulder, hand = scene()
other = cmds.circle(name="foot_ctrl")[0]
cmds.setKeyframe(other, at="tx", t=0, v=2)
cmds.setKeyframe(other, at="tx", t=20, v=6)
foot_before = wpos(other, 10)
cmds.select(hand, other)
made = tc.create("group")
group = cmds.listRelatives(made[0], parent=True, fullPath=True)[0]
check("group create", len(made) == 2 and cmds.attributeQuery(tc.TAG + "Group", node=group,
                                                             exists=True))
cmds.setAttr(group + ".tx", cmds.getAttr(group + ".tx") + 3)
cmds.select(group)
tc.bake_down()
check("group bake moves all", near(wpos(other, 10), [foot_before[0] + 3, foot_before[1],
                                                     foot_before[2]])
      and near(wpos(hand, 10), [before[10][0] + 3, before[10][1], before[10][2]]),
      (wpos(other, 10), wpos(hand, 10)))
check("group setup removed", not cmds.objExists(tc.ROOT))

# ---- every-frame mode and locked channels -------------------------------
shoulder, hand = scene()
cmds.setAttr(hand + ".ry", lock=True)
tc.set_option(tc.OPT_KEYS, "frames")
cmds.select(hand)
temp = tc.create("world")[0]
check("every frame keys", len(cmds.keyframe(temp, at="tx", q=True, tc=True)) == 21)
check("locked channel skipped", "rotateY" not in tc._data(temp)["original"])
tc.bake_down()
check("every frame bake", len(cmds.keyframe(hand, at="tx", q=True, tc=True) or []) >= 21)
tc.set_option(tc.OPT_KEYS, "keys")

print("\n%d failure(s)" % len(FAILS))
maya.standalone.uninitialize()
sys.exit(1 if FAILS else 0)
