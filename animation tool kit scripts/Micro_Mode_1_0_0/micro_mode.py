"""Micro Mode: one click for precision dragging in the viewport, no window.

Click the toolbar button and the viewport becomes a slow, precise drag tool:

* **Drag** anywhere in the viewport: the selection moves in the camera's
  view plane, at a fraction of the mouse speed (the Micro speed: 10 % by
  default).
* **Channels highlighted in the Channel Box**: a left / right drag changes
  just those channels, custom attributes included (a slow virtual slider).
* **Shift + drag**: move along one direction only (the first one dragged).
* **Ctrl + drag**: turn the selection around the camera's view axis.

Every drag is one undo step and Auto Key is honoured. Click the button again
(or pick any other tool) to go back to the tool used before. The speed
(1, 5, 10, 25 or 50 %) is on the button's right-click menu and is remembered
between sessions.
"""
from __future__ import absolute_import, division, print_function

import math

import maya.cmds as cmds

TITLE = "Micro Mode"
CONTEXT = "atkMicroModeCtx"
OPT_SPEED = "atkMicroModeSpeed"          # percent of normal speed
OPT_PREVIOUS = "atkMicroModePrevious"    # tool to go back to
DEFAULT_SPEED = 10
SPEEDS = (1, 5, 10, 25, 50)

# Units per screen pixel at 100 % speed when dragging a channel.
STEP_ANGLE = 0.5        # degrees
STEP_SCALE = 0.01
STEP_LINEAR = 0.05
LOCK_AFTER = 4          # pixels before Shift picks its direction

_drag = {}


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


def units_per_pixel(distance, port_width, hfov_degrees=None, ortho_width=None):
    """World units one screen pixel covers at *distance* from the camera."""
    port_width = max(1.0, float(port_width))
    if ortho_width:
        return float(ortho_width) / port_width
    hfov = math.radians(hfov_degrees or 54.43)
    return 2.0 * max(distance, 1e-4) * math.tan(hfov / 2.0) / port_width


def view_plane_delta(right, up, dx, dy, upp, factor):
    """World offset for a (dx, dy) pixel drag along the camera's right/up."""
    k = upp * factor
    return tuple(right[i] * dx * k + up[i] * dy * k for i in range(3))


def channel_step(attr_name, attr_type):
    """Units per pixel for dragging one channel at 100 % speed."""
    if attr_type == "doubleAngle":
        return STEP_ANGLE
    if attr_name.lower().startswith("scale"):
        return STEP_SCALE
    return STEP_LINEAR


def lock_axis(total_dx, total_dy, current=None):
    """Shift-drag direction: keeps *current*, else picks the dominant one
    once the drag has gone LOCK_AFTER pixels."""
    if current:
        return current
    if max(abs(total_dx), abs(total_dy)) < LOCK_AFTER:
        return None
    return "x" if abs(total_dx) >= abs(total_dy) else "y"


def modifier_name(mask):
    """Maya's getModifiers bit mask -> "ctrl", "shift" or "none" (Ctrl wins)."""
    if mask & 4:
        return "ctrl"
    if mask & 1:
        return "shift"
    return "none"


def _modifiers():
    try:
        return int(cmds.getModifiers())
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

def get_speed():
    try:
        if cmds.optionVar(exists=OPT_SPEED):
            return float(cmds.optionVar(q=OPT_SPEED))
    except Exception:
        pass
    return float(DEFAULT_SPEED)


def set_speed(percent):
    cmds.optionVar(fv=(OPT_SPEED, float(percent)))
    _message("speed {:g} %".format(float(percent)))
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


def _message(text):
    try:
        cmds.inViewMessage(amg="<hl>{}</hl>: {}".format(TITLE, text),
                           pos="topCenter", fade=True, fadeStayTime=1400)
    except Exception:
        pass
    print("{}: {}".format(TITLE, text))


# ---------------------------------------------------------------------------
# The viewport camera
# ---------------------------------------------------------------------------

