"""Temp Controls: temporary animation controls that drive rig controls.

Select rig controls and create a temp control for each one. The temp control
follows the rig control's animation (keyed on the rig control's own key
times, or every frame), and the rig control is constrained to it, so the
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


def _follow(temp, ctrl, times):
    """Key the temp control onto the rig control's pivot and orientation."""
    cmds.setAttr(temp + ".rotateOrder", cmds.getAttr(ctrl + ".rotateOrder"))
    for t in times:
        cmds.currentTime(t, update=True)
        pos = cmds.xform(ctrl, query=True, worldSpace=True, rotatePivot=True)
        rot = cmds.xform(ctrl, query=True, worldSpace=True, rotation=True)
        cmds.xform(temp, worldSpace=True, translation=pos)
        cmds.xform(temp, worldSpace=True, rotation=rot)
        cmds.setKeyframe(temp, attribute=list(TR), time=t)
    try:
        cmds.filterCurve(cmds.keyframe(temp, query=True, name=True,
                                       attribute=["rotateX", "rotateY", "rotateZ"]) or [])
    except Exception:
        pass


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
            _follow(temp, ctrl, times)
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


def _switch(temp, carrier, t0, hold):
    """From frame *t0* on, the temp control moves with *carrier* (or, with
    no carrier, with its home space again). Returns the temp's new name."""
    data = _data(temp)
    start, end = data.get("start", t0), data.get("end", t0)
    if t0 < start - 1e-6 or t0 > end + 1e-6:
        _warn("{}: frame {:g} is outside its range {:g}-{:g}, skipped."
              .format(_short(temp), t0, start, end))
        return None
    # Pin the pose at the switch frame, then sample the motion after it.
    cmds.currentTime(t0, update=True)
    cmds.setKeyframe(temp, attribute=list(TR), time=t0)
    samples = []
    if not hold:
        for t in switch_times(key_times(temp, t0, end), t0):
            cmds.currentTime(t, update=True)
            samples.append((t, cmds.xform(temp, query=True, worldSpace=True, rotatePivot=True),
                            cmds.xform(temp, query=True, worldSpace=True, rotation=True)))
    cmds.currentTime(t0, update=True)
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
    else:
        for t, pos, rot in samples:
            cmds.currentTime(t, update=True)
            cmds.xform(temp, worldSpace=True, translation=pos)
            cmds.xform(temp, worldSpace=True, rotation=rot)
            cmds.setKeyframe(temp, attribute=list(TR), time=t)
        try:
            cmds.filterCurve(cmds.keyframe(temp, query=True, name=True,
                                           attribute=["rotateX", "rotateY", "rotateZ"]) or [])
        except Exception:
            pass
    return temp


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


def show():
    """Options window."""
    win = "atkTempControlsWin"
    if cmds.window(win, exists=True):
        cmds.deleteUI(win)
    cmds.window(win, title=TITLE, widthHeight=(300, 470), sizeable=False)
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
    return win


def shutdown():
    win = "atkTempControlsWin"
    try:
        if cmds.window(win, exists=True):
            cmds.deleteUI(win)
    except Exception:
        pass
