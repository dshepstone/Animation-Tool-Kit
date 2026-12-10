"""Temp Pivot - turn the selection around any point, then carry on animating.

Part of the Animation Tool Kit (ATK). A temporary pivot handle appears and
is selected; move or rotate it and every selected object follows, keeping
its offset, as if they were one piece. No constraint, no change to any
object's own pivot, and the handle is removed when you select anything
else. It stays live, so you can keep correcting it (select the handle
again any time), until you click the button again: that keeps the result,
removes the handle and selects the objects again. Changing frame writes the
pose so far and carries on. Deleting the handle cancels.

Actions
-------
    temp_pivot()      Handle at the last selected object's pivot, on its
                      axes, with pivot editing on: drag the pivot where you
                      want it, press D, then move or rotate. All selected
                      objects follow. Run again to turn it off.
    reactivate()      Handle back where the last temp pivot was (its pivot
                      and axes), ready to turn.
    to_last_object()  Same handle, but the last selected object stays put:
                      the others turn around it (a hand around a held prop).
    centered()        Handle in the middle of the objects' pivots, world axes.
    world_space()     Line the live handle's axes up with the world (or a
                      centred world handle when there is none yet).
    edit_pivot()      Place the handle's pivot without moving anything
                      (Maya's pivot edit mode, the D key), and back.
    reset()           Put the handle's pivot back where it started.
    finish()          Keep the result and remove the handle.
    show_rig_window() The pivot rig window (temp_pivot_tool): a keyed pivot
                      control that stays in the scene, for pivots animated
                      over many frames.

Undo: the whole turn is one undo step. Undoing it brings the live handle
back, and further undos walk back through the handle's moves.

Version: 1.1.0
"""

import json
import math

try:
    import maya.cmds as cmds
except ImportError:                     # pure maths stays importable
    cmds = None

__version__ = "1.1.0"

TITLE = "Temp Pivot"
HANDLE = "atkTempPivot"
DATA_ATTR = "atkTempPivotData"
LAST_OPTION = "atkTempPivotLast"      # last pivot place and axes (JSON)
MOVE_TOOL = "moveSuperContext"
CHANNELS = ("translateX", "translateY", "translateZ",
            "rotateX", "rotateY", "rotateZ",
            "scaleX", "scaleY", "scaleZ")
# tool class -> (manip command, the manipulator's own context name); the
# tool (e.g. moveSuperContext) is not what the manip command edits
_MANIP_CONTEXTS = {
    "manipMove": ("manipMoveContext", "Move"),
    "manipRotate": ("manipRotateContext", "Rotate"),
    "manipScale": ("manipScaleContext", "Scale"),
}
_TOL = 1e-6
# Left exactly as they are: moving an object by matrix would otherwise
# shift these to make up for an offset pivot.
_KEEP = ("rotatePivotTranslate", "scalePivotTranslate", "shear")


# ---------------------------------------------------------------------------
# Maths: flat row-major 4x4 matrices, row vectors (Maya's convention)
# ---------------------------------------------------------------------------

def mat_mul(a, b):
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4))
            for r in range(4) for c in range(4)]


def mat_inverse(m):
    """Inverse of an affine matrix (last column 0, 0, 0, 1)."""
    a = [m[0:3], m[4:7], m[8:11]]
    det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
           - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
           + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    if abs(det) < 1e-12:
        raise ValueError("matrix has no inverse")
    inv = [[0.0] * 3 for _ in range(3)]
    for r in range(3):
        for c in range(3):
            rows = [i for i in range(3) if i != c]
            cols = [j for j in range(3) if j != r]
            minor = (a[rows[0]][cols[0]] * a[rows[1]][cols[1]]
                     - a[rows[0]][cols[1]] * a[rows[1]][cols[0]])
            inv[r][c] = ((-1) ** (r + c)) * minor / det
    t = m[12:15]
    it = [-sum(t[k] * inv[k][c] for k in range(3)) for c in range(3)]
    return (inv[0] + [0.0] + inv[1] + [0.0] + inv[2] + [0.0] + it + [1.0])


