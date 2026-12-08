"""Temp Controls: temporary animation controls that drive rig controls.

Select rig controls and create a temp control for each one. The temp control
follows the rig control's animation (keyed on the rig control's own key
times plus any frame needed to follow it exactly, or every frame), and the rig control is constrained to it, so the
animation can be edited in a different space:

* **World**: the temp control lives in world space: animate a hand or a foot
  in world space even when the rig only has FK, or re-time a COG path.
* **Relative**: the last selected object carries the temp controls (a hand
  held by a prop, a character riding a vehicle).
* **Group**: one group control at the centre carries a temp control for each
  selected rig control: move, turn or scale the whole set together.
* **Object**: each temp control's axes are the rig control's own axes, fixed
  at the current frame: slide a hand along its own forward axis for the
  whole shot, or move a COG along a slope.

Spaces can change mid-shot. **Grab** (temp controls selected, then last the
object to grab) makes them move with that object from the current frame on;
**Release** puts them back in their own space from the current frame on.
Both keep the motion as it is (no pop), so only later edits change: or, with
the *Hold pose* option, a grabbed control sticks to the object.

When done, **Bake Down** samples the rig controls over the range, removes the
setup and keys the rig controls (keys outside the range are kept). **Cancel**
removes the setup and puts the rig controls' original animation back.

Nothing is changed in the rig: the setup lives in ``atkTempControls_grp`` and
every action is one undo step.
"""
from __future__ import absolute_import, division, print_function

import json

import maya.cmds as cmds
import maya.mel as mel

TITLE = "Temp Controls"
ROOT = "atkTempControls_grp"
TAG = "atkTempControl"            # bool attr on every temp control
TR = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ")

OPT_KEYS = "atkTempControlsKeyMode"       # "keys" | "frames"
OPT_RANGE = "atkTempControlsRangeMode"    # "auto" | "playback" | "scene"
OPT_SIZE = "atkTempControlsSize"          # size multiplier
OPT_GRAB = "atkTempControlsGrabMode"      # "keep" | "hold"

SPACE_RIG = "atkSpaceRig"         # bool attr on the node that holds a temp's spaces
SPACE_NODE = "atkSpaceNode"       # bool attr on the node a temp control sits under

COLORS = {"world": (1.0, 0.55, 0.1), "relative": (0.3, 0.8, 1.0),
          "group": (1.0, 0.9, 0.2), "member": (0.85, 0.5, 1.0),
          "object": (0.4, 1.0, 0.5)}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _message(text):
    try:
        cmds.inViewMessage(amg="<hl>{}</hl>: {}".format(TITLE, text),
                           pos="topCenter", fade=True, fadeStayTime=1600)
    except Exception:
        pass
    print("{}: {}".format(TITLE, text))


def _warn(text):
    cmds.warning("{}: {}".format(TITLE, text))


class _Chunk(object):
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        cmds.undoInfo(openChunk=True, chunkName=self.name)
        self._auto = cmds.autoKeyframe(query=True, state=True)
        cmds.autoKeyframe(state=False)
        self._time = cmds.currentTime(query=True)

    def __exit__(self, *exc):
        try:
            cmds.currentTime(self._time, update=True)
            cmds.autoKeyframe(state=self._auto)
        finally:
            cmds.undoInfo(closeChunk=True)
        return False


def _opt(name, default):
    try:
        if cmds.optionVar(exists=name):
            return cmds.optionVar(q=name)
    except Exception:
        pass
    return default


def set_option(name, value):
    if isinstance(value, str):
        cmds.optionVar(sv=(name, value))
    elif isinstance(value, float):
        cmds.optionVar(fv=(name, value))
    else:
        cmds.optionVar(iv=(name, int(value)))


def _long(node):
    return (cmds.ls(node, long=True) or [node])[0]


def is_temp_control(node):
    try:
        return cmds.attributeQuery(TAG, node=node, exists=True)
    except Exception:
        return False


def _highlighted_range():
    try:
        slider = mel.eval("$atkTempCtlTmp = $gPlayBackSlider")
        if cmds.timeControl(slider, query=True, rangeVisible=True):
            start, end = cmds.timeControl(slider, query=True, rangeArray=True)
            return float(start), float(end) - 1.0
    except Exception:
        pass
    return None


def work_range():
    """Frames the temp controls cover: the highlighted Time Slider range,
    else the playback range (option: whole scene range)."""
    mode = _opt(OPT_RANGE, "auto")
    if mode == "auto":
        hl = _highlighted_range()
        if hl and hl[1] > hl[0]:
            return hl
    if mode == "scene":
        return (cmds.playbackOptions(q=True, animationStartTime=True),
                cmds.playbackOptions(q=True, animationEndTime=True))
    return (cmds.playbackOptions(q=True, minTime=True),
            cmds.playbackOptions(q=True, maxTime=True))


def _free_channels(ctrl):
    """Translate / rotate channels of *ctrl* that a constraint may drive:
    keyable, unlocked and not driven by anything but an animation curve."""
    free = []
    for attr in TR:
        plug = "{}.{}".format(ctrl, attr)
        try:
            if cmds.getAttr(plug, lock=True) or not cmds.getAttr(plug, keyable=True):
                continue
        except Exception:
            continue
        src = cmds.listConnections(plug, source=True, destination=False,
                                   skipConversionNodes=True) or []
        if any(not cmds.nodeType(s).startswith("animCurveT") for s in src):
            continue
        free.append(attr)
    return free


def key_times(ctrl, start, end):
    """Key times of the ctrl's translate/rotate in the range, with the range
    ends always included."""
    times = set()
    for attr in TR:
        for t in cmds.keyframe("{}.{}".format(ctrl, attr), query=True,
                               time=(start, end), timeChange=True) or []:
            times.add(round(float(t), 4))
    times.update((float(start), float(end)))
    return sorted(times)


