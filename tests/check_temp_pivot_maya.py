"""Run with mayapy. Temp Pivot against real Maya: the handle, objects
following it, finishing, undo / redo, auto-key and every action."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("MAYA_APP_DIR", os.path.join(tempfile.gettempdir(), "atk_tp_prefs"))
import maya.standalone
maya.standalone.initialize(name="python")
import maya.cmds as cmds

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "animation tool kit scripts" / "Temp_Pivot_Tool_1_0_5"))
import temp_pivot as tp

FAILS = []


def check(name, ok, detail=""):
    print("%s %s %s" % ("PASS" if ok else "FAIL", name, detail))
    if not ok:
        FAILS.append(name)


def near(a, b, tol=1e-3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def world(n):
    return cmds.xform(n, q=True, ws=True, m=True)


def rel(a, b):
    return tp.mat_mul(world(a), tp.mat_inverse(world(b)))


def scene():
    cmds.file(new=True, force=True)
    cmds.undoInfo(state=True, infinity=True)
    hand = cmds.polyCube(name="hand", ch=False)[0]
    cmds.move(0, 1, 0, hand)
    cup = cmds.polyCylinder(name="cup", height=3, ch=False)[0]
    cmds.move(4, 2, 1, cup)
    cmds.rotate(0, 30, 20, cup)
    cmds.xform(cup, os=True, piv=(0, 1.5, 0))
    cmds.select(hand, cup)
    return "|hand", "|cup"


def handle():
    return (cmds.ls(tp.HANDLE, long=True) or [None])[0]


def leave():
    """What the second button click does."""
    if tp.active():
        tp.finish()


# --- click: handle at the last object's pivot and axes --------------------
hand, cup = scene()
start = {n: world(n) for n in (hand, cup)}
PIVOT_PLUGS = [cup + "." + a for a in ("rotatePivot", "scalePivot", "rotatePivotTranslate", "scalePivotTranslate")]
pivots_before = [cmds.getAttr(p)[0] for p in PIVOT_PLUGS]
nodes = set(cmds.ls())
check("click starts", tp.temp_pivot() and tp.active())
h = handle()
check("handle selected", cmds.ls(sl=True, long=True) == [h])
check("handle at last pivot", near(cmds.xform(h, q=True, ws=True, rp=True),
                                   cmds.xform(cup, q=True, ws=True, rp=True)))
check("handle on last axes", near(tp.axes_of(world(h))[1], tp.axes_of(world(cup))[1]))
check("nothing moved yet", all(near(world(n), start[n]) for n in (hand, cup)))
GUI = not cmds.about(batch=True)            # tool contexts need the interface
if GUI:
    check("move tool", cmds.currentCtx() == "moveSuperContext")

offsets = {n: rel(n, h) for n in (hand, cup)}
cup_pivot = cmds.xform(cup, q=True, ws=True, rp=True)
cmds.rotate(0, 90, 0, h, r=True, os=True)
check("objects follow a turn", all(near(rel(n, h), offsets[n]) for n in (hand, cup)))
check("turn is around the pivot", near(cmds.xform(cup, q=True, ws=True, rp=True), cup_pivot))
cmds.move(1, 2, 3, h, r=True, ws=True)
check("objects follow a move", all(near(rel(n, h), offsets[n]) for n in (hand, cup)))
check("object pivots untouched", all(near(cmds.getAttr(p)[0], v, 1e-9)
                                    for p, v in zip(PIVOT_PLUGS, pivots_before)))
posed = {n: world(n) for n in (hand, cup)}

cmds.select(clear=True)                    # clicking away keeps it live
tp._session._on_selection()
check("clicking away keeps it live", tp.active() and handle() is not None)
cmds.select(handle())
cmds.rotate(0, 10, 0, handle(), r=True, os=True)
cmds.rotate(0, -10, 0, handle(), r=True, os=True)
check("reselected handle still drives", all(near(world(n), posed[n]) for n in (hand, cup)))
cmds.select(handle())
leave()
check("leaving removes the handle", handle() is None and not tp.active())
check("leaving selects the objects again", cmds.ls(sl=True, long=True) == [hand, cup])
check("pose kept", all(near(world(n), posed[n]) for n in (hand, cup)))
check("no nodes left", set(cmds.ls()) == nodes)

cmds.undo()
tp._after_undo()
check("undo brings the live handle back", tp.active() and handle() is not None)
check("undo keeps the pose on the handle", all(near(world(n), posed[n]) for n in (hand, cup)))
cmds.undo()                                # selecting the handle again
cmds.undo()                                # the turn back
cmds.undo()                                # the small turn
cmds.undo()                                # selecting the handle
cmds.undo()                                # clicking away
cmds.undo()                                # the move
tp._after_undo()
check("undoing a handle move walks back", all(near(rel(n, handle()), offsets[n]) for n in (hand, cup))
      and not near(world(hand), posed[hand]))
cmds.undo()                                # the turn
cmds.undo()                                # the handle itself
tp._after_undo()
check("undo all the way: no handle", handle() is None and not tp.active())
check("undo all the way: back to the start", all(near(world(n), start[n]) for n in (hand, cup)))
for _ in range(3):                         # handle, turn, move
    cmds.redo()
    tp._after_redo()
check("redo brings the live handle back", tp.active() and all(near(rel(n, handle()), offsets[n]) for n in (hand, cup)))
for _ in range(5):                         # away, reselect, turns, reselect
    cmds.redo()
    tp._after_redo()
cmds.redo()                                # finishing
tp._after_redo()
check("redo all the way: finished pose", not tp.active() and handle() is None
      and all(near(world(n), posed[n]) for n in (hand, cup)))

# --- an ended session's watcher fires late: the next session is safe ------
hand, cup = scene()
tp.temp_pivot()
old = tp._session
leave()
cmds.select(hand, cup)
tp.temp_pivot()
cmds.rotate(0, 60, 0, handle(), r=True, os=True)
turned = world(hand)
old._on_selection()                        # what a leftover watcher does
old._on_time()
check("old watcher leaves the new handle alone", tp.active() and near(world(hand), turned))
leave()
check("new session keeps its pose", near(world(hand), turned))

# --- to last object: the last one stays put -------------------------------
hand, cup = scene()
cup_start = world(cup)
check("last object starts", tp.to_last_object())
check("only the others follow", tp._session.targets == [hand])
check("selection was both", tp._session.selection == [hand, cup])
cmds.rotate(0, 45, 0, handle(), r=True, os=True)
check("last object did not move", near(world(cup), cup_start))
check("hand turned", not near(world(hand), start[hand]))
leave()
check("one object needs two", (cmds.select(hand), tp.to_last_object())[1] is False)

# --- centred and world --------------------------------------------------------
hand, cup = scene()
box = cmds.polyCube(name="box", ch=False)[0]
cmds.move(10, 0, 0, box)
cmds.select(hand, cup, box)
pivots = [cmds.xform(n, q=True, ws=True, rp=True) for n in (hand, cup, box)]
tp.centered()
check("centred at the middle of the pivots",
      near(cmds.xform(handle(), q=True, ws=True, rp=True), tp.middle_of(pivots)))
check("centred on world axes", near(cmds.xform(handle(), q=True, ws=True, ro=True), (0, 0, 0)))
leave()

cmds.select(hand, cup)
tp.temp_pivot()
cmds.rotate(0, 30, 0, handle(), r=True, os=True)
before = {n: world(n) for n in (hand, cup)}
place = cmds.xform(handle(), q=True, ws=True, rp=True)
tp.world_space()
check("world keeps the place", near(cmds.xform(handle(), q=True, ws=True, rp=True), place))
check("world lines up the axes", near(cmds.xform(handle(), q=True, ws=True, ro=True), (0, 0, 0)))
check("world moves nothing", all(near(world(n), before[n]) for n in (hand, cup)))
cmds.rotate(0, 0, 30, handle(), r=True, ws=True)
check("objects follow after world", not near(world(hand), before[hand]))
leave()

# --- pivot edit and reset ----------------------------------------------------------
hand, cup = scene()
tp.temp_pivot()
h = handle()
before = {n: world(n) for n in (hand, cup)}
cmds.xform(h, os=True, piv=(0, 3, 0))             # what a pivot drag does
check("moving the pivot moves nothing", all(near(world(n), before[n]) for n in (hand, cup)))
moved_pivot = cmds.xform(h, q=True, ws=True, rp=True)
cmds.rotate(0, 90, 0, h, r=True, os=True)
check("turn goes round the new pivot", near(cmds.xform(h, q=True, ws=True, rp=True), moved_pivot))
after_turn = {n: world(n) for n in (hand, cup)}
tp.reset()
check("reset puts the pivot back", near(cmds.getAttr(h + ".rotatePivot")[0], (0, 0, 0)))
check("reset moves nothing", all(near(world(n), after_turn[n]) for n in (hand, cup)))
if GUI:
    cmds.setToolTo("moveSuperContext")
    check("edit on", tp.edit_pivot() is True and cmds.manipMoveContext("Move", q=True, editPivotMode=True))
    check("edit off", tp.edit_pivot() is False and not cmds.manipMoveContext("Move", q=True, editPivotMode=True))
leave()

# --- auto-key and time ------------------------------------------------------------
hand, cup = scene()
cmds.setKeyframe(hand, attribute="rotateY", time=1, value=0)
cmds.setKeyframe(hand, attribute="rotateY", time=10, value=0)
cmds.currentTime(1)
cmds.autoKeyframe(state=True)
cmds.select(hand, cup)
tp.temp_pivot()
cmds.rotate(0, 40, 0, handle(), r=True, ws=True)
leave()
check("auto-key keys a keyed channel", abs(cmds.keyframe(hand + ".rotateY", q=True, t=(1, 1), vc=True)[0] - 40) < 1e-3)
check("other keys untouched", abs(cmds.keyframe(hand + ".rotateY", q=True, t=(10, 10), vc=True)[0]) < 1e-3)
check("unkeyed channels not keyed", not cmds.keyframe(hand + ".translateX", q=True, kc=True))
check("one undo step", (cmds.undo(), tp._drop(),
                        abs(cmds.keyframe(hand + ".rotateY", q=True, t=(1, 1), vc=True)[0]) < 1e-3)[2])
cmds.file(new=True, force=True)

hand, cup = scene()
cmds.setKeyframe(hand, attribute="rotateY", time=1, value=0)
cmds.setKeyframe(hand, attribute="rotateY", time=10, value=0)
cmds.currentTime(1)
cmds.autoKeyframe(state=True)
cmds.select(hand, cup)
tp.temp_pivot()
cmds.rotate(0, 25, 0, handle(), r=True, ws=True)
cmds.currentTime(5)
if tp.active():
    tp._session._on_time()
check("changing frame keeps it live", tp.active() and handle() is not None)
check("changing frame keys at the frame it was posed",
      abs(cmds.keyframe(hand + ".rotateY", q=True, t=(1, 1), vc=True)[0] - 25) < 1e-3)
check("other frame untouched", abs(cmds.getAttr(hand + ".rotateY") - cmds.keyframe(
    hand + ".rotateY", q=True, eval=True, t=(5, 5))[0]) < 1e-3)
cmds.rotate(0, 15, 0, handle(), r=True, ws=True)
before5 = cmds.getAttr(hand + ".rotateY")
leave()
check("carries on at the new frame",
      abs(cmds.keyframe(hand + ".rotateY", q=True, t=(5, 5), vc=True)[0] - before5) < 1e-3)
cmds.autoKeyframe(state=False)

# --- euler stays continuous ------------------------------------------------------
hand, cup = scene()
cmds.setAttr(hand + ".rotateY", 170)
cmds.select(hand)
tp.temp_pivot()
for _ in range(4):
    cmds.rotate(0, 10, 0, handle(), r=True, ws=True)
check("no 360 flips", abs(cmds.getAttr(hand + ".rotateY") - 210) < 1e-3,
      str(cmds.getAttr(hand + ".rotateY")))
leave()

# --- the button is a switch ---------------------------------------------------
hand, cup = scene()
tp.temp_pivot()
cmds.rotate(0, 35, 0, handle(), r=True, os=True)
turned = world(hand)
check("second click turns it off", tp.temp_pivot() is False and not tp.active() and handle() is None)
check("second click keeps the pose", near(world(hand), turned))
check("second click selects the objects again", cmds.ls(sl=True, long=True) == [hand, cup])
check("third click starts again", tp.temp_pivot() and tp.active())
leave()

# --- reactivate: back where the last one was ------------------------------
hand, cup = scene()
cmds.optionVar(remove=tp.LAST_OPTION)
check("nothing to bring back yet", tp.reactivate() is False)
tp.temp_pivot()
h = handle()
cmds.xform(h, os=True, piv=(0, 2, 0))          # placed with D
cmds.rotate(0, 25, 0, h, r=True, os=True)
place = cmds.xform(h, q=True, ws=True, rp=True)
axes = tp.axes_of(world(h))
leave()
check("finishing remembers the pivot", tp.last_pivot() is not None
      and near(tp.last_pivot()[0], place))
cmds.select(hand)
check("reactivate starts", tp.reactivate() and tp.active())
check("reactivate puts the pivot back", near(cmds.xform(handle(), q=True, ws=True, rp=True), place))
check("reactivate puts the axes back", all(near(a, b) for a, b in zip(tp.axes_of(world(handle())), axes)))
check("reactivate follows only the selection", tp._session.targets == [hand])
leave()

# --- rig controls with locked channels -------------------------------------
cmds.file(new=True, force=True)
cmds.undoInfo(state=True, infinity=True)
grp = cmds.group(empty=True, name="offset_grp")
cmds.move(1, 2, 0, grp)
ctrl = cmds.circle(name="pelvis_ctrl", ch=False)[0]
cmds.parent(ctrl, grp)
for ch in ("scaleX", "scaleY", "scaleZ", "rotateX", "visibility"):
    cmds.setAttr(ctrl + "." + ch, lock=True)
ty0 = cmds.getAttr(ctrl + ".translateY")
cmds.select(ctrl)
errors = []
try:
    tp.temp_pivot()
    cmds.move(0, 5, 0, handle(), r=True, os=True)
    cmds.rotate(0, 30, 0, handle(), r=True, os=True)
    leave()
except Exception as exc:
    errors.append(exc)
check("locked channels raise nothing", not errors, str(errors))
check("locked control still moves", abs(cmds.getAttr(ctrl + ".translateY") - ty0 - 5) < 1e-3)
check("locked channels untouched", cmds.getAttr(ctrl + ".rotateX") == 0
      and cmds.getAttr(ctrl + ".scaleX") == 1)

# --- nothing selected ---------------------------------------------------------
cmds.select(clear=True)
check("nothing selected", tp.temp_pivot() is False and tp.centered() is False)
check("reset with no handle", tp.reset() is False)

print("ALL OK" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
maya.standalone.uninitialize()