def point_times(p, m):
    """A point carried through a matrix."""
    return [p[0] * m[c] + p[1] * m[4 + c] + p[2] * m[8 + c] + m[12 + c]
            for c in range(3)]


def axes_of(m):
    """The three axes of a matrix, unit length and square to each other
    (scale and shear dropped)."""
    def norm(v):
        length = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / length for x in v]

    def sub(v, w):
        d = sum(x * y for x, y in zip(v, w))
        return [x - d * y for x, y in zip(v, w)]
    x = norm(m[0:3])
    y = norm(sub(m[4:7], x))
    z = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2],
         x[0] * y[1] - x[1] * y[0]]
    return [x, y, z]


def compose(axes, position):
    return (list(axes[0]) + [0.0] + list(axes[1]) + [0.0] + list(axes[2])
            + [0.0] + list(position) + [1.0])


WORLD_AXES = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def middle_of(points):
    """Middle of the box around a set of points."""
    points = [p for p in points if p]
    if not points:
        return None
    return [(min(p[i] for p in points) + max(p[i] for p in points)) / 2.0
            for i in range(3)]


# ---------------------------------------------------------------------------
# Small scene helpers
# ---------------------------------------------------------------------------

def _message(text):
    try:
        cmds.inViewMessage(amg="<hl>{}</hl>  {}".format(TITLE, text),
                           pos="topCenter", fade=True, fadeStayTime=1800)
    except Exception:
        pass


def _warn(text):
    try:
        cmds.warning("{}: {}".format(TITLE, text))
    except Exception:
        pass
    _message(text)


def _world(node):
    return cmds.xform(node, query=True, worldSpace=True, matrix=True)


def _pivot(node):
    return cmds.xform(node, query=True, worldSpace=True, rotatePivot=True)


def _values(node):
    out = {}
    for ch in CHANNELS:
        try:
            out[ch] = cmds.getAttr("{}.{}".format(node, ch))
        except Exception:
            pass
    return out


def _is_keyed(node, ch):
    try:
        return bool(cmds.keyframe("{}.{}".format(node, ch), query=True,
                                  keyframeCount=True))
    except Exception:
        return False


def _settable(node, ch):
    try:
        return bool(cmds.getAttr("{}.{}".format(node, ch), settable=True))
    except Exception:
        return False


class _UndoOff(object):
    """Change the scene without adding to the undo queue."""

    def __enter__(self):
        self.was_on = cmds.undoInfo(query=True, state=True)
        if self.was_on:
            cmds.undoInfo(stateWithoutFlush=False)

    def __exit__(self, *exc):
        if self.was_on:
            cmds.undoInfo(stateWithoutFlush=True)
        return False


class _Chunk(object):
    def __enter__(self):
        cmds.undoInfo(openChunk=True, chunkName=TITLE)

    def __exit__(self, *exc):
        cmds.undoInfo(closeChunk=True)
        return False


def _om():
    from maya.api import OpenMaya
    return OpenMaya


def _closest_rotation(node, previous):
    """Keep Euler rotation values next to where they were (no 360 flips),
    so keys and curves stay smooth."""
    try:
        om = _om()
        now = cmds.getAttr(node + ".rotate")[0]
        order = cmds.getAttr(node + ".rotateOrder")
        e = om.MEulerRotation([math.radians(v) for v in now], order)
        e.setToClosestSolution(om.MEulerRotation(
            [math.radians(v) for v in previous], order))
        fixed = [math.degrees(e.x), math.degrees(e.y), math.degrees(e.z)]
        for ch, a, b in zip(CHANNELS[3:6], now, fixed):
            if abs(a - b) > 1e-4 and _settable(node, ch):
                _set(node, ch, b)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# The live session
# ---------------------------------------------------------------------------

_session = None


