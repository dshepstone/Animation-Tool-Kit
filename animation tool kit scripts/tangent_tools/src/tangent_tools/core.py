"""Tangent Tools — core Maya operations.

This module is a thin wrapper over ``maya.cmds`` that centralizes every
tangent/curve operation the UI needs to drive.

Most implementations mirror how Maya's own Graph Editor menus invoke the
underlying commands (for example, ``setInfinity`` is called *without*
naming any target, so Maya's normal selection-context resolution handles
the "selected keys in the Graph Editor vs. selected object in the
viewport" case for us).  Matching the native menus keeps behaviour
predictable across Maya versions.

Tangent edits explicitly target a time interval or the active keys so
Maya cannot fall back to editing every key on the selected objects.
"""
from __future__ import absolute_import, division, print_function

import json
import math
import os
import sys
from contextlib import nullcontext

import maya.cmds as cmds
import maya.mel as mel


# ---------------------------------------------------------------------------
# Tangent type names
# ---------------------------------------------------------------------------

#: Maps the label shown in the UI to the ``keyTangent`` tangent type string.
#:
#: ``"spline"`` is the historic Maya "Auto Spline (Legacy)" tangent — that
#: is exactly what Maya's own menu item applies.
TANGENT_TYPES = {
    "auto_legacy": "spline",
    "linear":      "linear",
    "stepped":     "step",
}


# ---------------------------------------------------------------------------
# Graph Editor constants
# ---------------------------------------------------------------------------

GRAPH_EDITOR      = "graphEditor1GraphEd"
GRAPH_OUTLINER    = "graphEditor1OutlineEd"
GRAPH_FROM_OUTLR  = "graphEditor1FromOutliner"


def _graph_editor_exists():
    try:
        return bool(cmds.animCurveEditor(GRAPH_EDITOR, exists=True))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Selection helpers
# ---------------------------------------------------------------------------

def _selected_anim_curves():
    """Return anim curves currently selected in the Graph Editor."""
    try:
        curves = cmds.keyframe(query=True, selected=True, name=True) or []
    except Exception:
        curves = []
    # Deduplicate while preserving order.
    seen = set()
    out = []
    for c in curves:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _selected_objects():
    """Return the current object/component selection."""
    return cmds.ls(selection=True, long=False) or []


def _graph_editor_selected_plugs():
    """Return plugs currently selected in the Graph Editor outliner.

    Maya exposes the Graph Editor's outliner selection through its
    ``selectionConnection`` — ``graphEditor1FromOutliner`` holds the
    plugs that are lit up in the outliner, e.g. ``pCube1.rotateY``.

    We filter the result to entries that actually look like plugs
    (contain a ``.``) so a plain object selection falls through to the
    object-level code paths.
    """
    try:
        items = cmds.selectionConnection(
            GRAPH_FROM_OUTLR, query=True, object=True
        ) or []
    except Exception:
        items = []
    return [p for p in items if isinstance(p, str) and "." in p]


# ---------------------------------------------------------------------------
# Tangent type operations
# ---------------------------------------------------------------------------

def _time_slider():
    """Return the main Time Slider control name, or ``None``."""
    try:
        return mel.eval("$atkTangentToolsTmp = $gPlayBackSlider") or None
    except Exception:
        return None


def _timeline_range(slider):
    """Return the shift-dragged Time Slider range as ``(start, end)``.

    ``end`` is exclusive: ``rangeArray`` reports the frame *after* the
    last highlighted frame.  Returns ``None`` when nothing is highlighted.
    """
    if not slider:
        return None
    try:
        if not cmds.timeControl(slider, query=True, rangeVisible=True):
            return None
        start, end = cmds.timeControl(slider, query=True, rangeArray=True)
    except Exception:
        return None
    return float(start), float(end)


def _timeline_curves(slider):
    """Return the anim curves whose keys the Time Slider is showing.

    This follows the Time Slider's own rules (selected objects, narrowed to
    any channels highlighted in the Channel Box, animation layers included).
    Falls back to every curve on the selected objects.
    """
    curves = []
    if slider:
        try:
            curves = cmds.timeControl(
                slider, query=True, animCurveNames=True) or []
        except Exception:
            curves = []
    if not curves:
        objects = _selected_objects()
        if objects:
            try:
                curves = cmds.keyframe(objects, query=True, name=True) or []
            except Exception:
                curves = []
    seen = set()
    return [c for c in curves if not (c in seen or seen.add(c))]


