"""ATK Workspace — named toolbar setups (no Qt, no Maya).

A *workspace* is everything that decides how the toolbar looks: the layout
settings (``atk_layout``), where the bar docks, how its buttons align and
the icon size.  ATK ships three built-in workspaces (Full, Compact and
Minimal); users can change them (a changed built-in shows a ``*`` and can be
restored) and add their own.  The Workspace window (``atk_workspace_ui``)
edits them; this module only holds the data so it can be unit-tested
without Maya or a display (see ``tests/test_workspace.py``).

Stored data
-----------
One versioned JSON string, kept in the ``atk_toolbar_workspaces`` optionVar::

    {"version": 1, "active": "Full",
     "workspaces": [{"name": "Full", "layout": {...}, "dock": "above_timeline",
                     "align": "center", "icon_size": 24}, ...]}

Only user workspaces and changed built-ins are stored; an untouched built-in
comes from :func:`factory_workspace`.  Anything unreadable falls back to the
defaults; stored and imported data is only ever read with ``json.loads``.
"""

import json
import os

try:
    from . import atk_layout
except ImportError:                     # loaded by file path (tests)
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location(
        "atk_layout", os.path.join(os.path.dirname(os.path.abspath(__file__)), "atk_layout.py"))
    atk_layout = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(atk_layout)

STORE_VERSION = 1
EXPORT_KIND = "atk_toolbar_workspace"
EXPORT_EXT = ".atkworkspace"

MAX_NAME = 32
MAX_WORKSPACES = 40

# ---------------------------------------------------------------------------
# Dock positions
# ---------------------------------------------------------------------------
# Every place the bar can dock, in the order the window lists them.  The
# first four are the positions ATK 1.1.39 and older knew.
DOCK_POSITIONS = (
    "above_timeline", "below_timeline",
    "above_shelf", "below_shelf",
    "above_status_line", "below_status_line",
    "above_viewport", "below_viewport",
    "left", "right",
    "floating",
)
DOCK_DEFAULT = "above_timeline"

DOCK_LABELS = {
    "above_timeline":    "Above the Time Slider",
    "below_timeline":    "Below the Time Slider",
    "above_shelf":       "Above the Shelf",
    "below_shelf":       "Below the Shelf",
    "above_status_line": "Above the Status Line",
    "below_status_line": "Below the Status Line",
    "above_viewport":    "Top of the Viewport",
    "below_viewport":    "Bottom of the Viewport",
    "left":              "Left of the Viewport",
    "right":             "Right of the Viewport",
    "floating":          "Floating Window",
}

# Rows of the window's placement grid: (anchor label, its positions).
DOCK_ANCHORS = (
    ("Time Slider", ("above_timeline", "below_timeline")),
    ("Shelf",       ("above_shelf", "below_shelf")),
    ("Status Line", ("above_status_line", "below_status_line")),
    ("Viewport",    ("above_viewport", "below_viewport", "left", "right")),
    ("Window",      ("floating",)),
)

ALIGNMENTS = atk_layout.ALIGNMENTS          # left, center, right
ALIGN_LABELS = {"left": "Left", "center": "Centre", "right": "Right"}


def dock_orientation(dock):
    """The bar's orientation at a dock position."""
    return "vertical" if dock in ("left", "right") else "horizontal"


# The toolbar only tells four dock areas apart from where a docked bar sits
# (its drop zones, see atk_toolbar._auto_orient_docked): bottom, top, left
# and right of the main window.  Each position belongs to one of them.
_DOCK_ZONES = {
    "above_timeline": "above_timeline", "below_timeline": "above_timeline",
    "below_viewport": "above_timeline",
    "above_shelf": "below_shelf", "below_shelf": "below_shelf",
    "above_status_line": "below_shelf", "below_status_line": "below_shelf",
    "above_viewport": "below_shelf",
    "left": "left", "right": "right",
}


def dock_zone(dock):
    """The drop zone (above_timeline, below_shelf, left, right) a position
    is in, or None for floating / unknown positions."""
    return _DOCK_ZONES.get(dock)