class _Session(object):
    def __init__(self, handle, data):
        self.handle = handle
        self.targets = [t for t in data["targets"] if cmds.objExists(t)]
        self.selection = data["selection"]
        self.offsets = data["offsets"]
        self.points = data["points"]
        self.start = data["start"]
        self.frame = data["frame"]
        self.last = dict((t, _values(t)) for t in self.targets)
        self.busy = False
        self.callback = None
        self.jobs = []

    # -- wiring ---------------------------------------------------------
    def connect(self):
        om = _om()
        sel = om.MSelectionList()
        sel.add(self.handle)
        self.callback = om.MNodeMessage.addAttributeChangedCallback(
            sel.getDependNode(0), self._on_attribute)
        self.jobs = [
            cmds.scriptJob(event=["SelectionChanged", self._on_selection],
                           killWithScene=True),
            cmds.scriptJob(event=["timeChanged", self._on_time],
                           killWithScene=True),
        ]
        for event in ("SceneOpened", "NewSceneOpened"):
            self.jobs.append(cmds.scriptJob(event=[event, _drop],
                                            killWithScene=True))

    def disconnect(self):
        if self.callback is not None:
            try:
                _om().MMessage.removeCallback(self.callback)
            except Exception:
                pass
            self.callback = None
        for job in self.jobs:
            _kill_job(job)
        self.jobs = []

    def current(self):
        """False for a session that has ended (its watchers may still fire
        once: Maya can't remove a script job while it is running)."""
        return _session is self

    # -- following ------------------------------------------------------
    def _on_attribute(self, msg, plug, other, client):
        if self.current() and msg & _om().MNodeMessage.kAttributeSet:
            self.follow()

    def follow(self):
        if self.busy or not cmds.objExists(self.handle):
            return
        self.busy = True
        try:
            handle = _world(self.handle)
            with _UndoOff():
                for t in self.targets:
                    if t not in self.offsets:
                        continue
                    before = self.last.get(t) or _values(t)
                    kept = _kept(t)
                    try:
                        cmds.xform(t, worldSpace=True,
                                   matrix=mat_mul(self.offsets[t], handle))
                    except Exception:
                        continue
                    for attr, value in kept.items():
                        try:
                            if cmds.getAttr("{}.{}".format(t, attr))[0] != value:
                                cmds.setAttr("{}.{}".format(t, attr), *value)
                        except Exception:
                            pass
                    # turn and scale are right; slide the object so its own
                    # pivot lands where the handle carries it
                    want = point_times(self.points[t], handle)
                    have = _pivot(t)
                    delta = [w - h for w, h in zip(want, have)]
                    if any(abs(d) > 1e-9 for d in delta):
                        try:
                            cmds.move(delta[0], delta[1], delta[2], t,
                                      relative=True, worldSpace=True)
                        except Exception:
                            pass
                    _closest_rotation(t, [before.get(c, 0.0) for c in CHANNELS[3:6]])
                    now = _values(t)
                    for c in CHANNELS[6:]:   # no scale drift from rounding
                        if (c in now and c in before and now[c] != before[c]
                                and abs(now[c] - before[c]) < 1e-5
                                and _settable(t, c)):
                            _set(t, c, before[c])
                            now[c] = before[c]
                    self.last[t] = now
        finally:
            self.busy = False

    def rebase(self):
        """The objects stay where they are relative to the handle's new
        place (after its axes or pivot change without moving them)."""
        inv = mat_inverse(_world(self.handle))
        for t in self.targets:
            self.offsets[t] = mat_mul(_world(t), inv)
            self.points[t] = point_times(_pivot(t), inv)
        self.store()

    def store(self):
        data = {"targets": self.targets, "selection": self.selection,
                "offsets": self.offsets, "points": self.points,
                "start": self.start, "frame": self.frame}
        with _UndoOff():
            try:
                cmds.setAttr("{}.{}".format(self.handle, DATA_ATTR),
                             json.dumps(data), type="string")
            except Exception:
                pass

    # -- leaving --------------------------------------------------------
    def _on_selection(self):
        """Selecting other things leaves the temp pivot live (only the
        button turns it off); a handle that is gone means undo or Delete:
        cancel."""
        if self.busy or not self.current():
            return
        if not cmds.objExists(self.handle):
            _reconcile(undo=True)

    def _on_time(self):
        if self.busy or not self.current():
            return
        if not cmds.objExists(self.handle):
            _reconcile(undo=True)
            return
        self.busy = True
        try:
            with _Chunk():
                self._write(time_moved=True)
            # carry on from the new frame: the handle stays where it is
            self.frame = cmds.currentTime(query=True)
            self.start = dict((t, _values(t)) for t in self.targets)
            self.last = dict((t, dict(v)) for t, v in self.start.items())
            self.rebase()
        finally:
            self.busy = False

    def _changes(self):
        out = []
        for t in self.targets:
            start, last = self.start.get(t, {}), self.last.get(t, {})
            for ch, value in last.items():
                if ch in start and abs(value - start[ch]) > _TOL:
                    out.append((t, ch, start[ch], value, _is_keyed(t, ch)))
        return out

    def _write(self, time_moved=False):
        """Write the pose so far as undoable changes (inside a chunk):
        auto-keys on channels that already have keys, at the frame it was
        posed on."""
        auto_key = cmds.autoKeyframe(query=True, state=True)
        changes = self._changes()
        with _UndoOff():
            for t, ch, old, new, keyed in changes:
                if not (keyed and time_moved):
                    _set(t, ch, old)
        for t, ch, old, new, keyed in changes:
            if keyed:
                if auto_key:
                    cmds.setKeyframe(t, attribute=ch, time=self.frame,
                                     value=new)
                if not time_moved:
                    _set(t, ch, new)
            else:
                _set(t, ch, new)
        return bool(changes)

    def finish(self, restore=True):
        """Write the result as one undo step and remove the handle."""
        global _session
        self.disconnect()
        if _session is self:
            _session = None
        if cmds.objExists(self.handle):
            remember(_pivot(self.handle), axes_of(_world(self.handle)))
        _set_edit_mode(False)
        self.busy = True
        changed = False
        try:
            with _Chunk():
                changed = self._write()
                if cmds.objExists(self.handle):
                    cmds.delete(self.handle)
                if restore:
                    keep = [s for s in self.selection if cmds.objExists(s)]
                    if keep:
                        cmds.select(keep, replace=True)
        finally:
            self.busy = False
        return changed