def _keys_in_window(curves, start, end, end_inclusive):
    """Return ``{curve: [times]}`` for keys between ``start`` and ``end``."""
    targets = {}
    for curve in curves:
        try:
            times = cmds.keyframe(
                curve, query=True, timeChange=True, time=(start, end)) or []
        except Exception:
            times = []
        if not end_inclusive:
            times = [t for t in times if t < end]
        if times:
            targets[curve] = sorted(set(times))
    return targets


def _selected_keys():
    """Return ``{curve: [times]}`` for keys selected in the Graph Editor."""
    targets = {}
    for curve in _selected_anim_curves():
        try:
            times = cmds.keyframe(
                curve, query=True, selected=True, timeChange=True) or []
        except Exception:
            times = []
        if times:
            targets[curve] = sorted(set(times))
    return targets


def resolve_tangent_targets():
    """Work out which keys a tangent button should change.

    Returns ``(scope, {curve: [times]})``, checked in this order:

    1. ``"range"`` — a range is shift-dragged on the Time Slider: every
       key inside it on the Time Slider's curves, and nothing else.
    2. ``"selected"`` — keys are selected in the Graph Editor (or Dope
       Sheet): exactly those keys.
    3. ``"current"`` — nothing highlighted or selected: only the key at
       the current frame on the Time Slider's curves.
    """
    slider = _time_slider()

    window = _timeline_range(slider)
    if window is not None:
        start, end = window
        return "range", _keys_in_window(
            _timeline_curves(slider), start, end, end_inclusive=False)

    selected = _selected_keys()
    if selected:
        return "selected", selected

    now = cmds.currentTime(query=True)
    return "current", _keys_in_window(
        _timeline_curves(slider), now, now, end_inclusive=True)


_SCOPE_EMPTY_MESSAGES = {
    "range": "no keys inside the highlighted Time Slider range.",
    "selected": "no keys selected.",
    "current": "no key on the current frame. Move to a key, highlight a "
               "range on the Time Slider, or select keys in the Graph Editor.",
}


def set_tangent_type(kind):
    """Apply a tangent type to the targeted keys only.

    See :func:`resolve_tangent_targets` for which keys are affected.
    All targeted keys are changed in one undo step.
    """
    if kind not in TANGENT_TYPES:
        raise ValueError("Unknown tangent type: {0}".format(kind))

    tangent = TANGENT_TYPES[kind]
    if tangent == "step":
        # Step is only valid on the out-tangent side; Maya's own menu
        # leaves the in-tangent alone for stepped keys.
        flags = {"outTangentType": "step"}
    else:
        flags = {"inTangentType": tangent, "outTangentType": tangent}

    return _edit_targets(flags, "atkSetTangentType")


# ---------------------------------------------------------------------------
# Shaped tangents: bounce, flow and cycle match
# ---------------------------------------------------------------------------

BOUNCE_SIDES = ("both", "in", "out")


def bounce_tangent(side="both"):
    """Sharp, no-ease tangents: each targeted key points straight at its
    neighbours, so a contact "hits the wall" with no cushion.

    ``side`` is ``"both"``, ``"in"`` (shark fin: sharp arrival, eased
    departure) or ``"out"``. Targets as :func:`resolve_tangent_targets`.
    """
    if side not in BOUNCE_SIDES:
        raise ValueError("Unknown side: {0}".format(side))
    flags = {}
    if side in ("both", "in"):
        flags["inTangentType"] = "linear"
    if side in ("both", "out"):
        flags["outTangentType"] = "linear"
    return _edit_targets(flags, "atkBounceTangent")


def bounce_in_tangent():
    return bounce_tangent("in")


def bounce_out_tangent():
    return bounce_tangent("out")


def _set_locks(curve, times, desired):
    """Maya inverts even unchanged locks on undo. Edit only changed indices."""
    span = (times[0], times[-1])
    locks = cmds.keyTangent(curve, query=True, time=span, lock=True) or []
    if not locks:
        return
    if len(locks) == len(times) and all(lock != desired for lock in locks):
        cmds.keyTangent(curve, edit=True, time=span, lock=desired)
        return
    if all(lock == desired for lock in locks):
        return
    keys = cmds.keyframe(curve, query=True, time=span, timeChange=True)
    first = cmds.keyframe(curve, query=True, time=(times[0], times[0]), indexValue=True)[0]
    wanted = set(times)
    indices = [(first + i,) for i, (key, locked) in enumerate(zip(keys, locks))
               if key in wanted and locked != desired]
    if indices:
        cmds.keyTangent(curve, edit=True, index=indices, lock=desired)