def bake_times(ctrl, start, end):
    if _opt(OPT_KEYS, "keys") == "frames":
        out, t = [], float(start)
        while t <= end + 1e-6:
            out.append(t)
            t += 1.0
        return out
    return key_times(ctrl, start, end)


# ---------------------------------------------------------------------------
# Control shapes
# ---------------------------------------------------------------------------

def _shape_color(node, rgb):
    for shape in cmds.listRelatives(node, shapes=True, fullPath=True) or []:
        cmds.setAttr(shape + ".overrideEnabled", 1)
        cmds.setAttr(shape + ".overrideRGBColors", 1)
        cmds.setAttr(shape + ".overrideColorRGB", *rgb)
        cmds.setAttr(shape + ".lineWidth", 2)


def _make_orb(name, radius, rgb):
    """Three circles (an orb): reads as a temp control in any view."""
    node = cmds.createNode("transform", name=name)
    for normal in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        circle = cmds.circle(normal=normal, radius=radius, constructionHistory=False)[0]
        shape = cmds.listRelatives(circle, shapes=True, fullPath=True)[0]
        cmds.parent(shape, node, relative=True, shape=True)
        cmds.delete(circle)
    for i, shape in enumerate(cmds.listRelatives(node, shapes=True, fullPath=True) or []):
        cmds.rename(shape, "{}Shape{}".format(node.split("|")[-1], i + 1))
    _shape_color(node, rgb)
    for attr in ("scaleX", "scaleY", "scaleZ", "visibility"):
        cmds.setAttr("{}.{}".format(node, attr), keyable=False, channelBox=False)
    return _long(node)


def _make_square(name, radius, rgb):
    node = cmds.curve(name=name, degree=1, point=[
        (-radius, 0, -radius), (radius, 0, -radius), (radius, 0, radius),
        (-radius, 0, radius), (-radius, 0, -radius)])
    _shape_color(node, rgb)
    return _long(node)


def _ctrl_radius(ctrl):
    try:
        bb = cmds.exactWorldBoundingBox(ctrl)
        size = max(bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2])
    except Exception:
        size = 0.0
    if size <= 1e-4:
        size = 2.0
    return size * 0.6 * float(_opt(OPT_SIZE, 1.0))


def _root():
    if not cmds.objExists(ROOT):
        cmds.createNode("transform", name=ROOT)
        cmds.addAttr(ROOT, ln="atkNote", dt="string")
        cmds.setAttr(ROOT + ".atkNote", "Temp Controls setup: bake down or cancel "
                     "to remove it.", type="string")
    return _long(ROOT)


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

def _store(temp, ctrl, space, start, end, original):
    cmds.addAttr(temp, ln=TAG, at="bool", dv=True)
    cmds.setAttr("{}.{}".format(temp, TAG), keyable=False, channelBox=False)
    cmds.addAttr(temp, ln="atkTarget", at="message")
    cmds.connectAttr(ctrl + ".message", temp + ".atkTarget", force=True)
    cmds.addAttr(temp, ln="atkData", dt="string")
    cmds.setAttr(temp + ".atkData", json.dumps({
        "space": space, "start": start, "end": end, "original": original,
    }), type="string")


def _data(temp):
    try:
        return json.loads(cmds.getAttr(temp + ".atkData") or "{}")
    except Exception:
        return {}


def target_of(temp):
    src = cmds.listConnections(temp + ".atkTarget", source=True, destination=False) or []
    return _long(src[0]) if src else None


def _original_state(ctrl, channels):
    """What Cancel puts back: each channel's curve name or static value."""
    out = {}
    for attr in channels:
        plug = "{}.{}".format(ctrl, attr)
        curves = cmds.listConnections(plug, source=True, destination=False,
                                      type="animCurve") or []
        out[attr] = {"curve": curves[0]} if curves else {"value": cmds.getAttr(plug)}
    return out


def _pivot_world(ctrl, t):
    """What the temp control should be at time *t*: the rig control's
    rotate pivot and orientation in world space (a mirrored rig control
    gives the same rotation each frame, which the constraint offset takes
    up), evaluated without moving the Time Slider."""
    om = _om()
    world = om.MMatrix(_world_at(ctrl, t))
    pivot = cmds.getAttr(ctrl + ".rotatePivot", time=t)[0]
    unit = om.MDistance.uiUnit()
    pivot = [om.MDistance(v, unit).asUnits(om.MDistance.internalUnit()) for v in pivot]
    pos = om.MPoint(pivot) * world
    xf = om.MTransformationMatrix()
    xf.setRotation(om.MTransformationMatrix(world).rotation(asQuaternion=True))
    xf.setTranslation(om.MVector(pos.x, pos.y, pos.z), om.MSpace.kTransform)
    return list(xf.asMatrix())


def _follow(temp, ctrl, times, start, end):
    """Key the temp control onto the rig control's pivot and orientation.

    *times* are keyed first; the frames between are then checked and keys
    added wherever the temp would cut a corner (a parent group or a
    constraint can move the rig control between its own keys)."""
    cmds.setAttr(temp + ".rotateOrder", cmds.getAttr(ctrl + ".rotateOrder"))
    frames = set(float(t) for t in times)
    t = float(start)
    while t <= end + 1e-6:
        frames.add(t)
        t += 1.0
    desired = {t: _pivot_world(ctrl, t) for t in sorted(frames)}
    first = set(float(t) for t in times) | _carrier_times(ctrl, start, end)
    keep_world_motion(temp, desired, first)


