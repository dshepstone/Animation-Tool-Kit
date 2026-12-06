"""Arc Tracer 1.0.0: motion trails for reading arcs, spacing and easing.

Select objects and click the Arc Tracer button to show a trail of where each
one is on every frame.  The trail updates as keys change, marks keys with
larger squares and the current frame with a white dot, and colours the past
and future differently.

Toolbar click with modifier keys (each one is also its own button when the
Arc Tracer group is expanded on the toolbar, and a right-click menu item):

    Click                   toggle trails on the selected objects
    Shift+Click             create trails (keeps existing ones)
    Ctrl+Click              remove trails (selected objects, or all)
    Ctrl+Shift+Click        trail in camera space (arcs as the shot camera sees them)
    Alt+Click               offset: drag the trail beside the character; again to snap back
    Alt+Shift+Click         orientation tracking: trail a point fixed on the object
    Ctrl+Alt+Click          set the range (highlighted Time Slider range, or a menu)
    Ctrl+Alt+Shift+Click    cycle the trail style

Hide / Show (the eye button, and the right-click menu) hides every trail
without removing it, and shows them again.

Trails are display only: they are never saved with the scene, and creating or
removing them adds nothing to the undo queue.
"""

import json
import os
import time

import maya.cmds as cmds
import maya.mel as mel
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
try:
    import maya.api.OpenMayaRender as omr
    import maya.api.OpenMayaUI as omui
except ImportError:                       # batch mode without the renderer
    omr = omui = None

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:                       # Maya 2024 and older
    try:
        from PySide2 import QtCore, QtGui, QtWidgets
    except ImportError:                   # no Qt (batch mode)
        QtCore = QtGui = QtWidgets = None

import arc_tracer_core as core

VERSION = "1.0.0"
TOOL_NAME = "Arc Tracer"
PLUGIN = "arc_tracer_node"
NODE_TYPE = "atkArcTrail"
GROUP = "atkArcTrails_grp"
OPTION_VAR = "atkArcTracerSettings"

DEFAULTS = {
    "range_mode": "playback",
    "around": core.AROUND_DEFAULT,
    "custom": [1.0, 24.0],
    "step": 1.0,
    "style": "classic",
    "line_width": 2.0,
    "point_size": 5.0,
    "on_top": True,
    "frame_numbers": False,
    "tracking_axis": "z",
}


def _log(msg):
    print("// %s: %s" % (TOOL_NAME, msg))


def _message(msg):
    _log(msg)
    try:
        cmds.inViewMessage(amg="<hl>%s</hl>: %s" % (TOOL_NAME, msg), pos="topCenter",
                           fade=True, fadeStayTime=1600)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def get_settings():
    out = dict(DEFAULTS)
    try:
        if cmds.optionVar(exists=OPTION_VAR):
            data = json.loads(cmds.optionVar(q=OPTION_VAR))
            if isinstance(data, dict):
                for key, default in DEFAULTS.items():
                    value = data.get(key)
                    if isinstance(value, type(default)) or (
                            isinstance(default, float) and isinstance(value, int)):
                        out[key] = value
    except Exception:
        pass
    if out["range_mode"] not in core.RANGE_MODES:
        out["range_mode"] = "playback"
    if out["style"] not in core.STYLE_NAMES:
        out["style"] = core.STYLE_NAMES[0]
    return out


def save_settings(settings):
    cmds.optionVar(sv=(OPTION_VAR, json.dumps(settings, sort_keys=True)))


def update_settings(**changes):
    settings = get_settings()
    settings.update(changes)
    save_settings(settings)
    for trail in list_trails():
        _apply_display(trail, settings)
    refresh_all()
    _refresh_window()
    return settings


# ---------------------------------------------------------------------------
# Scene helpers
# ---------------------------------------------------------------------------
def ensure_plugin():
    """Load the trail node plug-in, which ships next to this module."""
    if not cmds.pluginInfo(PLUGIN, q=True, loaded=True):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), PLUGIN + ".py")
        cmds.loadPlugin(path.replace("\\", "/") if os.path.isfile(path) else PLUGIN + ".py",
                        quiet=True)


class _NoUndo(object):
    """Run scene edits without adding to (or flushing) the undo queue."""

    def __enter__(self):
        self.state = cmds.undoInfo(q=True, stateWithoutFlush=True)
        cmds.undoInfo(stateWithoutFlush=False)

    def __exit__(self, *exc):
        cmds.undoInfo(stateWithoutFlush=self.state)
        return False


def _do_not_write(node):
    try:
        sel = om.MSelectionList()
        sel.add(node)
        om.MFnDependencyNode(sel.getDependNode(0)).setDoNotWrite(True)
    except Exception:
        pass


def _long(node):
    found = cmds.ls(node, long=True) or []
    return found[0] if found else None


def _short(node):
    return node.split("|")[-1].split(":")[-1]