def synced_dock(stored, drop_zone):
    """The dock position to keep after a docked bar was found in ``drop_zone``.

    The stored position wins while it is in that zone: a bar placed below
    the Time Slider sits in the same zone as one above it, and must not be
    saved as "above_timeline" (the next click on Above the Time Slider would
    then look like no change and never move it back).  A bar the user dragged
    into another zone takes that zone's position.
    """
    if drop_zone is None:
        return stored
    if dock_zone(stored) == drop_zone:
        return stored
    return drop_zone


# ---------------------------------------------------------------------------
# Built-in workspaces
# ---------------------------------------------------------------------------
BUILTIN_NAMES = ("Full", "Compact", "Minimal")
DEFAULT_NAME = "Full"

BUILTIN_NOTES = {
    "Full":    "Every tool, in two rows above the Time Slider.",
    "Compact": "Each group folded into one button that opens its tools.",
    "Minimal": "Your most used tools only, small and tight; the rest under More.",
}


def factory_workspace(name, registry, group_order=None):
    """A built-in workspace as ATK ships it (None for any other name)."""
    key = _builtin_key(name)
    if key is None:
        return None
    layout = atk_layout.default_settings(registry, group_order)
    ws = {"name": key, "layout": layout, "dock": DOCK_DEFAULT,
          "align": "center", "icon_size": atk_layout.ICON_SIZE_DEFAULT}
    if key == "Compact":
        layout.update(preset="grouped", lines=1)
        ws["align"] = "left"
    elif key == "Minimal":
        layout.update(preset="most_used", most_used_count=8, expert=True, lines=1)
        ws["align"] = "left"
    return ws


def _builtin_key(name):
    if not isinstance(name, str):
        return None
    for key in BUILTIN_NAMES:
        if key.lower() == name.strip().lower():
            return key
    return None


def is_builtin(name):
    return _builtin_key(name) is not None


# ---------------------------------------------------------------------------
# One workspace
# ---------------------------------------------------------------------------

def clean_name(value):
    """A workspace name with spaces tidied, or '' when it is unusable."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:MAX_NAME]


def make_workspace(name, layout, dock=DOCK_DEFAULT, align="center",
                   icon_size=atk_layout.ICON_SIZE_DEFAULT):
    """A workspace record from its parts (not yet normalized)."""
    return {"name": name, "layout": layout, "dock": dock, "align": align,
            "icon_size": icon_size}


def normalize_workspace(data, registry, group_order=None, name=None):
    """A complete, valid workspace built from ``data``, or None.

    ``name`` replaces the stored name (import under a new name); without a
    usable name the workspace is None.  Every other field that is missing
    or wrong takes its default.
    """
    if not isinstance(data, dict):
        return None
    ws_name = clean_name(name if name is not None else data.get("name"))
    if not ws_name:
        return None
    builtin = _builtin_key(ws_name)
    if builtin:
        ws_name = builtin
    dock = data.get("dock")
    align = data.get("align")
    icon = data.get("icon_size")
    return {
        "name": ws_name,
        "layout": atk_layout.normalize_settings(data.get("layout"), registry, group_order),
        "dock": dock if dock in DOCK_POSITIONS else DOCK_DEFAULT,
        "align": align if align in ALIGNMENTS else "center",
        "icon_size": icon if icon in atk_layout.ICON_SIZES and not isinstance(icon, bool)
                     else atk_layout.ICON_SIZE_DEFAULT,
    }


def same_workspace(a, b, registry, group_order=None):
    """True when two workspaces would give the same toolbar (names aside)."""
    if a is None or b is None:
        return a is b
    na = normalize_workspace(dict(a, name="x"), registry, group_order)
    nb = normalize_workspace(dict(b, name="x"), registry, group_order)
    return json.dumps(na, sort_keys=True) == json.dumps(nb, sort_keys=True)


# ---------------------------------------------------------------------------
# The store: every workspace and which one is active
# ---------------------------------------------------------------------------

def default_store():
    return {"version": STORE_VERSION, "active": DEFAULT_NAME, "workspaces": []}


def normalize_store(data, registry, group_order=None):
    """A complete, valid store from ``data`` (defaults when unusable)."""
    out = default_store()
    if not isinstance(data, dict) or data.get("version") != STORE_VERSION:
        return out
    seen = set()
    raw = data.get("workspaces")
    if isinstance(raw, list):
        for item in raw:
            if len(out["workspaces"]) >= MAX_WORKSPACES + len(BUILTIN_NAMES):
                break
            ws = normalize_workspace(item, registry, group_order)
            if ws is None or ws["name"].lower() in seen:
                continue
            seen.add(ws["name"].lower())
            out["workspaces"].append(ws)
    active = data.get("active")
    if isinstance(active, str) and find_name(out, active) is not None:
        out["active"] = find_name(out, active)
    return out


def decode_store(raw, registry, group_order=None):
    """The store from its stored JSON string; defaults when it can't be used."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else None
    except (TypeError, ValueError):
        data = None
    return normalize_store(data, registry, group_order)