def _edit_targets(flags, chunk):
    scope, targets = resolve_tangent_targets()
    if not targets:
        cmds.warning("Tangent Tools: " + _SCOPE_EMPTY_MESSAGES[scope])
        return 0
    # Highlight/current targets contain *all* keys between their first and
    # last times. Selected keys can have gaps, even on a single curve.
    cmds.undoInfo(openChunk=True, chunkName=chunk)
    try:
        if "lock" in flags:
            desired = flags.pop("lock")
            for curve, times in targets.items():
                _set_locks(curve, times, desired)
            if not flags:
                return sum(len(ts) for ts in targets.values())
        if scope == "selected":
            cmds.keyTangent(edit=True, animation="keys", **flags)
        else:
            start = min(ts[0] for ts in targets.values())
            end = max(ts[-1] for ts in targets.values())
            cmds.keyTangent(list(targets), edit=True, animation="objects",
                            time=(start, end), **flags)
    except RuntimeError as exc:
        cmds.warning("Tangent Tools: %s failed. Check for partial changes. %s" % (chunk, exc))
        return 0
    finally:
        cmds.undoInfo(closeChunk=True)
    return sum(len(ts) for ts in targets.values())


def flow_slopes(times, values):
    """Slope (value per frame) through each key from its two neighbours.

    The tangent of a key follows the line from the key before it to the key
    after it, so motion carries through the key instead of settling on it
    (overshoots allowed). End keys use their one neighbour.
    """
    n = len(times)
    slopes = []
    for i in range(n):
        if n < 2:
            slopes.append(0.0)
            continue
        a, b = max(i - 1, 0), min(i + 1, n - 1)
        dt = float(times[b] - times[a])
        slopes.append((values[b] - values[a]) / dt if dt else 0.0)
    return slopes


def slope_to_angle(slope):
    """Graph Editor tangent angle (degrees) for a value-per-frame slope."""
    return math.degrees(math.atan(slope))


def _flow_runs(curve, wanted):
    """Read the target interval plus its two neighbours and group equal angles."""
    count = cmds.keyframe(curve, query=True, keyframeCount=True)
    if count < 2:
        return
    first = cmds.keyframe(curve, query=True, indexValue=True, time=(wanted[0], wanted[0]))[0]
    last = cmds.keyframe(curve, query=True, indexValue=True, time=(wanted[-1], wanted[-1]))[0]
    start, end = max(0, first - 1), min(count - 1, last + 1)
    times = cmds.keyframe(curve, query=True, timeChange=True, index=(start, end))
    values = cmds.keyframe(curve, query=True, valueChange=True, index=(start, end))
    selected = set(wanted)
    run = None
    for index, (time, slope) in enumerate(zip(times, flow_slopes(times, values)), start):
        if time not in selected:
            continue
        angle = slope_to_angle(slope)
        if run and run[1] + 1 == index and run[2] == angle:
            run = (run[0], index, angle)
        else:
            if run:
                yield run
            run = (index, index, angle)
    if run:
        yield run


def _lock_ranges(locks, start, desired):
    """Yield consecutive keys that actually need their lock state changed."""
    first = None
    for index, locked in enumerate(locks, start):
        if locked != desired:
            if first is None:
                first = index
        elif first is not None:
            yield first, index - 1
            first = None
    if first is not None:
        yield first, start + len(locks) - 1


def _flow_command():
    """Load the optional undoable API command on the first large Flow edit."""
    if not hasattr(cmds, "atkFlowTangents"):
        path = os.path.join(os.path.dirname(__file__), "atk_flow_command.py")
        try:
            cmds.loadPlugin(path, quiet=True)
        except RuntimeError as exc:
            cmds.warning("Tangent Tools: using standard Flow commands. %s" % exc)
            return None
    return getattr(cmds, "atkFlowTangents", None)


