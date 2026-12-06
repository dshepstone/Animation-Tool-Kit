"""Key Edit: copy, cut, paste and delete keys from the ATK toolbar.

One command per action, each working out what to act on the same way:

1. a range highlighted (Shift-drag) on the Time Slider: the keys inside it
   on the selected objects;
2. keys selected in the Graph Editor or Dope Sheet: exactly those keys;
3. otherwise the key on the current frame of the selected objects.

Channels highlighted in the Channel Box narrow the object cases to those
channels. Paste replaces the keys in the span it lands on; Paste Relative
also shifts each pasted curve so it starts from the channel's value at the
paste frame, so a copied motion can be added on top of a different pose.
Clear Animation removes every key of the selected objects (or of the
highlighted channels).

Every command is one undo step.
"""
from __future__ import absolute_import, division, print_function

import maya.cmds as cmds
import maya.mel as mel

TITLE = "Key Edit"
CLIP_EPS = 1e-4

# What the last Copy / Cut put on Maya's key clipboard.
_clip = {"start": None, "end": None, "count": 0}


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------

def _message(text):
    try:
        cmds.inViewMessage(amg="<hl>{}</hl>: {}".format(TITLE, text),
                           pos="topCenter", fade=True, fadeStayTime=1200)
    except Exception:
        pass
    print("{}: {}".format(TITLE, text))


def _warn(text):
    cmds.warning("{}: {}".format(TITLE, text))


def _time_slider():
    try:
        return mel.eval("$atkKeyEditTmp = $gPlayBackSlider") or None
    except Exception:
        return None


def highlighted_range():
    """``(start, end)`` of the Shift-dragged Time Slider range, end
    exclusive, or None when nothing is highlighted."""
    slider = _time_slider()
    if not slider:
        return None
    try:
        if not cmds.timeControl(slider, query=True, rangeVisible=True):
            return None
        start, end = cmds.timeControl(slider, query=True, rangeArray=True)
    except Exception:
        return None
    return float(start), float(end)


def channel_box_attrs():
    """Short names of the channels highlighted in the Channel Box."""
    attrs = []
    for flag in ("selectedMainAttributes", "selectedShapeAttributes",
                 "selectedHistoryAttributes", "selectedOutputAttributes"):
        try:
            attrs += cmds.channelBox("mainChannelBox", query=True, **{flag: True}) or []
        except Exception:
            pass
    return attrs


def selected_objects():
    return cmds.ls(selection=True, long=True) or []


def selected_key_count():
    try:
        return len(cmds.keyframe(query=True, selected=True, timeChange=True) or [])
    except Exception:
        return 0


def _object_flags():
    flags = {}
    attrs = channel_box_attrs()
    if attrs:
        flags["attribute"] = attrs
    return flags


def resolve_scope():
    """Work out what an action works on.

    Returns ``(scope, objects, time_range)``; ``scope`` is ``"range"``,
    ``"keys"`` (Graph Editor selection), ``"current"`` or ``None`` when there
    is nothing to work on. ``time_range`` is inclusive.
    """
    objects = selected_objects()
    window = highlighted_range()
    if window is not None and objects:
        start, end = window
        return "range", objects, (start, max(start, end - CLIP_EPS))
    if selected_key_count():
        return "keys", objects, None
    if objects:
        now = cmds.currentTime(query=True)
        return "current", objects, (now, now)
    return None, [], None


def _has_keys(objects, time_range, flags):
    try:
        return bool(cmds.keyframe(objects, query=True, time=time_range,
                                  timeChange=True, **flags))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

class _Chunk(object):
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        cmds.undoInfo(openChunk=True, chunkName=self.name)

    def __exit__(self, *exc):
        cmds.undoInfo(closeChunk=True)
        return False


def _remember_clip(times):
    if times:
        _clip.update(start=min(times), end=max(times), count=len(times))


def _copy(scope, objects, time_range, cut=False):
    command = cmds.cutKey if cut else cmds.copyKey
    if scope == "keys":
        times = cmds.keyframe(query=True, selected=True, timeChange=True) or []
        command(animation="keys")
        _remember_clip(times)
        return len(times)
    flags = _object_flags()
    if not _has_keys(objects, time_range, flags):
        return 0
    times = cmds.keyframe(objects, query=True, time=time_range, timeChange=True, **flags)
    command(objects, time=time_range, option="keys", **flags)
    _remember_clip(times)
    return len(times)


def copy_keys():
    """Copy keys to Maya's key clipboard (also pastes in the Graph Editor)."""
    scope, objects, time_range = resolve_scope()
    if scope is None:
        _warn("select objects or keys first.")
        return 0
    count = _copy(scope, objects, time_range)
    if count:
        _message("copied {} key(s)".format(count))
    else:
        _warn(_empty_text(scope))
    return count