def list_trails():
    """Transforms of every trail in the scene."""
    if not cmds.pluginInfo(PLUGIN, q=True, loaded=True):
        return []
    shapes = cmds.ls(type=NODE_TYPE, long=True) or []
    out = []
    for s in shapes:
        parent = cmds.listRelatives(s, parent=True, fullPath=True)
        if parent:
            out.append(parent[0])
    return out


def _connected(trail, attr):
    if not cmds.attributeQuery(attr, node=trail, exists=True):
        return None
    src = cmds.listConnections("%s.%s" % (trail, attr), source=True, destination=False) or []
    return _long(src[0]) if src else None


def trail_target(trail):
    return _connected(trail, "atkTarget")


def trail_mode(trail):
    try:
        return cmds.getAttr(trail + ".atkMode") or "world"
    except Exception:
        return "world"


def trail_shape(trail):
    shapes = cmds.listRelatives(trail, shapes=True, type=NODE_TYPE, fullPath=True) or []
    return shapes[0] if shapes else None


def _trails_for(targets):
    targets = set(_long(t) for t in targets if _long(t))
    return [t for t in list_trails() if trail_target(t) in targets]


def _selected_transforms():
    """Selected transforms (joints included), trails and trackers excluded."""
    sel = cmds.ls(selection=True, long=True, type="transform") or []
    sel += [j for j in cmds.ls(selection=True, long=True, type="joint") or [] if j not in sel]
    return [n for n in sel if not _is_trail(n) and not _is_tracker(n)]


def _is_trail(node):
    return bool(cmds.listRelatives(node, shapes=True, type=NODE_TYPE)) if cmds.pluginInfo(
        PLUGIN, q=True, loaded=True) else False


def _is_tracker(node):
    return cmds.attributeQuery("atkArcTracker", node=node, exists=True)


def _selected_trails():
    """Trails picked directly, of picked trackers, or of the picked objects."""
    sel = cmds.ls(selection=True, long=True) or []
    trails = [n for n in sel if _is_trail(n)]
    for n in sel:
        if _is_tracker(n):
            trails += [t for t in list_trails() if _connected(t, "atkTracker") == n]
    trails += _trails_for(_selected_transforms())
    out = []
    for t in trails:
        if t not in out:
            out.append(t)
    return out


def _group():
    if not cmds.objExists(GROUP):
        cmds.createNode("transform", name=GROUP, skipSelect=True)
        _do_not_write(GROUP)
        for attr in ("translate", "rotate", "scale"):
            cmds.setAttr("%s.%s" % (GROUP, attr), lock=True)
    return GROUP


def _add_message(node, attr):
    if not cmds.attributeQuery(attr, node=node, exists=True):
        cmds.addAttr(node, longName=attr, attributeType="message")


def _active_camera():
    panel = cmds.getPanel(withFocus=True)
    if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
        visible = [p for p in cmds.getPanel(visiblePanels=True) or []
                   if cmds.getPanel(typeOf=p) == "modelPanel"]
        panel = visible[0] if visible else None
    if not panel:
        return None
    cam = cmds.modelPanel(panel, q=True, camera=True)
    if cam and cmds.nodeType(cam) == "camera":
        cam = (cmds.listRelatives(cam, parent=True, fullPath=True) or [cam])[0]
    return _long(cam) if cam else None


def _next_color_index():
    used = []
    for t in list_trails():
        try:
            used.append(cmds.getAttr(t + ".atkColorIndex"))
        except Exception:
            pass
    i = 0
    while i in used:
        i += 1
    return i


def _apply_display(trail, settings=None):
    settings = settings or get_settings()
    shape = trail_shape(trail)
    if not shape:
        return
    with _NoUndo():
        cmds.setAttr(shape + ".trailStyle", core.STYLE_NAMES.index(settings["style"]))
        cmds.setAttr(shape + ".lineWidth", float(settings["line_width"]))
        cmds.setAttr(shape + ".pointSize", float(settings["point_size"]))
        cmds.setAttr(shape + ".drawOnTop", bool(settings["on_top"]))
        cmds.setAttr(shape + ".showFrameNumbers", bool(settings["frame_numbers"]))


