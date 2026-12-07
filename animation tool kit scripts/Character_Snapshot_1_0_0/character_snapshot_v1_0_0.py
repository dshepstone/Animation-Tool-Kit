#!/usr/bin/env python3
"""
character_snapshot_v1_0_0.py

Description:
    A standalone Animation Tool Kit utility for capturing, storing, and managing
    "Character Snapshots" of any rig referenced into a Maya scene.

    A Character Snapshot is a JSON-serialisable record describing every keyable
    control on a rig, its world-space axis orientation, its mirror partner, its
    side classification (left / right / middle) and arbitrary user metadata
    (rig name, description, mirror axis, custom categories).

    Snapshots are stored on a hidden scene node so they travel with the .ma /
    .mb file, and can also be exported to / imported from .json files for sharing
    between scenes.

    The tool is designed to act as a *registry* of rig information that other
    Animation Tool Kit tools can query at runtime — they do not need to ship
    their own rig-detection logic, they simply ask "what controls belong to
    'Chris_v01'?" and get an authoritative answer.

Public API (importable by other ATK tools):
    from character_snapshot_v1_0_0 import (
        CharacterSnapshot,
        list_prefixes,
        load_snapshot,
        has_snapshot,
        validate_snapshot,
        get_controls_for,
        get_partner,
        find_partner,
        find_prefix_for_control,
        get_side,
        is_excluded,
        get_manual_pairs,
        set_manual_pair,
        remove_manual_pair,
        get_mirror_rule,
        mirror_name_candidates,
        rename_prefix,
    )

Install:
    Drag and drop the install_character_snapshot.mel file onto the Maya
    viewport. This copies this script and the snapshot.png icon into the
    user's Maya scripts / icons folder and adds a shelf button.

Author:
    David Shepstone

Version:
    1.4.0 - Manual Pair Editor: "Add From Selection" button. Controls the
            list filters out automatically (centre-named, asymmetric, from
            another prefix, ...) can now be added manually: select one
            control in the viewport to add it as a source row, or select
            two to add a ready-made source + partner pair. Added rows
            persist across refreshes until saved (Save to Scene), excluded,
            or the dialog is closed, and adding a row never discards edits
            typed into other rows.
    1.3.0 - Manual Pair Editor and import workflow improvements:
              * Fixed the Pick / Exclude cell buttons being clipped at the
                bottom of table rows (rows are now 36px and button height is
                stylesheet-driven instead of fighting setFixedHeight).
              * Centre / unique controls (root, spine, hair, tail, ...) that
                carry a side-like token but have no resolvable partner are no
                longer reported as "needs manual pairing" — at snapshot time
                or in the Manual Pair Editor. Mirroring is unaffected: any
                control whose partner CAN be resolved still pairs normally.
              * Import / Export JSON buttons restored in the manager panel.
              * Importing a snapshot whose prefix has no match in the scene
                now pops up a prefix-remap dialog (with scene-namespace
                suggestions and an Apply button) so the imported control set
                is rewritten to this scene's namespace in one step.
    1.2.0 - UI cleanup pass:
              * Removed redundant left-panel buttons (Import JSON, Export
                JSON, Delete) and the Update / Replace Prefix button — all
                of these remain available from the File / Edit menus.
              * Replaced emoji button icons (which render as empty boxes in
                Maya's UI font on Windows) with plain text labels.
              * Manual Pair Editor pick buttons relabelled "+ Src" / "+ Prt".
    1.1.0 - Snapshot data is now the authoritative source for ATK mirror
            matching (schema 2):
              * Multi-convention automatic matching — configured tokens are
                tried first, then common pairs (lt/rt, l/r, left/right, lf/rf,
                L_/R_, _L/_R, ctrl_L/ctrl_R, camelCase Left/Right, …) with
                case-preserving, word-boundary-aware swapping.
              * Per-control default-pose values and auto-detected per-channel
                copy/negate mirror rules are stored in the snapshot, derived
                from comparing each control's default pose and axis
                orientation with its partner's.
              * Scene-validated partner resolution (find_partner_in_scene):
                manual pair → recorded partner → token-swap candidates.
              * Manual pairs are validated against the scene before saving;
                invalid entries are rejected with a clear report.
              * Channel-rule overrides (metadata['channel_flip_overrides'])
                let users correct automatic flip detection per channel.
              * Expanded module API: has_snapshot, validate_snapshot,
                find_partner, find_prefix_for_control, get_manual_pairs,
                set_manual_pair, remove_manual_pair, get_mirror_rule,
                mirror_name_candidates.
              * Fixed side classification false positives ('rt' in 'shirt')
                and pair_count always reporting 0 for DAG-path snapshots.
    1.0.0 - Initial release. Built on the rig-snapshot, manual-pair editor, and
            multi-prefix snapshot manager systems originally developed for
            digetMirrorControl v2.2.5 by Mikkel Diget Eriksen / David Shepstone.
            Fully independent — does not depend on the mirror tool being
            installed, and uses a separate scene node so the two tools can
            coexist without conflict.
"""

import json
import re
import datetime

from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import wrapInstance

import maya.OpenMayaUI as omui
import maya.cmds as cmds
import maya.OpenMaya as om


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TOOL_NAME       = "Character Snapshot"
TOOL_VERSION    = "1.4.0"

SNAPSHOT_NODE   = "characterSnapshotData"
SNAPSHOT_ATTR   = "characterSnapshots"     # multi-prefix store
DEFAULT_PREFIX  = "__scene__"

# Schema 2 adds per-control "default_values" (the pose sampled at snapshot
# time, expected to be the rig's default pose) and "mirror_rules" (the
# auto-detected copy/negate decision per channel). Schema-1 snapshots load
# fine — the new fields are simply absent and consumers fall back to their
# own heuristics.
SCHEMA_VERSION  = 2

# Channel mirror-rule vocabulary shared with Mirror Controls and any other
# ATK tool that mirrors values between paired controls.
RULE_COPY   = "copy"
RULE_NEGATE = "negate"
RULE_IGNORE = "ignore"
RULES       = [RULE_COPY, RULE_NEGATE, RULE_IGNORE]

# Metadata key under which per-control channel-rule overrides are stored:
#   metadata["channel_flip_overrides"] = {ctrl_leaf: {attr: rule, ...}, ...}
# Overrides take precedence over the auto-detected mirror_rules so the user
# can correct any channel the automatic detection gets wrong.
META_CHANNEL_OVERRIDES = "channel_flip_overrides"

# Common left/right naming-convention pairs tried (in order) when the
# snapshot's own configured tokens fail to produce a mirror partner.
# Matching is word-boundary aware and case-preserving, so the single pair
# ("l", "r") also covers L_/R_, _l/_r, _L/_R and ctrl_L/ctrl_R, while
# ("left", "right") covers Left/Right and LEFT/RIGHT.
COMMON_SIDE_TOKEN_PAIRS = [
    ("lf",   "rt"),
    ("lt",   "rt"),
    ("lf",   "rf"),
    ("l",    "r"),
    ("left", "right"),
    ("lft",  "rgt"),
]


# ---------------------------------------------------------------------------
# Naming / token helpers — these are intentionally identical in behaviour to
# the helpers used by digetMirrorControl so JSON files exported from the
# mirror tool can be imported here (and vice versa) without surprises.
# ---------------------------------------------------------------------------

def _detect_prefix(ctrl):
    """Return the namespace prefix of *ctrl* (e.g. 'Chris_v01') or DEFAULT_PREFIX."""
    leaf = ctrl.split("|")[-1]
    if ":" in leaf:
        return leaf.rsplit(":", 1)[0]
    return DEFAULT_PREFIX


def _match_case(sample, replacement):
    """Re-case *replacement* to match the casing style of *sample*.

    'RT' → 'LF',  'Rt'/'Right' → 'Lf'/'Left',  'rt' → 'lf'.
    Single-character samples keep their own case ('R' → 'L', 'r' → 'l').
    """
    if not sample:
        return replacement
    if sample.isupper():
        return replacement.upper()
    if sample[0].isupper():
        return replacement.capitalize()
    return replacement.lower()


def _iter_token_matches(base_name, token):
    """Yield regex matches where *token* appears as a delimited side segment.

    Two boundary styles are recognised:
      1. '_' or string start/end, case-insensitive  (ac_lf_handIK, L_arm, arm_L)
      2. camelCase transitions, for tokens of 2+ letters in Title or UPPER
         case (armLeftIK, handRT_ctrl) — case-sensitive so 'left' inside
         'cleft' is never matched.
    """
    seen = set()
    pat = r'(?:(?<=_)|(?<=\A))' + re.escape(token) + r'(?=_|\Z)'
    for m in re.finditer(pat, base_name, re.IGNORECASE):
        if m.span() not in seen:
            seen.add(m.span())
            yield m
    if len(token) >= 2 and token.isalpha():
        for variant in {token.capitalize(), token.upper()}:
            pat2 = r'(?<=[a-z0-9])' + re.escape(variant) + r'(?=[A-Z_]|\Z)'
            for m in re.finditer(pat2, base_name):
                if m.span() not in seen:
                    seen.add(m.span())
                    yield m


def _swap_side_token(base_name, left_token, right_token):
    """
    Swap left/right tokens in *base_name* using word-boundary-aware matching.

    Returns the swapped name, or None if no token was found.
    Boundaries are '_', string start/end and camelCase transitions so
    substrings inside other words (e.g. 'rt' inside 'shirt') are NOT matched.
    The replacement preserves the matched token's casing ('RT' → 'LF').
    """
    for tok, other in ((right_token, left_token), (left_token, right_token)):
        for m in _iter_token_matches(base_name, tok):
            return (base_name[:m.start()]
                    + _match_case(m.group(0), other)
                    + base_name[m.end():])
    return None


def mirror_name_candidates(base_name, left_token=None, right_token=None):
    """Return every plausible mirror name for *base_name*, best guess first.

    The snapshot's configured token pair (when given) is tried first,
    followed by every entry in COMMON_SIDE_TOKEN_PAIRS. Other ATK tools can
    call this directly to share the exact same matching behaviour instead of
    re-implementing token swapping.
    """
    pairs = []
    if left_token and right_token:
        pairs.append((left_token, right_token))
    pairs.extend(COMMON_SIDE_TOKEN_PAIRS)

    candidates = []
    seen = set()
    for lt, rt in pairs:
        swapped = _swap_side_token(base_name, lt, rt)
        if swapped and swapped != base_name and swapped not in seen:
            seen.add(swapped)
            candidates.append(swapped)
    return candidates


def _has_side_token(ctrl, token):
    leaf = ctrl.split("|")[-1]
    base = leaf.split(":")[-1] if ":" in leaf else leaf
    for _m in _iter_token_matches(base, token):
        return True
    return False


# Name fragments that mark a control as a probable centre / unique
# controller (root, spine, hair, tail, ...). Used ONLY to keep obviously
# partner-less controls out of "needs manual pairing" lists and reports —
# never to block mirroring: a control whose partner CAN be resolved still
# pairs and mirrors normally, whatever its name.
CENTER_NAME_HINTS = [
    "root", "spine", "cog", "pelvis", "chest", "torso", "neck", "head",
    "jaw", "mouth", "tongue", "teeth", "nose", "chin", "hair", "tail",
    "belly", "stomach", "body", "main", "master", "global", "placement",
    "world", "center", "centre", "middle",
]


def _is_probable_center(base_name):
    """True if *base_name* looks like a centre / unique control.

    Underscore segments are compared prefix-wise so 'hairA_1', 'spine01'
    and 'tailEnd_Ctrl' all match their hints.
    """
    for seg in base_name.lower().split("_"):
        if not seg:
            continue
        for hint in CENTER_NAME_HINTS:
            if seg.startswith(hint):
                return True
    return False


def _classify_side(base_name, left_token, right_token):
    """Return 'left' / 'right' / 'middle' for *base_name*.

    The configured token pair is checked first; if it doesn't decide the
    side, the common convention pairs are tried so rigs that mix
    conventions (or whose tokens the user mis-typed) still classify.
    Word-boundary matching prevents false hits like 'rt' in 'shirt'.
    """
    pairs = [(left_token, right_token)] + COMMON_SIDE_TOKEN_PAIRS
    for lt, rt in pairs:
        has_l = bool(next(_iter_token_matches(base_name, lt), None))
        has_r = bool(next(_iter_token_matches(base_name, rt), None))
        if has_l and not has_r:
            return "left"
        if has_r and not has_l:
            return "right"
    return "middle"


def _resolve_long(name):
    """Resolve a possibly-ambiguous short name to a unique full DAG path."""
    try:
        matches = cmds.ls(name, long=True)
    except Exception:
        return name
    if matches and len(matches) == 1:
        return matches[0]
    return name


def _swap_prefix_in_name(name, old_prefix, new_prefix):
    """
    Replace the leading namespace portion of a control name.

    Handles full DAG paths (|root|Chris_v01:ac_lf_handIK) and short names
    alike, leaving the leaf base-name intact.

    Returns the rewritten name. If old_prefix is not present, returns the
    original name unchanged.
    """
    if old_prefix == new_prefix:
        return name
    leaf = name.split("|")[-1]
    if ":" not in leaf:
        # No namespace — only matches if old_prefix is DEFAULT_PREFIX
        if old_prefix == DEFAULT_PREFIX and new_prefix != DEFAULT_PREFIX:
            new_leaf = "{}:{}".format(new_prefix, leaf)
            parent   = name[:-len(leaf)] if len(leaf) < len(name) else ""
            return parent + new_leaf
        return name

    ns, base = leaf.rsplit(":", 1)
    if ns != old_prefix:
        return name
    if new_prefix == DEFAULT_PREFIX:
        new_leaf = base
    else:
        new_leaf = "{}:{}".format(new_prefix, base)
    parent = name[:-len(leaf)] if len(leaf) < len(name) else ""
    return parent + new_leaf


# ---------------------------------------------------------------------------
# Maya helpers
# ---------------------------------------------------------------------------

def maya_main_window():
    ptr = omui.MQtUtil.mainWindow()
    return wrapInstance(int(ptr), QtWidgets.QWidget)


def _get_all_nurbs_controls():
    """Return full DAG paths of all NURBS-curve transforms with keyable attrs."""
    all_shapes = cmds.ls(type="nurbsCurve") or []
    seen   = set()
    result = []
    for shape in all_shapes:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        for full_path in parents:
            if full_path in seen:
                continue
            try:
                if cmds.listAttr(full_path, keyable=True):
                    result.append(full_path)
                    seen.add(full_path)
            except Exception:
                pass
    return result


_CONTROL_SET_WORDS = ("control", "ctrl", "anim")


def _set_members(object_set, seen=None):
    """Transforms in *object_set*, following nested sets."""
    seen = seen if seen is not None else set()
    if object_set in seen:
        return []
    seen.add(object_set)
    out = []
    for member in cmds.sets(object_set, query=True) or []:
        try:
            if cmds.nodeType(member) == "objectSet":
                out += _set_members(member, seen)
                continue
        except Exception:
            continue
        out += cmds.ls(member, type="transform", long=True) or []
    return out


def control_set_members(prefix=None):
    """Members of the rig's control sets (``*controlSet*``, ``*ctrl*``,
    ``*anim*`` object sets) that have keyable channels.

    Riggers list every animation control in such a set, including controls
    that are not NURBS curves (locators, joints, empty transforms) and,
    sometimes, controls outside the rig's namespace.
    """
    pattern = "*" if prefix in (None, DEFAULT_PREFIX) else prefix + ":*"
    found, seen = [], set()
    for object_set in cmds.ls(pattern, type="objectSet") or []:
        leaf = object_set.split(":")[-1].lower()
        if not any(word in leaf for word in _CONTROL_SET_WORDS):
            continue
        if cmds.nodeType(object_set) != "objectSet":
            continue                        # shading groups and the like
        for node in _set_members(object_set):
            if node in seen:
                continue
            seen.add(node)
            try:
                if cmds.listAttr(node, keyable=True, unlocked=True):
                    found.append(node)
            except Exception:
                pass
    return found