def _kill_job(job, retry=True):
    try:
        if cmds.scriptJob(exists=job):
            cmds.scriptJob(kill=job, force=True)
    except Exception:            # still running: remove it once it returns
        if retry:
            try:
                cmds.evalDeferred(lambda: _kill_job(job, retry=False),
                                  lowestPriority=True)
            except Exception:
                pass


def _set(node, ch, value):
    try:
        cmds.setAttr("{}.{}".format(node, ch), value)
    except Exception:
        pass


def _kept(node):
    out = {}
    for attr in _KEEP:
        try:
            out[attr] = cmds.getAttr("{}.{}".format(node, attr))[0]
        except Exception:
            pass
    return out


def _same(a, b):
    try:
        return cmds.ls(a, long=True) == cmds.ls(b, long=True)
    except Exception:
        return False


def _drop():
    """Forget the live session without writing anything (scene closed, or
    the handle was taken away by undo / redo)."""
    global _session
    if _session is not None:
        _session.disconnect()
        _session = None


def _reconcile(undo=True):
    """After undo / redo: resume the live handle if it came back, drop the
    session if its handle is gone. When undo took the handle away, the
    objects go back to where they were before it was made (undoing its
    placement dragged them along on the way out)."""
    global _session
    if _session is not None:
        if not cmds.objExists(_session.handle):
            if undo:
                with _UndoOff():
                    for t, values in _session.start.items():
                        if cmds.objExists(t):
                            for ch, value in values.items():
                                _set(t, ch, value)
            _drop()
        return
    for handle in cmds.ls(HANDLE, long=True) or []:
        try:
            data = json.loads(cmds.getAttr("{}.{}".format(handle, DATA_ATTR)))
        except Exception:
            continue
        _session = _Session(handle, data)
        _session.connect()
        _session.follow()
        return