def _drive(temp, ctrl, channels, first):
    """Constrain the rig control to the temp control (only free channels)."""
    cmds.currentTime(first, update=True)
    skip_t = [a[-1].lower() for a in ("translateX", "translateY", "translateZ")
              if a not in channels]
    skip_r = [a[-1].lower() for a in ("rotateX", "rotateY", "rotateZ")
              if a not in channels]
    kwargs = {"maintainOffset": True}
    if skip_t:
        kwargs["skipTranslate"] = skip_t
    if skip_r:
        kwargs["skipRotate"] = skip_r
    con = cmds.parentConstraint(temp, ctrl, name=ctrl.split("|")[-1].split(":")[-1]
                                + "_atkTempCon", **kwargs)[0]
    cmds.addAttr(temp, ln="atkConstraint", at="message")
    cmds.connectAttr(con + ".message", temp + ".atkConstraint", force=True)
    return con


def _rig_controls(selection):
    return [n for n in selection if not is_temp_control(n)
            and cmds.objectType(n, isAType="transform")]


def create(space="world"):
    """Create temp controls for the selected rig controls.

    ``space`` is ``"world"``, ``"relative"`` (the last selected object
    carries them), ``"group"`` (one group control carries them all) or
    ``"object"`` (each one uses its rig control's axes at the current frame).
    """
    selection = cmds.ls(selection=True, long=True) or []
    carrier = None
    if space == "relative":
        if len(selection) < 2:
            _warn("select the controls, then (last) the object that carries them.")
            return []
        carrier = selection[-1]
        selection = selection[:-1]
    ctrls = _rig_controls(selection)
    if not ctrls:
        _warn("select one or more rig controls.")
        return []
    busy = [c for c in ctrls if _temp_for(c)]
    if busy:
        _warn("already has a temp control: {} (bake down or cancel it first)."
              .format(", ".join(c.split("|")[-1] for c in busy)))
        ctrls = [c for c in ctrls if c not in busy]
        if not ctrls:
            return []
    start, end = work_range()
    made = []
    with _Chunk("atkTempControlsCreate"):
        root = _root()
        parent = root
        if space == "relative":
            parent = cmds.createNode("transform", name="atkTempFollow_" +
                                     carrier.split("|")[-1].split(":")[-1], parent=root)
            cmds.parentConstraint(carrier, parent, maintainOffset=False)
            parent = _long(parent)
        elif space == "group":
            cmds.currentTime(cmds.currentTime(query=True), update=True)
            pts = [cmds.xform(c, query=True, worldSpace=True, rotatePivot=True) for c in ctrls]
            centre = [sum(p[i] for p in pts) / len(pts) for i in range(3)]
            radius = max(_ctrl_radius(c) for c in ctrls) * 2.2
            group = _make_square("atkTempGroup_ctrl", radius, COLORS["group"])
            group = _long(cmds.parent(group, root)[0])
            cmds.xform(group, worldSpace=True, translation=centre)
            cmds.addAttr(group, ln=TAG + "Group", at="bool", dv=True)
            parent = group
        for ctrl in ctrls:
            channels = _free_channels(ctrl)
            if not channels:
                _warn("{}: no free translate/rotate channels, skipped."
                      .format(ctrl.split("|")[-1]))
                continue
            leaf = ctrl.split("|")[-1].split(":")[-1]
            color = COLORS["member" if space == "group" else space]
            temp = _make_orb(leaf + "_TEMP", _ctrl_radius(ctrl), color)
            holder = parent
            if space == "object":
                holder = _object_frame(ctrl, leaf, root)
            temp = _long(cmds.parent(temp, holder)[0])
            original = _original_state(ctrl, channels)
            _store(temp, ctrl, space, start, end, original)
            times = bake_times(ctrl, start, end)
            _follow(temp, ctrl, times, start, end)
            _drive(temp, ctrl, channels, times[0])
            made.append(temp)
        if made:
            cmds.select(made)
    if made:
        _message("{} temp control(s), {} space, frames {:g}-{:g}".format(
            len(made), space, start, end))
    return made


def create_world():
    return create("world")


def create_relative():
    return create("relative")


def create_group():
    return create("group")


def create_object():
    return create("object")


def _object_frame(ctrl, leaf, root):
    """A fixed transform with the rig control's position and axes at the
    current frame: the temp control's channels read along those axes."""
    frame = cmds.createNode("transform", name="atkTempAxes_" + leaf, parent=root)
    frame = _long(frame)
    cmds.setAttr(frame + ".rotateOrder", cmds.getAttr(ctrl + ".rotateOrder"))
    cmds.xform(frame, worldSpace=True, translation=cmds.xform(
        ctrl, query=True, worldSpace=True, rotatePivot=True))
    cmds.xform(frame, worldSpace=True, rotation=cmds.xform(
        ctrl, query=True, worldSpace=True, rotation=True))
    for attr in TR + ("scaleX", "scaleY", "scaleZ"):
        cmds.setAttr("{}.{}".format(frame, attr), lock=True)
    return frame


# ---------------------------------------------------------------------------
# Find, bake, cancel
# ---------------------------------------------------------------------------

def all_temp_controls():
    if not cmds.objExists(ROOT):
        return []
    nodes = cmds.listRelatives(ROOT, allDescendents=True, type="transform",
                               fullPath=True) or []
    return [n for n in nodes if is_temp_control(n)]


def _temp_for(ctrl):
    for temp in all_temp_controls():
        if target_of(temp) == _long(ctrl):
            return temp
    return None