def flow_tangent():
    """Carry motion through the target keys using their neighbours' slopes."""
    scope, targets = resolve_tangent_targets()
    if not targets:
        cmds.warning("Tangent Tools: " + _SCOPE_EMPTY_MESSAGES[scope])
        return 0
    plans = {}
    referenced = False
    for curve, wanted in targets.items():
        try:
            if cmds.lockNode(curve, query=True, lock=True)[0]:
                cmds.warning("Tangent Tools: skipping locked curve " + curve)
                continue
            runs = list(_flow_runs(curve, wanted))
            if runs:
                # Let Maya handle reference edits through its native commands.
                referenced = referenced or cmds.referenceQuery(curve, isNodeReferenced=True)
                plans[curve] = runs
        except (RuntimeError, IndexError, TypeError) as exc:
            cmds.warning("Tangent Tools: could not plan Flow on %s: %s" % (curve, exc))
    if not plans:
        return 0

    # Most small or constant-slope edits need only a few native commands.
    # Large variable slopes otherwise create thousands of undo records.
    large = sum(map(len, plans.values())) >= 128
    command = _flow_command() if large and not referenced else None
    tracker = getattr(sys.modules.get("timeline_ticks"), "_tracker", None)
    pause = getattr(tracker, "tangent_edit", None)
    with (pause() if large and pause else nullcontext()):
        changed = 0
        cmds.undoInfo(openChunk=True, chunkName="atkFlowTangent")
        try:
            if command:
                result = command(json.dumps(plans))
                return result[0] if isinstance(result, (list, tuple)) else result
            for curve, runs in plans.items():
                try:
                    for start, end, angle in runs:
                        # Reapplying lock=True to an already locked key can
                        # cause Maya to unlock it on undo.
                        locks = cmds.keyTangent(curve, query=True, index=(start, end), lock=True)
                        for left, right in _lock_ranges(locks, start, True):
                            cmds.keyTangent(curve, edit=True, index=(left, right), lock=True)
                        cmds.keyTangent(curve, edit=True, index=(start, end),
                                        inAngle=angle, outAngle=angle)
                        changed += end - start + 1
                except RuntimeError as exc:
                    cmds.warning("Tangent Tools: Flow stopped on %s: %s" % (curve, exc))
        finally:
            cmds.undoInfo(closeChunk=True)
        return changed


def break_tangents():
    """Break the targeted keys' tangents: the in and out handles move on
    their own (Maya's Keys > Break Tangents). Targets as
    :func:`resolve_tangent_targets`, so one key or many."""
    return _edit_targets({"lock": False}, "atkBreakTangents")


def unify_tangents():
    """Unify the targeted keys' tangents: the in and out handles move
    together again, each kept where it was set (nothing on the curve
    changes until a handle is moved). Targets as
    :func:`resolve_tangent_targets`."""
    return _edit_targets({"lock": True}, "atkUnifyTangents")


def default_tangent_types():
    """Maya's default in / out tangent types (Preferences > Animation)."""
    itt = cmds.keyTangent(query=True, g=True, inTangentType=True)[0]
    ott = cmds.keyTangent(query=True, g=True, outTangentType=True)[0]
    if itt == "step":            # not valid on the in side
        itt = "clamped"
    return itt, ott


def unify_tangents_to_default():
    """Unify the targeted keys' tangents and put them back to Maya's
    default tangent type, so the handles are worked out afresh (any
    angles that were set are dropped). Targets as
    :func:`resolve_tangent_targets`."""
    itt, ott = default_tangent_types()
    return _edit_targets({"lock": True, "inTangentType": itt, "outTangentType": ott},
                         "atkUnifyTangentsDefault")


def _shift_held():
    try:
        try:
            from PySide6 import QtCore, QtWidgets
        except ImportError:
            from PySide2 import QtCore, QtWidgets
        mods = QtWidgets.QApplication.keyboardModifiers()
        return bool(mods & QtCore.Qt.ShiftModifier)
    except Exception:
        return False


def cycle_match_curves():
    """``{curve: reverse}``: the curves Cycle Match works on and whether to
    match the first key to the last instead of the last to the first.

    Keys selected in the Graph Editor pick the curves; selecting a curve's
    first key (and not its last) matches the first key. Otherwise every
    curve the Time Slider shows for the selection.
    """
    out = {}
    selected = _selected_anim_curves()
    if selected:
        for curve in selected:
            count = cmds.keyframe(curve, query=True, keyframeCount=True)
            if count < 2:
                continue
            indices = cmds.keyframe(curve, query=True, selected=True, indexValue=True) or []
            out[curve] = 0 in indices and count - 1 not in indices
        return out
    for curve in _timeline_curves(_time_slider()):
        out[curve] = False
    return out


