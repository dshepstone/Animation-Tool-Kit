"""ATK Search: find and run any Animation Tool Kit command by name.

Every tool, each tool's click action, every action button and every
right-click action of the toolbar is one *command*.  This module builds
that list from ``atk_loader.TOOL_REGISTRY``, ranks commands against what
the user types, runs them, and gives them Maya hotkeys and shelf buttons.
The window lives in ``atk_search_ui``.

Command ids (used by hotkeys and shelf buttons, so keep them stable):

    tool:<tool>            open the tool
    click:<tool>           the tool button's left-click action (quick_fn)
    button:<tool>:<id>     one of the tool's action buttons (variants)
    menu:<tool>:<fn>       one of the tool's right-click actions
    atk:<name>             the toolbar's own commands (search, settings...)
"""

import json
import re

import maya.cmds as cmds

try:
    from . import atk_loader
except ImportError:                     # loaded by file path (tests)
    import atk_loader                   # noqa: F401  (tests put it on sys.path)


OPT_RECENT = "atkSearchRecent"
OPT_HOTKEYS = "atkSearchHotkeys"
RECENT_MAX = 10
HOTKEY_SET = "ATK_Hotkeys"
RTC_PREFIX = "ATK_"
RTC_CATEGORY = "Custom Scripts.Animation Tool Kit"

KIND_LABELS = {
    "tool":   "Open tool",
    "click":  "Toolbar click",
    "button": "Action button",
    "menu":   "Right-click action",
    "atk":    "Toolbar",
}
_KIND_ORDER = {"atk": 0, "tool": 1, "click": 2, "button": 3, "menu": 4}

# The toolbar's own commands: (name, label, description, keywords)
TOOLBAR_COMMANDS = [
    ("search", "ATK Search",
     "Find and run any Animation Tool Kit tool or action by typing part of "
     "its name. Give it a hotkey to open it from anywhere.",
     "find command palette run"),
    ("hotkeys", "ATK Hotkeys",
     "Every ATK command in one list, with its hotkey. Pick a command and "
     "press the keys you want for it.",
     "shortcut keyboard keys bind"),
    ("settings", "ATK Settings",
     "Toolbar settings: layout, icon size, which tools are shown, docking.",
     "preferences options layout"),
    ("workspace", "ATK Workspace",
     "Set up the toolbar: where it docks, how its buttons line up, which "
     "groups, tools and buttons it shows, and saved workspaces to switch "
     "between.",
     "layout dock position preset toolbar setup customize rows align"),
    ("whats_new", "What's New in ATK",
     "The release notes of the installed Animation Tool Kit version.",
     "release notes changes version"),
]


# ---------------------------------------------------------------------------
# The command list
# ---------------------------------------------------------------------------