def _after_undo():
    _reconcile(undo=True)


def _after_redo():
    _reconcile(undo=False)


def _ensure_undo_watch():
    """One Undo and one Redo watcher per Maya session (survives reloads)."""
    import __main__
    for job in getattr(__main__, "_atk_temp_pivot_jobs", []):
        _kill_job(job)
    __main__._atk_temp_pivot_jobs = [
        cmds.scriptJob(event=["Undo", _after_undo]),
        cmds.scriptJob(event=["Redo", _after_redo]),
    ]


def remember(position, axes):
    """Keep a pivot place for reactivate() (kept between Maya sessions)."""
    try:
        cmds.optionVar(stringValue=(LAST_OPTION, json.dumps(
            {"pivot": list(position), "axes": [list(a) for a in axes]})))
    except Exception:
        pass


def last_pivot():
    """The remembered pivot as (position, axes), or None."""
    try:
        if not cmds.optionVar(exists=LAST_OPTION):
            return None
        data = json.loads(cmds.optionVar(query=LAST_OPTION))
        return data["pivot"], data["axes"]
    except Exception:
        return None


def active():
    """True while a temp pivot handle is live."""
    return _session is not None and cmds.objExists(_session.handle)


# ---------------------------------------------------------------------------
# Starting a handle
# ---------------------------------------------------------------------------

def _current_selection():
    if active():
        return list(_session.selection)
    sel = cmds.ls(selection=True, long=True, type="transform") or []
    return [s for s in sel if s.split("|")[-1] != HANDLE]


def _start(placement, leave_last_out=False):
    global _session
    selection = _current_selection()
    need = 2 if leave_last_out else 1
    if len(selection) < need:
        _warn("Select an object first." if need == 1 else
              "Select the objects to turn, then last the object to turn "
              "them around.")
        return False
    if active():
        _session.finish(restore=False)
    targets = selection[:-1] if leave_last_out else list(selection)
    targets = [t for t in targets if any(_settable(t, c) for c in CHANNELS[:6])]
    if not targets:
        _warn("The selected objects can't move: their channels are locked "
              "or driven.")
        return False
    if placement == "last":
        last = selection[-1]
        matrix = compose(axes_of(_world(last)), _pivot(last))
    elif placement == "remembered":
        position, axes = last_pivot()
        matrix = compose(axes, position)
    else:
        matrix = compose(WORLD_AXES, middle_of([_pivot(s) for s in selection]))
    inv = mat_inverse(matrix)
    data = {
        "targets": targets,
        "selection": selection,
        "offsets": dict((t, mat_mul(_world(t), inv)) for t in targets),
        "points": dict((t, point_times(_pivot(t), inv)) for t in targets),
        "start": dict((t, _values(t)) for t in targets),
        "frame": cmds.currentTime(query=True),
    }
    with _Chunk():
        handle = cmds.createNode("transform", name=HANDLE, skipSelect=True)
        handle = cmds.ls(handle, long=True)[0]
        cmds.addAttr(handle, longName=DATA_ATTR, dataType="string")
        cmds.setAttr(handle + ".displayLocalAxis", True)
        cmds.setAttr(handle + ".hiddenInOutliner", True)
        cmds.xform(handle, worldSpace=True, matrix=matrix)
        cmds.setAttr("{}.{}".format(handle, DATA_ATTR), json.dumps(data),
                     type="string")
        cmds.select(handle, replace=True)
    _ensure_undo_watch()
    _session = _Session(handle, data)
    _session.connect()
    try:
        cmds.setToolTo(MOVE_TOOL)
    except Exception:
        pass
    return True


# ---------------------------------------------------------------------------
# Pivot edit mode
# ---------------------------------------------------------------------------

def _manip_command():
    """(command, context name) for the active Move / Rotate / Scale tool."""
    try:
        entry = _MANIP_CONTEXTS.get(cmds.contextInfo(cmds.currentCtx(), c=True))
    except Exception:
        return None, None
    if entry is None:
        return None, None
    return getattr(cmds, entry[0], None), entry[1]


