"""The post-install What's New dialog: notes lookup and markdown rendering.

Only the plain-Python half of ``atk_whats_new`` is tested; the module is
loaded straight from its file so neither Maya nor Qt is needed.
"""
import importlib.util
from pathlib import Path
import re
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("atk_whats_new", ROOT / "atk_toolbar" / "atk_whats_new.py")
whats_new = importlib.util.module_from_spec(spec)
spec.loader.exec_module(whats_new)


class WhatsNewTests(unittest.TestCase):
    def test_release_date_is_set_and_formatted(self):
        init = (ROOT / "atk_toolbar" / "__init__.py").read_text(encoding="utf-8")
        date = re.search(r'__release_date__ = "([^"]+)"', init).group(1)
        self.assertRegex(whats_new.format_release_date(date), r"^[A-Z][a-z]+ \d{1,2}, \d{4}$")
        self.assertEqual(whats_new.format_release_date("2026-11-05"), "November 5, 2026")
        self.assertEqual(whats_new.format_release_date("soon"), "soon")

    def test_release_url_uses_the_tag_format(self):
        self.assertEqual(whats_new.release_url("1.1.34"),
                         "https://github.com/dshepstone/Animation-Tool-Kit/releases/tag/ATK_1.1.34")

    def test_finds_notes_in_first_folder_that_has_them(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            path = Path(b) / "Animation_Tool_Kit_v9.9.9_Release_Notes.md"
            path.write_text("# x", encoding="utf-8")
            self.assertEqual(whats_new.find_release_notes("9.9.9", [None, a, b]), str(path))
            self.assertIsNone(whats_new.find_release_notes("9.9.8", [a, b]))

    def test_split_takes_release_name_from_title(self):
        name, body = whats_new.split_release_notes(
            "# Animation Tool Kit 1.1.34 — Mirror Pose\n\nNew tool.\n")
        self.assertEqual(name, "Mirror Pose")
        self.assertEqual(body, "New tool.")
        self.assertEqual(whats_new.split_release_notes("No heading")[1], "No heading")

    def test_markdown_rendering(self):
        out = whats_new.markdown_to_html(
            "## New\n\n- one **bold**\n  wrapped line\n- two `code`\n\n"
            "See [notes](https://example.com) & *more*.\n\n1. first\n2. second\n")
        self.assertIn("<ul", out)
        self.assertIn("one <b>bold</b> wrapped line</li>", out)
        self.assertIn("<code", out)
        self.assertIn('href="https://example.com"', out)
        self.assertIn("&amp;", out)
        self.assertIn("<i>more</i>", out)
        self.assertIn("<ol", out)
        self.assertEqual(out.count("<li"), 4)

    def test_current_release_notes_render(self):
        init = (ROOT / "atk_toolbar" / "__init__.py").read_text(encoding="utf-8")
        version = re.search(r'__version__ = "([\d.]+)"', init).group(1)
        notes = whats_new.find_release_notes(version, [str(ROOT)])
        self.assertIsNotNone(notes)
        html = whats_new.build_notes_html(version, "2026-11-25", Path(notes).read_text(encoding="utf-8"))
        self.assertIn("Version %s" % version, html)
        self.assertIn("New in this release", html)
        self.assertNotIn("**", html)

    def test_missing_notes_link_to_github(self):
        html = whats_new.build_notes_html("1.2.3", "", "")
        self.assertIn("releases/tag/ATK_1.2.3", html)

    def test_dialog_version_matches_github_release(self):
        """The dialog shows __version__ and links to tag ATK_<version>; the
        release workflow must publish exactly that tag and ZIP."""
        init = (ROOT / "atk_toolbar" / "__init__.py").read_text(encoding="utf-8")
        version = re.search(r'__version__ = "([\d.]+)"', init).group(1)
        workflow = (ROOT / ".github" / "workflows" / "playblast-tests.yml").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"--version (\S+)", workflow)), {version})
        self.assertEqual(set(re.findall(r"ATK_(\d+\.\d+\.\d+)", workflow)), {version})
        self.assertEqual(set(re.findall(r"ATK (\d+\.\d+\.\d+)", workflow)), {version})
        self.assertEqual(set(re.findall(r"AnimationToolKit_v(\d+_\d+_\d+)", workflow)),
                         {version.replace(".", "_")})
        self.assertIn("ATK_%s" % version, whats_new.release_url(version))

    def test_installer_opens_dialog_and_copies_notes(self):
        mel = (ROOT / "install_atk_toolbar.mel").read_text(encoding="utf-8")
        self.assertIn("atk_whats_new", mel)
        self.assertIn("_Release_Notes.md", mel)

    def test_installer_finish_is_not_lowest_priority(self):
        # A lowest-priority evalDeferred can starve forever in a busy Maya
        # session, so the toolbar and the "Installation complete" dialog
        # never appeared (Maya 2027.1).
        mel = (ROOT / "install_atk_toolbar.mel").read_text(encoding="utf-8")
        self.assertIn('evalDeferred "atk__finishInstall"', mel)
        self.assertNotRegex(mel, r"evalDeferred\s+-lowestPriority")


if __name__ == "__main__":
    unittest.main()