def cycle_match_tangent(reverse=None):
    """Make a cycle loop smoothly: the last key takes the first key's
    tangent (Shift+click, or select the first key: the first takes the
    last's)."""
    shift = _shift_held() if reverse is None else bool(reverse)
    curves = cycle_match_curves()
    if not curves:
        cmds.warning("Tangent Tools: select animated objects or keys to cycle-match.")
        return 0
    changed = 0
    cmds.undoInfo(openChunk=True, chunkName="atkCycleMatchTangent")
    try:
        for curve, rev in curves.items():
            try:
                count = cmds.keyframe(curve, query=True, keyframeCount=True)
                if count < 2:
                    continue
                src, dst = (count - 1, 0) if rev != shift else (0, count - 1)
                def query(**flags):
                    return cmds.keyTangent(curve, query=True, index=(src, src), **flags)[0]
                edit = {"inAngle": query(inAngle=True), "outAngle": query(outAngle=True)}
                if query(weightedTangents=True):
                    edit.update(inWeight=query(inWeight=True), outWeight=query(outWeight=True))
                if cmds.keyTangent(curve, query=True, index=(dst, dst), lock=True)[0]:
                    edit["lock"] = False
                cmds.keyTangent(curve, edit=True, index=(dst, dst), **edit)
                changed += 1
            except (RuntimeError, IndexError, TypeError) as exc:
                cmds.warning("Tangent Tools: Cycle Match failed on %s: %s" % (curve, exc))
    finally:
        cmds.undoInfo(closeChunk=True)
    return changed


def cycle_match_first():
    """Match the first key's tangent to the last key's."""
    return cycle_match_tangent(reverse=True)


def set_weighted(weighted):
    """Toggle weighted tangents on the targeted curves.

    Maya only allows switching weighted tangents on a *per-curve* basis.
    When the user only has keys selected we resolve their owning curves;
    otherwise we fall back to the selected objects and let ``keyTangent``
    walk their anim curves for us.
    """
    curves = _selected_anim_curves()
    if curves:
        targets = curves
    else:
        targets = _selected_objects()

    if not targets:
        cmds.warning("Tangent Tools: nothing selected.")
        return

    cmds.undoInfo(openChunk=True, chunkName="atkWeightedTangents")
    try:
        cmds.keyTangent(targets, edit=True, animation="objects", weightedTangents=bool(weighted))
    except RuntimeError as exc:
        cmds.warning("Tangent Tools: changing weighted tangents failed: %s" % exc)
    finally:
        cmds.undoInfo(closeChunk=True)


# ---------------------------------------------------------------------------
# Pre / Post Infinity
# ---------------------------------------------------------------------------

#: Infinity modes accepted by ``cmds.setInfinity``.
INFINITY_MODES = (
    "constant",
    "linear",
    "cycle",
    "cycleRelative",
    "oscillate",
)


def set_infinity(mode, pre=True, post=True):
    """Set pre and/or post infinity on the current selection.

    Matches the Graph Editor menu items, which issue commands like
    ``setInfinity -poi cycle;`` without naming any object.  We also use
    the short flag names (``pri`` / ``poi``) because Maya's Python
    binding for ``setInfinity`` does not always accept the long forms.
    """
    if mode not in INFINITY_MODES:
        raise ValueError("Unknown infinity mode: {0}".format(mode))

    if not (pre or post):
        return

    kwargs = {}
    if pre:
        kwargs["pri"] = mode
    if post:
        kwargs["poi"] = mode

    try:
        cmds.setInfinity(**kwargs)
    except Exception as exc:
        cmds.warning(
            "Tangent Tools: setInfinity failed ({0}). "
            "Make sure a curve or object with animation is selected."
            .format(exc)
        )


# ---------------------------------------------------------------------------
# Graph Editor — Show / Isolate toggles
# ---------------------------------------------------------------------------