def _view():
    """(camera transform, port width) of the viewport being dragged in."""
    try:
        import maya.OpenMayaUI as omui
        import maya.OpenMaya as om
        view = omui.M3dView.active3dView()
        path = om.MDagPath()
        view.getCamera(path)
        if path.apiType() == om.MFn.kCamera or path.node().hasFn(om.MFn.kCamera):
            path.pop()
        return path.fullPathName(), view.portWidth()
    except Exception:
        panel = cmds.getPanel(withFocus=True) or ""
        if cmds.getPanel(typeOf=panel) == "modelPanel":
            return cmds.modelPanel(panel, query=True, camera=True), 1000
    return None, 1000


def _camera_basis(cam):
    """Right, up, forward (world) and position of the camera."""
    m = cmds.xform(cam, query=True, worldSpace=True, matrix=True)
    right = m[0:3]
    up = m[4:7]
    forward = [-v for v in m[8:11]]
    pos = m[12:15]
    return right, up, forward, pos


def _camera_lens(cam):
    shape = (cmds.listRelatives(cam, shapes=True, fullPath=True) or [cam])[0]
    try:
        if cmds.camera(shape, query=True, orthographic=True):
            return None, cmds.camera(shape, query=True, orthographicWidth=True)
        return cmds.camera(shape, query=True, horizontalFieldOfView=True), None
    except Exception:
        return 54.43, None


# ---------------------------------------------------------------------------
# Drag
# ---------------------------------------------------------------------------

def _highlighted_channels():
    try:
        return cmds.channelBox("mainChannelBox", query=True,
                               selectedMainAttributes=True) or []
    except Exception:
        return []


def _plug_free(plug):
    try:
        if cmds.getAttr(plug, lock=True) or not cmds.getAttr(plug, settable=True):
            return False
    except Exception:
        return False
    return True


def _press():
    point = cmds.draggerContext(CONTEXT, query=True, anchorPoint=True)
    modifier = modifier_name(_modifiers())
    selection = cmds.ls(selection=True, long=True, type="transform") or []
    channels = _highlighted_channels()
    cam, width = _view()
    plugs = []
    if channels:
        for node in selection:
            for attr in channels:
                plug = "{}.{}".format(node, attr)
                if cmds.objExists(plug) and _plug_free(plug):
                    try:
                        kind = cmds.getAttr(plug, type=True)
                    except Exception:
                        kind = ""
                    if kind in ("double", "doubleLinear", "doubleAngle", "float",
                                "long", "short", "byte", "time"):
                        plugs.append((plug, channel_step(attr, kind)))
    _drag.clear()
    _drag.update({
        "last": point[:2], "start": point[:2], "modifier": modifier,
        "selection": selection, "plugs": plugs, "camera": cam, "width": width,
        "axis": None, "touched": set(), "factor": speed_factor(get_speed()),
    })
    if not selection:
        cmds.warning("{}: select something to drag.".format(TITLE))


def _drag_move():
    if not _drag.get("selection"):
        return
    point = cmds.draggerContext(CONTEXT, query=True, dragPoint=True)
    dx = point[0] - _drag["last"][0]
    dy = point[1] - _drag["last"][1]
    _drag["last"] = point[:2]
    factor = _drag["factor"]
    modifier = _drag["modifier"]
    if _drag["plugs"]:
        for plug, step in _drag["plugs"]:
            try:
                cmds.setAttr(plug, cmds.getAttr(plug) + dx * step * factor)
                _drag["touched"].add(plug)
            except Exception:
                pass
    elif modifier == "ctrl":
        _turn(dx * STEP_ANGLE * 2.0 * factor)
    else:
        if modifier == "shift":
            axis = lock_axis(point[0] - _drag["start"][0], point[1] - _drag["start"][1],
                             _drag["axis"])
            _drag["axis"] = axis
            if axis is None:
                return
            if axis == "x":
                dy = 0.0
            else:
                dx = 0.0
        _slide(dx, dy, factor)
    cmds.refresh(currentView=True)