def _chosen():
    """Temp controls to bake or cancel: the selected ones (a selected rig
    control or group control picks its temp controls), else all of them."""
    selection = cmds.ls(selection=True, long=True) or []
    picked = []
    for node in selection:
        if is_temp_control(node):
            picked.append(node)
        elif cmds.attributeQuery(TAG + "Group", node=node, exists=True):
            picked += [n for n in (cmds.listRelatives(node, allDescendents=True,
                                                      fullPath=True) or [])
                       if is_temp_control(n)]
        else:
            temp = _temp_for(node)
            if temp:
                picked.append(temp)
    picked = list(dict.fromkeys(picked))
    return picked or all_temp_controls()


def _constraint_of(temp):
    if not cmds.attributeQuery("atkConstraint", node=temp, exists=True):
        return None
    src = cmds.listConnections(temp + ".atkConstraint", source=True, destination=False) or []
    return src[0] if src else None


def _unblend(ctrl):
    """Remove the pairBlend Maya put between the rig control's curves and
    its channels when it was constrained; reconnect the curves."""
    blends = set(cmds.listConnections(ctrl, source=True, destination=False,
                                      type="pairBlend") or [])
    for blend in blends:
        for side in ("Translate", "Rotate"):
            for axis in "XYZ":
                out_plug = "{}.out{}{}".format(blend, side, axis)
                dests = cmds.listConnections(out_plug, plugs=True, source=False,
                                             destination=True) or []
                curves = cmds.listConnections("{}.in{}{}1".format(blend, side, axis),
                                              plugs=True, source=True,
                                              destination=False) or []
                for dest in dests:
                    if curves:
                        cmds.connectAttr(curves[0], dest, force=True)
                    else:
                        cmds.disconnectAttr(out_plug, dest)
        cmds.delete(blend)
    for attr in cmds.listAttr(ctrl, userDefined=True) or []:
        if attr.startswith("blendParent") or attr.startswith("blendPoint") \
                or attr.startswith("blendOrient"):
            try:
                cmds.deleteAttr(ctrl, attribute=attr)
            except Exception:
                pass


def _teardown(temp, ctrl):
    con = _constraint_of(temp)
    if con and cmds.objExists(con):
        cmds.delete(con)
    _unblend(ctrl)


def _cleanup_root():
    if not cmds.objExists(ROOT):
        return
    for node in cmds.listRelatives(ROOT, children=True, fullPath=True) or []:
        if not [n for n in (cmds.listRelatives(node, allDescendents=True,
                                               fullPath=True) or []) + [node]
                if is_temp_control(n)]:
            cmds.delete(node)
    if not cmds.listRelatives(ROOT, children=True):
        cmds.delete(ROOT)


def bake_down():
    """Key the rig controls from their temp controls, then remove the setup."""
    temps = _chosen()
    if not temps:
        _warn("no temp controls in the scene.")
        return 0
    done = 0
    with _Chunk("atkTempControlsBake"):
        jobs = []
        for temp in temps:
            ctrl = target_of(temp)
            if not ctrl:
                continue
            data = _data(temp)
            start, end = data.get("start"), data.get("end")
            channels = list((data.get("original") or {}).keys())
            times = sorted(set(key_times(temp, start, end))
                           | set(key_times(ctrl, start, end))) \
                if _opt(OPT_KEYS, "keys") == "keys" else bake_times(ctrl, start, end)
            jobs.append((temp, ctrl, channels, times, start, end))
        # Sample every rig control while the setup still drives it. getAttr
        # at a time evaluates without moving the Time Slider (no redraws).
        # (refresh(suspend=True) would empty the undo queue.)
        samples = {}
        for temp, ctrl, channels, times, _s, _e in jobs:
            samples[ctrl] = [
                (t, [cmds.getAttr("{}.{}".format(ctrl, a), time=t) for a in channels])
                for t in times]
        for temp, ctrl, channels, times, start, end in jobs:
            _teardown(temp, ctrl)
            for attr in channels:
                plug = "{}.{}".format(ctrl, attr)
                cmds.cutKey(plug, time=(start, end), clear=True)
            for t, values in samples.get(ctrl, []):
                for attr, value in zip(channels, values):
                    cmds.setKeyframe(ctrl, attribute=attr, time=t, value=value)
            rot = [a for a in channels if a.startswith("rotate")]
            if rot:
                try:
                    cmds.filterCurve(cmds.keyframe(ctrl, query=True, name=True,
                                                   attribute=rot) or [])
                except Exception:
                    pass
            _delete_temp(temp)
            done += 1
        _cleanup_root()
        if done:
            cmds.select([j[1] for j in jobs if cmds.objExists(j[1])])
    _message("baked {} control(s)".format(done))
    return done


def cancel():
    """Remove the setup and restore the rig controls' original animation."""
    temps = _chosen()
    if not temps:
        _warn("no temp controls in the scene.")
        return 0
    done = 0
    restored = []
    with _Chunk("atkTempControlsCancel"):
        for temp in temps:
            ctrl = target_of(temp)
            data = _data(temp)
            if ctrl:
                _teardown(temp, ctrl)
                for attr, state in (data.get("original") or {}).items():
                    plug = "{}.{}".format(ctrl, attr)
                    curve = state.get("curve")
                    if curve and cmds.objExists(curve):
                        if not cmds.isConnected(curve + ".output", plug):
                            cmds.connectAttr(curve + ".output", plug, force=True)
                    elif "value" in state:
                        try:
                            cmds.setAttr(plug, state["value"])
                        except Exception:
                            pass
                restored.append(ctrl)
            _delete_temp(temp)
            done += 1
        _cleanup_root()
        if restored:
            cmds.select(restored)
    _message("removed {} temp control(s), original animation kept".format(done))
    return done


# ---------------------------------------------------------------------------
# Grab / release: change a temp control's space mid-shot
# ---------------------------------------------------------------------------

def _short(node):
    return node.split("|")[-1].split(":")[-1]


