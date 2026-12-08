"""Micro Move / Micro Rotate: Maya's own Move and Rotate manipulators, slowed
down for precise posing.

Click the toolbar button for **Micro Move** (the arrow in its corner shows
**Micro Rotate**). The normal manipulator appears and works as usual (axis
handles, plane handles, world / object / gimbal modes from Maya's own Move
and Rotate tool settings), but the selection only travels a percentage of
what the mouse drags: at 10 %, dragging a handle 10 cm moves the control 1 cm,
and a 45 degree turn of the rotate ring turns it 4.5 degrees.

Set the percentage on the button's right-click menu (1, 5, 10, 25 or 50 %,
or **Set Speed...** for any value). It is remembered between sessions. Click
the button again, or press W / E / R or pick another tool, to go back to
normal speed.

How it works: Micro Move / Rotate are copies of Maya's Move and Rotate tool
contexts. When a drag starts, the translate / rotate values of the selection
are stored; every step the manipulator makes is then scaled down to the
speed (``last + (new - last) * speed``). The whole drag is one undo step and
Auto Key keys the slowed values when the drag ends, as usual.
"""
from __future__ import absolute_import, division, print_function

import maya.cmds as cmds

TITLE = "Micro Move"
MOVE_CTX = "atkMicroMoveCtx"
ROTATE_CTX = "atkMicroRotateCtx"
OPT_SPEED = "atkMicroModeSpeed"          # percent of normal speed
OPT_PREVIOUS = "atkMicroModePrevious"    # tool to go back to
DEFAULT_SPEED = 10.0
SPEEDS = (1, 5, 10, 25, 50)
CHANNELS = {"move": ("translateX", "translateY", "translateZ"),
            "rotate": ("rotateX", "rotateY", "rotateZ")}

_drag = {"active": False, "busy": False, "plugs": {}, "callbacks": [], "factor": 0.1}


# ---------------------------------------------------------------------------
# Maths (no Maya: unit tested)
# ---------------------------------------------------------------------------

def speed_factor(percent):
    """0-1 multiplier from a percent, clamped to 0.1 % - 100 %."""
    try:
        percent = float(percent)
    except (TypeError, ValueError):
        percent = DEFAULT_SPEED
    return min(1.0, max(0.001, percent / 100.0))


def new_channel(start):
    """Tracking state of one channel for one drag."""
    return {"start": float(start), "written": float(start)}


def slow_value(state, raw, factor):
    """The value to write when the manipulator has set a channel to *raw*.

    Maya's Move and Rotate manipulators move a channel step by step from its
    current value, so each step is scaled from the value this tool wrote last:
    ``written + (raw - written) * factor``. Returns None when there is nothing
    to write (the value is the one this tool wrote).
    """
    if abs(raw - state["written"]) < 1e-12:
        return None
    state["written"] += (raw - state["written"]) * factor
    return state["written"]


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

def get_speed():
    try:
        if cmds.optionVar(exists=OPT_SPEED):
            return float(cmds.optionVar(q=OPT_SPEED))
    except Exception:
        pass
    return DEFAULT_SPEED


def set_speed(percent):
    percent = speed_factor(percent) * 100.0
    cmds.optionVar(fv=(OPT_SPEED, percent))
    _message("speed {:g} % of normal".format(percent))
    return percent


def speed_1():
    return set_speed(1)


def speed_5():
    return set_speed(5)


def speed_10():
    return set_speed(10)


def speed_25():
    return set_speed(25)


def speed_50():
    return set_speed(50)


def ask_speed():
    """Right-click -> Set Speed...: any percentage."""
    result = cmds.promptDialog(
        title=TITLE, message="Speed, in % of normal manipulator speed (0.1 - 100):",
        text="{:g}".format(get_speed()), button=["OK", "Cancel"],
        defaultButton="OK", cancelButton="Cancel", dismissString="Cancel")
    if result != "OK":
        return None
    try:
        value = float(cmds.promptDialog(query=True, text=True).strip().rstrip("%"))
    except ValueError:
        cmds.warning("{}: type a number, for example 10.".format(TITLE))
        return None
    return set_speed(value)


def _message(text):
    try:
        cmds.inViewMessage(amg="<hl>{}</hl>: {}".format(TITLE, text),
                           pos="topCenter", fade=True, fadeStayTime=1400)
    except Exception:
        pass
    print("{}: {}".format(TITLE, text))


# ---------------------------------------------------------------------------
# Drag tracking
# ---------------------------------------------------------------------------

def _om():
    import maya.api.OpenMaya as om
    return om


def _free(plug_name):
    try:
        return (not cmds.getAttr(plug_name, lock=True)
                and cmds.getAttr(plug_name, settable=True))
    except Exception:
        return False


def _on_attribute(msg, plug, _other, _data):
    """Attribute-changed callback: slow down each step the manipulator made."""
    if _drag["busy"] or not _drag["active"]:
        return
    om = _om()
    if not msg & om.MNodeMessage.kAttributeSet:
        return
    if om.MGlobal.isUndoing() or om.MGlobal.isRedoing():
        return
    plugs = [plug.child(i) for i in range(plug.numChildren())] if plug.isCompound else [plug]
    _drag["busy"] = True
    try:
        for p in plugs:
            name = p.name()
            state = _drag["plugs"].get(name)
            if state is None:
                continue
            value = slow_value(state, p.asDouble(), _drag["factor"])
            if value is None:
                continue
            _open_chunk()
            if p.attribute().apiType() == om.MFn.kDoubleAngleAttribute:
                value = om.MAngle(value, om.MAngle.kRadians).asUnits(om.MAngle.uiUnit())
            elif p.attribute().apiType() == om.MFn.kDoubleLinearAttribute:
                value = om.MDistance(value, om.MDistance.internalUnit()).asUnits(
                    om.MDistance.uiUnit())
            cmds.setAttr(state["path"], value)
    except Exception:
        pass
    finally:
        _drag["busy"] = False