def toggle_show_selected_curves_only(enabled):
    """Toggle the Graph Editor's *Show > Selected Type(s)* filter.

    Mirrors Maya's built-in Show menu, which calls the ``filterUI``
    procs:

    * ``filterUIFilterSelection`` — build an item filter from the
      currently-selected channels and apply it to the outliner.
    * ``filterUIClearFilter`` — drop the filter again.

    These procs ship with every modern Maya, unlike the older
    ``showSelectedAnimCurves`` / ``showAllAnimCurves`` helpers which are
    not present in some Maya 2022+ installations.
    """
    if not _graph_editor_exists():
        cmds.warning("Tangent Tools: Graph Editor is not open.")
        return

    if enabled:
        # The second arg of filterUIFilterSelection is the menu it
        # should refresh after building the filter; passing an empty
        # string skips the refresh and is harmless.
        try:
            mel.eval(
                'filterUIFilterSelection "{0}" "";'.format(GRAPH_OUTLINER)
            )
            return
        except Exception as exc:
            primary_exc = exc
        # Fall back to the older showSelectedAnimCurves proc if the
        # filterUI variant isn't available on this Maya.
        try:
            mel.eval(
                'showSelectedAnimCurves "{0}";'.format(GRAPH_OUTLINER)
            )
            return
        except Exception:
            pass
        cmds.warning(
            "Tangent Tools: could not enable Show Selected Type(s) "
            "({0})".format(primary_exc)
        )
    else:
        try:
            mel.eval(
                'filterUIClearFilter "{0}";'.format(GRAPH_OUTLINER)
            )
        except Exception as exc:
            cmds.warning(
                "Tangent Tools: could not clear filter ({0})".format(exc)
            )


def show_all_curves():
    """Clear any Graph Editor outliner filter and show every channel."""
    if not _graph_editor_exists():
        cmds.warning("Tangent Tools: Graph Editor is not open.")
        return

    try:
        mel.eval('filterUIClearFilter "{0}";'.format(GRAPH_OUTLINER))
    except Exception as exc:
        cmds.warning(
            "Tangent Tools: could not clear filter ({0})".format(exc)
        )


def toggle_isolate_curves(enabled):
    """Toggle the Graph Editor's *Curves > Isolate Curve Display*.

    The menu item is implemented through the ``isolateAnimCurve`` MEL
    proc which takes a boolean plus the outliner/graph editor names.
    We try a few argument orderings because Maya has shipped slightly
    different signatures across versions, and finally fall back to a
    direct ``animCurveEditor -displayInfinities`` toggle as a last
    resort.
    """
    if not _graph_editor_exists():
        cmds.warning("Tangent Tools: Graph Editor is not open.")
        return

    state = "true" if enabled else "false"
    attempts = (
        'isolateAnimCurve {state} "{outliner}" "{editor}";',
        'isolateAnimCurve {state} "{from_outliner}" "{editor}";',
        'isolateAnimCurve("{from_outliner}", "{editor}", {state});',
    )
    last_exc = None
    for tmpl in attempts:
        try:
            mel.eval(tmpl.format(
                state=state,
                outliner=GRAPH_OUTLINER,
                from_outliner=GRAPH_FROM_OUTLR,
                editor=GRAPH_EDITOR,
            ))
            return
        except Exception as exc:
            last_exc = exc
            continue
    cmds.warning(
        "Tangent Tools: could not toggle Isolate Curve Display "
        "({0}). Select one or more curves in the Graph Editor first."
        .format(last_exc)
    )


# ---------------------------------------------------------------------------
# Buffer curves
# ---------------------------------------------------------------------------