def encode_store(store):
    data = dict(store)
    data["version"] = STORE_VERSION
    return json.dumps(data, sort_keys=True)


def names(store):
    """Every workspace name: built-ins first, then the user's in order."""
    user = [ws["name"] for ws in store["workspaces"] if not is_builtin(ws["name"])]
    return list(BUILTIN_NAMES) + user


def find_name(store, name):
    """The workspace's name as stored (any case), or None."""
    if not isinstance(name, str):
        return None
    for n in names(store):
        if n.lower() == name.strip().lower():
            return n
    return None


def _stored(store, name):
    for ws in store["workspaces"]:
        if ws["name"].lower() == name.lower():
            return ws
    return None


def get_workspace(store, name, registry, group_order=None):
    """A copy of one workspace (stored, else factory), or None."""
    key = find_name(store, name)
    if key is None:
        return None
    ws = _stored(store, key) or factory_workspace(key, registry, group_order)
    return json.loads(json.dumps(ws))


def active_workspace(store, registry, group_order=None):
    return get_workspace(store, store["active"], registry, group_order) or \
        factory_workspace(DEFAULT_NAME, registry, group_order)


def is_modified(store, name, registry, group_order=None):
    """True for a built-in the user changed (the window marks it with *)."""
    key = _builtin_key(name)
    if key is None:
        return False
    ws = _stored(store, key)
    return ws is not None and not same_workspace(
        ws, factory_workspace(key, registry, group_order), registry, group_order)


def display_name(store, name, registry, group_order=None):
    return name + (" *" if is_modified(store, name, registry, group_order) else "")


def put_workspace(store, ws, registry, group_order=None):
    """A new store with ``ws`` saved (replacing one of the same name).

    A built-in saved back unchanged is dropped from the store again, so
    it follows ATK's own defaults in later versions.
    """
    ws = normalize_workspace(ws, registry, group_order)
    if ws is None:
        raise ValueError("A workspace needs a name.")
    out = dict(store, workspaces=[w for w in store["workspaces"]
                                  if w["name"].lower() != ws["name"].lower()])
    key = _builtin_key(ws["name"])
    if key and same_workspace(ws, factory_workspace(key, registry, group_order),
                              registry, group_order):
        return out
    if not key and len([n for n in names(out) if not is_builtin(n)]) >= MAX_WORKSPACES:
        raise ValueError("There are already %d workspaces; delete one first." % MAX_WORKSPACES)
    if key:
        out["workspaces"].insert(0, ws)
    else:
        out["workspaces"].append(ws)
    return out


def check_new_name(store, name, allow=None):
    """The cleaned name for a new or renamed workspace.

    Raises ``ValueError`` with a short message when it is empty or taken
    (``allow`` is the workspace being renamed, which may keep its name).
    """
    cleaned = clean_name(name)
    if not cleaned:
        raise ValueError("Type a name for the workspace.")
    taken = find_name(store, cleaned)
    if taken is not None and (allow is None or taken.lower() != allow.lower()):
        raise ValueError("There is already a workspace called \"%s\"." % taken)
    return cleaned