def _plain(text):
    """Tooltip HTML to plain text."""
    text = re.sub(r"<br\s*/?>", " ", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _quick_label(tool):
    """'Click: copy keys<br>...' -> 'Copy Keys'."""
    tip = _plain(tool.get("quick_tip", ""))
    m = re.match(r"(?:left-)?click:\s*([^.(]+)", tip, re.I)
    words = (m.group(1) if m else "").strip().rstrip(".")
    if not words:
        return "%s: Click Action" % tool["label"]
    words = words[0].upper() + words[1:]
    return "%s: %s" % (tool["label"], words) if len(words) < 20 else words


def build_index(registry=None, installed=None):
    """All commands, as dicts:

    id, kind, label, tool_id, tool_label, group, description, keywords
    (``installed`` -- a callable tool_id -> bool -- leaves out tools that
    are not installed.)
    """
    registry = atk_loader.TOOL_REGISTRY if registry is None else registry
    out = []
    for name, label, desc, keys in TOOLBAR_COMMANDS:
        out.append({"id": "atk:" + name, "kind": "atk", "label": label,
                    "tool_id": None, "tool_label": "ATK Toolbar", "group": "settings",
                    "description": desc, "keywords": keys})
    for tool in registry:
        tid = tool["id"]
        if installed is not None and not installed(tid):
            continue
        base = {"tool_id": tid, "tool_label": tool["label"],
                "group": tool.get("group", "settings")}
        tip = _plain(tool.get("tooltip", ""))
        out.append(dict(base, id="tool:" + tid, kind="tool",
                        label=tool["label"], description=tip,
                        keywords="open window " + tool.get("module", "")))
        if tool.get("quick_fn"):
            out.append(dict(base, id="click:" + tid, kind="click",
                            label=_quick_label(tool),
                            description=_plain(tool.get("quick_tip", "")),
                            keywords=tool["quick_fn"].replace("_", " ")))
        for v in tool.get("variants", ()):
            out.append(dict(base, id="button:%s:%s" % (tid, v["id"]), kind="button",
                            label=v["label"], description=_plain(v.get("tip", "")),
                            keywords=v.get("fn", "").replace("_", " ")))
        # a right-click action that runs the same function as a button is
        # listed once, as the button
        seen = {v["fn"] for v in tool.get("variants", ())
                if not v.get("args") and v.get("module", tool.get("module")) == tool.get("module")}
        names = {e["label"].lower() for e in out if e["tool_id"] == tid}
        for entry in tool.get("context_actions", ()):
            if not entry:
                continue
            label, fn = entry
            if fn in seen or fn == tool.get("launch_fn") or label.lower() in names:
                continue
            seen.add(fn)
            out.append(dict(base, id="menu:%s:%s" % (tid, fn), kind="menu",
                            label=label,
                            description="%s, from the %s button's right-click menu. %s"
                                        % (label, tool["label"], tip),
                            keywords=fn.replace("_", " ")))
    return out


def find(command_id, index=None):
    for entry in index if index is not None else build_index():
        if entry["id"] == command_id:
            return entry
    return None


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def _words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def _subsequence_gap(needle, hay):
    """Letters of needle in order inside hay: total gap, or None."""
    pos, gap, last = 0, 0, -1
    for ch in needle:
        i = hay.find(ch, pos)
        if i < 0:
            return None
        if last >= 0:
            gap += i - last - 1
        last, pos = i, i + 1
    return gap


def _token_score(token, entry):
    label = entry["label"].lower()
    words = _words(entry["label"])
    if any(w.startswith(token) for w in words):
        return 300 if words and words[0].startswith(token) else 220
    if token in label:
        return 150
    tool_words = _words(entry["tool_label"] or "")
    if any(w.startswith(token) for w in tool_words):
        return 90
    extra = " ".join(_words(entry["keywords"] + " " + entry["description"]))
    if re.search(r"\b" + re.escape(token), extra):
        return 40
    if len(token) >= 3:
        gap = _subsequence_gap(token, label.replace(" ", ""))
        if gap is not None and gap <= 2 * len(token):
            return max(10, 60 - 5 * gap)
    return 0


def score(query, entry):
    """How well ``entry`` matches ``query`` (0 = no match)."""
    query = query.strip().lower()
    if not query:
        return 1
    label = entry["label"].lower()
    total = 0
    if label.startswith(query):
        total += 1000
    elif query in label:
        total += 400
    for token in _words(query) or [query]:
        s = _token_score(token, entry)
        if not s:
            return 0
        total += s
    return total


def search(query, index=None, limit=60, usage=None):
    """Commands matching ``query``, best first."""
    index = build_index() if index is None else index
    usage = usage or {}
    hits = []
    for entry in index:
        s = score(query, entry)
        if s:
            hits.append((-s, -usage.get(entry["tool_id"], 0),
                         _KIND_ORDER.get(entry["kind"], 9), entry["label"].lower(), entry))
    hits.sort(key=lambda h: h[:4])
    return [h[-1] for h in hits[:limit]]


def completion(query, results):
    """The rest of the top result's name when it starts with ``query``."""
    if not query or not results:
        return ""
    label = results[0]["label"]
    if label.lower().startswith(query.lower()) and len(label) > len(query):
        return label[len(query):]
    return ""


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def _run_toolbar_command(name):
    if name == "search":
        from . import atk_search_ui
        atk_search_ui.show()
    elif name == "hotkeys":
        from . import atk_search_ui
        atk_search_ui.show_hotkeys()
    elif name == "settings":
        from . import atk_settings, atk_toolbar
        atk_settings.show(rebuild_callback=atk_toolbar.rebuild_current)
    elif name == "workspace":
        from . import atk_workspace_ui
        atk_workspace_ui.show()
    elif name == "whats_new":
        from . import atk_whats_new
        atk_whats_new.show(installed=False)
    else:
        raise ValueError("unknown ATK command '%s'" % name)


def run(command_id, remember=True):
    """Run one command by id.  Used by the window, hotkeys and shelf buttons."""
    parts = command_id.split(":")
    kind = parts[0]
    if remember:
        record_recent(command_id)
    if kind == "atk":
        _run_toolbar_command(parts[1])
    elif kind == "tool":
        atk_loader.launch_tool(parts[1])
    elif kind == "click":
        tool = atk_loader._tool_by_id(parts[1])
        atk_loader.launch_tool_fn(parts[1], tool.get("quick_fn") if tool else None)
    elif kind == "button":
        atk_loader.launch_variant(parts[1], parts[2])
    elif kind == "menu":
        atk_loader.launch_tool_fn(parts[1], parts[2])
    else:
        cmds.warning("ATK Search: unknown command '%s'" % command_id)


def recent():
    try:
        if cmds.optionVar(exists=OPT_RECENT):
            data = json.loads(cmds.optionVar(q=OPT_RECENT))
            return [c for c in data if isinstance(c, str)]
    except Exception:
        pass
    return []


def record_recent(command_id):
    try:
        ids = [command_id] + [c for c in recent() if c != command_id]
        cmds.optionVar(sv=(OPT_RECENT, json.dumps(ids[:RECENT_MAX])))
    except Exception:
        pass


def run_command_string(command_id):
    """Python that runs the command (for hotkeys and shelf buttons)."""
    return "import atk_toolbar.atk_search as _atk_search; _atk_search.run(%r)" % command_id


# ---------------------------------------------------------------------------
# Hotkeys
# ---------------------------------------------------------------------------

def runtime_command_name(command_id):
    return RTC_PREFIX + re.sub(r"[^A-Za-z0-9]+", "_", command_id).strip("_")


def hotkey_text(key, ctl=False, alt=False, sht=False):
    """('k', ctl=True) -> 'Ctrl+K'."""
    mods = [n for n, on in (("Ctrl", ctl), ("Alt", alt), ("Shift", sht)) if on]
    return "+".join(mods + [key.upper() if len(key) == 1 else key])


def parse_hotkey(text):
    """'Ctrl+Shift+K' -> ('k', True, False, True)."""
    parts = [p for p in text.split("+") if p]
    key = parts[-1] if parts else ""
    mods = {p.lower() for p in parts[:-1]}
    if len(key) == 1:
        key = key.lower()
    return key, "ctrl" in mods, "alt" in mods, "shift" in mods


def stored_hotkeys():
    """{command id: 'Ctrl+K'} as set through ATK."""
    try:
        if cmds.optionVar(exists=OPT_HOTKEYS):
            data = json.loads(cmds.optionVar(q=OPT_HOTKEYS))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_hotkeys(data):
    cmds.optionVar(sv=(OPT_HOTKEYS, json.dumps(data, sort_keys=True)))


def _name_command(command_id):
    return runtime_command_name(command_id) + "NameCommand"


def ensure_runtime_command(entry):
    """Maya runTimeCommand + nameCommand that run the command."""
    name = runtime_command_name(entry["id"])
    kwargs = dict(annotation="ATK: %s" % entry["label"], category=RTC_CATEGORY,
                  commandLanguage="python", command=run_command_string(entry["id"]))
    if cmds.runTimeCommand(name, exists=True):
        cmds.runTimeCommand(name, edit=True, **kwargs)
    else:
        cmds.runTimeCommand(name, **kwargs)
    cmds.nameCommand(_name_command(entry["id"]), annotation=kwargs["annotation"],
                     command=name, sourceType="mel")
    return name


def editable_hotkey_set():
    """The current hotkey set, or ATK_Hotkeys (a copy of it) when the current
    one is Maya's locked default.  Returns (set name, created?)."""
    current = cmds.hotkeySet(q=True, current=True)
    if current != "Maya_Default":
        return current, False
    if cmds.hotkeySet(HOTKEY_SET, exists=True):
        cmds.hotkeySet(HOTKEY_SET, edit=True, current=True)
        return HOTKEY_SET, False
    cmds.hotkeySet(HOTKEY_SET, source=current, current=True)
    return HOTKEY_SET, True


def hotkey_owner(text):
    """What a key does now in the current set: the name command, or ''."""
    key, ctl, alt, sht = parse_hotkey(text)
    try:
        return cmds.hotkey(key, query=True, name=True, ctrlModifier=ctl,
                           altModifier=alt, shiftModifier=sht) or ""
    except Exception:
        return ""


def describe_owner(name_command):
    """A readable name for a name command ('' when unknown)."""
    if not name_command:
        return ""
    for entry in build_index():
        if _name_command(entry["id"]) == name_command:
            return "ATK: " + entry["label"]
    try:
        ann = cmds.nameCommand(name_command, query=True, annotation=True)
        if ann:
            return ann
    except Exception:
        pass
    return re.sub(r"^NameCom|NameCommand$", "", name_command)


def hotkey_for(command_id):
    """The command's hotkey text, '' if none (checked against Maya)."""
    text = stored_hotkeys().get(command_id, "")
    if text and hotkey_owner(text) != _name_command(command_id):
        return ""
    return text


def assign_hotkey(command_id, text):
    """Give the command a hotkey ('Ctrl+Alt+K'), replacing its old one.
    Returns (hotkey set, created the set?)."""
    entry = find(command_id)
    if entry is None:
        raise ValueError("unknown ATK command '%s'" % command_id)
    hk_set, created = editable_hotkey_set()
    clear_hotkey(command_id)
    ensure_runtime_command(entry)
    key, ctl, alt, sht = parse_hotkey(text)
    cmds.hotkey(keyShortcut=key, ctrlModifier=ctl, altModifier=alt,
                shiftModifier=sht, name=_name_command(command_id))
    data = stored_hotkeys()
    data[command_id] = hotkey_text(key, ctl, alt, sht)
    _save_hotkeys(data)
    try:
        cmds.savePrefs(hotkeys=True)
    except Exception:
        pass
    return hk_set, created


def clear_hotkey(command_id):
    data = stored_hotkeys()
    text = data.pop(command_id, "")
    if text and hotkey_owner(text) == _name_command(command_id):
        key, ctl, alt, sht = parse_hotkey(text)
        cmds.hotkey(keyShortcut=key, ctrlModifier=ctl, altModifier=alt,
                    shiftModifier=sht, name="")
    _save_hotkeys(data)


# ---------------------------------------------------------------------------
# Shelf
# ---------------------------------------------------------------------------

def current_shelf():
    import maya.mel as mel
    top = mel.eval("$_atk_tmp = $gShelfTopLevel")
    return cmds.tabLayout(top, query=True, selectTab=True), top


def add_to_shelf(entry, image, overlay=""):
    """A button on the current shelf that runs the command."""
    shelf, top = current_shelf()
    btn = cmds.shelfButton(parent="%s|%s" % (top, shelf) if "|" not in shelf else shelf,
                           label=entry["label"], annotation="ATK: %s" % entry["label"],
                           image=image, image1=image, imageOverlayLabel=overlay,
                           command=run_command_string(entry["id"]), sourceType="python")
    return shelf, btn