def _make_trail(target, mode="world", camera=None, tracker=None):
    ensure_plugin()
    settings = get_settings()
    with _NoUndo():
        group = _group()
        name = "arcTrail_%s%s" % (_short(target), "" if mode == "world" else "_" + mode)
        xform = cmds.createNode("transform", name=name, parent=group, skipSelect=True)
        xform = _long(xform) or cmds.ls(GROUP + "|" + name, long=True)[0]
        shape = cmds.createNode(NODE_TYPE, name=_short(xform) + "Shape", parent=xform,
                                skipSelect=True)
        _do_not_write(xform)
        _do_not_write(shape)
        cmds.addAttr(xform, longName="atkMode", dataType="string")
        cmds.setAttr(xform + ".atkMode", mode, type="string")
        cmds.addAttr(xform, longName="atkColorIndex", attributeType="long",
                     defaultValue=_next_color_index())
        _add_message(xform, "atkTarget")
        cmds.connectAttr(target + ".message", xform + ".atkTarget")
        if camera:
            _add_message(xform, "atkCamera")
            cmds.connectAttr(camera + ".message", xform + ".atkCamera")
        if tracker:
            _add_message(xform, "atkTracker")
            cmds.connectAttr(tracker + ".message", xform + ".atkTracker")
        past, future = core.palette_colors(cmds.getAttr(xform + ".atkColorIndex"))
        cmds.setAttr(shape + ".pastColor", *past)
        cmds.setAttr(shape + ".futureColor", *future)
        for attr in ("translate", "rotate", "scale"):
            cmds.setAttr("%s.%s" % (xform, attr), lock=True)
        for attr in ("rotate", "scale"):
            cmds.setAttr("%s.%s" % (xform, attr), keyable=False, channelBox=False)
    _apply_display(xform, settings)
    _state.trails_changed()
    if trails_hidden():
        set_trails_visible(True)    # a new trail is meant to be seen
    else:
        refresh(xform)
    return xform


def _delete_trail(trail):
    tracker = _connected(trail, "atkTracker")
    with _NoUndo():
        if tracker and cmds.objExists(tracker):
            cmds.delete(tracker)
        if cmds.objExists(trail):
            cmds.delete(trail)
        if cmds.objExists(GROUP) and not cmds.listRelatives(GROUP, children=True):
            cmds.delete(GROUP)
    _state.cache.pop(trail, None)


# ---------------------------------------------------------------------------
# Sampling
# ---------------------------------------------------------------------------
def _world_plug(node):
    sel = om.MSelectionList()
    sel.add(node)
    fn = om.MFnDagNode(sel.getDagPath(0))
    return fn.findPlug("worldMatrix", False).elementByLogicalIndex(0)


def _matrix_from_obj(obj):
    m = om.MFnMatrixData(obj).matrix()
    return [m.getElement(r, c) for r in range(4) for c in range(4)]


def _matrix_at(plug, frame):
    ctx = om.MDGContext(om.MTime(frame, om.MTime.uiUnit()))
    guard = getattr(om, "MDGContextGuard", None)
    if guard is not None:
        with guard(ctx):
            return _matrix_from_obj(plug.asMObject())
    return _matrix_from_obj(plug.asMObject(ctx))


def _matrix_now(plug):
    return _matrix_from_obj(plug.asMObject())


def _sample(node, frames, current):
    """World matrices of ``node`` on each frame; the current frame is read
    live so dragging an unkeyed control moves its trail point."""
    plug = _world_plug(node)
    out = []
    for f in frames:
        if abs(f - current) < 1e-4:
            out.append(_matrix_now(plug))
        else:
            out.append(_matrix_at(plug, f))
    return out


def _key_frames(target):
    try:
        keys = cmds.keyframe(target, q=True, timeChange=True) or []
    except Exception:
        keys = []
    return sorted(set(round(k, 3) for k in keys))


def _frames(settings, current):
    playback = (cmds.playbackOptions(q=True, minTime=True),
                cmds.playbackOptions(q=True, maxTime=True))
    return core.trail_frames(settings["range_mode"], playback, current,
                             settings["around"], settings["custom"], settings["step"])


def _write(shape, points, frames, keys):
    sel = om.MSelectionList()
    sel.add(shape)
    node = om.MFnDependencyNode(sel.getDependNode(0))
    arr = om.MPointArray()
    for p in points:
        arr.append(om.MPoint(p[0], p[1], p[2]))
    node.findPlug("points", False).setMObject(om.MFnPointArrayData().create(arr))
    node.findPlug("frames", False).setMObject(
        om.MFnDoubleArrayData().create(om.MDoubleArray([float(f) for f in frames])))
    node.findPlug("keyFrames", False).setMObject(
        om.MFnDoubleArrayData().create(om.MDoubleArray([float(k) for k in keys])))
    # The points moved: have Viewport 2.0 re-read the bounding box (else
    # the trail can be culled as if it were still where it was) and redraw.
    if omr is not None:
        try:
            omr.MRenderer.setGeometryDrawDirty(sel.getDependNode(0), True)
        except Exception:
            pass