def _get_controls_for_prefix_in_scene(prefix):
    """All scene controls of *prefix*: NURBS-curve controls in its namespace
    plus every member of the rig's control sets."""
    all_ctrls = _get_all_nurbs_controls()
    if prefix is None:
        found = all_ctrls
    else:
        found = [c for c in all_ctrls if _detect_prefix(c) == prefix]
    for node in control_set_members(prefix):
        if node not in found:
            found.append(node)
    return found


# ---------------------------------------------------------------------------
# Dark stylesheet — visually consistent with the rest of the ATK toolset.
# ---------------------------------------------------------------------------

DARK_STYLESHEET = """
QDialog { background-color: #2b2b2b; color: #d4d4d4; font-size: 12px; }
QMenuBar { background-color: #333333; color: #d4d4d4; border-bottom: 1px solid #444444; padding: 2px 0px; }
QMenuBar::item:selected { background-color: #4a90d9; color: #ffffff; border-radius: 3px; }
QMenu { background-color: #353535; color: #d4d4d4; border: 1px solid #555555; padding: 4px; }
QMenu::item { padding: 5px 25px 5px 20px; }
QMenu::item:selected { background-color: #4a90d9; color: #ffffff; border-radius: 3px; }
QMenu::separator { height: 1px; background: #555555; margin: 4px 8px; }
QGroupBox {
    font-weight: bold; font-size: 11px;
    border: 1px solid #555555; border-radius: 6px;
    margin-top: 10px; padding: 14px 8px 8px 8px;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    padding: 2px 10px; border-radius: 3px; left: 8px;
}
QLabel { color: #cccccc; }
QPushButton {
    background-color: #404040; color: #d4d4d4;
    border: 1px solid #555555; border-radius: 4px;
    padding: 5px 14px; min-height: 22px; font-size: 11px;
}
QPushButton:hover  { background-color: #505050; border-color: #6a6a6a; }
QPushButton:pressed { background-color: #353535; }
QPushButton:disabled { background-color: #333333; color: #666666; border-color: #444444; }
QPushButton#primaryBtn {
    background-color: #3a7abd; color: #ffffff; font-weight: bold;
    border: 1px solid #4a90d9; border-radius: 5px; min-height: 28px;
}
QPushButton#primaryBtn:hover { background-color: #4a90d9; }
QPushButton#snapshotBtn {
    background-color: #3a5a3a; color: #b0dab0; border: 1px solid #4a7a4a;
}
QPushButton#snapshotBtn:hover { background-color: #4a6a4a; border-color: #5a9a5a; }
QPushButton#dangerBtn {
    background-color: #5a2a2a; color: #e8a0a0; border: 1px solid #7a4040;
}
QPushButton#dangerBtn:hover { background-color: #6a3030; border-color: #9a5050; }
QComboBox, QLineEdit {
    background-color: #383838; color: #d4d4d4;
    border: 1px solid #555555; border-radius: 4px;
    padding: 4px 8px; min-height: 20px;
}
QComboBox:hover, QLineEdit:focus { border-color: #4a90d9; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    background-color: #383838; color: #d4d4d4;
    selection-background-color: #4a90d9; border: 1px solid #555555;
}
QCheckBox { color: #cccccc; spacing: 6px; }
QCheckBox::indicator {
    width: 14px; height: 14px;
    border: 1px solid #666666; border-radius: 3px; background-color: #383838;
}
QCheckBox::indicator:checked { background-color: #4a90d9; border-color: #5a9ada; }
QListWidget, QTableWidget, QTreeWidget {
    background-color: #333333; color: #d4d4d4;
    border: 1px solid #555555; border-radius: 4px;
    alternate-background-color: #383838;
}
QListWidget::item, QTableWidget::item { padding: 4px 6px; }
QListWidget::item:selected, QTableWidget::item:selected { background-color: #4a90d9; color: #ffffff; }
QHeaderView::section {
    background-color: #3a3a3a; color: #d4d4d4;
    border: 0; border-right: 1px solid #2a2a2a;
    padding: 4px 8px;
}
QPlainTextEdit, QTextEdit {
    background-color: #2f2f2f; color: #d4d4d4;
    border: 1px solid #555555; border-radius: 4px;
    padding: 6px; font-family: monospace;
}
QToolTip {
    background-color: #404040; color: #e0e0e0;
    border: 1px solid #666666; border-radius: 3px;
    padding: 4px 8px;
}
QFrame#separator { background-color: #444444; max-height: 1px; }
"""


# ---------------------------------------------------------------------------
# CharacterSnapshot — core data class
# ---------------------------------------------------------------------------

