"""Tumble Around Selection: one click to orbit the camera around what is
selected, one more to go back to how Maya tumbled before.

Uses Maya's own tumble settings (the same ones as the viewport's View ->
Camera Tools -> Tumble on Recent Selection): the tumble pivot follows the
selection, so there is no need to press F to frame it first. The previous
settings are stored when it is switched on and restored when it is
switched off; the on/off state is remembered between Maya sessions.
"""
from __future__ import absolute_import, division, print_function

import json

import maya.cmds as cmds

TITLE = "Tumble Around Selection"
CONTEXT = "tumbleContext"
OPT_STATE = "atkTumbleSelection"
OPT_SAVED = "atkTumbleSelectionSaved"


def _ctx_exists():
    try:
        return bool(cmds.tumbleCtx(CONTEXT, exists=True))
    except Exception:
        return False


def _read_settings():
    return {
        "localTumble": int(cmds.tumbleCtx(CONTEXT, query=True, localTumble=True)),
        "autoSetPivot": bool(cmds.tumbleCtx(CONTEXT, query=True, autoSetPivot=True)),
    }


def _apply_settings(settings):
    cmds.tumbleCtx(CONTEXT, edit=True, localTumble=int(settings["localTumble"]))
    cmds.tumbleCtx(CONTEXT, edit=True, autoSetPivot=bool(settings["autoSetPivot"]))


ON_SETTINGS = {"localTumble": 0, "autoSetPivot": True}


def is_on():
    """True when the tumble pivot follows the selection."""
    if not _ctx_exists():
        return False
    try:
        return _read_settings() == ON_SETTINGS
    except Exception:
        return False


def _message(text):
    try:
        cmds.inViewMessage(amg="<hl>{}</hl>: {}".format(TITLE, text),
                           pos="topCenter", fade=True, fadeStayTime=1200)
    except Exception:
        pass
    print("{}: {}".format(TITLE, text))


def set_on(on, quiet=False):
    """Switch tumbling around the selection on or off."""
    if not _ctx_exists():
        cmds.warning("{}: Maya's tumble tool is not available.".format(TITLE))
        return False
    if on:
        current = _read_settings()
        if current != ON_SETTINGS:
            cmds.optionVar(sv=(OPT_SAVED, json.dumps(current)))
        _apply_settings(ON_SETTINGS)
    else:
        saved = {"localTumble": 1, "autoSetPivot": False}
        try:
            if cmds.optionVar(exists=OPT_SAVED):
                data = json.loads(cmds.optionVar(q=OPT_SAVED))
                if isinstance(data, dict) and data != ON_SETTINGS:
                    saved.update({k: data[k] for k in saved if k in data})
        except Exception:
            pass
        _apply_settings(saved)
    cmds.optionVar(iv=(OPT_STATE, 1 if on else 0))
    if not quiet:
        _message("ON (the camera orbits the selection)" if on else "OFF")
    return on


def toggle():
    """Toolbar click."""
    return set_on(not is_on())


def turn_on():
    return set_on(True)


def turn_off():
    return set_on(False)


def restore_saved_state():
    """Toolbar start-up: put back the state from the last session."""
    try:
        if cmds.optionVar(exists=OPT_STATE) and cmds.optionVar(q=OPT_STATE):
            if not is_on():
                set_on(True, quiet=True)
    except Exception:
        pass


def show():
    return toggle()