def refresh(trail, settings=None):
    """Resample one trail.  Returns False when its object is gone."""
    if not cmds.objExists(trail):
        return False
    target = trail_target(trail)
    if not target or not cmds.objExists(target):
        _delete_trail(trail)
        return False
    shape = trail_shape(trail)
    if not shape:
        return False
    settings = settings or get_settings()
    current = cmds.currentTime(q=True)
    frames = _frames(settings, current)
    mode = trail_mode(trail)
    source = _connected(trail, "atkTracker") if mode == "tracking" else target
    if not source:
        source = target
    mats = _sample(source, frames, current)
    points = [core.translation(m) for m in mats]
    if mode == "camera":
        cam = _connected(trail, "atkCamera")
        if cam and cmds.objExists(cam):
            cam_mats = _sample(cam, frames, current)
            cam_now = _matrix_now(_world_plug(cam))
            points = core.camera_space_points(points, cam_mats, cam_now)
    _write(shape, points, frames, _key_frames(target))
    return True


def refresh_all():
    settings = get_settings()
    for trail in list_trails():
        try:
            refresh(trail, settings)
        except Exception as exc:
            _log("could not update %s: %s" % (_short(trail), exc))


# ---------------------------------------------------------------------------
# Live updates
# ---------------------------------------------------------------------------
class _State(object):
    """Maya callbacks that keep the trails up to date."""

    def __init__(self):
        self.jobs = []
        self.callbacks = []
        self.node_callbacks = []
        self.pending = False
        self.last_flush = 0.0
        self.cache = {}

    def started(self):
        return bool(self.jobs)

    def start(self):
        if self.jobs:
            return
        self.jobs.append(cmds.scriptJob(event=["timeChanged", _on_time_changed]))
        for event in ("Undo", "Redo"):
            self.jobs.append(cmds.scriptJob(event=[event, _on_undo_redo]))
        for event in ("SceneOpened", "NewSceneOpened"):
            self.jobs.append(cmds.scriptJob(event=[event, _on_new_scene]))
        try:
            self.callbacks.append(oma.MAnimMessage.addAnimCurveEditedCallback(
                lambda *args: schedule_refresh()))
        except Exception:
            pass

    def stop(self):
        for job in self.jobs:
            try:
                if cmds.scriptJob(exists=job):
                    cmds.scriptJob(kill=job, force=True)
            except Exception:
                pass
        self.jobs = []
        for cb in self.callbacks + self.node_callbacks:
            try:
                om.MMessage.removeCallback(cb)
            except Exception:
                pass
        self.callbacks, self.node_callbacks = [], []

    def trails_changed(self):
        """Watch the trailed objects, their parents, trackers and cameras."""
        for cb in self.node_callbacks:
            try:
                om.MMessage.removeCallback(cb)
            except Exception:
                pass
        self.node_callbacks = []
        trails = list_trails()
        if not trails:
            self.stop()
            return
        self.start()
        watched = set()
        for trail in trails:
            for node in (trail_target(trail), _connected(trail, "atkTracker"),
                         _connected(trail, "atkCamera")):
                while node and node not in watched:
                    watched.add(node)
                    parent = cmds.listRelatives(node, parent=True, fullPath=True)
                    node = parent[0] if parent else None
        for node in watched:
            try:
                sel = om.MSelectionList()
                sel.add(node)
                obj = sel.getDependNode(0)
                self.node_callbacks.append(om.MNodeMessage.addAttributeChangedCallback(
                    obj, _on_attr_changed))
            except Exception:
                pass


_state = _State()


def _on_attr_changed(msg, plug, other, client):
    if msg & om.MNodeMessage.kAttributeSet or msg & om.MNodeMessage.kConnectionMade \
            or msg & om.MNodeMessage.kConnectionBroken:
        schedule_refresh()


def schedule_refresh():
    """Resample every trail once Maya is idle (many edits -> one update)."""
    if _state.pending:
        return
    _state.pending = True
    if QtCore is not None:
        QtCore.QTimer.singleShot(30, _flush)
    else:
        cmds.evalDeferred(_flush, lowestPriority=True)


# Maya's Undo/Redo events arrive a few hundred milliseconds after the undo,
# by which time the curve and attribute callbacks have already updated the
# trails; a refresh that recent makes the event's own refresh redundant.
UNDO_SETTLE = 0.75


def _on_undo_redo():
    """Undo/Redo: refresh, unless the callbacks did already (one update,
    not two, per undo)."""
    if time.time() - _state.last_flush < UNDO_SETTLE:
        return
    schedule_refresh()


def _redraw():
    """Ask the viewports to redraw, so new trail points show at once rather
    than at the next repaint (the update runs after Maya's own redraw)."""
    try:
        omui.M3dView.scheduleRefreshAllViews()
    except Exception:
        try:
            cmds.refresh(currentView=False)
        except Exception:
            pass


def _flush():
    _state.pending = False
    try:
        if cmds.play(q=True, state=True):
            return
    except Exception:
        pass
    if trails_hidden():
        return                      # resampled when shown again
    refresh_all()
    _state.last_flush = time.time()
    _redraw()