def _has_attr(node, attr):
    try:
        return cmds.attributeQuery(attr, node=node, exists=True)
    except Exception:
        return False


def _space_rig_of(temp):
    """The node holding the temp control's spaces, or None."""
    parents = cmds.listRelatives(temp, parent=True, fullPath=True) or []
    if parents and _has_attr(parents[0], SPACE_NODE):
        rig = cmds.listRelatives(parents[0], parent=True, fullPath=True) or []
        return rig[0] if rig else None
    return None


def _delete_temp(temp):
    """Delete a temp control and the spaces it was given by grab/release."""
    rig = _space_rig_of(temp)
    cmds.delete(rig or temp)


def _ensure_space(temp):
    """Put the temp control under a space node (once) and return
    ``(temp, space, rig, constraint)``.

    The space node starts at the temp control's own space ("home": the world,
    the carrier of a relative setup, the group control...): a static target
    under the same parent, so nothing moves.
    """
    parent = (cmds.listRelatives(temp, parent=True, fullPath=True) or [None])[0]
    if parent and _has_attr(parent, SPACE_NODE):
        space = parent
        rig = cmds.listRelatives(space, parent=True, fullPath=True)[0]
    else:
        leaf = _short(temp)
        rig = _long(cmds.createNode("transform", name=leaf + "_spaces", parent=parent))
        cmds.addAttr(rig, ln=SPACE_RIG, at="bool", dv=True)
        space = _long(cmds.createNode("transform", name=leaf + "_space", parent=rig))
        cmds.addAttr(space, ln=SPACE_NODE, at="bool", dv=True)
        home = cmds.createNode("transform", name=leaf + "_home", parent=rig)
        cmds.parentConstraint(home, space, maintainOffset=False,
                              name=leaf + "_spaceCon")
        temp = _long(cmds.parent(temp, space, relative=True)[0])
    cons = cmds.listRelatives(space, type="parentConstraint", fullPath=True) or []
    return temp, space, rig, cons[0]


def _weights(con, space):
    aliases = cmds.parentConstraint(con, query=True, weightAliasList=True) or []
    return ["{}.{}".format(con, a) for a in aliases]


def _key_step(plug, t, value):
    cmds.setKeyframe(plug, time=t, value=value)
    cmds.keyTangent(plug, time=(t, t), outTangentType="step")


def switch_times(times, t0):
    """Sample times after the switch frame (the switch frame itself keeps
    its pose because the new space's offset is taken there)."""
    return [t for t in times if t > t0 + 1e-6]


TOL_POS = 0.05       # scene units: how far a kept motion may drift
TOL_ROT = 0.005      # rotation-matrix elements (about 0.3 degrees)
MAX_ROUNDS = 12


def frames_after(t0, end):
    """Whole frames after *t0* up to *end*."""
    out, t = [], float(int(t0)) + 1.0
    while t <= end + 1e-6:
        out.append(t)
        t += 1.0
    return out


def matrix_error(a, b):
    """How far world matrix *b* is from *a*, as a multiple of the tolerance
    (1.0 = just at it): the larger of the axis and the position error."""
    rot = max(abs(a[i] - b[i]) for i in (0, 1, 2, 4, 5, 6, 8, 9, 10))
    pos = max(abs(a[i] - b[i]) for i in (12, 13, 14))
    return max(rot / TOL_ROT, pos / TOL_POS)


def worst_per_run(errors):
    """*errors* is ``[(t, error)]`` in time order. For each run of frames
    over the tolerance, the frame where it is worst: one new key per run
    and round lets the curve find its shape with few keys."""
    picks, best = [], None
    for t, err in errors:
        if err > 1.0:
            if best is None or err > best[1]:
                best = (t, err)
        elif best is not None:
            picks.append(best[0])
            best = None
    if best is not None:
        picks.append(best[0])
    return picks


def _om():
    import maya.api.OpenMaya as om
    return om


def _world_at(node, t):
    """World matrix of *node* at time *t*, evaluated without moving the
    Time Slider (only what drives the node is computed)."""
    return list(cmds.getAttr(node + ".worldMatrix[0]", time=t))


def _key_world(temp, t, world):
    """Key the temp control's translate / rotate at *t* so its world matrix
    is *world*. The Euler angles closest to the curve's current value are
    used, so no flips are made."""
    om = _om()
    parent = om.MMatrix(cmds.getAttr(temp + ".parentMatrix[0]", time=t))
    local = om.MTransformationMatrix(om.MMatrix(world) * parent.inverse())
    order = cmds.getAttr(temp + ".rotateOrder")
    rot = local.rotation(asQuaternion=False)
    rot.reorderIt(order)
    ui_angle = om.MAngle.uiUnit()
    ref = cmds.getAttr(temp + ".rotate", time=t)[0]
    rot.setToClosestSolution(om.MEulerRotation(
        [om.MAngle(v, ui_angle).asRadians() for v in ref], order))
    ui_dist = om.MDistance.uiUnit()
    move = local.translation(om.MSpace.kTransform)
    for attr, value in zip(("translateX", "translateY", "translateZ"), move):
        cmds.setKeyframe(temp, attribute=attr, time=t,
                         value=om.MDistance(value, om.MDistance.internalUnit()).asUnits(ui_dist))
    for attr, value in zip(("rotateX", "rotateY", "rotateZ"), (rot.x, rot.y, rot.z)):
        cmds.setKeyframe(temp, attribute=attr, time=t,
                         value=om.MAngle(value, om.MAngle.kRadians).asUnits(ui_angle))