def toggle_show_buffer_curves(enabled):
    """Pure on/off toggle for buffer curve display.

    Mirrors the Graph Editor's *View > Show Buffer Curves* menu item.
    No snapshot is taken here — use :func:`create_buffer_curves` for
    that — this function only controls whether existing buffer curves
    are drawn.

    We update both ``animCurveEditor -showBufferCurves`` and the
    ``graphEditorShowBufferCurves`` option var that Maya consults on
    refresh, otherwise the state flips back as soon as the Graph
    Editor redraws.
    """
    if not _graph_editor_exists():
        cmds.warning("Tangent Tools: Graph Editor is not open.")
        return

    # First, mirror Maya's own Script Editor output for
    # View > Show Buffer Curves as closely as possible.
    desired = bool(enabled)
    mel_state = "true" if desired else "false"
    primary_exc = None
    applied = False
    try:
        mel.eval(
            "animCurveEditor -edit -showBufferCurves {0} {1}; "
            "optionVar -iv graphEditorShowBufferCurves {0};".format(
                mel_state, GRAPH_EDITOR
            )
        )
        applied = True
    except Exception as exc:
        primary_exc = exc

    if not applied:
        try:
            cmds.animCurveEditor(
                GRAPH_EDITOR, edit=True, showBufferCurves=desired
            )
            cmds.optionVar(
                intValue=("graphEditorShowBufferCurves", 1 if desired else 0)
            )
            applied = True
        except Exception as exc:
            primary_exc = exc

    if not applied:
        mel_attempts = (
            # Some Maya builds route through this proc.
            "performShowBufferCurves {0} {1};".format(
                1 if desired else 0, GRAPH_EDITOR
            ),
            # Keep a final legacy fallback.
            "doBufferGraphEditor {0} {1} {2};".format(
                1 if desired else 0, GRAPH_EDITOR, GRAPH_OUTLINER
            ),
        )
        for cmd in mel_attempts:
            try:
                mel.eval(cmd)
                mel.eval(
                    "optionVar -iv graphEditorShowBufferCurves {0};".format(
                        mel_state
                    )
                )
                applied = True
                break
            except Exception as exc:
                primary_exc = exc

    if not applied:
        cmds.warning(
            "Tangent Tools: could not toggle buffer curve display "
            "({0})".format(primary_exc)
        )


def show_buffer_curves():
    """Show buffer curves in the Graph Editor."""
    toggle_show_buffer_curves(True)


def hide_buffer_curves():
    """Hide buffer curves in the Graph Editor."""
    toggle_show_buffer_curves(False)


def create_buffer_curves():
    """Snapshot the current selection as buffer curves.

    Runs the documented command::

        bufferCurve -animation keys -overwrite true
    """
    try:
        cmds.bufferCurve(animation="keys", overwrite=True)
        print("// Tangent Tools: buffer curve snapshot created")
    except Exception as exc:
        cmds.warning(
            "Tangent Tools: bufferCurve snapshot failed ({0}). "
            "Select an object or keys in the Graph Editor first."
            .format(exc)
        )


def use_referenced_buffer_curve():
    """Set the buffer curve to the referenced anim curve.

    Runs ``bufferCurve -useReferencedCurve``, which makes the buffer
    curve equal to the animation curve stored in the reference file.
    Useful when comparing against the original referenced animation
    after local edits.
    """
    try:
        cmds.bufferCurve(useReferencedCurve=True)
        print("// Tangent Tools: buffer curve set to referenced anim curve")
    except Exception as exc:
        cmds.warning(
            "Tangent Tools: bufferCurve -useReferencedCurve failed "
            "({0}). Make sure a referenced anim curve is selected."
            .format(exc)
        )


def swap_buffer_curves():
    """Swap the live curve with its buffer snapshot.

    Runs ``bufferCurve -animation keys -swap``, which exchanges the
    current animation with the buffer curve — a fast way to A/B
    between the original and an edit.
    """
    try:
        cmds.bufferCurve(animation="keys", swap=True)
        print("// Tangent Tools: buffer curve swapped")
    except Exception as exc:
        cmds.warning(
            "Tangent Tools: bufferCurve swap failed ({0}). "
            "Select an object or keys in the Graph Editor first."
            .format(exc)
        )


# ---------------------------------------------------------------------------
# Mute / Unmute
# ---------------------------------------------------------------------------

def _muted_plugs_for(obj):
    """Return plugs on *obj* that currently have a mute node connected."""
    plugs = []
    mute_nodes = cmds.listConnections(obj, type="mute") or []
    for node in mute_nodes:
        driven = cmds.listConnections(
            node + ".output", plugs=True, source=False, destination=True
        ) or []
        plugs.extend(driven)
    return plugs


def _keyable_plugs_for(obj):
    """Return leaf keyable unlocked plugs on *obj*."""
    attrs = cmds.listAttr(obj, keyable=True, unlocked=True) or []
    plugs = []
    for a in attrs:
        plug = "{0}.{1}".format(obj, a)
        if cmds.objExists(plug):
            plugs.append(plug)
    return plugs