def _on_time_changed():
    """Camera-space and "around the current frame" trails follow the time."""
    if trails_hidden():
        return
    settings = get_settings()
    follow = settings["range_mode"] == "around"
    for trail in list_trails():
        if follow or trail_mode(trail) == "camera":
            try:
                refresh(trail, settings)
            except Exception:
                pass


def _on_new_scene():
    _state.stop()
    _state.cache.clear()


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
def _require_selection(objs, what="objects"):
    if not objs:
        _message("Select the %s to trail first." % what)
        return False
    return True


def create(nodes=None, mode="world"):
    """Trail each selected object (objects that have one keep it)."""
    targets = [_long(n) for n in (nodes or _selected_transforms()) if _long(n)]
    if not _require_selection(targets):
        return []
    made = []
    for target in targets:
        if any(trail_mode(t) == mode for t in _trails_for([target])):
            continue
        camera = _active_camera() if mode == "camera" else None
        if mode == "camera" and not camera:
            _message("No camera found in the viewport.")
            return made
        made.append(_make_trail(target, mode, camera=camera))
    if made:
        _message("Trail on %s." % ", ".join(_short(trail_target(t)) for t in made))
    return made


def remove(nodes=None):
    """Remove the selected objects' trails; with nothing selected, all trails."""
    if nodes:
        trails = _trails_for(nodes)
    elif cmds.ls(selection=True):
        trails = _selected_trails()
    else:
        trails = list_trails()
    for trail in trails:
        _delete_trail(trail)
    _state.trails_changed()
    _message("Removed %d trail%s." % (len(trails), "" if len(trails) == 1 else "s"))
    return len(trails)


def remove_all():
    trails = list_trails()
    for trail in trails:
        _delete_trail(trail)
    _state.trails_changed()
    return len(trails)


def toggle():
    """Trail the selection, or remove its trails if it already has them."""
    targets = _selected_transforms()
    picked_trails = [n for n in (cmds.ls(selection=True, long=True) or []) if _is_trail(n)]
    if not targets and picked_trails:
        for trail in picked_trails:
            _delete_trail(trail)
        _state.trails_changed()
        return
    if not targets:
        if list_trails():
            remove_all()
            _message("Removed all trails.")
        else:
            _message("Select the objects to trail first.")
        return
    with_trail = [t for t in targets if _trails_for([t])]
    if len(with_trail) == len(targets):
        remove(targets)
    else:
        create([t for t in targets if t not in with_trail])


def camera_space():
    """Trail the selection as the viewport camera sees it (toggles)."""
    targets = _selected_transforms()
    if not _require_selection(targets):
        return
    existing = [t for t in _trails_for(targets) if trail_mode(t) == "camera"]
    if existing:
        for trail in existing:
            _delete_trail(trail)
        _state.trails_changed()
        _message("Camera-space trails removed.")
        return
    made = create(targets, mode="camera")
    if made:
        cam = _connected(made[0], "atkCamera")
        _message("Camera-space trail through %s." % _short(cam or "camera"))


def offset():
    """Free the trail so it can be dragged beside the character; run again
    on an offset trail to snap it back."""
    trails = _selected_trails()
    if not trails:
        trails = create()
    if not trails:
        return
    moved = [t for t in trails if any(abs(v) > 1e-6 for v in cmds.getAttr(t + ".translate")[0])]
    with _NoUndo():
        if moved:
            for t in moved:
                cmds.setAttr(t + ".translate", lock=False)
                cmds.setAttr(t + ".translate", 0, 0, 0)
                cmds.setAttr(t + ".translate", lock=True)
            _message("Trail snapped back onto the object.")
            return
        for t in trails:
            cmds.setAttr(t + ".translate", lock=False)
    cmds.select(trails, replace=True)
    try:
        mel.eval("setToolTo $gMove;")
    except Exception:
        pass
    _message("Drag the trail with the Move tool. Alt+Click again to snap it back.")


def tracking(axis=None):
    """Trail a point fixed on the object: rotations draw arcs.

    A small tracker locator is parented under the object and selected, so
    it can be moved to the point to follow (nose tip, fingertip...).  Run
    again on the object to remove the tracking trail.
    """
    targets = _selected_transforms()
    if not _require_selection(targets):
        return
    existing = [t for t in _trails_for(targets) if trail_mode(t) == "tracking"]
    if existing:
        for trail in existing:
            _delete_trail(trail)
        _state.trails_changed()
        _message("Tracking trails removed.")
        return
    axis = axis or get_settings()["tracking_axis"]
    trackers = []
    for target in targets:
        box = cmds.exactWorldBoundingBox(target) if cmds.listRelatives(
            target, shapes=True) else [0, 0, 0, 0, 0, 0]
        size = max(box[3] - box[0], box[4] - box[1], box[5] - box[2])
        offset_vec = core.default_tracking_offset(size, axis)
        with _NoUndo():
            loc = cmds.spaceLocator(name="arcTracker_%s" % _short(target))[0]
            shape = cmds.listRelatives(loc, shapes=True, fullPath=True)[0]
            cmds.setAttr(shape + ".overrideEnabled", 1)
            cmds.setAttr(shape + ".overrideColor", 18)
            scale = max(size * 0.15, 0.5)
            cmds.setAttr(shape + ".localScale", scale, scale, scale)
            loc = cmds.parent(loc, target, relative=True)[0]
            loc = _long(loc)
            cmds.setAttr(loc + ".translate", *offset_vec)
            cmds.addAttr(loc, longName="atkArcTracker", attributeType="bool")
            _do_not_write(loc)
            _do_not_write(shape)
        _make_trail(target, "tracking", tracker=loc)
        trackers.append(loc)
    cmds.select(trackers, replace=True)
    try:
        mel.eval("setToolTo $gMove;")
    except Exception:
        pass
    _message("Move the tracker to the point to follow; the trail follows it.")


