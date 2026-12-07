"""Run with mayapy. Checks the 1.1.36 tools against real Maya.

Key Edit (copy / cut / paste / paste relative / delete / clear), Tumble
Around Selection, the Reset Tool's All Channels / Whole Character, the
Bounce / Flow / Cycle Match tangents and the Inbetweener's Pull / Push.
The interactive Time Slider is replaced by a stand-in (no UI in mayapy).
"""
import math
import sys
from pathlib import Path

import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

TOOLS = Path(__file__).resolve().parents[1] / "animation tool kit scripts"
for sub in ("Key_Edit_1_0_0", "Tumble_Selection_1_0_0", "Reset_Tool_2_0_1",
            "Character_Snapshot_1_0_0", "inbetweener_2_0_2", "tangent_tools/src"):
    sys.path.insert(0, str(TOOLS / sub))

import key_edit
import tumble_selection
import transform_reset_tool as reset
from tangent_tools import core as tangents

FAILS = []


def check(name, ok, detail=""):
    print("%s %s %s" % ("PASS" if ok else "FAIL", name, detail))
    if not ok:
        FAILS.append(name)


def close(a, b, tol=1e-4):
    return abs(a - b) <= tol


# No Time Slider in standalone: no highlighted range.
key_edit.highlighted_range = lambda: None


def keys(node, attr="tx"):
    return list(zip(cmds.keyframe(node, at=attr, q=True, tc=True) or [],
                    cmds.keyframe(node, at=attr, q=True, vc=True) or []))


def fresh():
    cmds.file(new=True, force=True)
    n = cmds.createNode("transform", name="ball")
    for t, v in ((0, 0), (10, 10), (20, 0)):
        cmds.setKeyframe(n, at="tx", t=t, v=v)
        cmds.setKeyframe(n, at="ty", t=t, v=v * 2)
    cmds.select(n)
    return n


# ---- Key Edit --------------------------------------------------------------
n = fresh()
cmds.currentTime(10)
check("copy current frame", key_edit.copy_keys() == 2)
cmds.currentTime(30)
key_edit.paste_keys()
check("paste single frame", (30.0, 10.0) in keys(n), keys(n))

n = fresh()
cmds.selectKey(n, at="tx", t=(0, 10))
check("copy selected keys", key_edit.copy_keys() == 2)
cmds.selectKey(clear=True)
cmds.setKeyframe(n, at="tx", t=35, v=99)
cmds.currentTime(30)
key_edit.paste_keys()
k = keys(n)
check("paste replaces span", (30.0, 0.0) in k and (40.0, 10.0) in k
      and not any(t == 35 for t, _ in k), k)

n = fresh()
cmds.selectKey(n, at="tx", t=(0, 10))
key_edit.copy_keys()
cmds.selectKey(clear=True)
cmds.setKeyframe(n, at="tx", t=50, v=5)
cmds.currentTime(50)
key_edit.paste_keys_relative()
k = dict(keys(n))
check("paste relative starts from pose", close(k[50.0], 5) and close(k[60.0], 15), k)

n = fresh()
cmds.currentTime(10)
key_edit.cut_keys()
check("cut removes current frame", 10.0 not in dict(keys(n)), keys(n))
cmds.undo()
check("cut is one undo", 10.0 in dict(keys(n)) and 10.0 in dict(keys(n, "ty")))

n = fresh()
cmds.selectKey(n, at="ty", t=(20, 20))
key_edit.delete_keys()
check("delete selected key only", 20.0 not in dict(keys(n, "ty"))
      and 20.0 in dict(keys(n)))

n = fresh()
check("clear animation", key_edit.clear_animation() == 6 and not keys(n) and not keys(n, "ty"))
cmds.undo()
check("clear is one undo", len(keys(n)) == 3)

# ---- Tumble Around Selection ----------------------------------------------
if cmds.tumbleCtx("tumbleContext", exists=True):   # GUI Maya only
    cmds.tumbleCtx("tumbleContext", e=True, localTumble=1)
    cmds.tumbleCtx("tumbleContext", e=True, autoSetPivot=False)
    tumble_selection.toggle()
    check("tumble on", tumble_selection.is_on())
    tumble_selection.toggle()
    check("tumble off restores", not tumble_selection.is_on() and
          cmds.tumbleCtx("tumbleContext", q=True, localTumble=True) == 1)
else:
    print("SKIP tumble (no tumble tool in standalone Maya)")

# ---- Reset: all channels, whole character ---------------------------------
cmds.file(new=True, force=True)
grp = cmds.createNode("transform", name="rig")
ctrls = []
for name in ("hand_ctrl", "foot_ctrl"):
    c = cmds.circle(name=name)[0]
    cmds.parent(c, grp)
    cmds.addAttr(c, ln="curl", at="double", dv=0.25, k=True)
    cmds.setAttr(c + ".tx", 3)
    cmds.setAttr(c + ".sx", 2)
    cmds.setAttr(c + ".curl", 9)
    ctrls.append(c)