def _mute_targets(prefer_muted=False):
    """Resolve plugs to target for mute/unmute operations.

    When ``prefer_muted`` is ``True`` (unmute path) we only include plugs
    that actually have a mute node attached, so we never send spurious
    ``-disable -force`` calls to unrelated channels.
    """
    # 1. Graph Editor curve selection always wins.
    curves = _selected_anim_curves()
    if curves:
        plugs = []
        for c in curves:
            conns = cmds.listConnections(
                c + ".output", plugs=True, source=False, destination=True
            ) or []
            plugs.extend(conns)
        if plugs:
            return plugs

    objects = _selected_objects()
    if not objects:
        return []

    # 2. Channel Box attribute selection (if any) wins over everything else.
    try:
        selected_attrs = cmds.channelBox(
            "mainChannelBox",
            query=True,
            selectedMainAttributes=True,
        ) or []
    except Exception:
        selected_attrs = []

    plugs = []
    if selected_attrs:
        for obj in objects:
            for attr in selected_attrs:
                plug = "{0}.{1}".format(obj, attr)
                if cmds.objExists(plug):
                    plugs.append(plug)
        if plugs:
            if prefer_muted:
                return [p for p in plugs if _is_muted(p)]
            return plugs

    # 3. Fall back to the full set of keyable unlocked channels.
    for obj in objects:
        if prefer_muted:
            plugs.extend(_muted_plugs_for(obj))
        else:
            plugs.extend(_keyable_plugs_for(obj))
    return plugs


def _is_muted(plug):
    """Return ``True`` when *plug* has a mute node connected."""
    try:
        return bool(cmds.listConnections(plug, type="mute"))
    except Exception:
        return False


def mute_channels():
    """Mute channels based on the active selection.

    Priority order:

    1. If the user has individual channels highlighted in the Graph
       Editor outliner, only those plugs are muted.
    2. Otherwise we fall back to the broader resolution handled by
       ``_mute_targets`` (channel box selection, full object).
    """
    # 1. Graph Editor outliner plug selection wins.
    plugs = _graph_editor_selected_plugs()
    if plugs:
        muted = 0
        for plug in plugs:
            try:
                cmds.mute(plug)
                muted += 1
            except Exception:
                pass
        if not muted:
            cmds.warning("Tangent Tools: no channels were muted.")
        return

    # 2. Fallback — existing object / channel box path.
    plugs = _mute_targets(prefer_muted=False)
    if not plugs:
        cmds.warning("Tangent Tools: nothing to mute.")
        return

    muted = 0
    for plug in plugs:
        try:
            cmds.mute(plug)
            muted += 1
        except Exception:
            pass
    if not muted:
        cmds.warning("Tangent Tools: no channels were muted.")


def unmute_channels():
    """Unmute channels based on the active selection.

    Priority order mirrors :func:`mute_channels`:

    1. Plugs selected in the Graph Editor outliner are unmuted
       individually — calling ``cmds.mute(plug, disable=True)`` on a
       per-plug basis so only the channels the user highlighted are
       affected.
    2. Otherwise the whole-object form from the Maya docs example is
       used: ``cmds.mute(obj, disable=True)`` drops every mute node on
       every muted attribute of each object in the selection.
    """
    # 1. Graph Editor outliner plug selection wins.
    plugs = _graph_editor_selected_plugs()
    if plugs:
        unmuted = 0
        for plug in plugs:
            try:
                cmds.mute(plug, disable=True)
                unmuted += 1
            except Exception:
                pass
        if unmuted == 0:
            cmds.warning(
                "Tangent Tools: no muted channels found on the "
                "selection."
            )
        return

    # 2. Resolve owning objects from the regular selection + any
    #    curves selected in the Graph Editor.
    objects = set()
    for obj in _selected_objects():
        objects.add(obj)
    for curve in _selected_anim_curves():
        try:
            driven = cmds.listConnections(
                curve + ".output",
                plugs=True,
                source=False,
                destination=True,
            ) or []
        except Exception:
            driven = []
        for plug in driven:
            objects.add(plug.split(".")[0])

    if not objects:
        cmds.warning("Tangent Tools: nothing selected.")
        return

    unmuted = 0
    for obj in objects:
        try:
            cmds.mute(obj, disable=True)
            unmuted += 1
        except Exception:
            pass

    if unmuted == 0:
        cmds.warning(
            "Tangent Tools: no muted channels found on the selection."
        )
    else:
        print(
            "// Tangent Tools: unmuted channels on {0} object(s)"
            .format(unmuted)
        )
