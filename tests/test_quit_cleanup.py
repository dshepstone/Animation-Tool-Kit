"""Quitting Maya: the toolbar's quit clean-up leaves no ATK Qt object alive.

Qt objects of Python classes that outlive the interpreter are torn down by
shiboken after Python has finalized, which crashes Maya on exit (access
violation in pyside6 / shiboken6).
"""
import gc
import unittest
from unittest import mock

from test_toolbar_layout_qt import QtWidgets, _FakeMayaCase

if QtWidgets is not None:
    import shiboken6
    from PySide6 import QtCore


@unittest.skipIf(QtWidgets is None, "PySide6 is required")
class QuitCleanupTests(_FakeMayaCase):
    def live_atk_objects(self):
        roots = self.tb._atk_module_roots()
        out = []
        for obj in gc.get_objects():
            try:
                if (isinstance(obj, QtCore.QObject)
                        and (type(obj).__module__ or "").split(".")[0] in roots
                        and shiboken6.isValid(obj)):
                    out.append(type(obj).__name__)
            except Exception:
                continue
        return out

    def test_quit_deletes_toolbar_windows_and_filters(self):
        import importlib
        ui = importlib.import_module("atk_toolbar.atk_search_ui")
        host = QtWidgets.QWidget()
        self.configure("horizontal")
        self.tb.ATKToolbarWidget(parent=host)
        host.show()
        ui.show()
        ui.show_hotkeys()
        loose = self.tb._DockWatcher()            # unparented event filter
        self.app.processEvents()
        self.assertTrue(self.live_atk_objects())
        with mock.patch.object(self.tb, "_live_control_widget", lambda: host):
            self.tb._shutdown_cleanup()
        self.app.processEvents()
        self.assertEqual(self.live_atk_objects(), [])
        self.assertFalse(shiboken6.isValid(loose))
        self.assertTrue(shiboken6.isValid(host))  # Maya's own widget stays
        host.deleteLater()

    def test_atk_toolbar_windows_count_as_atk(self):
        self.assertIn("atk_toolbar", self.tb._atk_module_roots())


if __name__ == "__main__":
    unittest.main()