def _open_chunk():
    if not _drag.get("chunk"):
        cmds.undoInfo(openChunk=True, chunkName="atkMicroMove")
        _drag["chunk"] = True


def _close_chunk():
    # Only close a chunk this tool opened: an unmatched closeChunk breaks
    # Maya's undo queue.
    if _drag.get("chunk"):
        _drag["chunk"] = False
        try:
            cmds.undoInfo(closeChunk=True)
        except Exception:
            pass


def _remove_callbacks():
    if _drag["callbacks"]:
        try:
            _om().MMessage.removeCallbacks(_drag["callbacks"])
        except Exception:
            pass
    _drag["callbacks"] = []


def pre_drag(kind):
    """Called by the tool when a manipulator drag starts."""
    _remove_callbacks()
    _close_chunk()
    _drag["plugs"] = {}
    _drag["factor"] = speed_factor(get_speed())
    om = _om()
    for node in cmds.ls(selection=True, long=True, type="transform") or []:
        tracked = False
        for attr in CHANNELS[kind]:
            name = "{}.{}".format(node, attr)
            if not _free(name):
                continue
            try:
                sel = om.MSelectionList()
                sel.add(name)
                plug = sel.getPlug(0)
                state = new_channel(plug.asDouble())
                state["path"] = name
                _drag["plugs"][plug.name()] = state
                tracked = True
            except Exception:
                continue
        if tracked:
            try:
                sel = om.MSelectionList()
                sel.add(node)
                _drag["callbacks"].append(om.MNodeMessage.addAttributeChangedCallback(
                    sel.getDependNode(0), _on_attribute))
            except Exception:
                pass
    _drag["active"] = bool(_drag["callbacks"])


def post_drag(kind=None):
    """Called by the tool when the drag ends."""
    _drag["active"] = False
    _remove_callbacks()
    _drag["plugs"] = {}
    _close_chunk()


# ---------------------------------------------------------------------------
# Tool contexts
# ---------------------------------------------------------------------------

def _hook(fn, kind):
    return ('python("import micro_mode; micro_mode.{}(\\"{}\\")")'.format(fn, kind),
            "transform")


def _copy_setting(cmd, source, target, flag):
    try:
        value = cmd(source, query=True, **{flag: True})
        if value is not None:
            cmd(target, edit=True, **{flag: value})
    except Exception:
        pass


def _make_context(kind):
    if kind == "move":
        cmd, name, source = cmds.manipMoveContext, MOVE_CTX, "Move"
    else:
        cmd, name, source = cmds.manipRotateContext, ROTATE_CTX, "Rotate"
    if not cmd(name, exists=True):
        cmd(name)
    cmd(name, edit=True, preDragCommand=_hook("pre_drag", kind),
        postDragCommand=_hook("post_drag", kind))
    # Same handles and axes as Maya's own Move / Rotate tool.
    for flag in ("mode", "orientAxes") if kind == "move" else ("mode",):
        _copy_setting(cmd, source, name, flag)
    try:
        cmd(name, edit=True, image1="moveManip.png" if kind == "move" else "rotateManip.png")
    except Exception:
        pass
    return name


def current_kind():
    try:
        ctx = cmds.currentCtx()
    except Exception:
        return None
    return {MOVE_CTX: "move", ROTATE_CTX: "rotate"}.get(ctx)


def is_on():
    return current_kind() is not None


def turn_on(kind="move"):
    current = cmds.currentCtx()
    if current not in (MOVE_CTX, ROTATE_CTX):
        cmds.optionVar(sv=(OPT_PREVIOUS, current or "selectSuperContext"))
    try:
        cmds.setToolTo(_make_context(kind))
    except Exception as exc:
        cmds.warning("{}: could not start the tool ({}).".format(TITLE, exc))
        return False
    _message("Micro {} ON at {:g} % speed".format("Move" if kind == "move" else "Rotate",
                                                 get_speed()))
    return True


def turn_off():
    post_drag()
    previous = "selectSuperContext"
    try:
        if cmds.optionVar(exists=OPT_PREVIOUS):
            previous = cmds.optionVar(q=OPT_PREVIOUS) or previous
    except Exception:
        pass
    if previous in (MOVE_CTX, ROTATE_CTX):
        previous = "selectSuperContext"
    try:
        cmds.setToolTo(previous)
    except Exception:
        cmds.setToolTo("selectSuperContext")
    _message("OFF (normal speed)")
    return False


def toggle(kind="move"):
    """Same kind on: off. Otherwise: switch to that kind."""
    if current_kind() == kind:
        return turn_off()
    return turn_on(kind)


def toggle_move():
    """Toolbar click."""
    return toggle("move")


def toggle_rotate():
    return toggle("rotate")


def micro_move():
    return turn_on("move")


def micro_rotate():
    return turn_on("rotate")


def show():
    return toggle_move()


def shutdown():
    post_drag()
    try:
        if is_on():
            cmds.setToolTo("selectSuperContext")
        for name in (MOVE_CTX, ROTATE_CTX):
            if cmds.contextInfo(name, exists=True):
                cmds.deleteUI(name, toolContext=True)
    except Exception:
        pass