def _carrier_times(node, start, end):
    """Key times of *node* and the objects above it in (start, end]: where
    a carrier's motion may bend."""
    times = set()
    long_name = _long(node)
    nodes = [long_name] + [long_name.rsplit("|", i)[0]
                           for i in range(1, long_name.count("|"))]
    for n in nodes:
        if not n or not cmds.objExists(n):
            continue
        for t in cmds.keyframe(n, query=True, time=(start, end), timeChange=True) or []:
            if t > start + 1e-6:
                times.add(round(float(t), 4))
    return times


def keep_world_motion(temp, desired, first_times):
    """Key the temp control so it follows the *desired* world matrices
    (``{time: matrix}``): first on *first_times*, then, round by round, on
    the frame where each stretch still drifts most, until no frame is out
    by more than the tolerance. Returns the times keyed."""
    keyed = set()
    for t in sorted(first_times):
        if t in desired:
            _key_world(temp, t, desired[t])
            keyed.add(t)
    for _round in range(MAX_ROUNDS):
        errors = [(t, matrix_error(desired[t], _world_at(temp, t)))
                  for t in sorted(desired)]
        picks = worst_per_run(errors)
        if not picks:
            return keyed
        for t in picks:
            _key_world(temp, t, desired[t])
            keyed.add(t)
    # Still out after the rounds: key every frame that is.
    for t in sorted(desired):
        if matrix_error(desired[t], _world_at(temp, t)) > 1.0:
            _key_world(temp, t, desired[t])
            keyed.add(t)
    return keyed


def _switch(temp, carrier, t0, hold):
    """From frame *t0* on, the temp control moves with *carrier* (or, with
    no carrier, with its home space again). Returns the temp's new name."""
    data = _data(temp)
    start, end = data.get("start", t0), data.get("end", t0)
    if t0 < start - 1e-6 or t0 > end + 1e-6:
        _warn("{}: frame {:g} is outside its range {:g}-{:g}, skipped."
              .format(_short(temp), t0, start, end))
        return None
    # Pin the pose at the switch frame, then record the motion after it:
    # every frame, and the temp control's own key times.
    cmds.currentTime(t0, update=True)
    _pin(temp, t0)
    _freeze_in_tangents(temp, t0)
    old_keys = switch_times(key_times(temp, t0, end), t0)
    desired = {}
    if not hold:
        for t in sorted(set(frames_after(t0, end)) | set(old_keys)):
            desired[t] = _world_at(temp, t)
    old_carriers = _carriers_of(temp)
    temp, space, rig, con = _ensure_space(temp)
    leaf = _short(temp)
    before = _weights(con, space)
    # Each switch gets its own target: a node that follows the carrier (or
    # stays put in the home space) with a child placed where the space node
    # is at t0. Constraining to that child needs no constraint offsets, so
    # the space node does not move at the switch frame.
    here = cmds.xform(space, query=True, worldSpace=True, matrix=True)
    tag = "grab_{}".format(_short(carrier)) if carrier else "release"
    name = "{}_{}_f{:g}".format(leaf, tag, t0).replace(".", "_").replace("-", "m")
    follow = _long(cmds.createNode("transform", name=name, parent=rig))
    if carrier:
        cmds.parentConstraint(carrier, follow, maintainOffset=False)
    target = _long(cmds.createNode("transform", name=name + "_at", parent=follow))
    cmds.xform(target, worldSpace=True, matrix=here)
    for plug in before:          # hold the old weights before t0
        if not cmds.keyframe(plug, query=True, keyframeCount=True):
            _key_step(plug, start, cmds.getAttr(plug))
    cmds.parentConstraint(target, space, maintainOffset=False)
    weights = _weights(con, space)
    new = [w for w in weights if w not in before]
    # A switch replaces any later ones: the new space holds to the end.
    for plug in weights:
        cmds.cutKey(plug, time=(t0 + 1e-3, end + 1e6), clear=True)
        if plug in new and t0 > start + 1e-6:
            _key_step(plug, start, 0.0)
        _key_step(plug, t0, 1.0 if plug in new else 0.0)
    cmds.currentTime(t0, update=True)
    if hold:
        cmds.cutKey(temp, attribute=list(TR), time=(t0 + 1e-3, end + 1e6), clear=True)
        cmds.setKeyframe(temp, attribute=list(TR), time=t0)
    elif desired:
        # Keep the motion: the old keys first, plus where the old or new
        # carrier's motion bends, then more keys only where it still drifts.
        first = set(old_keys)
        for node in old_carriers + ([carrier] if carrier else []):
            first |= _carrier_times(node, t0, end)
        keep_world_motion(temp, desired, first)
        cmds.currentTime(t0, update=True)
    return temp


def _pin(temp, t0):
    """Key the temp control at *t0* without changing its motion: an inserted
    key keeps the curve's shape (a plain key would re-shape it on both
    sides)."""
    for attr in TR:
        plug = "{}.{}".format(temp, attr)
        if cmds.keyframe(plug, query=True, time=(t0, t0), keyframeCount=True):
            continue
        if cmds.keyframe(plug, query=True, keyframeCount=True):
            cmds.setKeyframe(plug, time=t0, insert=True)
        else:
            cmds.setKeyframe(plug, time=t0)


def _freeze_in_tangents(temp, t0):
    """Fix the in-tangents of the key at *t0* as they are: keys added after
    it must not change the curve before it (an auto or spline tangent is
    worked out from the next key too)."""
    for attr in TR:
        plug = "{}.{}".format(temp, attr)
        try:
            angle = cmds.keyTangent(plug, query=True, time=(t0, t0), inAngle=True)
            weight = cmds.keyTangent(plug, query=True, time=(t0, t0), inWeight=True)
            if not angle:
                continue
            cmds.keyTangent(plug, edit=True, time=(t0, t0), lock=False)
            cmds.keyTangent(plug, edit=True, time=(t0, t0), inTangentType="fixed",
                            inAngle=angle[0], inWeight=weight[0])
        except Exception:
            pass