def _highlighted_range():
    try:
        slider = mel.eval("$atk_tmp = $gPlayBackSlider")
        if cmds.timeControl(slider, q=True, rangeVisible=True):
            start, end = cmds.timeControl(slider, q=True, rangeArray=True)
            return float(start), float(end) - 1.0
    except Exception:
        pass
    return None


def set_range(mode=None, start=None, end=None, around=None):
    """Ctrl+Alt+Click: use the highlighted Time Slider range, else a menu."""
    if mode is not None:
        changes = {"range_mode": mode}
        if start is not None and end is not None:
            changes["custom"] = [float(start), float(end)]
        if around is not None:
            changes["around"] = int(around)
        update_settings(**changes)
        return
    highlight = _highlighted_range()
    if highlight:
        update_settings(range_mode="custom", custom=list(highlight))
        _message("Trail range %g to %g." % highlight)
        return
    if QtWidgets is None:
        update_settings(range_mode="playback")
        return
    _range_menu()


def _range_menu():
    settings = get_settings()
    menu = QtWidgets.QMenu()
    menu.setStyleSheet(_MENU_STYLE)
    title = menu.addAction("Arc Trail Range")
    title.setEnabled(False)
    menu.addSeparator()
    entries = [
        ("Playback range", "playback"),
        ("%d frames around the current frame" % settings["around"], "around"),
    ]
    for label, mode in entries:
        act = menu.addAction(label)
        act.setCheckable(True)
        act.setChecked(settings["range_mode"] == mode)
        act.triggered.connect(lambda checked=False, m=mode: set_range(m))
    for n in (6, 12, 24):
        if n != settings["around"]:
            act = menu.addAction("    %d frames around" % n)
            act.triggered.connect(lambda checked=False, n=n: set_range("around", around=n))
    custom = menu.addAction("Custom: %g to %g" % tuple(settings["custom"]))
    custom.setCheckable(True)
    custom.setChecked(settings["range_mode"] == "custom")
    custom.triggered.connect(lambda checked=False: set_range("custom"))
    menu.addSeparator()
    menu.addAction("Tip: highlight frames on the Time Slider first").setEnabled(False)
    menu.addAction("Options...", show)
    menu.exec(QtGui.QCursor.pos())


def cycle_style():
    settings = update_settings(style=core.next_style(get_settings()["style"]))
    _message("Style: %s." % core.style_label(settings["style"]))


def trails_hidden():
    """True while the trails are hidden with Hide / Show."""
    try:
        return cmds.objExists(GROUP) and not cmds.getAttr(GROUP + ".visibility")
    except Exception:
        return False


def set_trails_visible(visible):
    """Show or hide every trail at once, keeping them and their settings.

    Hidden trails are not resampled (nothing to see), so showing them
    brings them up to date first.
    """
    if not cmds.objExists(GROUP):
        return
    with _NoUndo():
        cmds.setAttr(GROUP + ".visibility", bool(visible))
    if visible:
        refresh_all()
        _state.last_flush = time.time()
    _redraw()
    _refresh_window()


def toggle_visibility():
    """Hide every trail, or show them again."""
    if not list_trails():
        _message("No trails to hide or show: select objects and click Arc Tracer.")
        return
    hide = not trails_hidden()
    set_trails_visible(not hide)
    _message("Trails hidden. Click Hide / Show again to bring them back." if hide
             else "Trails shown.")


# ---------------------------------------------------------------------------
# Toolbar entry points
# ---------------------------------------------------------------------------
_ACTIONS = {
    "toggle": toggle,
    "create": lambda: create(),
    "remove": lambda: remove(),
    "camera": camera_space,
    "offset": offset,
    "tracking": lambda: tracking(),
    "range": lambda: set_range(),
    "style": cycle_style,
    "visibility": toggle_visibility,
}


def run(action):
    try:
        _ACTIONS[action]()
    except Exception as exc:
        cmds.warning("%s: %s failed: %s" % (TOOL_NAME, core.action_label(action), exc))
        raise