def _slide(dx, dy, factor):
    cam = _drag["camera"]
    if not cam:
        return
    right, up, forward, cam_pos = _camera_basis(cam)
    hfov, ortho = _camera_lens(cam)
    for node in _drag["selection"]:
        try:
            pos = cmds.xform(node, query=True, worldSpace=True, rotatePivot=True)
        except Exception:
            continue
        distance = abs(sum((pos[i] - cam_pos[i]) * forward[i] for i in range(3)))
        upp = units_per_pixel(distance, _drag["width"], hfov, ortho)
        offset = view_plane_delta(right, up, dx, dy, upp, factor)
        try:
            cmds.move(offset[0], offset[1], offset[2], node, relative=True,
                      worldSpace=True)
            for axis in "XYZ":
                _drag["touched"].add("{}.translate{}".format(node, axis))
        except Exception:
            pass


def _turn(angle):
    cam = _drag["camera"]
    if not cam:
        return
    forward = _camera_basis(cam)[2]
    try:
        import maya.api.OpenMaya as om2
        euler = om2.MQuaternion(math.radians(angle), om2.MVector(*forward)).asEulerRotation()
        rot = [math.degrees(euler.x), math.degrees(euler.y), math.degrees(euler.z)]
    except Exception:
        rot = [forward[i] * angle for i in range(3)]
    for node in _drag["selection"]:
        try:
            cmds.rotate(rot[0], rot[1], rot[2], node, relative=True, worldSpace=True,
                        forceOrderXYZ=True)
            for axis in "XYZ":
                _drag["touched"].add("{}.rotate{}".format(node, axis))
        except Exception:
            pass


def _release():
    """Honour Auto Key: key the dragged channels that are already animated."""
    try:
        if not cmds.autoKeyframe(query=True, state=True):
            return
    except Exception:
        return
    for plug in sorted(_drag.get("touched", ())):
        try:
            if cmds.keyframe(plug, query=True, keyframeCount=True):
                cmds.setKeyframe(plug)
        except Exception:
            pass


def _make_context():
    if not cmds.draggerContext(CONTEXT, exists=True):
        cmds.draggerContext(CONTEXT, name=CONTEXT)
    cmds.draggerContext(CONTEXT, edit=True, pressCommand=_press, dragCommand=_drag_move,
                        releaseCommand=_release, cursor="crossHair", space="screen",
                        undoMode="sequence", projection="viewPlane")
    return CONTEXT


# ---------------------------------------------------------------------------
# On / off
# ---------------------------------------------------------------------------

def is_on():
    try:
        return cmds.currentCtx() == CONTEXT
    except Exception:
        return False


def turn_on():
    current = cmds.currentCtx()
    if current != CONTEXT:
        cmds.optionVar(sv=(OPT_PREVIOUS, current or "selectSuperContext"))
    cmds.setToolTo(_make_context())
    _message("ON at {:g} %: drag in the viewport (Shift: one direction, Ctrl: turn; "
             "highlighted channels drag on their own)".format(get_speed()))
    return True


def turn_off():
    previous = "selectSuperContext"
    try:
        if cmds.optionVar(exists=OPT_PREVIOUS):
            previous = cmds.optionVar(q=OPT_PREVIOUS) or previous
    except Exception:
        pass
    if previous == CONTEXT:
        previous = "selectSuperContext"
    try:
        cmds.setToolTo(previous)
    except Exception:
        cmds.setToolTo("selectSuperContext")
    _message("OFF")
    return False


def toggle():
    """Toolbar click."""
    return turn_off() if is_on() else turn_on()


def show():
    return toggle()


def shutdown():
    try:
        if is_on():
            cmds.setToolTo("selectSuperContext")
        if cmds.draggerContext(CONTEXT, exists=True):
            cmds.deleteUI(CONTEXT)
    except Exception:
        pass