def _carriers_of(temp):
    """Objects that carry the temp control now or did before (the targets of
    its space's follow nodes, and a relative setup's carrier)."""
    found = []
    nodes = cmds.listRelatives(temp, allParents=True, fullPath=True) or []
    rig = _space_rig_of(temp)
    if rig:
        nodes += cmds.listRelatives(rig, children=True, fullPath=True) or []
    long_name = _long(temp)
    nodes += [long_name.rsplit("|", i)[0] for i in range(1, long_name.count("|"))]
    for node in dict.fromkeys(nodes):
        for con in cmds.listRelatives(node, type="parentConstraint", fullPath=True) or []:
            for target in cmds.parentConstraint(con, query=True, targetList=True) or []:
                if target and cmds.objExists(target) and not _has_attr(target, SPACE_NODE):
                    found.append(_long(target))
    return list(dict.fromkeys(found))


def _temps_in(nodes):
    picked = []
    for node in nodes:
        if is_temp_control(node):
            picked.append(node)
        elif _has_attr(node, TAG + "Group"):
            picked += [n for n in (cmds.listRelatives(node, allDescendents=True,
                                                      fullPath=True) or [])
                       if is_temp_control(n)]
        else:
            temp = _temp_for(node)
            if temp:
                picked.append(temp)
    return list(dict.fromkeys(picked))


def grab():
    """Select temp controls (or their rig controls), then last the object to
    grab: from the current frame on they move with it."""
    selection = cmds.ls(selection=True, long=True) or []
    if len(selection) < 2:
        _warn("select the temp controls, then (last) the object to grab.")
        return []
    carrier = selection[-1]
    temps = _temps_in(selection[:-1])
    if not temps:
        _warn("select temp controls (or rig controls that have one), then the object.")
        return []
    if is_temp_control(carrier) and carrier in temps:
        _warn("the object to grab cannot be one of the grabbing controls.")
        return []
    hold = _opt(OPT_GRAB, "keep") == "hold"
    t0 = cmds.currentTime(query=True)
    done = []
    with _Chunk("atkTempControlsGrab"):
        for temp in temps:
            new = _switch(temp, carrier, t0, hold)
            if new:
                done.append(new)
        if done:
            cmds.select(done)
    if done:
        _message("{} control(s) grab {} from frame {:g}{}".format(
            len(done), _short(carrier), t0, " (pose held)" if hold else ""))
    return done


def release():
    """From the current frame on, the selected temp controls move in their
    own space again (world, group or relative carrier)."""
    selection = cmds.ls(selection=True, long=True) or []
    temps = [t for t in _temps_in(selection) if _space_rig_of(t)]
    if not temps:
        _warn("select temp controls that grabbed something.")
        return []
    t0 = cmds.currentTime(query=True)
    done = []
    with _Chunk("atkTempControlsRelease"):
        for temp in temps:
            new = _switch(temp, None, t0, False)
            if new:
                done.append(new)
        if done:
            cmds.select(done)
    if done:
        _message("{} control(s) released from frame {:g}".format(len(done), t0))
    return done


def select_all():
    temps = all_temp_controls()
    if temps:
        cmds.select(temps)
    else:
        _warn("no temp controls in the scene.")
    return temps


# ---------------------------------------------------------------------------
# Toolbar
# ---------------------------------------------------------------------------

def click():
    """Toolbar click: temp controls in world space for the selection; with
    only temp controls selected, bake them down."""
    selection = cmds.ls(selection=True, long=True) or []
    if selection and all(is_temp_control(n) or
                         cmds.attributeQuery(TAG + "Group", node=n, exists=True)
                         for n in selection):
        return bake_down()
    return create("world")


HELP_DIR = "atk_temp_controls_help"
HELP_WIN = "atkTempControlsHelp"
HELP_TOPICS = (("Temp Controls Guide", "start"), ("Spaces", "spaces"),
               ("How to Grab and Release", "grab"), ("Keep Motion or Hold Pose", "grab_mode"),
               ("Bake Down and Cancel", "finish"), ("Options", "options"), ("Tips", "tips"))


def help_path():
    """The help page next to this script (in the repo and when installed)."""
    import os
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), HELP_DIR, "help.html")


def _qt():
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtWidgets
    return QtCore, QtWidgets


def _maya_window():
    QtCore, QtWidgets = _qt()
    try:
        import maya.OpenMayaUI as omui
        try:
            from shiboken6 import wrapInstance
        except ImportError:
            from shiboken2 import wrapInstance
        ptr = omui.MQtUtil.mainWindow()
        if ptr:
            return wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        pass
    return None