def click():
    """Toolbar left-click: the modifier keys held pick the action."""
    shift = ctrl = alt = False
    if QtWidgets is not None:
        mods = QtWidgets.QApplication.keyboardModifiers()
        shift = bool(mods & QtCore.Qt.ShiftModifier)
        ctrl = bool(mods & QtCore.Qt.ControlModifier)
        alt = bool(mods & QtCore.Qt.AltModifier)
    run(core.action_for_modifiers(shift, ctrl, alt))


# One function per action, for toolbar variant buttons and menus.
def action_create():
    run("create")


def action_remove():
    run("remove")


def action_camera():
    run("camera")


def action_offset():
    run("offset")


def action_tracking():
    run("tracking")


def action_range():
    run("range")


def action_style():
    run("style")


def action_visibility():
    run("visibility")


def remove_all_trails():
    n = remove_all()
    _message("Removed %d trail%s." % (n, "" if n == 1 else "s"))


def shutdown():
    """Remove the trails and release callbacks (Reload Scripts / Maya quit).

    The trails go too: the plug-in cannot be reloaded while its nodes exist,
    and they are never saved anyway.
    """
    try:
        remove_all()
    except Exception:
        pass
    _state.stop()
    global _window
    if _window is not None:
        try:
            _window.close()
        except Exception:
            pass
        _window = None


# ---------------------------------------------------------------------------
# Options window
# ---------------------------------------------------------------------------
_MENU_STYLE = (
    "QMenu { background:#2b2b2b; color:#ddd; border:1px solid #444; }"
    "QMenu::item { padding:4px 20px; }"
    "QMenu::item:selected { background:#3d6e8c; }"
    "QMenu::item:disabled { color:#888; }"
)

_window = None

HELP_ROWS = [(core.action_label(a), core.SHORTCUTS.get(a, "Click"))
             for a, _l, _s, _c, _alt in core.ACTIONS]
HELP_ROWS += [(label, "Eye button") for _a, label in core.EXTRA_ACTIONS]


def _maya_window():
    try:
        from maya import OpenMayaUI as omui1
        try:
            from shiboken6 import wrapInstance
        except ImportError:
            from shiboken2 import wrapInstance
        return wrapInstance(int(omui1.MQtUtil.mainWindow()), QtWidgets.QWidget)
    except Exception:
        return None


def _refresh_window():
    if _window is not None:
        try:
            _window.load()
        except Exception:
            pass


def show():
    """Open the Arc Tracer options window."""
    global _window
    if QtWidgets is None:
        cmds.warning("%s: the options window needs Qt." % TOOL_NAME)
        return None
    if _window is not None:
        try:
            _window.load()
            _window.show()
            _window.raise_()
            return _window
        except RuntimeError:
            _window = None
    _window = _OptionsWindow(_maya_window())
    _window.show()
    return _window