def cut_keys():
    """Copy the keys, then remove them."""
    scope, objects, time_range = resolve_scope()
    if scope is None:
        _warn("select objects or keys first.")
        return 0
    with _Chunk("atkCutKeys"):
        count = _copy(scope, objects, time_range, cut=True)
    if count:
        _message("cut {} key(s)".format(count))
    else:
        _warn(_empty_text(scope))
    return count


def delete_keys():
    """Remove the keys without touching the clipboard."""
    scope, objects, time_range = resolve_scope()
    if scope is None:
        _warn("select objects or keys first.")
        return 0
    with _Chunk("atkDeleteKeys"):
        if scope == "keys":
            count = selected_key_count()
            cmds.cutKey(animation="keys", clear=True)
        else:
            flags = _object_flags()
            count = len(cmds.keyframe(objects, query=True, time=time_range,
                                      timeChange=True, **flags) or [])
            if count:
                cmds.cutKey(objects, time=time_range, option="keys", clear=True, **flags)
    if count:
        _message("deleted {} key(s)".format(count))
    else:
        _warn(_empty_text(scope))
    return count


def clear_animation():
    """Remove every key of the selected objects (or highlighted channels)."""
    objects = selected_objects()
    if not objects:
        _warn("select the objects to clear.")
        return 0
    flags = _object_flags()
    count = len(cmds.keyframe(objects, query=True, timeChange=True, **flags) or [])
    if not count:
        _warn("the selection has no keys.")
        return 0
    with _Chunk("atkClearAnimation"):
        cmds.cutKey(objects, clear=True, **flags)
    _message("cleared {} key(s) from {} object(s)".format(count, len(objects)))
    return count


def _paste_time():
    window = highlighted_range()
    if window is not None:
        return window[0]
    return cmds.currentTime(query=True)


def _channel_values(objects):
    """Current value of every keyable scalar channel: ``{plug: value}``."""
    values = {}
    for obj in objects:
        for attr in cmds.listAttr(obj, keyable=True, scalar=True) or []:
            plug = "{}.{}".format(obj, attr)
            try:
                values[plug] = float(cmds.getAttr(plug))
            except Exception:
                pass
    return values


def _curve_plug(curve):
    plugs = cmds.listConnections(curve + ".output", plugs=True, source=False,
                                 destination=True, skipConversionNodes=True) or []
    return plugs[0] if plugs else None


def paste_keys(relative=False):
    """Paste the clipboard at the current frame (or the start of the
    highlighted range), replacing the keys in the span it covers."""
    objects = selected_objects()
    if not objects:
        _warn("select the objects to paste onto.")
        return 0
    when = _paste_time()
    before = _channel_values(objects) if relative else {}
    flags = _object_flags()
    span = 0.0
    if _clip["start"] is not None:
        span = _clip["end"] - _clip["start"]
    with _Chunk("atkPasteKeysRelative" if relative else "atkPasteKeys"):
        try:
            if span > 0:
                # "replace" needs the span: keys already inside it go.
                result = cmds.pasteKey(objects, time=(when, when + span),
                                       option="replace", **flags)
            else:
                result = cmds.pasteKey(objects, time=(when, when), option="merge", **flags)
        except RuntimeError as exc:
            _warn("nothing to paste ({}). Copy keys first.".format(str(exc).strip()))
            return 0
        if relative:
            _offset_pasted(objects, when, before, flags)
    count = result if isinstance(result, int) else 0
    _message("pasted {}at frame {:g}".format("relative " if relative else "", when))
    return count


def paste_keys_relative():
    """Paste, then shift each pasted curve to start from the current pose."""
    return paste_keys(relative=True)


def _offset_pasted(objects, when, before, flags):
    span = 0.0
    if _clip["start"] is not None:
        span = _clip["end"] - _clip["start"]
    end = when + span
    curves = cmds.keyframe(objects, query=True, name=True, **flags) or []
    for curve in set(curves):
        plug = _curve_plug(curve)
        if plug is None:
            continue
        node, _, attr = plug.partition(".")
        long_node = (cmds.ls(node, long=True) or [node])[0]
        target = before.get("{}.{}".format(long_node, attr))
        if target is None:
            continue
        times = cmds.keyframe(curve, query=True, time=(when, end), timeChange=True) or []
        if not times:
            continue
        first = cmds.keyframe(curve, query=True, time=(times[0], times[0]),
                              valueChange=True)[0]
        delta = target - first
        if abs(delta) > 1e-9:
            cmds.keyframe(curve, edit=True, time=(when, end), relative=True,
                          valueChange=delta)


def _empty_text(scope):
    return {
        "range": "no keys in the highlighted range.",
        "keys": "no keys selected.",
        "current": "no key on the current frame. Highlight a range on the "
                   "Time Slider or select keys in the Graph Editor.",
    }.get(scope, "nothing to do.")


def show():
    """Toolbar click: copy keys."""
    return copy_keys()