def show_help(anchor="start"):
    """Open the Temp Controls guide at *anchor* in a help window (or, without
    Qt, in the web browser)."""
    import os
    path = help_path()
    if not os.path.exists(path):
        _warn("help file not found: " + path)
        return None
    try:
        QtCore, QtWidgets = _qt()
    except ImportError:
        cmds.showHelp("file:///" + path.replace("\\", "/") + "#" + anchor, absolute=True)
        return None
    app = QtWidgets.QApplication.instance()
    dialog = None
    for widget in (app.topLevelWidgets() if app else []):
        if widget.objectName() == HELP_WIN:
            dialog = widget
            break
    if dialog is None:
        dialog = QtWidgets.QDialog(_maya_window())
        dialog.setObjectName(HELP_WIN)
        dialog.setWindowTitle(TITLE + " Help")
        dialog.setWindowFlags(dialog.windowFlags() | QtCore.Qt.Window)
        dialog.resize(900, 780)
        layout = QtWidgets.QHBoxLayout(dialog)
        topics = QtWidgets.QListWidget()
        topics.setFixedWidth(235)
        topics.setStyleSheet("QListWidget { font-size: 10pt; } "
                             "QListWidget::item { padding: 4px; }")
        browser = QtWidgets.QTextBrowser()
        browser.setObjectName(HELP_WIN + "Browser")
        browser.setOpenExternalLinks(True)
        browser.setSource(QtCore.QUrl.fromLocalFile(path))
        for label, key in HELP_TOPICS:
            item = QtWidgets.QListWidgetItem(label)
            item.setData(QtCore.Qt.UserRole, key)
            topics.addItem(item)
        topics.itemClicked.connect(
            lambda item: browser.scrollToAnchor(item.data(QtCore.Qt.UserRole)))
        layout.addWidget(topics)
        layout.addWidget(browser, 1)
    browser = dialog.findChild(QtWidgets.QTextBrowser, HELP_WIN + "Browser")
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    if browser is not None:
        browser.scrollToAnchor(anchor)
    return dialog


def show_grab_help():
    return show_help("grab")


def show():
    """Options window."""
    win = "atkTempControlsWin"
    if cmds.window(win, exists=True):
        cmds.deleteUI(win)
    if cmds.windowPref(win, exists=True):
        cmds.windowPref(win, remove=True)     # an older, shorter window size
    cmds.window(win, title=TITLE, widthHeight=(300, 500), sizeable=False, menuBar=True)
    cmds.menu(label="Help", helpMenu=True)
    for label, anchor in HELP_TOPICS:
        cmds.menuItem(label=label, command=lambda _x=None, a=anchor: show_help(a))
    cmds.columnLayout(adjustableColumn=True, rowSpacing=6, columnOffset=("both", 8))
    cmds.text(label="Select rig controls, then:", align="left", height=22)
    cmds.button(label="World Space", height=28, command=lambda *_: create("world"),
                annotation="A temp control in world space for each selected control.")
    cmds.button(label="Relative to Last Selected", height=28,
                command=lambda *_: create("relative"),
                annotation="The last selected object carries the temp controls.")
    cmds.button(label="Group Control", height=28, command=lambda *_: create("group"),
                annotation="One group control carries a temp control for each control.")
    cmds.button(label="Object Space (Control's Own Axes)", height=28,
                command=lambda *_: create("object"),
                annotation="Each temp control uses its rig control's axes at the current frame.")
    cmds.separator(height=8, style="in")
    cmds.text(label="Change space at the current frame:", align="left", height=20)
    cmds.rowLayout(numberOfColumns=2, adjustableColumn=1, columnAttach2=("both", "both"))
    cmds.button(label="Grab Last Selected", height=26, command=lambda *_: grab(),
                annotation="Select temp controls, then the object: from this frame on "
                           "they move with it.")
    cmds.button(label="Release", height=26, width=90, command=lambda *_: release(),
                annotation="From this frame on the temp controls are back in their own space.")
    cmds.setParent("..")
    grab_mode = _opt(OPT_GRAB, "keep")
    cmds.radioButtonGrp(label="Grab", labelArray2=["Keep motion", "Hold pose"],
                        numberOfRadioButtons=2, columnWidth3=(60, 100, 90),
                        select=1 if grab_mode == "keep" else 2,
                        annotation="Keep motion: nothing moves, later edits follow the object. "
                                   "Hold pose: the control sticks to the object.",
                        onCommand1=lambda *_: set_option(OPT_GRAB, "keep"),
                        onCommand2=lambda *_: set_option(OPT_GRAB, "hold"))
    cmds.separator(height=8, style="in")
    cmds.button(label="Bake Down", height=28, backgroundColor=(0.3, 0.45, 0.3),
                command=lambda *_: bake_down(),
                annotation="Key the rig controls and remove the setup "
                           "(selected temp controls, else all).")
    cmds.button(label="Cancel (Keep Original Animation)", height=26,
                command=lambda *_: cancel())
    cmds.button(label="Select All Temp Controls", height=24, command=lambda *_: select_all())
    cmds.separator(height=8, style="in")
    keys = _opt(OPT_KEYS, "keys")
    cmds.radioButtonGrp(label="Keys on", labelArray2=["Rig keys", "Every frame"],
                        numberOfRadioButtons=2, columnWidth3=(60, 90, 90),
                        select=1 if keys == "keys" else 2,
                        onCommand1=lambda *_: set_option(OPT_KEYS, "keys"),
                        onCommand2=lambda *_: set_option(OPT_KEYS, "frames"))
    ranges = (("Highlighted, else playback", "auto"), ("Playback range", "playback"),
              ("Whole scene", "scene"))
    menu = cmds.optionMenu(label="Range ", changeCommand=lambda v: set_option(
        OPT_RANGE, dict(ranges)[v]))
    for label, _key in ranges:
        cmds.menuItem(label=label)
    current = _opt(OPT_RANGE, "auto")
    cmds.optionMenu(menu, edit=True, value=next(
        (label for label, key in ranges if key == current), ranges[0][0]))
    cmds.floatSliderGrp(label="Size", field=True, minValue=0.2, maxValue=5.0,
                        value=float(_opt(OPT_SIZE, 1.0)), columnWidth3=(40, 50, 180),
                        changeCommand=lambda v: set_option(OPT_SIZE, float(v)))
    cmds.showWindow(win)
    cmds.window(win, edit=True, widthHeight=(300, 500))
    return win


def shutdown():
    win = "atkTempControlsWin"
    try:
        if cmds.window(win, exists=True):
            cmds.deleteUI(win)
    except Exception:
        pass