if QtWidgets is not None:
    class _OptionsWindow(QtWidgets.QDialog):
        def __init__(self, parent=None):
            super(_OptionsWindow, self).__init__(parent)
            self.setWindowTitle("%s %s" % (TOOL_NAME, VERSION))
            self.setObjectName("atkArcTracerOptions")
            self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
            self.setMinimumWidth(380)
            self._loading = False
            layout = QtWidgets.QVBoxLayout(self)

            intro = QtWidgets.QLabel(
                "Trails show where the selected objects are on every frame, to "
                "read arcs, spacing and easing. Keys are drawn larger, the "
                "current frame white; the past and the future take different "
                "colours.")
            intro.setWordWrap(True)
            layout.addWidget(intro)

            # Range
            range_box = QtWidgets.QGroupBox("Range")
            grid = QtWidgets.QGridLayout(range_box)
            self.rb_playback = QtWidgets.QRadioButton("Playback range")
            self.rb_around = QtWidgets.QRadioButton("Around the current frame, +/-")
            self.rb_custom = QtWidgets.QRadioButton("Custom")
            self.sp_around = QtWidgets.QSpinBox()
            self.sp_around.setRange(core.AROUND_MIN, core.AROUND_MAX)
            self.sp_start = QtWidgets.QDoubleSpinBox()
            self.sp_end = QtWidgets.QDoubleSpinBox()
            for sp in (self.sp_start, self.sp_end):
                sp.setRange(-100000, 100000)
                sp.setDecimals(1)
            self.sp_step = QtWidgets.QDoubleSpinBox()
            self.sp_step.setRange(core.STEP_MIN, core.STEP_MAX)
            self.sp_step.setSingleStep(0.25)
            grid.addWidget(self.rb_playback, 0, 0, 1, 3)
            grid.addWidget(self.rb_around, 1, 0, 1, 2)
            grid.addWidget(self.sp_around, 1, 2)
            grid.addWidget(self.rb_custom, 2, 0)
            grid.addWidget(self.sp_start, 2, 1)
            grid.addWidget(self.sp_end, 2, 2)
            grid.addWidget(QtWidgets.QLabel("Sample every"), 3, 0)
            grid.addWidget(self.sp_step, 3, 1)
            grid.addWidget(QtWidgets.QLabel("frames"), 3, 2)
            layout.addWidget(range_box)

            # Style
            style_box = QtWidgets.QGroupBox("Style")
            form = QtWidgets.QFormLayout(style_box)
            self.cb_style = QtWidgets.QComboBox()
            for key, label, _flags in core.STYLES:
                self.cb_style.addItem(label, key)
            self.sp_width = QtWidgets.QDoubleSpinBox()
            self.sp_width.setRange(0.5, 12.0)
            self.sp_size = QtWidgets.QDoubleSpinBox()
            self.sp_size.setRange(1.0, 30.0)
            self.ck_top = QtWidgets.QCheckBox("Draw on top of the geometry")
            self.ck_numbers = QtWidgets.QCheckBox("Frame number on every frame")
            self.cb_axis = QtWidgets.QComboBox()
            for axis in ("x", "y", "z", "-x", "-y", "-z"):
                self.cb_axis.addItem(axis.upper(), axis)
            form.addRow("Look", self.cb_style)
            form.addRow("Line width", self.sp_width)
            form.addRow("Dot size", self.sp_size)
            form.addRow("", self.ck_top)
            form.addRow("", self.ck_numbers)
            form.addRow("Tracker axis", self.cb_axis)
            layout.addWidget(style_box)

            # Buttons
            row = QtWidgets.QHBoxLayout()
            for label, fn in (("Trail Selected", lambda: create()),
                              ("Hide / Show", toggle_visibility),
                              ("Camera Space", camera_space),
                              ("Tracking", lambda: tracking()),
                              ("Remove All", remove_all_trails)):
                btn = QtWidgets.QPushButton(label)
                btn.clicked.connect(fn)
                row.addWidget(btn)
            layout.addLayout(row)

            # Shortcuts
            help_box = QtWidgets.QGroupBox("Toolbar shortcuts")
            help_grid = QtWidgets.QGridLayout(help_box)
            for i, (label, keys) in enumerate(HELP_ROWS):
                help_grid.addWidget(QtWidgets.QLabel(label), i, 0)
                keys_lbl = QtWidgets.QLabel(keys)
                keys_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                keys_lbl.setStyleSheet("color:#9aa;")
                help_grid.addWidget(keys_lbl, i, 1)
            layout.addWidget(help_box)
            note = QtWidgets.QLabel("<i>Trails are not saved with the scene and add "
                                    "nothing to the undo queue.</i>")
            note.setWordWrap(True)
            layout.addWidget(note)

            self.load()
            for rb in (self.rb_playback, self.rb_around, self.rb_custom):
                rb.toggled.connect(self.save)
            for sp in (self.sp_around, self.sp_start, self.sp_end, self.sp_step,
                       self.sp_width, self.sp_size):
                sp.editingFinished.connect(self.save)
            for cb in (self.cb_style, self.cb_axis):
                cb.currentIndexChanged.connect(self.save)
            for ck in (self.ck_top, self.ck_numbers):
                ck.toggled.connect(self.save)

        def load(self):
            self._loading = True
            try:
                s = get_settings()
                {"playback": self.rb_playback, "around": self.rb_around,
                 "custom": self.rb_custom}[s["range_mode"]].setChecked(True)
                self.sp_around.setValue(s["around"])
                self.sp_start.setValue(s["custom"][0])
                self.sp_end.setValue(s["custom"][1])
                self.sp_step.setValue(s["step"])
                self.cb_style.setCurrentIndex(core.STYLE_NAMES.index(s["style"]))
                self.sp_width.setValue(s["line_width"])
                self.sp_size.setValue(s["point_size"])
                self.ck_top.setChecked(s["on_top"])
                self.ck_numbers.setChecked(s["frame_numbers"])
                self.cb_axis.setCurrentIndex(max(0, self.cb_axis.findData(s["tracking_axis"])))
            finally:
                self._loading = False

        def save(self, *args):
            if self._loading:
                return
            mode = ("around" if self.rb_around.isChecked() else
                    "custom" if self.rb_custom.isChecked() else "playback")
            update_settings(
                range_mode=mode,
                around=int(self.sp_around.value()),
                custom=[float(self.sp_start.value()), float(self.sp_end.value())],
                step=float(self.sp_step.value()),
                style=self.cb_style.currentData(),
                line_width=float(self.sp_width.value()),
                point_size=float(self.sp_size.value()),
                on_top=self.ck_top.isChecked(),
                frame_numbers=self.ck_numbers.isChecked(),
                tracking_axis=self.cb_axis.currentData(),
            )
