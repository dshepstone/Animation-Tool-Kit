"""Every window keeps its close button.

Under PySide6, ``widget.windowFlags() & ~Qt.WindowContextHelpButtonHint``
also clears Qt.WindowCloseButtonHint, so the title bar's X stops working
(ATK 1.1.37's Arc Tracer window could not be closed). Use
``setWindowFlag(Qt.WindowContextHelpButtonHint, False)`` instead.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BAD = re.compile(r"windowFlags\(\)\s*&\s*~\s*(QtCore\.)?Qt\.WindowContextHelpButtonHint")


class CloseButtonTests(unittest.TestCase):
    def test_no_flag_mask_that_drops_the_close_button(self):
        offenders = []
        for base in ("animation tool kit scripts", "atk_toolbar"):
            for folder, _dirs, files in os.walk(os.path.join(ROOT, base)):
                for name in files:
                    if not name.endswith(".py"):
                        continue
                    path = os.path.join(folder, name)
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        for n, line in enumerate(fh, 1):
                            if BAD.search(line):
                                offenders.append("%s:%d" % (os.path.relpath(path, ROOT), n))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