class CharacterSnapshot(object):
    """
    A serialisable record describing a single character rig.

    Schema
    ------
    {
      "schema_version":  1,
      "prefix":          "Chris_v01",
      "rig_name":        "Chris",
      "description":     "Hero rig used for shot 010-040",
      "created":         "2026-04-27T10:30:00",
      "modified":        "2026-04-27T10:30:00",
      "left_token":      "lf",
      "right_token":     "rt",
      "mirror_axis":     "X",
      "controls": {
        "Chris_v01:ac_lf_handIK": {
          "side":           "left",
          "partner":        "Chris_v01:ac_rt_handIK",
          "category":       "arm",        # optional, user-assigned
          "dominant_axes":  {"x": "X",  "y": "Y",  "z": "Z"},
          "partner_dominant_axes": {"x": "-X", "y": "Y", "z": "Z"},
          "attributes":     ["translateX", "translateY", "rotateZ", ...]
        },
        ...
      },
      "manual_pairs":      {"src_leaf": "partner_leaf", ...},
      "excluded_controls": ["leaf1", "leaf2", ...],
      "categories":        {"arm": [...], "leg": [...], "spine": [...]},
      "metadata":          {}      # arbitrary user/tool data
    }
    """

    def __init__(self):
        self.prefix            = DEFAULT_PREFIX
        self.rig_name          = ""
        self.description       = ""
        self.created           = self._timestamp()
        self.modified          = self.created
        self.left_token        = "lf"
        self.right_token       = "rt"
        self.mirror_axis       = "X"
        self.controls          = {}
        self.manual_pairs      = {}
        self.excluded_controls = []
        self.categories        = {}
        self.metadata          = {}

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    @staticmethod
    def _timestamp():
        return datetime.datetime.now().isoformat(timespec="seconds")

    def to_dict(self):
        return {
            "schema_version":    SCHEMA_VERSION,
            "prefix":            self.prefix,
            "rig_name":          self.rig_name,
            "description":       self.description,
            "created":           self.created,
            "modified":          self.modified,
            "left_token":        self.left_token,
            "right_token":       self.right_token,
            "mirror_axis":       self.mirror_axis,
            "controls":          self.controls,
            "manual_pairs":      self.manual_pairs,
            "excluded_controls": self.excluded_controls,
            "categories":        self.categories,
            "metadata":          self.metadata,
        }

    @classmethod
    def from_dict(cls, d):
        snap                   = cls()
        snap.prefix            = d.get("prefix",            DEFAULT_PREFIX)
        snap.rig_name          = d.get("rig_name",          "")
        snap.description       = d.get("description",       "")
        snap.created           = d.get("created",           snap.created)
        snap.modified          = d.get("modified",          snap.created)
        snap.left_token        = d.get("left_token",        "lf")
        snap.right_token       = d.get("right_token",       "rt")
        snap.mirror_axis       = d.get("mirror_axis",       "X")
        snap.controls          = d.get("controls",          {})
        snap.manual_pairs      = d.get("manual_pairs",      {})
        snap.excluded_controls = d.get("excluded_controls", [])
        snap.categories        = d.get("categories",        {})
        snap.metadata          = d.get("metadata",          {})
        return snap

    # ------------------------------------------------------------------
    # Scene-node persistence
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_node():
        node = SNAPSHOT_NODE
        if not cmds.objExists(node):
            node = cmds.createNode("transform", name=node)
            cmds.setAttr("{}.visibility".format(node), 0)
        return node

    @classmethod
    def _load_store(cls):
        """Return the {prefix: snapshot_dict} store, or {} if none."""
        if not cmds.objExists(SNAPSHOT_NODE):
            return {}
        if not cmds.attributeQuery(SNAPSHOT_ATTR, node=SNAPSHOT_NODE, exists=True):
            return {}
        raw = cmds.getAttr("{}.{}".format(SNAPSHOT_NODE, SNAPSHOT_ATTR))
        if not raw:
            return {}
        try:
            store = json.loads(raw)
            if isinstance(store, dict):
                return store
        except Exception:
            pass
        return {}

    @classmethod
    def _save_store(cls, store):
        node = cls._ensure_node()
        if not cmds.attributeQuery(SNAPSHOT_ATTR, node=node, exists=True):
            cmds.addAttr(node, longName=SNAPSHOT_ATTR, dataType="string")
        cmds.setAttr(
            "{}.{}".format(node, SNAPSHOT_ATTR),
            json.dumps(store, indent=2),
            type="string",
        )

    def save_to_scene(self):
        """Write this snapshot to the scene store under self.prefix."""
        self.modified = self._timestamp()
        store = self._load_store()
        store[self.prefix] = self.to_dict()
        self._save_store(store)
        om.MGlobal.displayInfo(
            "[{}] Snapshot saved — '{}' ({} controls).".format(
                TOOL_NAME, self.prefix, len(self.controls)
            )
        )

    @classmethod
    def load_from_scene(cls, prefix):
        store = cls._load_store()
        data  = store.get(prefix)
        if data is None:
            return None
        try:
            return cls.from_dict(data)
        except Exception as exc:
            om.MGlobal.displayError(
                "[{}] Failed to load snapshot for '{}': {}".format(TOOL_NAME, prefix, exc)
            )
            return None

    @classmethod
    def list_prefixes(cls):
        return sorted(cls._load_store().keys())

    @classmethod
    def delete_prefix(cls, prefix):
        store = cls._load_store()
        if prefix in store:
            del store[prefix]
            cls._save_store(store)
            om.MGlobal.displayInfo(
                "[{}] Deleted snapshot '{}'.".format(TOOL_NAME, prefix)
            )
            return True
        return False

    # ------------------------------------------------------------------
    # JSON file import / export
    # ------------------------------------------------------------------

    def export_to_file(self, filepath):
        with open(filepath, "w") as f:
            json.dump(self.to_dict(), f, indent=2)
        om.MGlobal.displayInfo(
            "[{}] Exported '{}' to: {}".format(TOOL_NAME, self.prefix, filepath)
        )
        return True

    @classmethod
    def import_from_file(cls, filepath):
        """
        Import a snapshot JSON file. Accepts:
          - native CharacterSnapshot dicts (with 'schema_version')
          - digetMirrorControl-exported wrapped dicts: {'prefix': ..., 'snapshot': {...}}
          - raw mirror RigSnapshot dicts (no 'schema_version', has 'controls')

        Returns the CharacterSnapshot instance (NOT yet saved to scene), or None.
        """
        try:
            with open(filepath, "r") as f:
                file_data = json.load(f)
        except Exception as exc:
            om.MGlobal.displayError(
                "[{}] Failed to read JSON: {}".format(TOOL_NAME, exc)
            )
            return None

        # digetMirrorControl wrapped format
        if isinstance(file_data, dict) and "prefix" in file_data and "snapshot" in file_data \
                and "schema_version" not in file_data:
            mirror_prefix = file_data["prefix"]
            inner         = file_data["snapshot"]
            snap = cls._adopt_mirror_snapshot(inner, mirror_prefix)
        elif isinstance(file_data, dict) and "schema_version" in file_data:
            snap = cls.from_dict(file_data)
        elif isinstance(file_data, dict) and "controls" in file_data:
            # raw mirror RigSnapshot
            mirror_prefix = DEFAULT_PREFIX
            for ctrl_key in file_data.get("controls", {}):
                p = _detect_prefix(ctrl_key)
                if p != DEFAULT_PREFIX:
                    mirror_prefix = p
                    break
            snap = cls._adopt_mirror_snapshot(file_data, mirror_prefix)
        else:
            om.MGlobal.displayError(
                "[{}] Unrecognised snapshot file format.".format(TOOL_NAME)
            )
            return None

        return snap

    @classmethod
    def _adopt_mirror_snapshot(cls, mirror_dict, prefix):
        """Convert a digetMirrorControl RigSnapshot dict into a CharacterSnapshot."""
        snap            = cls()
        snap.prefix     = prefix
        snap.rig_name   = prefix.split(":")[-1] if prefix != DEFAULT_PREFIX else ""
        snap.left_token  = mirror_dict.get("left_token",  "lf")
        snap.right_token = mirror_dict.get("right_token", "rt")
        snap.mirror_axis = mirror_dict.get("mirror_axis", "X")

        # Down-convert the mirror schema's per-attribute dict into a flat list
        # of attribute names so the character snapshot stays compact.
        mc = mirror_dict.get("controls", {})
        for ctrl_key, ctrl_data in mc.items():
            attrs_payload = ctrl_data.get("attributes", {})
            mirror_rules  = {}
            if isinstance(attrs_payload, dict):
                attr_names = sorted(attrs_payload.keys())
                # Preserve the legacy per-attribute copy/negate/ignore rules
                # as this snapshot's auto-detected mirror_rules.
                for attr, attr_data in attrs_payload.items():
                    if isinstance(attr_data, dict) and attr_data.get("rule") in RULES:
                        mirror_rules[attr] = attr_data["rule"]
            else:
                attr_names = list(attrs_payload)
            snap.controls[ctrl_key] = {
                "side":                  ctrl_data.get("side",    "middle"),
                "partner":               ctrl_data.get("partner", None),
                "category":              ctrl_data.get("category", ""),
                "dominant_axes":         ctrl_data.get("dominant_axes",         {}),
                "partner_dominant_axes": ctrl_data.get("partner_dominant_axes", {}),
                "attributes":            attr_names,
                "default_values":        {},
                "mirror_rules":          mirror_rules,
            }

        snap.manual_pairs      = dict(mirror_dict.get("manual_pairs", {}))
        snap.excluded_controls = list(mirror_dict.get("excluded_controls", []))
        snap.metadata["imported_from"] = "digetMirrorControl"
        return snap

    # ------------------------------------------------------------------
    # Building a snapshot from scene controls
    # ------------------------------------------------------------------

    @classmethod
    def build(cls, ctrl_list, prefix=None, rig_name="", description="",
              left_token="lf", right_token="rt", mirror_axis="X"):
        """
        Sample *ctrl_list* and build a CharacterSnapshot.

        Reads each control's world-space axis vectors at its current pose
        (rotations are temporarily zeroed for accurate axis sampling, then
        restored), classifies each as left / right / middle by token, and
        records every keyable / unlocked scalar attribute together with its
        current value ("default_values" — the snapshot is expected to be
        taken at the rig's default pose).

        A second pass compares each control's default pose and axis
        orientation with its partner's to auto-detect, per channel, whether
        a mirrored value should be copied or negated ("mirror_rules").
        """
        snap              = cls()
        snap.prefix       = prefix or DEFAULT_PREFIX
        snap.rig_name     = rig_name
        snap.description  = description
        snap.left_token   = left_token
        snap.right_token  = right_token
        snap.mirror_axis  = mirror_axis

        if snap.prefix == DEFAULT_PREFIX and ctrl_list:
            for c in ctrl_list:
                p = _detect_prefix(c)
                if p != DEFAULT_PREFIX:
                    snap.prefix = p
                    if not snap.rig_name:
                        snap.rig_name = p.split(":")[-1]
                    break

        classification = cls._classify(ctrl_list, left_token, right_token)
        vector_data    = cls._sample_axis_vectors(ctrl_list)

        # Map leaf names (namespace:name) to full keys so partner short
        # names returned by _find_partner can be matched against the full
        # DAG paths in ctrl_list.
        leaf_to_key = {c.split("|")[-1]: c for c in ctrl_list}

        for ctrl in ctrl_list:
            side    = classification.get(ctrl, "middle")
            partner = cls._find_partner(ctrl, left_token, right_token)
            if partner and not cmds.objExists(partner):
                partner = None

            partner_key = leaf_to_key.get(partner.split("|")[-1]) if partner else None
            vd  = vector_data.get(ctrl, {})
            pvd = vector_data.get(partner_key or partner, {}) if partner else {}

            attr_names     = []
            default_values = {}
            raw_attrs  = cmds.listAttr(ctrl, keyable=True, unlocked=True) or []
            for attr in raw_attrs:
                try:
                    val = cmds.getAttr("{}.{}".format(ctrl, attr))
                except Exception:
                    continue
                if isinstance(val, (int, float)):
                    attr_names.append(attr)
                    try:
                        default_values[attr] = round(float(val), 6)
                    except Exception:
                        pass

            snap.controls[ctrl] = {
                "side":                  side,
                "partner":               partner,
                "category":              "",
                "dominant_axes":         cls._dominant_axes(vd),
                "partner_dominant_axes": cls._dominant_axes(pvd),
                "attributes":            attr_names,
                "default_values":        default_values,
            }

        # Second pass: per-channel copy/negate detection (needs all
        # default_values captured first).
        snap_leaf_to_key = {k.split("|")[-1]: k for k in snap.controls}
        for ctrl, data in snap.controls.items():
            partner = data.get("partner")
            if not partner:
                # Middle / unique controls have no mirror partner — storing
                # rules against a default-identity partner would be wrong.
                data["mirror_rules"] = {}
                continue
            partner_data = snap.controls.get(
                snap_leaf_to_key.get(partner.split("|")[-1], partner)
            )
            data["mirror_rules"] = cls._infer_mirror_rules(
                data, partner_data, mirror_axis
            )

        return snap

    # ------------------------------------------------------------------
    # Automatic channel-flip (copy / negate) detection
    # ------------------------------------------------------------------

    @staticmethod
    def _attr_type(attr):
        al = attr.lower()
        if "translate" in al:
            return "translate"
        if "rotate" in al:
            return "rotate"
        if "scale" in al:
            return "scale"
        return "custom"

    @classmethod
    def _infer_rule_from_axes(cls, attr, dom, pdom, mirror_axis):
        """Axis-orientation heuristic: decide copy / negate for one channel
        by comparing the control's dominant world-axis mapping with its
        partner's. Custom and scale channels always default to copy."""
        attr_type = cls._attr_type(attr)
        if attr_type in ("custom", "scale"):
            return RULE_COPY

        al = attr.lower()
        if   al.endswith("x"):  chan = "X"
        elif al.endswith("y"):  chan = "Y"
        elif al.endswith("z"):  chan = "Z"
        else:                   return RULE_COPY

        x_dom,     y_dom,     z_dom     = dom.get("x", "X"),  dom.get("y", "Y"),  dom.get("z", "Z")
        opp_x_dom, opp_y_dom, opp_z_dom = pdom.get("x", "X"), pdom.get("y", "Y"), pdom.get("z", "Z")

        def mirror_local(m_ax, xd, yd, zd):
            if m_ax == xd or ("-" + m_ax) == xd:  return "X"
            if m_ax == yd or ("-" + m_ax) == yd:  return "Y"
            if m_ax == zd or ("-" + m_ax) == zd:  return "Z"
            return m_ax

        mirror_local_ax = mirror_local(mirror_axis, x_dom, y_dom, z_dom)
        same_ori = (x_dom == opp_x_dom and y_dom == opp_y_dom and z_dom == opp_z_dom)

        if same_ori:
            if attr_type == "translate":
                return RULE_NEGATE if chan == mirror_local_ax else RULE_COPY
            if attr_type == "rotate":
                return RULE_COPY   if chan == mirror_local_ax else RULE_NEGATE
        else:
            local_map     = {"X": x_dom,     "Y": y_dom,     "Z": z_dom}
            opp_local_map = {"X": opp_x_dom, "Y": opp_y_dom, "Z": opp_z_dom}
            ctrl_world    = local_map.get(chan, chan)
            part_world    = opp_local_map.get(chan, chan)

            def is_mirror_same(m_ax, a, b):
                return (m_ax == a and m_ax == b) or \
                       ("-" + m_ax == a and "-" + m_ax == b)

            def is_same_not_mirror(m_ax, a, b):
                return (a == b) and (a != m_ax) and (a != "-" + m_ax)

            if attr_type == "translate":
                if is_mirror_same(mirror_axis, ctrl_world, part_world):
                    return RULE_NEGATE
                if ctrl_world == part_world:
                    return RULE_COPY if (chan == mirror_local_ax or chan == mirror_axis) else RULE_NEGATE
                return RULE_NEGATE

            if attr_type == "rotate":
                if is_same_not_mirror(mirror_axis, ctrl_world, part_world):
                    return RULE_NEGATE if (chan == mirror_local_ax or chan == mirror_axis) else RULE_COPY
                return RULE_COPY

        return RULE_COPY

    @classmethod
    def _infer_mirror_rules(cls, ctrl_data, partner_data, mirror_axis):
        """Return {attr: copy|negate} for every recorded channel of a control.

        Strategy 1 — default-pose comparison: when both sides hold matching
        non-zero default magnitudes, opposite signs mean the channel must be
        negated when mirrored; matching signs mean it copies directly. This
        is the most reliable signal because it reflects how the rig was
        actually built.

        Strategy 2 — axis orientation: channels whose defaults are zero (the
        common case) fall back to comparing the dominant world-axis
        orientation of the control against its partner's.
        """
        rules = {}
        if not ctrl_data:
            return rules
        dom  = ctrl_data.get("dominant_axes", {}) or {}
        pdom = ctrl_data.get("partner_dominant_axes", {}) or {}
        src_def = ctrl_data.get("default_values", {}) or {}
        prt_def = (partner_data or {}).get("default_values", {}) or {}

        for attr in ctrl_data.get("attributes", []):
            rule = cls._infer_rule_from_axes(attr, dom, pdom, mirror_axis)
            sv = src_def.get(attr)
            pv = prt_def.get(attr)
            if sv is not None and pv is not None:
                tol = max(abs(sv), abs(pv)) * 0.01 + 1e-4
                if abs(sv) > 1e-4 and abs(pv) > 1e-4 and abs(abs(sv) - abs(pv)) <= tol:
                    rule = RULE_NEGATE if (sv > 0) != (pv > 0) else RULE_COPY
            rules[attr] = rule
        return rules

    # ------------------------------------------------------------------
    # Internal sampling / classification helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _classify(ctrl_list, left_token, right_token):
        """Classify each control as left / right / middle.

        Uses word-boundary token matching (not naive substring search, which
        would classify 'shirt' as right because of the embedded 'rt') and
        falls back to the common convention pairs when the configured tokens
        don't decide the side.
        """
        result = {}
        for ctrl in ctrl_list:
            leaf = ctrl.split("|")[-1]
            base = leaf.split(":")[-1] if ":" in leaf else leaf
            result[ctrl] = _classify_side(base, left_token, right_token)
        return result

    @staticmethod
    def _find_partner(ctrl, left_token, right_token):
        """Best-guess mirror partner name for *ctrl*.

        Tries the configured token pair first, then every common naming
        convention. Candidates that exist in the scene win; otherwise the
        first (configured-token) candidate is returned so callers can decide
        what to do with a name that isn't currently loaded.
        """
        leaf = ctrl.split("|")[-1]
        if ":" in leaf:
            ns, base = leaf.rsplit(":", 1)
            ns_prefix = ns + ":"
        else:
            ns_prefix = ""
            base = leaf
        candidates = mirror_name_candidates(base, left_token, right_token)
        if not candidates:
            return None
        for cand in candidates:
            if cmds.objExists(ns_prefix + cand):
                return ns_prefix + cand
        return ns_prefix + candidates[0]

    @staticmethod
    def _sample_axis_vectors(ctrl_list):
        """Briefly zero each control's rotation to read clean world-axis vectors."""
        saved = {}
        for ctrl in ctrl_list:
            saved[ctrl] = {}
            for ax in ["X", "Y", "Z"]:
                attr = "{}.rotate{}".format(ctrl, ax)
                try:
                    if cmds.listAttr(attr, keyable=True, unlocked=True):
                        saved[ctrl][ax] = cmds.getAttr(attr)
                except Exception:
                    pass

        auto_key = cmds.autoKeyframe(state=True, query=True)
        if auto_key:
            cmds.autoKeyframe(state=False)
        for ctrl in ctrl_list:
            for ax in saved[ctrl]:
                try:
                    cmds.setAttr("{}.rotate{}".format(ctrl, ax), 0)
                except Exception:
                    pass

        vector_data = {}
        for ctrl in ctrl_list:
            try:
                wm = cmds.xform(ctrl, matrix=True, worldSpace=True, query=True)
                wm = [round(v, 4) for v in wm]
                vector_data[ctrl] = {
                    "x_axis": wm[0:3],
                    "y_axis": wm[4:7],
                    "z_axis": wm[8:11],
                }
            except Exception:
                vector_data[ctrl] = {}

        for ctrl in ctrl_list:
            for ax, val in saved[ctrl].items():
                try:
                    cmds.setAttr("{}.rotate{}".format(ctrl, ax), val)
                except Exception:
                    pass
        if auto_key:
            cmds.autoKeyframe(state=True)

        return vector_data

    @staticmethod
    def _dominant_axis_of(vector):
        if not vector or all(v == 0 for v in vector):
            return "X"
        denom = sum(abs(v) for v in vector)
        if denom == 0:
            return "X"
        pct  = [abs(v) / denom for v in vector]
        idx  = pct.index(max(pct))
        lab  = ["X", "Y", "Z"][idx]
        return ("-" + lab) if vector[idx] < 0 else lab

    @classmethod
    def _dominant_axes(cls, vd):
        if not vd:
            return {"x": "X", "y": "Y", "z": "Z"}
        return {
            "x": cls._dominant_axis_of(vd.get("x_axis", [1, 0, 0])),
            "y": cls._dominant_axis_of(vd.get("y_axis", [0, 1, 0])),
            "z": cls._dominant_axis_of(vd.get("z_axis", [0, 0, 1])),
        }

    # ------------------------------------------------------------------
    # Manual pair / exclusion helpers
    # ------------------------------------------------------------------

    def get_manual_partner(self, ctrl):
        """Return the manually-assigned partner for *ctrl*, or None.

        Checks both directions (src→prt and prt→src) and falls back to a
        namespace-stripped comparison so pairs saved as bare names still
        resolve on namespaced rigs (and vice versa).
        """
        leaf = ctrl.split("|")[-1]
        if leaf in self.manual_pairs:
            return self.manual_pairs[leaf]
        for src, prt in self.manual_pairs.items():
            if prt == leaf:
                return src
        base = leaf.split(":")[-1]
        for src, prt in self.manual_pairs.items():
            if src.split(":")[-1] == base:
                return prt
            if prt.split(":")[-1] == base:
                return src
        return None

    def is_excluded(self, ctrl):
        return ctrl.split("|")[-1] in self.excluded_controls

    def add_manual_pair(self, source_leaf, partner_leaf):
        self.manual_pairs[source_leaf] = partner_leaf

    def remove_manual_pair(self, source_leaf):
        self.manual_pairs.pop(source_leaf, None)
        for k in [k for k, v in self.manual_pairs.items() if v == source_leaf]:
            del self.manual_pairs[k]

    def set_excluded(self, ctrl_leaf, excluded=True):
        if excluded:
            if ctrl_leaf not in self.excluded_controls:
                self.excluded_controls.append(ctrl_leaf)
        else:
            if ctrl_leaf in self.excluded_controls:
                self.excluded_controls.remove(ctrl_leaf)

    def get_partner(self, ctrl):
        """Manual pair first, then token-swap heuristic (name-level only —
        the returned name is not guaranteed to exist in the scene; use
        find_partner_in_scene() for a validated lookup)."""
        manual = self.get_manual_partner(ctrl)
        if manual:
            return manual
        return self._find_partner(ctrl, self.left_token, self.right_token)

    def _control_data(self, ctrl):
        """Return the recorded control dict for *ctrl*, tolerating DAG-path,
        namespace-qualified and bare-leaf lookups. None if not recorded."""
        if ctrl in self.controls:
            return self.controls[ctrl]
        leaf = ctrl.split("|")[-1]
        for k, v in self.controls.items():
            if k.split("|")[-1] == leaf:
                return v
        base = leaf.split(":")[-1]
        for k, v in self.controls.items():
            if k.split("|")[-1].split(":")[-1] == base:
                return v
        return None

    def _resolve_to_scene(self, name):
        """Resolve *name* (leaf, namespace-qualified or DAG path) to a node
        that currently exists in the scene, or None.

        Tries the name as given, then the bare leaf, then the leaf qualified
        with this snapshot's namespace prefix — so manual pairs saved as
        bare names still resolve on a namespaced rig.
        """
        if not name:
            return None
        if cmds.objExists(name):
            return _resolve_long(name)
        leaf = name.split("|")[-1]
        if leaf != name and cmds.objExists(leaf):
            return _resolve_long(leaf)
        if ":" not in leaf and self.prefix and self.prefix != DEFAULT_PREFIX:
            qualified = "{}:{}".format(self.prefix, leaf)
            if cmds.objExists(qualified):
                return _resolve_long(qualified)
        return None

    def find_partner_in_scene(self, ctrl):
        """Authoritative, scene-validated mirror-partner lookup for *ctrl*.

        Resolution order (the centralised matching logic other ATK tools
        such as Mirror Controls should call):
          1. excluded controls have no partner — returns None immediately
          2. user-defined manual pair                     (manual_pairs)
          3. the partner recorded at snapshot time        (controls[..].partner)
          4. token-swap candidates: the snapshot's configured tokens first,
             then every common left/right naming convention
        Every result is validated against the current scene and returned as
        a resolvable node name (full DAG path when unambiguous), or None.
        """
        if self.is_excluded(ctrl):
            return None

        manual = self.get_manual_partner(ctrl)
        if manual:
            resolved = self._resolve_to_scene(manual)
            if resolved:
                return resolved

        data = self._control_data(ctrl)
        if data:
            recorded = data.get("partner")
            if recorded:
                resolved = self._resolve_to_scene(recorded)
                if resolved:
                    return resolved

        leaf = ctrl.split("|")[-1]
        if ":" in leaf:
            ns, base = leaf.rsplit(":", 1)
            ns_prefix = ns + ":"
        else:
            ns_prefix = ""
            base = leaf
        for cand in mirror_name_candidates(base, self.left_token, self.right_token):
            resolved = self._resolve_to_scene(ns_prefix + cand)
            if resolved:
                return resolved
        return None

    def get_side(self, ctrl):
        ctrl_data = self._control_data(ctrl)
        if ctrl_data is None:
            return None
        return ctrl_data.get("side", "middle")

    # ------------------------------------------------------------------
    # Channel mirror rules (auto-detected + user overrides)
    # ------------------------------------------------------------------

    def get_auto_mirror_rule(self, ctrl, attr):
        """Return the auto-detected copy/negate rule recorded for ctrl.attr,
        or None when the snapshot has no rule for it (schema-1 data)."""
        data = self._control_data(ctrl)
        if not data:
            return None
        rules = data.get("mirror_rules") or {}
        return rules.get(attr)

    def get_mirror_rule_override(self, ctrl, attr):
        """Return the user's channel-rule override for ctrl.attr, or None."""
        overrides = (self.metadata or {}).get(META_CHANNEL_OVERRIDES, {})
        if not isinstance(overrides, dict):
            return None
        leaf = ctrl.split("|")[-1]
        per_ctrl = overrides.get(leaf) or overrides.get(leaf.split(":")[-1])
        if isinstance(per_ctrl, dict):
            return per_ctrl.get(attr)
        return None

    def get_mirror_rule(self, ctrl, attr):
        """Effective rule for ctrl.attr: user override → auto-detected rule
        → None (caller should fall back to its own heuristic)."""
        override = self.get_mirror_rule_override(ctrl, attr)
        if override in RULES:
            return override
        return self.get_auto_mirror_rule(ctrl, attr)

    def set_mirror_rule_override(self, ctrl, attr, rule):
        """Store a manual channel-rule override (copy / negate / ignore)."""
        if rule not in RULES:
            raise ValueError("rule must be one of {}".format(RULES))
        if not isinstance(self.metadata, dict):
            self.metadata = {}
        overrides = self.metadata.setdefault(META_CHANNEL_OVERRIDES, {})
        leaf = ctrl.split("|")[-1]
        overrides.setdefault(leaf, {})[attr] = rule

    def clear_mirror_rule_override(self, ctrl, attr=None):
        """Remove the override for ctrl.attr (or all of ctrl's overrides)."""
        overrides = (self.metadata or {}).get(META_CHANNEL_OVERRIDES, {})
        if not isinstance(overrides, dict):
            return
        leaf = ctrl.split("|")[-1]
        for key in (leaf, leaf.split(":")[-1]):
            per_ctrl = overrides.get(key)
            if not isinstance(per_ctrl, dict):
                continue
            if attr is None:
                overrides.pop(key, None)
            else:
                per_ctrl.pop(attr, None)
                if not per_ctrl:
                    overrides.pop(key, None)

    def list_controls(self, side=None, category=None):
        """Return control keys filtered by side and/or category."""
        result = []
        for ctrl, data in self.controls.items():
            if side is not None and data.get("side") != side:
                continue
            if category is not None and data.get("category", "") != category:
                continue
            result.append(ctrl)
        return result

    # ------------------------------------------------------------------
    # Prefix replacement (Studio Library style search & replace)
    # ------------------------------------------------------------------

    def rename_prefix(self, new_prefix):
        """
        Rewrite every control name, manual-pair entry, and excluded entry to
        use *new_prefix* instead of self.prefix.

        This is the primary use case for "the same rig referenced in another
        scene under a different namespace": import the JSON, then call
        rename_prefix("ScenesRefName") to remap all stored references.
        """
        if not new_prefix:
            new_prefix = DEFAULT_PREFIX
        if new_prefix == self.prefix:
            return False

        old = self.prefix

        # Controls dict — keys + nested 'partner' values
        new_controls = {}
        for ctrl_key, ctrl_data in self.controls.items():
            new_key = _swap_prefix_in_name(ctrl_key, old, new_prefix)
            data    = dict(ctrl_data)
            partner = data.get("partner")
            if partner:
                data["partner"] = _swap_prefix_in_name(partner, old, new_prefix)
            new_controls[new_key] = data
        self.controls = new_controls

        # Manual pairs — both key and value
        new_manual = {}
        for src, prt in self.manual_pairs.items():
            new_src = _swap_prefix_in_name(src, old, new_prefix)
            new_prt = _swap_prefix_in_name(prt, old, new_prefix)
            new_manual[new_src] = new_prt
        self.manual_pairs = new_manual

        # Excluded controls
        self.excluded_controls = [
            _swap_prefix_in_name(c, old, new_prefix)
            for c in self.excluded_controls
        ]

        # Categories — list of leaf names
        for cat, members in list(self.categories.items()):
            self.categories[cat] = [
                _swap_prefix_in_name(c, old, new_prefix) for c in members
            ]

        self.prefix   = new_prefix
        self.modified = self._timestamp()
        return True

    # ------------------------------------------------------------------
    # Health check / report
    # ------------------------------------------------------------------

    def analyse_pairing(self):
        """Return (paired_count, unpaired_leaves).

        A control counts as paired when its partner (manual pair first, then
        the recorded auto partner) either resolves in the current scene or is
        itself recorded in this snapshot — so analysing a snapshot whose rig
        is not currently referenced doesn't report everything as unpaired.
        Excluded controls are skipped entirely.
        """
        paired      = set()
        unpaired    = []
        snap_leaves = {k.split("|")[-1] for k in self.controls}
        for ctrl_key, ctrl_data in self.controls.items():
            leaf = ctrl_key.split("|")[-1]
            if ctrl_data.get("side", "middle") == "middle":
                continue
            if leaf in paired:
                continue
            if self.is_excluded(ctrl_key):
                continue
            partner = self.get_manual_partner(ctrl_key) or ctrl_data.get("partner")
            partner_ok = False
            if partner:
                p_leaf = partner.split("|")[-1]
                partner_ok = (p_leaf in snap_leaves
                              or self._resolve_to_scene(partner) is not None)
            if partner_ok:
                paired.add(leaf)
                paired.add(partner.split("|")[-1])
            elif not _is_probable_center(leaf.split(":")[-1]):
                # Centre-looking controls (root/spine/hair/...) without a
                # resolvable partner are treated as unique, not failures.
                unpaired.append(leaf)
        return len(paired) // 2, unpaired

    def control_count(self):
        return len(self.controls)

    def pair_count(self):
        # Partner names are stored as namespace-qualified short names while
        # control keys are full DAG paths — compare on leaf names.
        snap_leaves = {k.split("|")[-1] for k in self.controls}
        n = 0
        for ctrl, data in self.controls.items():
            if data.get("side") == "left":
                partner = data.get("partner")
                if partner and (partner in self.controls
                                or partner.split("|")[-1] in snap_leaves):
                    n += 1
        return n

    def validate_against_scene(self):
        """Compare this snapshot with the current scene contents.

        Returns a report dict:
          {
            "exists": True,
            "control_count": <recorded controls>,
            "in_scene":      <recorded controls present in the scene>,
            "missing":       [leaf names not found],
            "stale":         True when most recorded controls are gone,
            "message":       human-readable one-line summary,
          }
        """
        missing = []
        for ctrl_key in self.controls:
            if self._resolve_to_scene(ctrl_key) is None:
                missing.append(ctrl_key.split("|")[-1])
        total    = len(self.controls)
        in_scene = total - len(missing)
        stale    = bool(total) and (in_scene == 0 or len(missing) > total // 2)
        if not total:
            message = "Snapshot for '{}' records no controls.".format(self.prefix)
        elif stale:
            message = ("Snapshot for '{}' looks stale — only {} of {} recorded "
                       "controls are in the scene. Re-snapshot or use "
                       "'Update / Replace Prefix' if the rig namespace "
                       "changed.").format(self.prefix, in_scene, total)
        else:
            message = "Snapshot for '{}': {} of {} controls present in scene.".format(
                self.prefix, in_scene, total)
        return {
            "exists":        True,
            "control_count": total,
            "in_scene":      in_scene,
            "missing":       missing,
            "stale":         stale,
            "message":       message,
        }


# ---------------------------------------------------------------------------
# Public module-level API for use by other Animation Tool Kit tools.
# These are thin wrappers so callers don't need to know the class.
# ---------------------------------------------------------------------------

def list_prefixes():
    """Return a sorted list of every stored character prefix."""
    return CharacterSnapshot.list_prefixes()


def load_snapshot(prefix):
    """Return the CharacterSnapshot stored under *prefix*, or None."""
    return CharacterSnapshot.load_from_scene(prefix)


def has_snapshot(prefix):
    """Return True if a Character Snapshot is stored for *prefix*."""
    if prefix is None:
        return False
    return prefix in CharacterSnapshot.list_prefixes()


def validate_snapshot(prefix):
    """Validate the stored snapshot for *prefix* against the current scene.

    Always returns a report dict (see CharacterSnapshot.validate_against_scene);
    when no snapshot exists the report has exists=False and an explanatory
    message, so callers can surface it to the user instead of failing silently.
    """
    snap = load_snapshot(prefix)
    if snap is None:
        return {
            "exists":        False,
            "control_count": 0,
            "in_scene":      0,
            "missing":       [],
            "stale":         True,
            "message":       "No Character Snapshot stored for '{}'. Create one "
                             "in the rig's default pose first.".format(prefix),
        }
    return snap.validate_against_scene()


def detect_prefix(ctrl):
    """Return the namespace prefix of *ctrl* (DEFAULT_PREFIX if none)."""
    return _detect_prefix(ctrl)


def find_prefix_for_control(ctrl):
    """Return the stored snapshot prefix that covers *ctrl*, or None.

    Checks the control's own namespace first, then scans every stored
    snapshot for a leaf-name match — so renamed/re-referenced rigs can still
    be associated with their snapshot data.
    """
    detected = _detect_prefix(ctrl)
    if has_snapshot(detected):
        return detected
    leaf = ctrl.split("|")[-1]
    base = leaf.split(":")[-1]
    for pfx in CharacterSnapshot.list_prefixes():
        snap = load_snapshot(pfx)
        if snap is None:
            continue
        for key in snap.controls:
            k_leaf = key.split("|")[-1]
            if k_leaf == leaf or k_leaf.split(":")[-1] == base:
                return pfx
    return None


def get_controls_for(prefix, side=None, category=None):
    """Return the list of control names recorded for *prefix*, optionally filtered."""
    snap = load_snapshot(prefix)
    if snap is None:
        return []
    return snap.list_controls(side=side, category=category)


def get_partner(prefix, ctrl):
    """Return the mirror partner for *ctrl* using the snapshot's data.

    Name-level lookup — the result is not guaranteed to exist in the scene.
    Most tools should call find_partner() instead.
    """
    snap = load_snapshot(prefix)
    if snap is None:
        return None
    return snap.get_partner(ctrl)


def find_partner(prefix, ctrl):
    """Scene-validated mirror partner for *ctrl* (manual pair → recorded
    partner → multi-convention token swap). Returns None when no existing
    partner can be resolved."""
    snap = load_snapshot(prefix)
    if snap is None:
        return None
    return snap.find_partner_in_scene(ctrl)


def get_manual_pairs(prefix):
    """Return a copy of the manual pair dict for *prefix* ({} if none)."""
    snap = load_snapshot(prefix)
    if snap is None:
        return {}
    return dict(snap.manual_pairs)


def set_manual_pair(prefix, source, partner):
    """Validate and store a manual mirror pair on the stored snapshot.

    Both controls must currently exist in the scene (names are resolved
    namespace-aware). Returns (ok, message) so callers can give feedback.
    """
    snap = load_snapshot(prefix)
    if snap is None:
        return False, ("No Character Snapshot stored for '{}'. Create one "
                       "before adding manual pairs.".format(prefix))
    src = snap._resolve_to_scene(source)
    if src is None:
        return False, "Source control '{}' was not found in the scene.".format(source)
    prt = snap._resolve_to_scene(partner)
    if prt is None:
        return False, "Partner control '{}' was not found in the scene.".format(partner)
    src_leaf = src.split("|")[-1]
    prt_leaf = prt.split("|")[-1]
    if src_leaf == prt_leaf:
        return False, "Source and partner are the same control ('{}').".format(src_leaf)
    snap.add_manual_pair(src_leaf, prt_leaf)
    snap.save_to_scene()
    return True, "Saved manual pair {} ↔ {}.".format(src_leaf, prt_leaf)


def remove_manual_pair(prefix, source):
    """Remove the manual pair involving *source*. Returns True if removed."""
    snap = load_snapshot(prefix)
    if snap is None:
        return False
    leaf = source.split("|")[-1]
    before = len(snap.manual_pairs)
    snap.remove_manual_pair(leaf)
    if len(snap.manual_pairs) != before:
        snap.save_to_scene()
        return True
    return False


def get_mirror_rule(prefix, ctrl, attr):
    """Effective channel rule (copy / negate / ignore) for ctrl.attr, or
    None when neither an override nor an auto-detected rule is stored."""
    snap = load_snapshot(prefix)
    if snap is None:
        return None
    return snap.get_mirror_rule(ctrl, attr)


def get_side(prefix, ctrl):
    snap = load_snapshot(prefix)
    if snap is None:
        return None
    return snap.get_side(ctrl)


def is_excluded(prefix, ctrl):
    snap = load_snapshot(prefix)
    if snap is None:
        return False
    return snap.is_excluded(ctrl)


def rename_prefix(old_prefix, new_prefix):
    """
    Rename a stored snapshot's prefix in place. Returns True on success.
    Useful when the same rig has been referenced into a new scene under a
    different namespace.
    """
    snap = load_snapshot(old_prefix)
    if snap is None:
        return False
    if not snap.rename_prefix(new_prefix):
        return False
    # Remove old key from store and insert the renamed snapshot
    store = CharacterSnapshot._load_store()
    store.pop(old_prefix, None)
    store[new_prefix] = snap.to_dict()
    CharacterSnapshot._save_store(store)
    return True


# ---------------------------------------------------------------------------
# ManualPairEditorDialog — adapted from digetMirrorControl ManualPairEditor
# ---------------------------------------------------------------------------

class ManualPairEditorDialog(QtWidgets.QDialog):
    """
    Per-rig editor for assigning mirror partners that the automatic token-swap
    cannot resolve, and for excluding controls entirely.

    Workflow:
      1. Select a control in the Maya viewport.
      2. Click  + Src  or  + Prt  to assign it to a row.
      3. Or type a namespace:nodeName directly into the Partner field.
      4. Controls not listed (centre-filtered, asymmetric, etc.) can be added
         manually: select them in the viewport and click "Add From
         Selection" — one selected control adds a source row, two selected
         controls add source + partner in one step.
      5. Click "Exclude" to permanently skip a control.
      6. Click "Save to Scene" — pairs are written into the snapshot.
         Re-saving later updates the stored set in place.
    """

    STATUS_UNPAIRED = "unpaired"
    STATUS_MANUAL   = "manual"
    STATUS_AUTO_OK  = "auto_ok"
    STATUS_EXCLUDED = "excluded"

    COL_STATUS, COL_SOURCE, COL_ARROW, COL_PARTNER, COL_PICK, COL_EXCL = range(6)

    _BG = {
        STATUS_UNPAIRED: QtGui.QColor(80,  30,  30),
        STATUS_MANUAL:   QtGui.QColor(30,  50,  80),
        STATUS_AUTO_OK:  QtGui.QColor(30,  55,  30),
        STATUS_EXCLUDED: QtGui.QColor(45,  45,  45),
    }

    def __init__(self, prefix, parent=None):
        super().__init__(parent or maya_main_window())
        self._prefix    = prefix
        self._snapshot  = CharacterSnapshot.load_from_scene(prefix) or CharacterSnapshot()
        if self._snapshot.prefix == DEFAULT_PREFIX and prefix:
            self._snapshot.prefix = prefix
        self._rows_data  = []
        # Rows the user added explicitly via "Add From Selection":
        # {source_leaf: {"full": dag_path, "partner": leaf_or_empty}}.
        # They persist across refreshes until saved as a manual pair,
        # excluded, or the dialog is closed.
        self._user_added = {}
        self.setWindowTitle("Manual Pair Editor — {}".format(prefix or "(no rig)"))
        self.setMinimumWidth(860)
        self.resize(960, 620)
        self.setStyleSheet(DARK_STYLESHEET)
        self._build_ui()
        self._refresh()

    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        self.info_label = QtWidgets.QLabel()
        self.info_label.setWordWrap(True)
        root.addWidget(self.info_label)

        hint = QtWidgets.QLabel(
            "<i>Select a control in the Maya viewport, then click "
            "<b>+ Src</b> or <b>+ Prt</b> to assign it to a row, or type a "
            "<tt>namespace:nodeName</tt> directly in the field. "
            "A control that isn't listed? Select it (optionally with its "
            "match) and click <b>Add From Selection</b>.</i>"
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        sep.setFrameShadow(QtWidgets.QFrame.Sunken)
        root.addWidget(sep)

        flt_row = QtWidgets.QHBoxLayout()
        flt_row.addWidget(QtWidgets.QLabel("View:"))
        self._flt_issues   = QtWidgets.QRadioButton("Needs Attention")
        self._flt_issues.setChecked(True)
        self._flt_all      = QtWidgets.QRadioButton("All Controls")
        self._flt_manual   = QtWidgets.QRadioButton("Manual Overrides")
        self._flt_excluded = QtWidgets.QRadioButton("Excluded")
        for rb in (self._flt_issues, self._flt_all, self._flt_manual, self._flt_excluded):
            flt_row.addWidget(rb)
        flt_row.addStretch()

        self._auto_select_chk = QtWidgets.QCheckBox("Select in viewport on click")
        self._auto_select_chk.setChecked(True)
        flt_row.addWidget(self._auto_select_chk)
        root.addLayout(flt_row)

        self.table = QtWidgets.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["", "Source Control", "", "Mirror Partner", "Pick", ""]
        )
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(self.COL_STATUS,  QtWidgets.QHeaderView.Fixed)
        hdr.setSectionResizeMode(self.COL_SOURCE,  QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(self.COL_ARROW,   QtWidgets.QHeaderView.Fixed)
        hdr.setSectionResizeMode(self.COL_PARTNER, QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(self.COL_PICK,    QtWidgets.QHeaderView.Fixed)
        hdr.setSectionResizeMode(self.COL_EXCL,    QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(self.COL_STATUS, 28)
        self.table.setColumnWidth(self.COL_ARROW,  22)
        self.table.setColumnWidth(self.COL_PICK,   170)
        self.table.setColumnWidth(self.COL_EXCL,   110)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(False)
        root.addWidget(self.table)

        self.summary_label = QtWidgets.QLabel()
        root.addWidget(self.summary_label)

        btn_row = QtWidgets.QHBoxLayout()
        self.add_sel_btn      = QtWidgets.QPushButton("Add From Selection")
        self.add_sel_btn.setObjectName("snapshotBtn")
        self.add_sel_btn.setToolTip(
            "Add the selected viewport control(s) to the list as a manual\n"
            "pair row.\n\n"
            "Select ONE control to add it as a source (fill its partner\n"
            "afterwards), or select TWO controls to add source + partner in\n"
            "one step (first selected = source, second = partner).\n\n"
            "Use this for controls the list filters out automatically, e.g.\n"
            "centre-named controls (hair, spine, ...) that do have a mirror."
        )
        self.refresh_btn      = QtWidgets.QPushButton("Refresh")
        self.clear_manual_btn = QtWidgets.QPushButton("Clear All Manual Pairs")
        self.save_btn         = QtWidgets.QPushButton("Save to Scene")
        self.save_btn.setObjectName("primaryBtn")
        self.close_btn        = QtWidgets.QPushButton("Close")
        btn_row.addWidget(self.add_sel_btn)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.clear_manual_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.save_btn)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

        self._flt_issues.toggled.connect(self._apply_filter)
        self._flt_all.toggled.connect(self._apply_filter)
        self._flt_manual.toggled.connect(self._apply_filter)
        self._flt_excluded.toggled.connect(self._apply_filter)
        self.add_sel_btn.clicked.connect(self._on_add_from_selection)
        self.refresh_btn.clicked.connect(self._on_refresh)
        self.clear_manual_btn.clicked.connect(self._on_clear_manual)
        self.save_btn.clicked.connect(self._on_save)
        self.close_btn.clicked.connect(self.close)
        self.table.currentItemChanged.connect(self._on_row_selected)

    # ------------------------------------------------------------------

    @staticmethod
    def _leaf(ctrl):
        return ctrl.split("|")[-1]

    def _refresh(self, reload=True):
        """Rebuild the table rows.

        reload=False keeps the current in-memory snapshot (with any
        collected-but-unsaved edits) instead of re-reading the scene store —
        used by "Add From Selection" so adding a row never discards edits
        typed into other rows.
        """
        if reload:
            self._snapshot = CharacterSnapshot.load_from_scene(self._prefix) or CharacterSnapshot()
            if self._snapshot.prefix == DEFAULT_PREFIX and self._prefix:
                self._snapshot.prefix = self._prefix

        left_token  = self._snapshot.left_token
        right_token = self._snapshot.right_token
        manual      = dict(self._snapshot.manual_pairs)
        excluded    = list(self._snapshot.excluded_controls)

        if self._prefix:
            scene_ctrls = _get_controls_for_prefix_in_scene(self._prefix)
        else:
            scene_ctrls = _get_all_nurbs_controls()

        # Combine scene-current controls with controls recorded in the snapshot
        # so a rig that's not currently referenced can still be edited.
        combined = list(scene_ctrls)
        scene_leaves = {self._leaf(c) for c in scene_ctrls}
        for snap_ctrl in self._snapshot.controls.keys():
            if self._leaf(snap_ctrl) not in scene_leaves:
                combined.append(snap_ctrl)

        # User-added entries that have since been saved as manual pairs or
        # excluded are now represented by their normal rows — drop them.
        for ua_leaf in list(self._user_added.keys()):
            if ua_leaf in manual or ua_leaf in excluded:
                del self._user_added[ua_leaf]

        rows = []
        seen = set()

        for ctrl in combined:
            leaf = self._leaf(ctrl)
            if leaf in seen:
                continue

            # Explicitly added by the user — render as an editable manual
            # row even if it would otherwise be auto-paired or filtered out.
            if leaf in self._user_added:
                ua = self._user_added[leaf]
                rows.append({
                    "status":      self.STATUS_MANUAL,
                    "source":      leaf,
                    "partner":     ua.get("partner", ""),
                    "source_full": ua.get("full") or ctrl,
                    "editable":    True,
                    "user_added":  True,
                })
                seen.add(leaf)
                continue

            if leaf in excluded:
                rows.append({
                    "status":      self.STATUS_EXCLUDED,
                    "source":      leaf,
                    "partner":     "",
                    "source_full": ctrl,
                    "editable":    False,
                })
                seen.add(leaf)
                continue

            if leaf in manual:
                rows.append({
                    "status":      self.STATUS_MANUAL,
                    "source":      leaf,
                    "partner":     manual[leaf],
                    "source_full": ctrl,
                    "editable":    True,
                })
                seen.add(leaf)
                seen.add(manual[leaf])
                continue

            if leaf in manual.values():
                seen.add(leaf)
                continue

            partner = self._snapshot.find_partner_in_scene(ctrl)
            if partner:
                p_leaf = self._leaf(partner)
                rows.append({
                    "status":      self.STATUS_AUTO_OK,
                    "source":      leaf,
                    "partner":     p_leaf,
                    "source_full": ctrl,
                    "editable":    False,
                })
                seen.add(leaf)
                seen.add(p_leaf)
            else:
                # Word-boundary side classification (configured tokens plus
                # the common conventions): only flag as unpaired if the
                # control is actually sided. Centre / unique controls
                # (e.g. ac_cn_jaw, spine, head) have no mirror partner by
                # design and are silently skipped — as are controls whose
                # names mark them as centre rig parts (root, spine, hair,
                # tail, ...) even when they carry a side-like token, since
                # those are usually asymmetric one-offs.
                base = leaf.split(":")[-1]
                if (_classify_side(base, left_token, right_token) != "middle"
                        and not _is_probable_center(base)):
                    rows.append({
                        "status":      self.STATUS_UNPAIRED,
                        "source":      leaf,
                        "partner":     "",
                        "source_full": ctrl,
                        "editable":    True,
                    })
                seen.add(leaf)

        # User-added controls that didn't appear in the scene/snapshot scan
        # at all (e.g. a control from outside this prefix) still get a row.
        for ua_leaf, ua in self._user_added.items():
            if ua_leaf in seen:
                continue
            rows.append({
                "status":      self.STATUS_MANUAL,
                "source":      ua_leaf,
                "partner":     ua.get("partner", ""),
                "source_full": ua.get("full", ua_leaf),
                "editable":    True,
                "user_added":  True,
            })
            seen.add(ua_leaf)

        self._rows_data = rows

        n_unpaired = sum(1 for r in rows if r["status"] == self.STATUS_UNPAIRED)
        n_manual   = sum(1 for r in rows if r["status"] == self.STATUS_MANUAL)
        n_auto     = sum(1 for r in rows if r["status"] == self.STATUS_AUTO_OK)
        n_excl     = sum(1 for r in rows if r["status"] == self.STATUS_EXCLUDED)

        if n_unpaired:
            self.info_label.setText(
                "<span style='color:#e06060;'><b>{} control{} need manual pairing.</b></span>  "
                "Auto: {} · Manual: {} · Excluded: {}".format(
                    n_unpaired, "s" if n_unpaired != 1 else "", n_auto, n_manual, n_excl
                )
            )
        else:
            self.info_label.setText(
                "<span style='color:#60c060;'><b>All controls paired ✔</b></span>  "
                "Auto: {} · Manual: {} · Excluded: {}".format(n_auto, n_manual, n_excl)
            )

        self._apply_filter()

    # ------------------------------------------------------------------

    def _visible_statuses(self):
        if self._flt_issues.isChecked():
            return {self.STATUS_UNPAIRED, self.STATUS_MANUAL}
        if self._flt_manual.isChecked():
            return {self.STATUS_MANUAL}
        if self._flt_excluded.isChecked():
            return {self.STATUS_EXCLUDED}
        return {self.STATUS_UNPAIRED, self.STATUS_MANUAL,
                self.STATUS_AUTO_OK, self.STATUS_EXCLUDED}

    def _apply_filter(self):
        visible = self._visible_statuses()
        self.table.setRowCount(0)
        for rd in self._rows_data:
            if rd["status"] in visible:
                self._insert_row(rd)
        n = self.table.rowCount()
        self.summary_label.setText("Showing {} row{}.".format(n, "s" if n != 1 else ""))

    def _insert_row(self, rd):
        row = self.table.rowCount()
        self.table.insertRow(row)
        # 36px rows leave room for the 26px cell buttons plus margins —
        # 30px rows clipped the buttons' bottom edge on Windows.
        self.table.setRowHeight(row, 36)
        bg = self._BG.get(rd["status"], QtGui.QColor(50, 50, 50))

        def _item(text, align=QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, editable=False):
            it = QtWidgets.QTableWidgetItem(text)
            it.setTextAlignment(align)
            it.setBackground(bg)
            if not editable:
                it.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable)
            return it

        badge_map = {
            self.STATUS_UNPAIRED: ("✗", "#e06060"),
            self.STATUS_MANUAL:   ("★", "#6090e0"),
            self.STATUS_AUTO_OK:  ("✔", "#60c060"),
            self.STATUS_EXCLUDED: ("○", "#888888"),
        }
        badge_txt, badge_col = badge_map.get(rd["status"], ("?", "#fff"))
        badge_item = _item(badge_txt, QtCore.Qt.AlignCenter)
        badge_item.setForeground(QtGui.QColor(badge_col))
        badge_item.setData(QtCore.Qt.UserRole, rd)
        self.table.setItem(row, self.COL_STATUS, badge_item)

        src_item = _item(rd["source"])
        src_item.setToolTip(rd.get("source_full", rd["source"]))
        self.table.setItem(row, self.COL_SOURCE, src_item)

        arr_item = _item("↔", QtCore.Qt.AlignCenter)
        self.table.setItem(row, self.COL_ARROW, arr_item)

        if rd["editable"]:
            le = QtWidgets.QLineEdit(rd["partner"])
            le.setPlaceholderText("Select in Maya, then click + Prt  (or type name)")
            le.setStyleSheet("background: #2a3a4a; border: 1px solid #4a6a8a;")
            le.textChanged.connect(lambda txt, r=rd: r.update({"partner": txt}))
            self.table.setCellWidget(row, self.COL_PARTNER, le)
        else:
            prt_item = _item(rd["partner"])
            if rd["status"] == self.STATUS_EXCLUDED:
                prt_item.setForeground(QtGui.QColor("#666"))
            self.table.setItem(row, self.COL_PARTNER, prt_item)

        # Compact stylesheet for inline cell buttons — overrides the dialog-wide
        # QPushButton padding (5px 14px) which clips small labels in narrow cells.
        # Height is constrained via the stylesheet only — mixing
        # setFixedHeight() with a QSS min-height made the effective button
        # box taller than the row and clipped it at the bottom.
        cell_btn_qss = (
            "QPushButton {"
            "  padding: 1px 6px; min-height: 24px; max-height: 24px;"
            "  min-width: 0px; font-size: 11px;"
            "}"
        )

        if rd["editable"]:
            pick_w   = QtWidgets.QWidget()
            pick_lay = QtWidgets.QHBoxLayout(pick_w)
            pick_lay.setContentsMargins(2, 2, 2, 2)
            pick_lay.setSpacing(4)
            btn_src = QtWidgets.QPushButton("+ Src")
            btn_prt = QtWidgets.QPushButton("+ Prt")
            for b in (btn_src, btn_prt):
                b.setStyleSheet(cell_btn_qss)
                b.setMinimumWidth(72)
                b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            pick_lay.addWidget(btn_src)
            pick_lay.addWidget(btn_prt)
            btn_src.clicked.connect(lambda _c=False, r=row: self._pick_from_selection(r, True))
            btn_prt.clicked.connect(lambda _c=False, r=row: self._pick_from_selection(r, False))
            self.table.setCellWidget(row, self.COL_PICK, pick_w)

        excl_w   = QtWidgets.QWidget()
        excl_lay = QtWidgets.QHBoxLayout(excl_w)
        excl_lay.setContentsMargins(2, 2, 2, 2)
        if rd["status"] == self.STATUS_EXCLUDED:
            btn = QtWidgets.QPushButton("Un-Excl")
            btn.clicked.connect(lambda _c=False, leaf=rd["source"]: self._toggle_excluded(leaf, False))
        else:
            btn = QtWidgets.QPushButton("Exclude")
            btn.clicked.connect(lambda _c=False, leaf=rd["source"]: self._toggle_excluded(leaf, True))
        btn.setStyleSheet(cell_btn_qss)
        btn.setMinimumWidth(96)
        btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        excl_lay.addWidget(btn)
        self.table.setCellWidget(row, self.COL_EXCL, excl_w)

    # ------------------------------------------------------------------

    def _on_row_selected(self, current, previous):
        if not self._auto_select_chk.isChecked() or current is None:
            return
        row = current.row()
        badge_item = self.table.item(row, self.COL_STATUS)
        if badge_item is None:
            return
        rd = badge_item.data(QtCore.Qt.UserRole)
        if rd is None:
            return
        to_select = []
        full = rd.get("source_full", rd.get("source", ""))
        if full and cmds.objExists(full):
            to_select.append(full)
        elif rd.get("source") and cmds.objExists(rd["source"]):
            to_select.append(rd["source"])
        partner = rd.get("partner", "").strip()
        if partner and cmds.objExists(partner):
            to_select.append(partner)
        if to_select:
            cmds.select(to_select, replace=True)

    def _pick_from_selection(self, table_row, pick_source):
        sel = cmds.ls(selection=True, long=False) or []
        if not sel:
            om.MGlobal.displayWarning(
                "[{}] Nothing selected in Maya. "
                "Select a control in the viewport first.".format(TOOL_NAME)
            )
            return
        picked = sel[0].split("|")[-1]
        badge_item = self.table.item(table_row, self.COL_STATUS)
        if badge_item is None:
            return
        rd = badge_item.data(QtCore.Qt.UserRole)
        if rd is None:
            return
        if pick_source:
            rd["source"] = picked
            it = self.table.item(table_row, self.COL_SOURCE)
            if it:
                it.setText(picked)
        else:
            rd["partner"] = picked
            w = self.table.cellWidget(table_row, self.COL_PARTNER)
            if isinstance(w, QtWidgets.QLineEdit):
                w.setText(picked)

    def _toggle_excluded(self, leaf, exclude):
        self._collect_pending_edits()
        self._snapshot.set_excluded(leaf, exclude)
        if exclude:
            self._snapshot.remove_manual_pair(leaf)
        self._snapshot.save_to_scene()
        self._refresh()

    def _collect_pending_edits(self):
        new_manual = {}
        visible_sources = set()
        for row in range(self.table.rowCount()):
            badge_item = self.table.item(row, self.COL_STATUS)
            if badge_item is None:
                continue
            rd = badge_item.data(QtCore.Qt.UserRole)
            if rd is None or not rd.get("editable"):
                continue
            source = rd.get("source", "").strip()
            if not source:
                continue
            partner = ""
            w = self.table.cellWidget(row, self.COL_PARTNER)
            if isinstance(w, QtWidgets.QLineEdit):
                partner = w.text().strip()
            else:
                partner = rd.get("partner", "").strip()
            visible_sources.add(source)
            if rd.get("user_added") and source in self._user_added:
                self._user_added[source]["partner"] = partner
            if partner:
                new_manual[source] = partner
        for src in list(self._snapshot.manual_pairs.keys()):
            if src in visible_sources:
                del self._snapshot.manual_pairs[src]
        self._snapshot.manual_pairs.update(new_manual)

    def _validate_manual_pairs(self):
        """Drop manual pairs whose controls can't be resolved in the scene.

        Only runs when the rig is actually loaded (otherwise editing snapshot
        data for an un-referenced rig would wipe valid pairs). Returns a list
        of human-readable problems that were removed.
        """
        if self._prefix:
            rig_in_scene = bool(_get_controls_for_prefix_in_scene(self._prefix))
        else:
            rig_in_scene = bool(_get_all_nurbs_controls())
        if not rig_in_scene:
            return []
        problems = []
        for src, prt in list(self._snapshot.manual_pairs.items()):
            src_ok = self._snapshot._resolve_to_scene(src) is not None
            prt_ok = self._snapshot._resolve_to_scene(prt) is not None
            if src_ok and prt_ok:
                continue
            missing = []
            if not src_ok:
                missing.append("source '{}'".format(src))
            if not prt_ok:
                missing.append("partner '{}'".format(prt))
            problems.append("{} ↔ {}  ({} not found)".format(
                src, prt, " and ".join(missing)))
            del self._snapshot.manual_pairs[src]
        return problems

    def _on_save(self):
        self._collect_pending_edits()
        problems = self._validate_manual_pairs()
        self._snapshot.save_to_scene()
        if problems:
            sample = problems[:12]
            extra  = len(problems) - len(sample)
            detail = "\n".join("  • {}".format(p) for p in sample)
            if extra > 0:
                detail += "\n  … and {} more".format(extra)
            QtWidgets.QMessageBox.warning(
                self, "Saved — Some Pairs Rejected",
                "{} manual pair{} saved.\n\n"
                "{} entr{} could NOT be validated against the scene and "
                "{} not saved:\n\n{}\n\n"
                "Check spelling / namespace and try again.".format(
                    len(self._snapshot.manual_pairs),
                    "s" if len(self._snapshot.manual_pairs) != 1 else "",
                    len(problems), "ies" if len(problems) != 1 else "y",
                    "were" if len(problems) != 1 else "was",
                    detail,
                )
            )
        else:
            QtWidgets.QMessageBox.information(
                self, "Saved",
                "{} manual pair{} saved to scene.".format(
                    len(self._snapshot.manual_pairs),
                    "s" if len(self._snapshot.manual_pairs) != 1 else "",
                )
            )
        self._refresh()

    def _on_add_from_selection(self):
        """Add the selected viewport control(s) to the list as a manual row.

        One selected control becomes a source row with an empty partner;
        two selected controls become a pre-filled source + partner pair
        (first selected = source). The row is editable like any other and
        is persisted by "Save to Scene".
        """
        sel = cmds.ls(selection=True, long=True) or []
        if not sel:
            QtWidgets.QMessageBox.information(
                self, "Nothing Selected",
                "Select a control in the Maya viewport first.\n\n"
                "Tip: select the control AND its mirror match together to "
                "add them as a ready-made pair (first selected = source)."
            )
            return

        src      = sel[0]
        src_leaf = self._leaf(src)
        prt_leaf = self._leaf(sel[1]) if len(sel) > 1 else ""
        if prt_leaf == src_leaf:
            prt_leaf = ""
        if len(sel) > 2:
            om.MGlobal.displayWarning(
                "[{}] {} controls selected — using the first two as "
                "source / partner.".format(TOOL_NAME, len(sel))
            )

        if self._snapshot.is_excluded(src):
            QtWidgets.QMessageBox.warning(
                self, "Control Is Excluded",
                "'{}' is currently excluded from mirroring.\n"
                "Un-exclude it first (see the Excluded view).".format(src_leaf)
            )
            return

        # Keep anything typed into other rows, then register the new entry.
        self._collect_pending_edits()
        entry = self._user_added.setdefault(src_leaf, {"full": src, "partner": ""})
        entry["full"] = src
        if prt_leaf:
            entry["partner"] = prt_leaf

        self._refresh(reload=False)
        if self._flt_excluded.isChecked():
            # Make sure the new row's view is active so the user sees it.
            self._flt_issues.setChecked(True)
        self._focus_source_row(src_leaf)
        om.MGlobal.displayInfo(
            "[{}] Added '{}'{} — click Save to Scene to store the pair.".format(
                TOOL_NAME, src_leaf,
                " ↔ '{}'".format(prt_leaf) if prt_leaf else ""
            )
        )

    def _focus_source_row(self, source_leaf):
        """Select and scroll to the table row whose source is *source_leaf*."""
        for row in range(self.table.rowCount()):
            badge_item = self.table.item(row, self.COL_STATUS)
            if badge_item is None:
                continue
            rd = badge_item.data(QtCore.Qt.UserRole)
            if rd and rd.get("source") == source_leaf:
                self.table.setCurrentCell(row, self.COL_SOURCE)
                self.table.scrollToItem(
                    self.table.item(row, self.COL_SOURCE),
                    QtWidgets.QAbstractItemView.PositionAtCenter,
                )
                return

    def _on_refresh(self):
        self._refresh()

    def _on_clear_manual(self):
        result = QtWidgets.QMessageBox.question(
            self, "Clear Manual Pairs",
            "Remove ALL manual pair assignments?\n"
            "(Exclusions are not affected. Auto-matched pairs still work.)",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
        )
        if result == QtWidgets.QMessageBox.Yes:
            self._snapshot.manual_pairs.clear()
            self._snapshot.save_to_scene()
            self._refresh()


# ---------------------------------------------------------------------------
# RenamePrefixDialog — search/replace prefix on a stored snapshot
# ---------------------------------------------------------------------------

class RenamePrefixDialog(QtWidgets.QDialog):
    """
    Prompt the user for a new prefix and rewrite every reference inside a
    stored snapshot. Mirrors Studio Library's pose prefix search/replace.
    """

    def __init__(self, current_prefix, parent=None, title=None, message=None):
        super().__init__(parent or maya_main_window())
        self.current_prefix = current_prefix
        self._title   = title or "Update / Replace Prefix"
        self._message = message or (
            "Use this when the same rig is referenced in another scene under "
            "a different namespace prefix. Every stored control name, manual "
            "pair, and excluded entry will be rewritten to use the new prefix."
        )
        self.setWindowTitle(self._title)
        self.setStyleSheet(DARK_STYLESHEET)
        self.setMinimumWidth(460)
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        info = QtWidgets.QLabel(
            "<b>{}</b><br>"
            "<span style='color:#999;font-size:11px;'>{}</span>".format(
                self._title, self._message)
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QtWidgets.QFormLayout()
        form.setSpacing(6)

        self.current_le = QtWidgets.QLineEdit(self.current_prefix)
        self.current_le.setReadOnly(True)
        self.current_le.setStyleSheet("color: #888;")
        form.addRow("Current Prefix:", self.current_le)

        self.new_le = QtWidgets.QLineEdit()
        self.new_le.setPlaceholderText("e.g. Chris_anim_v02")
        form.addRow("New Prefix:", self.new_le)

        # Helpful hint: list scene namespaces
        hint_row = QtWidgets.QHBoxLayout()
        self.suggest_cb = QtWidgets.QComboBox()
        self.suggest_cb.addItem("(detect from scene…)")
        self._populate_suggestions()
        self.suggest_cb.currentTextChanged.connect(self._on_suggestion_chosen)
        hint_row.addWidget(QtWidgets.QLabel("Scene namespaces:"))
        hint_row.addWidget(self.suggest_cb, 1)
        layout.addLayout(form)
        layout.addLayout(hint_row)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        layout.addWidget(sep)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self.ok_btn     = QtWidgets.QPushButton("Apply")
        self.ok_btn.setObjectName("primaryBtn")
        self.cancel_btn = QtWidgets.QPushButton("Cancel")
        btn_row.addWidget(self.ok_btn)
        btn_row.addWidget(self.cancel_btn)
        layout.addLayout(btn_row)

        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)
        self.new_le.returnPressed.connect(self.accept)

    def _populate_suggestions(self):
        try:
            ns_list = cmds.namespaceInfo(listOnlyNamespaces=True, recurse=True) or []
        except Exception:
            ns_list = []
        for ns in sorted(ns_list):
            if ns in ("UI", "shared"):
                continue
            self.suggest_cb.addItem(ns)

    def _on_suggestion_chosen(self, text):
        if text and not text.startswith("("):
            self.new_le.setText(text)

    def get_new_prefix(self):
        return self.new_le.text().strip() or DEFAULT_PREFIX


# ---------------------------------------------------------------------------
# CharacterSnapshotManager — main window
# ---------------------------------------------------------------------------

class CharacterSnapshotManager(QtWidgets.QDialog):
    """
    Independent main window for the Character Snapshot tool.

    Lists every stored character snapshot, lets the user create new ones from
    the current selection, edit metadata, run manual-pair editing, export to
    JSON, import from JSON, rename prefixes, and delete snapshots.
    """

    dlg_instance              = None
    manual_pair_editor_instance = None

    @classmethod
    def show_dialog(cls):
        if not cls.dlg_instance:
            cls.dlg_instance = cls()
        if cls.dlg_instance.isHidden():
            cls.dlg_instance.show()
        else:
            cls.dlg_instance.raise_()
            cls.dlg_instance.activateWindow()
        cls.dlg_instance._refresh_list()

    def __init__(self, parent=None):
        # Resolve the Maya main window lazily — evaluating it in the default
        # argument runs at import time and crashes when the UI isn't up yet.
        super().__init__(parent or maya_main_window())
        self.setWindowTitle("{} v{}".format(TOOL_NAME, TOOL_VERSION))
        flags = self.windowFlags()
        flags ^= QtCore.Qt.WindowMinimizeButtonHint
        flags ^= QtCore.Qt.WindowMaximizeButtonHint
        self.setWindowFlags(flags)

        # Keep the minimized title bar at the bottom of the screen instead of
        # floating over Maya (ATK toolbar helper; absent when standalone).
        try:
            from atk_toolbar.atk_window import watch_window
            watch_window(self)
        except Exception:
            pass

        self.setStyleSheet(DARK_STYLESHEET)
        self.setMinimumSize(820, 560)
        self.resize(900, 640)

        self._current_prefix = None

        self._create_menus()
        self._build_ui()
        self._wire()
        self._refresh_list()

    # ------------------------------------------------------------------
    # Menu bar
    # ------------------------------------------------------------------

    def _create_menus(self):
        self.menu_bar = QtWidgets.QMenuBar(self)

        file_menu = self.menu_bar.addMenu("File")
        new_act = QtGui.QAction("New Snapshot from Selection…", self)
        new_act.triggered.connect(self.create_snapshot)
        file_menu.addAction(new_act)
        file_menu.addSeparator()

        imp_act = QtGui.QAction("Import Snapshot from JSON…", self)
        imp_act.triggered.connect(self.import_snapshot)
        file_menu.addAction(imp_act)

        exp_act = QtGui.QAction("Export Selected to JSON…", self)
        exp_act.triggered.connect(self.export_selected)
        file_menu.addAction(exp_act)

        file_menu.addSeparator()
        del_act = QtGui.QAction("Delete Selected Snapshot", self)
        del_act.triggered.connect(self.delete_selected)
        file_menu.addAction(del_act)

        edit_menu = self.menu_bar.addMenu("Edit")

        ren_act = QtGui.QAction("Update / Replace Prefix…", self)
        ren_act.triggered.connect(self.rename_selected_prefix)
        edit_menu.addAction(ren_act)

        manual_act = QtGui.QAction("Manual Pair Editor…", self)
        manual_act.triggered.connect(self.open_manual_pairs)
        edit_menu.addAction(manual_act)

        edit_menu.addSeparator()
        select_act = QtGui.QAction("Select Rig Controls in Maya", self)
        select_act.triggered.connect(self.select_controls_in_scene)
        edit_menu.addAction(select_act)

        help_menu = self.menu_bar.addMenu("Help")
        howto_act = QtGui.QAction("How To Use…", self)
        howto_act.triggered.connect(self.show_help)
        help_menu.addAction(howto_act)
        about_act = QtGui.QAction("About {}".format(TOOL_NAME), self)
        about_act.triggered.connect(self.show_about)
        help_menu.addAction(about_act)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)
        root.setMenuBar(self.menu_bar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        # ---- Left: snapshot list + list-level buttons ----
        left = QtWidgets.QWidget()
        left_lay = QtWidgets.QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)

        # ---- Naming Convention group — used for NEW snapshots ----
        # The user must specify the rig's left/right tokens before clicking
        # "New from Selection" so the snapshot can correctly classify each
        # control. Controls that contain neither token are treated as unique
        # (middle) and require no mirror partner.
        naming_grp = QtWidgets.QGroupBox("Naming Convention  (used for new snapshots)")
        naming_grp.setStyleSheet(
            "QGroupBox { border-color: #6a5a8a; }"
            "QGroupBox::title { color: #c0a0e0; background-color: #3a2f4a; }"
        )
        naming_form = QtWidgets.QFormLayout(naming_grp)
        naming_form.setLabelAlignment(QtCore.Qt.AlignRight)
        naming_form.setSpacing(4)

        self.new_left_token_le  = QtWidgets.QLineEdit("lf")
        self.new_left_token_le.setPlaceholderText("lf")
        self.new_left_token_le.setToolTip(
            "Left-side naming token used in this rig's control names.\n"
            "Example: 'lf' matches ac_lf_handIK, ac_lf_footIK, …\n"
            "Common alternatives: L, l, left, _L_"
        )
        self.new_right_token_le = QtWidgets.QLineEdit("rt")
        self.new_right_token_le.setPlaceholderText("rt")
        self.new_right_token_le.setToolTip(
            "Right-side naming token used in this rig's control names.\n"
            "Example: 'rt' matches ac_rt_handIK, ac_rt_footIK, …\n"
            "Common alternatives: R, r, right, _R_"
        )
        self.new_mirror_axis_cb = QtWidgets.QComboBox()
        self.new_mirror_axis_cb.addItems(["X", "Y", "Z"])
        self.new_mirror_axis_cb.setToolTip(
            "World axis across which the rig is mirrored.\n"
            "Most bipedal rigs mirror across X."
        )

        token_row = QtWidgets.QHBoxLayout()
        token_row.setSpacing(4)
        token_row.addWidget(QtWidgets.QLabel("Left:"))
        token_row.addWidget(self.new_left_token_le)
        token_row.addWidget(QtWidgets.QLabel("Right:"))
        token_row.addWidget(self.new_right_token_le)
        token_row.addWidget(QtWidgets.QLabel("Axis:"))
        token_row.addWidget(self.new_mirror_axis_cb)
        naming_form.addRow(token_row)

        hint = QtWidgets.QLabel(
            "<span style='color:#888;font-size:10px;'>"
            "Set these <b>before</b> clicking <i>New from Selection</i>. "
            "Controls without either token are treated as unique and need "
            "no mirror partner."
            "</span>"
        )
        hint.setWordWrap(True)
        naming_form.addRow(hint)

        left_lay.addWidget(naming_grp)

        list_header = QtWidgets.QLabel("<b>Stored Character Snapshots</b>")
        left_lay.addWidget(list_header)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setAlternatingRowColors(True)
        left_lay.addWidget(self.list_widget, 1)

        list_btn_row = QtWidgets.QHBoxLayout()
        self.new_btn     = QtWidgets.QPushButton("New from Selection")
        self.new_btn.setObjectName("snapshotBtn")
        self.new_btn.setToolTip(
            "Capture a new Character Snapshot of the rig under the\n"
            "current selection (pose the rig at its default pose first)."
        )
        self.refresh_btn = QtWidgets.QPushButton("Refresh")
        self.refresh_btn.setToolTip("Re-read the stored snapshots from the scene.")
        list_btn_row.addWidget(self.new_btn)
        list_btn_row.addWidget(self.refresh_btn)
        left_lay.addLayout(list_btn_row)

        list_btn_row2 = QtWidgets.QHBoxLayout()
        self.import_btn = QtWidgets.QPushButton("Import JSON…")
        self.import_btn.setToolTip(
            "Import a rig snapshot from a .json file.\n"
            "If the stored prefix doesn't match this scene you will be\n"
            "prompted to remap it to the rig's namespace here."
        )
        self.export_btn = QtWidgets.QPushButton("Export JSON…")
        self.export_btn.setToolTip(
            "Save the selected rig snapshot as a .json file so it can be\n"
            "reused in other scenes or shared with other animators."
        )
        list_btn_row2.addWidget(self.import_btn)
        list_btn_row2.addWidget(self.export_btn)
        left_lay.addLayout(list_btn_row2)

        # Delete stays menu-only to avoid one-click accidental deletes.
        menu_hint = QtWidgets.QLabel(
            "<span style='color:#777;font-size:10px;'>"
            "Delete Snapshot is in the <b>File</b> menu."
            "</span>"
        )
        menu_hint.setWordWrap(True)
        left_lay.addWidget(menu_hint)

        splitter.addWidget(left)

        # ---- Right: detail panel for the selected snapshot ----
        right = QtWidgets.QWidget()
        right_lay = QtWidgets.QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(6)

        # Metadata group
        meta_grp = QtWidgets.QGroupBox("Snapshot Details")
        meta_grp.setStyleSheet(
            "QGroupBox { border-color: #4a6a9a; }"
            "QGroupBox::title { color: #8ab4f8; background-color: #2f3a4a; }"
        )
        meta_form = QtWidgets.QFormLayout(meta_grp)
        meta_form.setLabelAlignment(QtCore.Qt.AlignRight)
        meta_form.setSpacing(6)

        self.prefix_le      = QtWidgets.QLineEdit()
        self.prefix_le.setReadOnly(True)
        self.prefix_le.setToolTip("Namespace prefix used as the unique key for this snapshot.")
        self.prefix_le.setStyleSheet("color:#aaa;")

        self.rig_name_le    = QtWidgets.QLineEdit()
        self.rig_name_le.setPlaceholderText("e.g. Chris")

        self.description_te = QtWidgets.QPlainTextEdit()
        self.description_te.setMaximumHeight(80)
        self.description_te.setPlaceholderText("Optional notes about this rig…")

        self.left_token_le  = QtWidgets.QLineEdit()
        self.left_token_le.setPlaceholderText("lf")
        self.right_token_le = QtWidgets.QLineEdit()
        self.right_token_le.setPlaceholderText("rt")
        self.mirror_axis_cb = QtWidgets.QComboBox()
        self.mirror_axis_cb.addItems(["X", "Y", "Z"])

        token_row = QtWidgets.QHBoxLayout()
        token_row.addWidget(QtWidgets.QLabel("Left:"))
        token_row.addWidget(self.left_token_le)
        token_row.addWidget(QtWidgets.QLabel("Right:"))
        token_row.addWidget(self.right_token_le)
        token_row.addWidget(QtWidgets.QLabel("Axis:"))
        token_row.addWidget(self.mirror_axis_cb)

        meta_form.addRow("Prefix:",      self.prefix_le)
        meta_form.addRow("Rig Name:",    self.rig_name_le)
        meta_form.addRow("Description:", self.description_te)
        meta_form.addRow("Mirror:",      token_row)

        meta_btn_row = QtWidgets.QHBoxLayout()
        self.save_meta_btn = QtWidgets.QPushButton("Save Details")
        self.save_meta_btn.setObjectName("primaryBtn")
        meta_btn_row.addWidget(self.save_meta_btn)
        meta_btn_row.addStretch()
        meta_form.addRow("", meta_btn_row)
        right_lay.addWidget(meta_grp)

        # Stats / actions group
        stats_grp = QtWidgets.QGroupBox("Rig Contents")
        stats_grp.setStyleSheet(
            "QGroupBox { border-color: #4a6a4a; }"
            "QGroupBox::title { color: #90c890; background-color: #2f3a2f; }"
        )
        stats_lay = QtWidgets.QVBoxLayout(stats_grp)

        self.stats_label = QtWidgets.QLabel()
        self.stats_label.setWordWrap(True)
        stats_lay.addWidget(self.stats_label)

        actions_row = QtWidgets.QHBoxLayout()
        self.manual_btn = QtWidgets.QPushButton("Manual Pair Editor")
        self.manual_btn.setObjectName("snapshotBtn")
        self.select_btn = QtWidgets.QPushButton("Select Rig Controls in Scene")
        self.resnap_btn = QtWidgets.QPushButton("Re-Snapshot")
        self.resnap_btn.setToolTip(
            "Re-capture this rig at its current pose, preserving manual\n"
            "pairs, exclusions, rule overrides and metadata."
        )
        actions_row.addWidget(self.manual_btn)
        actions_row.addWidget(self.select_btn)
        actions_row.addWidget(self.resnap_btn)
        actions_row.addStretch()
        stats_lay.addLayout(actions_row)

        right_lay.addWidget(stats_grp, 1)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 600])

        # Status bar
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setStyleSheet("color: #888; font-size: 10px;")
        root.addWidget(self.status_label)

        self._set_detail_enabled(False)

    def _wire(self):
        self.list_widget.currentItemChanged.connect(self._on_list_selection)
        self.new_btn.clicked.connect(self.create_snapshot)
        self.refresh_btn.clicked.connect(self._refresh_list)
        self.import_btn.clicked.connect(self.import_snapshot)
        self.export_btn.clicked.connect(self.export_selected)
        self.save_meta_btn.clicked.connect(self._save_details)
        self.manual_btn.clicked.connect(self.open_manual_pairs)
        self.select_btn.clicked.connect(self.select_controls_in_scene)
        self.resnap_btn.clicked.connect(self.resnap_selected)

    # ------------------------------------------------------------------
    # List management
    # ------------------------------------------------------------------

    def _refresh_list(self):
        prev = self._current_prefix
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        prefixes = list_prefixes()
        for pfx in prefixes:
            snap = CharacterSnapshot.load_from_scene(pfx)
            n_ctrls = snap.control_count() if snap else 0
            n_pairs = snap.pair_count()    if snap else 0
            label   = pfx if pfx != DEFAULT_PREFIX else "(no namespace)"
            text = "{}     {} controls · {} pairs".format(label, n_ctrls, n_pairs)
            it = QtWidgets.QListWidgetItem(text)
            it.setData(QtCore.Qt.UserRole, pfx)
            if snap and snap.rig_name:
                it.setToolTip("{} — {}".format(snap.rig_name, snap.description or "no description"))
            self.list_widget.addItem(it)

        if not prefixes:
            placeholder = QtWidgets.QListWidgetItem("  No snapshots stored yet.")
            placeholder.setFlags(QtCore.Qt.NoItemFlags)
            self.list_widget.addItem(placeholder)

        self.list_widget.blockSignals(False)

        # Restore previous selection if still present
        if prev:
            for i in range(self.list_widget.count()):
                if self.list_widget.item(i).data(QtCore.Qt.UserRole) == prev:
                    self.list_widget.setCurrentRow(i)
                    break

        if self.list_widget.currentItem() is None and self.list_widget.count():
            first = self.list_widget.item(0)
            if first.flags() & QtCore.Qt.ItemIsEnabled:
                self.list_widget.setCurrentRow(0)

        self.status_label.setText("{} snapshot{} stored.".format(
            len(prefixes), "s" if len(prefixes) != 1 else ""))

    def _on_list_selection(self, current, previous):
        if current is None:
            self._current_prefix = None
            self._set_detail_enabled(False)
            return
        prefix = current.data(QtCore.Qt.UserRole)
        if prefix is None:
            return
        self._current_prefix = prefix
        self._load_details_into_panel(prefix)
        self._set_detail_enabled(True)

    def _set_detail_enabled(self, enabled):
        for w in (self.rig_name_le, self.description_te,
                  self.left_token_le, self.right_token_le, self.mirror_axis_cb,
                  self.save_meta_btn, self.manual_btn,
                  self.select_btn, self.resnap_btn, self.export_btn):
            w.setEnabled(enabled)
        if not enabled:
            self.prefix_le.setText("")
            self.rig_name_le.setText("")
            self.description_te.setPlainText("")
            self.left_token_le.setText("")
            self.right_token_le.setText("")
            self.stats_label.setText("")

    def _load_details_into_panel(self, prefix):
        snap = load_snapshot(prefix)
        if snap is None:
            self._set_detail_enabled(False)
            return
        self.prefix_le.setText(prefix if prefix != DEFAULT_PREFIX else "(no namespace)")
        self.rig_name_le.setText(snap.rig_name or "")
        self.description_te.setPlainText(snap.description or "")
        self.left_token_le.setText(snap.left_token or "lf")
        self.right_token_le.setText(snap.right_token or "rt")
        idx = self.mirror_axis_cb.findText(snap.mirror_axis or "X")
        self.mirror_axis_cb.setCurrentIndex(idx if idx >= 0 else 0)

        # Sync the left-panel "Naming Convention" inputs so the user can
        # re-snapshot or create a sibling snapshot using the same tokens
        # without having to retype them.
        self.new_left_token_le.setText(snap.left_token or "lf")
        self.new_right_token_le.setText(snap.right_token or "rt")
        nidx = self.new_mirror_axis_cb.findText(snap.mirror_axis or "X")
        self.new_mirror_axis_cb.setCurrentIndex(nidx if nidx >= 0 else 0)

        n_ctrls   = snap.control_count()
        n_pairs   = snap.pair_count()
        n_manual  = len(snap.manual_pairs)
        n_excl    = len(snap.excluded_controls)
        scene_cnt = len(_get_controls_for_prefix_in_scene(prefix)) if prefix != DEFAULT_PREFIX else 0
        match_pct = 0
        if n_ctrls and scene_cnt:
            in_scene = sum(1 for c in snap.controls if cmds.objExists(c) or
                           cmds.objExists(c.split("|")[-1]))
            match_pct = int(100 * in_scene / n_ctrls) if n_ctrls else 0

        text = (
            "<table cellpadding='2'>"
            "<tr><td><b>Controls:</b></td><td>{}</td></tr>"
            "<tr><td><b>Auto pairs:</b></td><td>{}</td></tr>"
            "<tr><td><b>Manual pairs:</b></td><td>{}</td></tr>"
            "<tr><td><b>Excluded:</b></td><td>{}</td></tr>"
            "<tr><td><b>Created:</b></td><td>{}</td></tr>"
            "<tr><td><b>Modified:</b></td><td>{}</td></tr>"
            "<tr><td><b>Scene match:</b></td><td>{} controls present in scene "
            "({}%)</td></tr>"
            "</table>"
        ).format(
            n_ctrls, n_pairs, n_manual, n_excl,
            snap.created, snap.modified,
            scene_cnt, match_pct,
        )
        self.stats_label.setText(text)

    # ------------------------------------------------------------------
    # Snapshot creation / re-snapshot
    # ------------------------------------------------------------------

    def create_snapshot(self):
        sel = cmds.ls(selection=True, long=True)
        if sel:
            prefix    = _detect_prefix(sel[0])
            ctrl_list = _get_controls_for_prefix_in_scene(prefix)
            if not ctrl_list:
                ctrl_list = sel
        else:
            QtWidgets.QMessageBox.warning(
                self, "Nothing Selected",
                "Select at least one control on the rig you want to snapshot, "
                "then try again.\n\n"
                "Tip: selecting any single controller is enough — every other "
                "control sharing the same namespace will be auto-included."
            )
            return

        rig_name = ""
        if prefix != DEFAULT_PREFIX:
            rig_name = prefix.split(":")[-1]

        # Tokens / mirror axis specified by the user in the Naming Convention
        # group at the top of the left panel. These drive auto-pairing for
        # NEW snapshots; existing snapshots keep their previously-stored values
        # unless the user opts to override.
        ui_left  = self.new_left_token_le.text().strip()  or "lf"
        ui_right = self.new_right_token_le.text().strip() or "rt"
        ui_axis  = self.new_mirror_axis_cb.currentText()  or "X"

        existing = load_snapshot(prefix)
        if existing is not None:
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Snapshot Exists")
            box.setText(
                "A snapshot already exists for '{}' with {} controls.\n\n"
                "Replace      —  capture fresh, using the Naming Convention "
                "tokens currently set in the UI ({} / {} / {}).\n"
                "Keep Tokens  —  capture fresh, but preserve the existing "
                "snapshot's tokens ({} / {} / {}).\n"
                "Cancel       —  do nothing.".format(
                    prefix, existing.control_count(),
                    ui_left, ui_right, ui_axis,
                    existing.left_token, existing.right_token, existing.mirror_axis,
                )
            )
            replace_btn = box.addButton("Replace (use UI tokens)",
                                        QtWidgets.QMessageBox.AcceptRole)
            keep_btn    = box.addButton("Keep Tokens",
                                        QtWidgets.QMessageBox.ActionRole)
            cancel_btn  = box.addButton("Cancel",
                                        QtWidgets.QMessageBox.RejectRole)
            box.setDefaultButton(replace_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked is cancel_btn:
                return

            # Preserve metadata that doesn't depend on naming tokens
            rig_name      = existing.rig_name    or rig_name
            description   = existing.description
            manual_pairs  = dict(existing.manual_pairs)
            excluded      = list(existing.excluded_controls)

            if clicked is keep_btn:
                left_token  = existing.left_token
                right_token = existing.right_token
                mirror_axis = existing.mirror_axis
            else:
                left_token, right_token, mirror_axis = ui_left, ui_right, ui_axis
        else:
            description    = ""
            left_token     = ui_left
            right_token    = ui_right
            mirror_axis    = ui_axis
            manual_pairs   = {}
            excluded       = []

        snap = CharacterSnapshot.build(
            ctrl_list, prefix=prefix, rig_name=rig_name,
            description=description, left_token=left_token,
            right_token=right_token, mirror_axis=mirror_axis,
        )
        snap.manual_pairs      = manual_pairs
        snap.excluded_controls = excluded
        snap.save_to_scene()

        self._refresh_list()
        # Select the newly created prefix
        for i in range(self.list_widget.count()):
            if self.list_widget.item(i).data(QtCore.Qt.UserRole) == prefix:
                self.list_widget.setCurrentRow(i)
                break

        # Pairing report
        unique_pairs, unpaired = snap.analyse_pairing()
        if not unpaired:
            QtWidgets.QMessageBox.information(
                self, "Snapshot Created",
                "✔  '{}' captured: {} controls, {} pairs.".format(
                    prefix, snap.control_count(), unique_pairs
                )
            )
        else:
            sample  = unpaired[:10]
            surplus = len(unpaired) - len(sample)
            names   = "\n".join("  • {}".format(n) for n in sample)
            if surplus > 0:
                names += "\n  … and {} more".format(surplus)
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Snapshot — Unpaired Controls")
            box.setText(
                "'{}' captured ({} controls, {} pairs).\n\n"
                "⚠  {} control{} could not be auto-paired:\n\n{}\n\n"
                "Open the Manual Pair Editor now?".format(
                    prefix, snap.control_count(), unique_pairs,
                    len(unpaired), "s" if len(unpaired) != 1 else "", names
                )
            )
            yes_btn = box.addButton("Open Manual Pairs", QtWidgets.QMessageBox.AcceptRole)
            no_btn  = box.addButton("Dismiss",           QtWidgets.QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is yes_btn:
                self.open_manual_pairs()

    def resnap_selected(self):
        prefix = self._current_prefix
        if not prefix:
            return
        existing = load_snapshot(prefix)
        if existing is None:
            return
        ctrl_list = _get_controls_for_prefix_in_scene(prefix)
        if not ctrl_list:
            QtWidgets.QMessageBox.warning(
                self, "No Controls in Scene",
                "No controls with the prefix '{}' are currently in the scene.\n"
                "Reference the rig into your scene first, then try again.".format(prefix)
            )
            return
        snap = CharacterSnapshot.build(
            ctrl_list, prefix=prefix, rig_name=existing.rig_name,
            description=existing.description, left_token=existing.left_token,
            right_token=existing.right_token, mirror_axis=existing.mirror_axis,
        )
        snap.manual_pairs      = dict(existing.manual_pairs)
        snap.excluded_controls = list(existing.excluded_controls)
        snap.categories        = dict(existing.categories)
        snap.metadata          = dict(existing.metadata)
        snap.created           = existing.created
        snap.save_to_scene()
        self._refresh_list()
        QtWidgets.QMessageBox.information(
            self, "Re-Snapshot Complete",
            "Re-captured '{}' — {} controls.".format(prefix, snap.control_count())
        )

    # ------------------------------------------------------------------
    # Save metadata / rename / delete / import / export
    # ------------------------------------------------------------------

    def _save_details(self):
        prefix = self._current_prefix
        if not prefix:
            return
        snap = load_snapshot(prefix)
        if snap is None:
            return
        snap.rig_name    = self.rig_name_le.text().strip()
        snap.description = self.description_te.toPlainText().strip()
        snap.left_token  = self.left_token_le.text().strip() or "lf"
        snap.right_token = self.right_token_le.text().strip() or "rt"
        snap.mirror_axis = self.mirror_axis_cb.currentText() or "X"
        snap.save_to_scene()
        self._refresh_list()
        self.status_label.setText("Saved details for '{}'.".format(prefix))

    def rename_selected_prefix(self):
        prefix = self._current_prefix
        if not prefix:
            QtWidgets.QMessageBox.warning(
                self, "No Selection",
                "Select a snapshot from the list first."
            )
            return
        dlg = RenamePrefixDialog(prefix, parent=self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        new_prefix = dlg.get_new_prefix()
        if not new_prefix or new_prefix == prefix:
            return
        if new_prefix in list_prefixes():
            QtWidgets.QMessageBox.warning(
                self, "Prefix In Use",
                "A snapshot already exists for '{}'.\n\n"
                "Delete it first if you want to overwrite.".format(new_prefix)
            )
            return
        if not rename_prefix(prefix, new_prefix):
            QtWidgets.QMessageBox.warning(
                self, "Rename Failed",
                "Could not rename '{}' → '{}'.".format(prefix, new_prefix)
            )
            return
        self._current_prefix = new_prefix
        self._refresh_list()
        for i in range(self.list_widget.count()):
            if self.list_widget.item(i).data(QtCore.Qt.UserRole) == new_prefix:
                self.list_widget.setCurrentRow(i)
                break
        QtWidgets.QMessageBox.information(
            self, "Prefix Updated",
            "Renamed '{}' → '{}'.\n\n"
            "All control references inside the snapshot were rewritten.".format(
                prefix, new_prefix
            )
        )

    def delete_selected(self):
        prefix = self._current_prefix
        if not prefix:
            return
        result = QtWidgets.QMessageBox.question(
            self, "Delete Snapshot",
            "Delete the snapshot for '{}'?\n\nThis cannot be undone.\n"
            "Consider exporting it first.".format(prefix),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
        )
        if result != QtWidgets.QMessageBox.Yes:
            return
        CharacterSnapshot.delete_prefix(prefix)
        self._current_prefix = None
        self._refresh_list()

    def export_selected(self):
        prefix = self._current_prefix
        if not prefix:
            QtWidgets.QMessageBox.warning(
                self, "No Selection", "Select a snapshot to export.")
            return
        snap = load_snapshot(prefix)
        if snap is None:
            return
        safe_name = prefix.replace(":", "_") if prefix != DEFAULT_PREFIX else "scene_snapshot"
        filepath, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Character Snapshot — {}".format(prefix),
            safe_name + ".json",
            "JSON Files (*.json);;All Files (*)",
        )
        if not filepath:
            return
        snap.export_to_file(filepath)
        QtWidgets.QMessageBox.information(
            self, "Exported", "Exported '{}' to:\n{}".format(prefix, filepath))

    def import_snapshot(self):
        filepath, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import Character Snapshot",
            "", "JSON Files (*.json);;All Files (*)",
        )
        if not filepath:
            return
        snap = CharacterSnapshot.import_from_file(filepath)
        if snap is None:
            return

        # Check for collision
        if snap.prefix in list_prefixes():
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle("Prefix Collision")
            box.setText(
                "A snapshot already exists for '{}'.\n\n"
                "Replace the existing one, or import under a new prefix?".format(
                    snap.prefix
                )
            )
            replace_btn = box.addButton("Replace",          QtWidgets.QMessageBox.AcceptRole)
            rename_btn  = box.addButton("Import As New…",   QtWidgets.QMessageBox.ActionRole)
            cancel_btn  = box.addButton("Cancel",           QtWidgets.QMessageBox.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is cancel_btn:
                return
            if clicked is rename_btn:
                dlg = RenamePrefixDialog(snap.prefix, parent=self)
                if dlg.exec() != QtWidgets.QDialog.Accepted:
                    return
                new_prefix = dlg.get_new_prefix()
                if not new_prefix or new_prefix == snap.prefix:
                    return
                snap.rename_prefix(new_prefix)
                if snap.prefix in list_prefixes():
                    QtWidgets.QMessageBox.warning(
                        self, "Prefix In Use",
                        "'{}' is also already taken — import cancelled.".format(snap.prefix)
                    )
                    return

        # --- Scene-match check ---------------------------------------
        # When none of the imported controls exist in this scene under the
        # stored prefix (the rig was referenced under a different namespace),
        # offer to remap the prefix right away so the snapshot works without
        # a separate Update / Replace Prefix step.
        report = snap.validate_against_scene()
        if snap.control_count() and report["in_scene"] == 0:
            shown = snap.prefix if snap.prefix != DEFAULT_PREFIX else "(no namespace)"
            dlg = RenamePrefixDialog(
                snap.prefix, parent=self,
                title="Imported Prefix Not Found in Scene",
                message=(
                    "None of the imported snapshot's controls exist in this "
                    "scene under the prefix '<b>{}</b>'.<br>"
                    "Pick (or type) the namespace prefix this character's "
                    "rig controls use in <i>this</i> scene and click "
                    "<b>Apply</b> — every stored control name, manual pair "
                    "and excluded entry will be rewritten to match.".format(shown)
                ),
            )
            if dlg.exec() == QtWidgets.QDialog.Accepted:
                new_prefix = dlg.get_new_prefix()
                if new_prefix and new_prefix != snap.prefix:
                    if new_prefix in list_prefixes():
                        QtWidgets.QMessageBox.warning(
                            self, "Prefix In Use",
                            "A snapshot already exists for '{}'.\n"
                            "The import keeps its original prefix — delete "
                            "the existing snapshot first if you want to "
                            "remap onto it.".format(new_prefix)
                        )
                    else:
                        snap.rename_prefix(new_prefix)
                        report = snap.validate_against_scene()
            if report["in_scene"] == 0:
                QtWidgets.QMessageBox.warning(
                    self, "No Scene Match",
                    "No imported controls were found in the scene under "
                    "'{}'.\n\nThe snapshot was imported anyway — use "
                    "Edit > Update / Replace Prefix… once the rig is "
                    "referenced into the scene.".format(snap.prefix)
                )

        snap.save_to_scene()
        self._refresh_list()
        for i in range(self.list_widget.count()):
            if self.list_widget.item(i).data(QtCore.Qt.UserRole) == snap.prefix:
                self.list_widget.setCurrentRow(i)
                break
        QtWidgets.QMessageBox.information(
            self, "Imported",
            "Imported '{}' — {} controls, {} found in the current scene.".format(
                snap.prefix, snap.control_count(), report["in_scene"]
                if snap.control_count() else 0),
        )

    # ------------------------------------------------------------------
    # Manual pairs / scene helpers
    # ------------------------------------------------------------------

    def open_manual_pairs(self):
        prefix = self._current_prefix
        if not prefix:
            QtWidgets.QMessageBox.warning(
                self, "No Selection", "Select a snapshot to edit manual pairs.")
            return
        cls = CharacterSnapshotManager
        if cls.manual_pair_editor_instance and not cls.manual_pair_editor_instance.isHidden():
            cls.manual_pair_editor_instance.close()
        cls.manual_pair_editor_instance = ManualPairEditorDialog(prefix=prefix, parent=self)
        cls.manual_pair_editor_instance.show()

    def select_controls_in_scene(self):
        prefix = self._current_prefix
        if not prefix:
            return
        snap = load_snapshot(prefix)
        if snap is None:
            return
        scene_ctrls = _get_controls_for_prefix_in_scene(prefix)
        if not scene_ctrls:
            # Fallback to whatever the snapshot has that exists
            scene_ctrls = [c for c in snap.controls if cmds.objExists(c)]
        if not scene_ctrls:
            QtWidgets.QMessageBox.warning(
                self, "No Controls Found",
                "No controls with the prefix '{}' are currently in the scene.".format(prefix)
            )
            return
        cmds.select(scene_ctrls, replace=True)
        self.status_label.setText("Selected {} controls in scene.".format(len(scene_ctrls)))

    # ------------------------------------------------------------------
    # Help / About
    # ------------------------------------------------------------------

    def show_help(self):
        text = (
            "<h3>Character Snapshot — How To Use</h3><hr>"
            "<h4>① Create a Snapshot</h4>"
            "<ol>"
            "<li>Reference the rig into your scene.</li>"
            "<li>In the <b>Naming Convention</b> group, enter the rig's left "
            "and right tokens (e.g. <tt>lf</tt> / <tt>rt</tt>, or <tt>L</tt> / "
            "<tt>R</tt>) and pick the mirror axis. Controls whose names "
            "contain neither token are treated as <i>unique</i> and will "
            "not be paired or shown in the Manual Pair Editor.</li>"
            "<li>Select <i>any single</i> controller on the rig.</li>"
            "<li>Click <b>New from Selection</b> — every controller sharing the "
            "same namespace prefix is captured automatically and classified "
            "as left / right / unique using the tokens you specified.</li>"
            "</ol>"
            "<h4>② Edit Metadata</h4>"
            "<p>Fill in the <b>Rig Name</b>, <b>Description</b>, and mirror tokens / axis "
            "in the right-hand panel and click <b>Save Details</b>.</p>"
            "<h4>③ Manual Pair Editor</h4>"
            "<p>For controls whose mirror partner can't be detected by the "
            "<tt>lf</tt>↔<tt>rt</tt> token-swap heuristic, open the "
            "<b>Manual Pair Editor</b> and assign partners by selecting them "
            "in the viewport and clicking <b>+ Src</b> / <b>+ Prt</b>.</p>"
            "<h4>④ Export / Import JSON</h4>"
            "<p>Snapshots live in the scene file by default, but you can also "
            "<b>Export</b> them as <tt>.json</tt> for sharing between scenes "
            "and <b>Import</b> them back (File menu). Mirror-tool exports are "
            "accepted and converted automatically.</p>"
            "<h4>⑤ Update / Replace Prefix</h4>"
            "<p>If the same rig is referenced into another scene under a "
            "<i>different</i> namespace, import the JSON and use Edit &gt; "
            "<b>Update / Replace Prefix…</b> to rewrite every stored "
            "control name to use the new prefix in one operation. "
            "Behaves like Studio Library's pose prefix search/replace.</p>"
            "<h4>⑥ Use From Other Tools</h4>"
            "<p>Other Animation Tool Kit tools can query rig data via the "
            "module API:</p>"
            "<pre style='color:#a0d0ff;'>"
            "import character_snapshot_v1_0_0 as cs\n"
            "for prefix in cs.list_prefixes():\n"
            "    snap = cs.load_snapshot(prefix)\n"
            "    print(prefix, snap.rig_name, snap.control_count())\n"
            "    left  = cs.get_controls_for(prefix, side='left')\n"
            "    partner = cs.get_partner(prefix, 'Chris_v01:ac_lf_handIK')\n"
            "</pre>"
        )
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("How To Use — {}".format(TOOL_NAME))
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText(text)
        box.setStandardButtons(QtWidgets.QMessageBox.Ok)
        box.exec()

    def show_about(self):
        text = (
            "<h3>{name}</h3>"
            "<p style='color:#8ab4f8;'>Version {ver}</p><hr>"
            "<p>An Animation Tool Kit utility for capturing, storing, and "
            "managing rig metadata as portable Character Snapshots.</p>"
            "<p>Built on the snapshot, manual-pair editor, and multi-prefix "
            "manager systems originally developed for "
            "<i>digetMirrorControl</i>.</p>"
            "<h4>Author</h4>"
            "<p>David Shepstone</p>"
            "<p style='color:#888; font-size:10px;'>Python · PySide6 · Maya 2025+</p>"
        ).format(name=TOOL_NAME, ver=TOOL_VERSION)
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("About {}".format(TOOL_NAME))
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText(text)
        box.setStandardButtons(QtWidgets.QMessageBox.Ok)
        box.exec()


# ---------------------------------------------------------------------------
# Standalone test entry point
# ---------------------------------------------------------------------------

def show_dialog():
    """Convenience launcher used by the shelf button."""
    CharacterSnapshotManager.show_dialog()


if __name__ == "__main__":
    try:
        _existing.close()       # type: ignore
        _existing.deleteLater() # type: ignore
    except Exception:
        pass
    _existing = CharacterSnapshotManager()
    _existing.show()