def _edit_mode():
    command, ctx = _manip_command()
    try:
        return bool(command and command(ctx, query=True, editPivotMode=True))
    except Exception:
        return False


def _set_edit_mode(on):
    """Turn pivot editing on or off in the active Move / Rotate / Scale
    tool. editPivotMode can only be read, so this runs Maya's own toggle
    (what the D key does) when the state needs to change."""
    if _manip_command()[0] is None:
        return False
    if _edit_mode() == bool(on):
        return True
    try:
        import maya.mel as mel
        mel.eval("ctxEditMode")
    except Exception:
        return False
    return _edit_mode() == bool(on)


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def temp_pivot():
    """Handle at the last selected object's pivot and axes, pivot editing
    on so it can be placed straight away. While one is live, this turns it
    off instead (keeping the result), so the button works as a switch."""
    if active():
        finish()
        _message("Temp pivot off.")
        return False
    if not _start("last"):
        return False
    _set_edit_mode(True)
    _message("Drag the pivot where you want it, then press D and move or "
             "rotate: the selection follows. Click the button again when done.")
    return True


def reactivate():
    """Handle back at the last temp pivot's place and axes."""
    if last_pivot() is None:
        _warn("No temp pivot to bring back yet: place one first.")
        return False
    if not _start("remembered"):
        return False
    _message("Temp pivot back where it was. Click the button again when done.")
    return True


def to_last_object():
    """Handle on the last selected object; that object stays put."""
    if not _start("last", leave_last_out=True):
        return False
    n = len(_session.targets)
    _message("Turning {} object{} around {}.".format(
        n, "" if n == 1 else "s", _session.selection[-1].split("|")[-1]))
    return True


def centered():
    """Handle in the middle of the selected objects' pivots, world axes."""
    if not _start("centre"):
        return False
    _message("Handle at the centre of the selection, world axes.")
    return True


def world_space():
    """Line the live handle up with the world, without moving anything."""
    if not active():
        return centered()
    s = _session
    s.busy = True
    try:
        position = _pivot(s.handle)
        with _UndoOff():
            for attr, value in (("rotatePivot", (0, 0, 0)),
                                ("scalePivot", (0, 0, 0)),
                                ("rotatePivotTranslate", (0, 0, 0)),
                                ("scalePivotTranslate", (0, 0, 0)),
                                ("rotateAxis", (0, 0, 0)),
                                ("rotate", (0, 0, 0)),
                                ("scale", (1, 1, 1)),
                                ("shear", (0, 0, 0))):
                cmds.setAttr("{}.{}".format(s.handle, attr), *value)
            cmds.xform(s.handle, worldSpace=True, translation=position)
        s.rebase()
    finally:
        s.busy = False
    _message("Handle axes lined up with the world.")
    return True


def edit_pivot():
    """Switch between placing the handle's pivot and moving with it."""
    if not active() and not temp_pivot():
        return False
    if _manip_command()[0] is None:
        cmds.setToolTo(MOVE_TOOL)
    on = not _edit_mode()
    _set_edit_mode(on)
    _message("Placing the pivot: nothing else moves. Run again (or D) when "
             "done." if on else "Moving with the temp pivot.")
    return on


def reset():
    """Put the live handle's pivot back where it started."""
    if not active():
        _message("No temp pivot to reset.")
        return False
    s = _session
    _set_edit_mode(False)
    s.busy = True
    try:
        with _UndoOff():
            cmds.xform(s.handle, objectSpace=True, pivots=(0, 0, 0))
        s.rebase()
    finally:
        s.busy = False
    _message("Pivot back where it started.")
    return True


def finish():
    """Keep the result, remove the handle and select the objects again."""
    if not active():
        return False
    _session.finish(restore=True)
    return True


def show_rig_window():
    """Open the pivot rig window (a pivot control kept in the scene)."""
    import temp_pivot_tool
    return temp_pivot_tool.show()


def show():
    """Toolbar click: place a temp pivot."""
    return temp_pivot()