cmds.select(ctrls[0])
reset.reset_all_channels()
check("reset all channels", close(cmds.getAttr("hand_ctrl.tx"), 0)
      and close(cmds.getAttr("hand_ctrl.sx"), 1) and close(cmds.getAttr("hand_ctrl.curl"), 0.25)
      and close(cmds.getAttr("foot_ctrl.tx"), 3))
cmds.undo()
check("reset all channels undo", close(cmds.getAttr("hand_ctrl.curl"), 9))
cmds.select(ctrls[0])
reset.reset_character()
check("reset whole character", close(cmds.getAttr("foot_ctrl.tx"), 0)
      and close(cmds.getAttr("foot_ctrl.curl"), 0.25))

# Animated custom channel, Auto Key off: the reset must survive a frame
# change. A control listed only in the rig's control set (no namespace,
# not under the rig) is reset too.
cmds.file(new=True, force=True)
cmds.namespace(add="Hero")
grp = cmds.createNode("transform", name="Hero:rig")
foot = cmds.circle(name="Hero:foot_ctrl")[0]
cmds.parent(foot, grp)
cmds.addAttr(foot, ln="ballRoll", at="double", dv=0, k=True)
for t, v in ((0, 0), (10, 30), (20, 0)):
    cmds.setKeyframe(foot, at="ballRoll", t=t, v=v)
stray = cmds.spaceLocator(name="brow_ctrl")[0]
cmds.setAttr(stray + ".ty", 4)
cmds.sets([foot, stray], name="Hero:controlSet")
cmds.autoKeyframe(state=False)
cmds.currentTime(10)
cmds.select(foot)
reset.reset_character()
cmds.currentTime(11)
cmds.currentTime(10)
check("animated channel reset sticks (Auto Key off)",
      close(cmds.getAttr(foot + ".ballRoll"), 0), cmds.getAttr(foot + ".ballRoll"))
check("control-set member outside namespace reset", close(cmds.getAttr("brow_ctrl.ty"), 0))

# ---- Tangents ---------------------------------------------------------------
n = fresh()
cmds.selectKey(n, at="tx", t=(10, 10))
tangents.bounce_tangent()
check("bounce linear", cmds.keyTangent(n, at="tx", t=(10, 10), q=True, itt=True) == ["linear"])
cmds.selectKey(n, at="ty", t=(10, 10))
tangents.bounce_tangent("in")
check("bounce in only", cmds.keyTangent(n, at="ty", t=(10, 10), q=True, itt=True) == ["linear"]
      and cmds.keyTangent(n, at="ty", t=(10, 10), q=True, ott=True) != ["linear"])

cmds.file(new=True, force=True)
n = cmds.createNode("transform", name="tail")
for t, v in ((0, 0), (10, 10), (20, 30)):
    cmds.setKeyframe(n, at="tx", t=t, v=v)
cmds.selectKey(n, at="tx", t=(10, 10))
tangents.flow_tangent()
angle = cmds.keyTangent(n, at="tx", t=(10, 10), q=True, outAngle=True)[0]
check("flow slope", close(angle, math.degrees(math.atan(30 / 20.0)), 1e-3), angle)

cmds.file(new=True, force=True)
n = cmds.createNode("transform", name="cyc")
for t, v in ((0, 0), (10, 10), (20, 3)):
    cmds.setKeyframe(n, at="tx", t=t, v=v)
cmds.keyTangent(n, at="tx", t=(0, 0), outAngle=20, inAngle=20)
cmds.select(n)
cmds.selectKey(clear=True)
tangents.cycle_match_tangent(reverse=False)
last = cmds.keyTangent(n, at="tx", t=(20, 20), q=True, inAngle=True, outAngle=True)
check("cycle match last to first", all(close(a, 20) for a in last), last)

# ---- Pull / Push ------------------------------------------------------------
import vertex_tweener as vt
cmds.file(new=True, force=True)
n = cmds.createNode("transform", name="pp")
for t, v in ((0, 0), (10, 10), (20, 0)):
    cmds.setKeyframe(n, at="tx", t=t, v=v)
cmds.selectKey(n, at="tx", t=(10, 10))
session = vt.SliderSession("PP")
session.begin()
session.update(0)
check("pull to linear", close(dict(keys(n))[10.0], 0), keys(n))
session.end(100)
check("push doubles", close(dict(keys(n))[10.0], 20), keys(n))
cmds.undo()
check("pull/push undo", close(dict(keys(n))[10.0], 10), keys(n))

print("\n%d failure(s)" % len(FAILS))
maya.standalone.uninitialize()
sys.exit(1 if FAILS else 0)
