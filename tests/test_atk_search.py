"""ATK Search: the command list, ranking, completion, hotkey text and the
window (offscreen, fake Maya; see test_toolbar_layout_qt)."""
import unittest

from test_toolbar_layout_qt import QtWidgets, _FakeMayaCase


@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class SearchTests(_FakeMayaCase):
    @classmethod
    def setUpClass(cls):
        super(SearchTests, cls).setUpClass()
        import importlib
        cls.s = importlib.import_module("atk_toolbar.atk_search")
        cls.ui = importlib.import_module("atk_toolbar.atk_search_ui")

    def index(self):
        return self.s.build_index(installed=self.loader.is_tool_installed)

    def test_every_kind_of_command_is_listed(self):
        ids = {e["id"] for e in self.index()}
        self.assertIn("atk:search", ids)
        self.assertIn("atk:hotkeys", ids)
        self.assertIn("tool:arc_tracer", ids)
        self.assertIn("click:arc_tracer", ids)
        self.assertIn("button:tangent_tools:auto_legacy", ids)
        self.assertNotIn("menu:tangent_tools:flow_tangent", ids)     # same name as its button
        self.assertIn("menu:tangent_tools:bounce_tangent", ids)
        self.assertGreater(len(ids), 100)

    def test_ids_are_unique_and_not_installed_tools_are_left_out(self):
        index = self.index()
        ids = [e["id"] for e in index]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse([i for i in ids if ":inbetweener" in i or ":add_remove" in i])

    def test_every_command_resolves_to_a_function(self):
        for e in self.index():
            kind, _, rest = e["id"].partition(":")
            if kind == "atk":
                continue
            tool = self.loader._tool_by_id(e["tool_id"])
            self.assertIsNotNone(tool, e["id"])
            if kind == "button":
                vid = rest.split(":")[1]
                self.assertTrue(any(v["id"] == vid for v in tool["variants"]), e["id"])
            if kind == "menu":
                fn = rest.split(":")[1]
                self.assertTrue(any(a and a[1] == fn for a in tool["context_actions"]), e["id"])

    def test_descriptions_are_plain_text(self):
        for e in self.index():
            self.assertNotIn("<br", e["description"], e["id"])
            self.assertNotIn("<b>", e["description"], e["id"])

    def test_ranking(self):
        index = self.index()
        top = lambda q: self.s.search(q, index)[0]["label"]
        self.assertEqual(top("arc tracer"), "Arc Tracer")
        self.assertEqual(top("tangent tools"), "Tangent Tools")
        self.assertTrue(top("bounce").lower().startswith("bounce"))
        labels = [e["label"] for e in self.s.search("reset whole", index)]
        self.assertTrue(any("Whole Character" in l for l in labels), labels)
        self.assertEqual(self.s.search("zzqqxx", index), [])

    def test_misspelt_letters_still_find_a_tool(self):
        labels = [e["label"] for e in self.s.search("trcr", self.index())]
        self.assertIn("Arc Tracer", labels)

    def test_completion(self):
        results = self.s.search("arc tr", self.index())
        self.assertEqual(self.s.completion("arc tr", results), "acer")
        self.assertEqual(self.s.completion("", results), "")

    def test_hotkey_text_round_trip(self):
        self.assertEqual(self.s.hotkey_text("k", ctl=True, sht=True), "Ctrl+Shift+K")
        self.assertEqual(self.s.parse_hotkey("Ctrl+Shift+K"), ("k", True, False, True))
        self.assertEqual(self.s.parse_hotkey("Alt+F5"), ("F5", False, True, False))
        self.assertEqual(self.s.runtime_command_name("button:tangent_tools:auto_legacy"),
                         "ATK_button_tangent_tools_auto_legacy")

    def test_shelf_and_hotkey_command_string_runs_the_id(self):
        cmd = self.s.run_command_string("menu:tangent_tools:bounce_tangent")
        self.assertIn("atk_toolbar.atk_search", cmd)
        self.assertIn("'menu:tangent_tools:bounce_tangent'", cmd)

    def test_run_routes_each_kind(self):
        calls = []
        from unittest import mock
        with mock.patch.object(self.loader, "launch_tool", lambda t: calls.append(("tool", t))), \
             mock.patch.object(self.loader, "launch_tool_fn", lambda t, f=None: calls.append(("fn", t, f))), \
             mock.patch.object(self.loader, "launch_variant", lambda t, v: calls.append(("var", t, v))):
            self.s.run("tool:arc_tracer")
            self.s.run("click:arc_tracer")
            self.s.run("button:tangent_tools:auto_legacy")
            self.s.run("menu:tangent_tools:bounce_tangent")
        self.assertEqual(calls, [("tool", "arc_tracer"), ("fn", "arc_tracer", "click"),
                                 ("var", "tangent_tools", "auto_legacy"),
                                 ("fn", "tangent_tools", "bounce_tangent")])
        self.assertEqual(self.s.recent()[0], "menu:tangent_tools:bounce_tangent")

    def test_window_lists_and_filters(self):
        w = self.ui.SearchWindow()
        self.widgets.append(w)
        w.reload_index()
        w._refresh()
        self.assertGreater(w.list.count(), 20)
        w.field.setText("arc tra")
        self.assertEqual(w._current()["label"], "Arc Tracer")
        self.assertEqual(w.field.ghost, "cer")
        self.assertTrue(w.b_run.isEnabled())

    def test_search_button_is_on_the_toolbar(self):
        w = self.build("horizontal")
        self.assertIsNotNone(w.findChild(QtWidgets.QToolButton, "atkSearchButton"))


if __name__ == "__main__":
    unittest.main()
