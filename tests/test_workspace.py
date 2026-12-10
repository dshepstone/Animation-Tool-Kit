"""Toolbar workspaces (atk_toolbar/atk_workspace.py): pure Python, no Maya, no Qt."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "atk_toolbar" / "atk_workspace.py"


def _load():
    spec = importlib.util.spec_from_file_location("atk_test_workspace", WORKSPACE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


W = _load()
L = W.atk_layout

GROUPS = ["timing", "viewport", "rigging", "pipeline"]


def _tool(tid, group, variants=()):
    t = {"id": tid, "label": tid.title(), "group": group}
    if variants:
        t["variants"] = [{"id": v, "label": v.title()} for v in variants]
    return t


REGISTRY = [
    _tool("ticks", "timing"), _tool("tween", "timing"),
    _tool("tangent", "timing", ("auto", "flat")),
    _tool("snap", "viewport"), _tool("pivot", "viewport", ("centre", "world")),
    _tool("reset", "rigging"), _tool("save", "pipeline"),
]


def store_with(*workspaces, active=None):
    store = W.default_store()
    for ws in workspaces:
        store = W.put_workspace(store, ws, REGISTRY, GROUPS)
    if active:
        store = W.set_active(store, active)
    return store


def mine(name="Blocking", **changes):
    ws = W.factory_workspace("Full", REGISTRY, GROUPS)
    ws["name"] = name
    ws.update(changes)
    return ws



class DockZoneTests(unittest.TestCase):
    """The toolbar re-syncs the stored dock position from four drop zones;
    a finer position in the same zone must survive (ATK 1.1.40 bug: below
    the Time Slider was saved as above it, so clicking Above the Time Slider
    never moved the bar back)."""

    def test_every_docked_position_has_a_zone(self):
        for pos in W.DOCK_POSITIONS:
            zone = W.dock_zone(pos)
            if pos == "floating":
                self.assertIsNone(zone)
            else:
                self.assertIn(zone, ("above_timeline", "below_shelf", "left", "right"))

    def test_a_position_survives_its_own_zone(self):
        for pos in W.DOCK_POSITIONS:
            with self.subTest(pos=pos):
                self.assertEqual(W.synced_dock(pos, W.dock_zone(pos)), pos)
                self.assertEqual(W.synced_dock(pos, None), pos)

    def test_dragging_into_another_zone_takes_that_zone(self):
        self.assertEqual(W.synced_dock("below_timeline", "below_shelf"), "below_shelf")
        self.assertEqual(W.synced_dock("above_status_line", "left"), "left")
        self.assertEqual(W.synced_dock("right", "above_timeline"), "above_timeline")
        self.assertEqual(W.synced_dock("floating", "right"), "right")

    def test_round_trip_through_every_position_ends_where_it_started(self):
        start = "above_timeline"
        for other in W.DOCK_POSITIONS:
            with self.subTest(other=other):
                stored = W.synced_dock(other, W.dock_zone(other))   # watcher after B
                self.assertEqual(stored, other)
                back = W.synced_dock(start, W.dock_zone(start))     # watcher after A
                self.assertEqual(back, start)


class DefaultsTests(unittest.TestCase):
    def test_builtins_come_first_and_full_is_active(self):
        store = W.default_store()
        self.assertEqual(W.names(store), ["Full", "Compact", "Minimal"])
        self.assertEqual(store["active"], "Full")
        ws = W.active_workspace(store, REGISTRY, GROUPS)
        self.assertEqual(ws["name"], "Full")

    def test_full_is_every_tool_on_two_rows_above_the_time_slider(self):
        ws = W.factory_workspace("Full", REGISTRY, GROUPS)
        self.assertEqual(ws["layout"]["preset"], "full")
        self.assertEqual(ws["layout"]["lines"], 2)
        self.assertEqual(ws["layout"]["hidden"], [])
        self.assertEqual(ws["dock"], "above_timeline")
        self.assertEqual(ws["icon_size"], 24)

    def test_compact_and_minimal_are_smaller(self):
        compact = W.factory_workspace("Compact", REGISTRY, GROUPS)
        minimal = W.factory_workspace("Minimal", REGISTRY, GROUPS)
        self.assertEqual(compact["layout"]["preset"], "grouped")
        self.assertEqual(minimal["layout"]["preset"], "most_used")
        self.assertTrue(minimal["layout"]["expert"])
        full = L.plan_layout(REGISTRY, W.factory_workspace("Full", REGISTRY, GROUPS)["layout"],
                             group_order=GROUPS)
        small = L.plan_layout(REGISTRY, compact["layout"], group_order=GROUPS)
        self.assertLess(L.measure(small)[0], L.measure(full)[0] * 2)
        self.assertEqual(len(small.lines), 1)

    def test_factory_for_unknown_name_is_none(self):
        self.assertIsNone(W.factory_workspace("Mine", REGISTRY, GROUPS))
        self.assertEqual(W.factory_workspace("compact", REGISTRY, GROUPS)["name"], "Compact")

    def test_dock_positions(self):
        self.assertEqual(len(W.DOCK_POSITIONS), 11)
        for pos in ("above_timeline", "below_shelf", "left", "right"):
            self.assertIn(pos, W.DOCK_POSITIONS)          # 1.1.39 positions kept
        anchored = [p for _a, ps in W.DOCK_ANCHORS for p in ps]
        self.assertEqual(sorted(anchored), sorted(W.DOCK_POSITIONS))
        self.assertEqual(set(W.DOCK_LABELS), set(W.DOCK_POSITIONS))
        self.assertEqual(W.dock_orientation("left"), "vertical")
        self.assertEqual(W.dock_orientation("floating"), "horizontal")
        self.assertEqual(W.dock_orientation("below_status_line"), "horizontal")


class SaveLoadTests(unittest.TestCase):
    def test_round_trip(self):
        ws = mine(dock="below_status_line", align="right", icon_size=32)
        ws["layout"]["hidden"] = ["snap"]
        ws["layout"]["hidden_groups"] = ["pipeline"]
        store = store_with(ws, active="Blocking")
        again = W.decode_store(W.encode_store(store), REGISTRY, GROUPS)
        self.assertEqual(again, store)
        got = W.get_workspace(again, "blocking", REGISTRY, GROUPS)
        self.assertEqual(got["dock"], "below_status_line")
        self.assertEqual(got["align"], "right")
        self.assertEqual(got["icon_size"], 32)
        self.assertEqual(got["layout"]["hidden"], ["snap"])
        self.assertEqual(got["layout"]["hidden_groups"], ["pipeline"])
        self.assertEqual(again["active"], "Blocking")

    def test_get_returns_a_copy(self):
        store = store_with(mine())
        ws = W.get_workspace(store, "Blocking", REGISTRY, GROUPS)
        ws["layout"]["hidden"].append("snap")
        self.assertEqual(W.get_workspace(store, "Blocking", REGISTRY, GROUPS)["layout"]["hidden"], [])

    def test_unchanged_builtin_is_not_stored(self):
        store = store_with(W.factory_workspace("Full", REGISTRY, GROUPS))
        self.assertEqual(store["workspaces"], [])
        self.assertFalse(W.is_modified(store, "Full", REGISTRY, GROUPS))

    def test_changed_builtin_is_marked(self):
        ws = W.factory_workspace("Full", REGISTRY, GROUPS)
        ws["dock"] = "left"
        store = store_with(ws)
        self.assertTrue(W.is_modified(store, "Full", REGISTRY, GROUPS))
        self.assertEqual(W.display_name(store, "Full", REGISTRY, GROUPS), "Full *")
        self.assertEqual(W.display_name(store, "Compact", REGISTRY, GROUPS), "Compact")
        # Saving it back as shipped clears the mark.
        store = W.put_workspace(store, W.factory_workspace("Full", REGISTRY, GROUPS),
                                REGISTRY, GROUPS)
        self.assertFalse(W.is_modified(store, "Full", REGISTRY, GROUPS))

    def test_names_keep_user_order(self):
        store = store_with(mine("B"), mine("A"))
        self.assertEqual(W.names(store), ["Full", "Compact", "Minimal", "B", "A"])

    def test_put_replaces_same_name_any_case(self):
        store = store_with(mine("Blocking"), mine("BLOCKING", dock="right"))
        self.assertEqual(W.names(store)[3:], ["BLOCKING"])
        self.assertEqual(W.get_workspace(store, "blocking", REGISTRY, GROUPS)["dock"], "right")

    def test_too_many_workspaces(self):
        store = W.default_store()
        for n in range(W.MAX_WORKSPACES):
            store = W.put_workspace(store, mine("W%d" % n), REGISTRY, GROUPS)
        with self.assertRaises(ValueError):
            W.put_workspace(store, mine("One more"), REGISTRY, GROUPS)
        # Changing a built-in is still allowed.
        W.put_workspace(store, dict(W.factory_workspace("Full", REGISTRY, GROUPS),
                                    dock="left"), REGISTRY, GROUPS)


class BrokenDataTests(unittest.TestCase):
    def test_unreadable_store_falls_back_to_defaults(self):
        for raw in (None, "", "not json", "[]", "42", json.dumps({"version": 99}),
                    json.dumps({"version": 1, "workspaces": "nope"})):
            with self.subTest(raw=raw):
                store = W.decode_store(raw, REGISTRY, GROUPS)
                self.assertEqual(store["active"], "Full")
                self.assertEqual(W.names(store), list(W.BUILTIN_NAMES))

    def test_bad_entries_are_dropped_or_repaired(self):
        raw = json.dumps({"version": 1, "active": "Gone", "workspaces": [
            "junk", {"name": ""}, {"name": 5},
            {"name": "  Keep   me ", "dock": "ceiling", "align": "diagonal",
             "icon_size": True, "layout": {"preset": "nope", "hidden": ["snap", "zzz"]}},
            {"name": "keep me", "dock": "left"},
        ]})
        store = W.decode_store(raw, REGISTRY, GROUPS)
        self.assertEqual(W.names(store)[3:], ["Keep me"])
        ws = W.get_workspace(store, "Keep me", REGISTRY, GROUPS)
        self.assertEqual(ws["dock"], "above_timeline")
        self.assertEqual(ws["align"], "center")
        self.assertEqual(ws["icon_size"], 24)
        self.assertEqual(ws["layout"]["preset"], "full")
        self.assertEqual(ws["layout"]["hidden"], ["snap"])
        self.assertEqual(store["active"], "Full")          # "Gone" is not there

    def test_tools_new_to_the_registry_show(self):
        store = store_with(mine())
        raw = W.encode_store(store)
        bigger = REGISTRY + [_tool("library", "pipeline")]
        ws = W.get_workspace(W.decode_store(raw, bigger, GROUPS), "Blocking", bigger, GROUPS)
        self.assertIn("library", ws["layout"]["order"])
        self.assertNotIn("library", ws["layout"]["hidden"])

    def test_long_names_are_cut(self):
        ws = W.normalize_workspace(mine("x" * 80), REGISTRY, GROUPS)
        self.assertEqual(len(ws["name"]), W.MAX_NAME)


class EditTests(unittest.TestCase):
    def test_new_copies_the_source_and_activates_it(self):
        src = W.factory_workspace("Compact", REGISTRY, GROUPS)
        store = W.new_workspace(W.default_store(), "  Layout  2 ", src, REGISTRY, GROUPS)
        self.assertEqual(store["active"], "Layout 2")
        ws = W.get_workspace(store, "Layout 2", REGISTRY, GROUPS)
        self.assertEqual(ws["layout"]["preset"], "grouped")

    def test_new_name_checks(self):
        store = store_with(mine())
        src = mine()
        for bad in ("", "   ", "full", "blocking"):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                W.new_workspace(store, bad, src, REGISTRY, GROUPS)
        self.assertEqual(W.unique_name(store, "Blocking"), "Blocking 2")
        self.assertEqual(W.unique_name(store, "Fresh"), "Fresh")
        self.assertEqual(W.unique_name(store, ""), "My Workspace")

    def test_rename(self):
        store = store_with(mine(), active="Blocking")
        store = W.rename_workspace(store, "blocking", "Polish", REGISTRY, GROUPS)
        self.assertEqual(W.names(store)[3:], ["Polish"])
        self.assertEqual(store["active"], "Polish")
        # Same name in another case is fine; a taken name or a built-in is not.
        store = W.rename_workspace(store, "Polish", "POLISH", REGISTRY, GROUPS)
        with self.assertRaises(ValueError):
            W.rename_workspace(store, "POLISH", "Compact", REGISTRY, GROUPS)
        with self.assertRaises(ValueError):
            W.rename_workspace(store, "Full", "Mine", REGISTRY, GROUPS)
        with self.assertRaises(ValueError):
            W.rename_workspace(store, "Nobody", "Mine", REGISTRY, GROUPS)

    def test_delete(self):
        store = store_with(mine(), mine("Other"), active="Blocking")
        store = W.delete_workspace(store, "Blocking")
        self.assertEqual(W.names(store)[3:], ["Other"])
        self.assertEqual(store["active"], "Full")
        with self.assertRaises(ValueError):
            W.delete_workspace(store, "Minimal")
        self.assertEqual(W.delete_workspace(store, "nobody"), store)

    def test_restore_defaults(self):
        full = dict(W.factory_workspace("Full", REGISTRY, GROUPS), dock="right")
        compact = dict(W.factory_workspace("Compact", REGISTRY, GROUPS), icon_size=48)
        store = store_with(full, compact, mine())
        one = W.restore_defaults(store, "Full")
        self.assertFalse(W.is_modified(one, "Full", REGISTRY, GROUPS))
        self.assertTrue(W.is_modified(one, "Compact", REGISTRY, GROUPS))
        every = W.restore_defaults(store)
        self.assertFalse(W.is_modified(every, "Full", REGISTRY, GROUPS))
        self.assertFalse(W.is_modified(every, "Compact", REGISTRY, GROUPS))
        self.assertIn("Blocking", W.names(every))          # the user's own are kept
        self.assertEqual(W.restore_defaults(store, "Blocking"), store)

    def test_set_active(self):
        store = W.set_active(W.default_store(), "minimal")
        self.assertEqual(store["active"], "Minimal")
        with self.assertRaises(ValueError):
            W.set_active(store, "Nope")


class ImportExportTests(unittest.TestCase):
    def test_export_import_round_trip(self):
        ws = mine("Shared", dock="floating", align="left", icon_size=48)
        ws["layout"]["hidden_variants"] = {"pivot": ["world"]}
        ws["layout"]["pinned_variants"] = {"tangent": ["flat"]}
        text = W.export_workspace(W.normalize_workspace(ws, REGISTRY, GROUPS))
        self.assertEqual(json.loads(text)["kind"], W.EXPORT_KIND)
        back = W.import_workspace(text, REGISTRY, GROUPS)
        self.assertEqual(back, W.normalize_workspace(ws, REGISTRY, GROUPS))

    def test_import_rejects_other_files(self):
        for text in ("", "{", "[]", json.dumps({"kind": "something"}),
                     json.dumps({"kind": W.EXPORT_KIND, "version": 2, "workspace": {}}),
                     json.dumps({"kind": W.EXPORT_KIND, "version": 1, "workspace": []})):
            with self.subTest(text=text), self.assertRaises(ValueError):
                W.import_workspace(text, REGISTRY, GROUPS)

    def test_import_without_a_name_uses_the_file_name(self):
        text = json.dumps({"kind": W.EXPORT_KIND, "version": 1,
                           "workspace": {"name": "", "dock": "left"}})
        ws = W.import_workspace(text, REGISTRY, GROUPS, fallback_name="from_file")
        self.assertEqual(ws["name"], "from_file")
        self.assertEqual(ws["dock"], "left")

    def test_import_reads_an_old_layout_export(self):
        settings = L.default_settings(REGISTRY, GROUPS)
        settings.update(preset="grouped", hidden=["snap"])
        text = L.export_layout(settings, icon_size=32, align="right")
        ws = W.import_workspace(text, REGISTRY, GROUPS, fallback_name="Old")
        self.assertEqual(ws["name"], "Old")
        self.assertEqual(ws["layout"]["preset"], "grouped")
        self.assertEqual(ws["layout"]["hidden"], ["snap"])
        self.assertEqual(ws["icon_size"], 32)
        self.assertEqual(ws["align"], "right")
        self.assertEqual(ws["dock"], "above_timeline")

    def test_imported_unknown_tools_are_dropped(self):
        text = json.dumps({"kind": W.EXPORT_KIND, "version": 1, "workspace": {
            "name": "X", "layout": {"hidden": ["snap", "not_a_tool"],
                                    "hidden_groups": ["viewport", "no_group"]}}})
        ws = W.import_workspace(text, REGISTRY, GROUPS)
        self.assertEqual(ws["layout"]["hidden"], ["snap"])
        self.assertEqual(ws["layout"]["hidden_groups"], ["viewport"])


if __name__ == "__main__":
    unittest.main()