def unique_name(store, base):
    """``base``, or ``base 2``, ``base 3``... whichever is free."""
    base = clean_name(base) or "My Workspace"
    if find_name(store, base) is None:
        return base
    n = 2
    while True:
        suffix = " %d" % n
        candidate = base[:MAX_NAME - len(suffix)] + suffix
        if find_name(store, candidate) is None:
            return candidate
        n += 1


def new_workspace(store, name, source, registry, group_order=None):
    """A new store with a copy of ``source`` saved as ``name``; makes it active."""
    name = check_new_name(store, name)
    ws = dict(json.loads(json.dumps(source)), name=name)
    out = put_workspace(store, ws, registry, group_order)
    out["active"] = find_name(out, name)
    return out


def rename_workspace(store, old, new, registry, group_order=None):
    if is_builtin(old):
        raise ValueError("Built-in workspaces keep their names; use New to copy one.")
    key = find_name(store, old)
    if key is None:
        raise ValueError("There is no workspace called \"%s\"." % old)
    new = check_new_name(store, new, allow=key)
    out = dict(store, workspaces=[dict(w, name=new) if w["name"] == key else w
                                  for w in store["workspaces"]])
    if store["active"] == key:
        out["active"] = new
    return out


def delete_workspace(store, name):
    """A new store without ``name``; the active one falls back to Full."""
    if is_builtin(name):
        raise ValueError("Built-in workspaces can't be deleted; Restore Defaults "
                         "puts them back as ATK ships them.")
    key = find_name(store, name)
    if key is None:
        return dict(store)
    out = dict(store, workspaces=[w for w in store["workspaces"] if w["name"] != key])
    if store["active"] == key:
        out["active"] = DEFAULT_NAME
    return out


def restore_defaults(store, name=None):
    """Put built-ins back as ATK ships them: one (``name``) or all of them.

    The user's own workspaces are kept.
    """
    key = _builtin_key(name) if name is not None else None
    if name is not None and key is None:
        return dict(store)
    out = dict(store, workspaces=[
        w for w in store["workspaces"]
        if not (is_builtin(w["name"]) and (key is None or w["name"] == key))])
    return out


def set_active(store, name):
    key = find_name(store, name)
    if key is None:
        raise ValueError("There is no workspace called \"%s\"." % name)
    return dict(store, active=key)


# ---------------------------------------------------------------------------
# Export / import
# ---------------------------------------------------------------------------

def export_workspace(ws):
    """JSON text for Export (one workspace per file)."""
    payload = {"kind": EXPORT_KIND, "version": STORE_VERSION,
               "workspace": json.loads(json.dumps(ws))}
    return json.dumps(payload, indent=2, sort_keys=True)


def import_workspace(text, registry, group_order=None, fallback_name="Imported"):
    """Parse an exported workspace file.

    Also reads a layout file from Settings -> Layout -> Export (ATK
    1.1.17+), which becomes a workspace docked above the Time Slider.
    Raises ``ValueError`` with a short message when the file is neither.
    """
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        raise ValueError("The file is not valid JSON.")
    if not isinstance(payload, dict):
        raise ValueError("The file is not an ATK workspace.")
    if payload.get("kind") == atk_layout.EXPORT_KIND:
        settings, icon_size, align = atk_layout.import_layout(text, registry, group_order)
        return normalize_workspace(make_workspace(fallback_name, settings, DOCK_DEFAULT,
                                                  align, icon_size),
                                   registry, group_order)
    if payload.get("kind") != EXPORT_KIND:
        raise ValueError("The file is not an ATK workspace.")
    if payload.get("version") != STORE_VERSION:
        raise ValueError("This workspace is from a newer ATK.")
    data = payload.get("workspace")
    if not isinstance(data, dict):
        raise ValueError("The file has no workspace in it.")
    name = clean_name(data.get("name")) or fallback_name
    return normalize_workspace(data, registry, group_order, name=name)
