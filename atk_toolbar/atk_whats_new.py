"""ATK "Installation complete" / What's New dialog.

Shown by ``install_atk_toolbar.mel`` once the toolbar has been installed, and
from the toolbar's settings menu (right-click the gear) afterwards.  It shows
the version, the release date and the release notes of this version, with
links to the GitHub release notes and shepstone.ca.

The notes come from ``Animation_Tool_Kit_vX.Y.Z_Release_Notes.md``.  The
release ZIP ships it next to the installer, and the installer copies it into
the installed ``atk_toolbar`` package so the dialog can be opened again later.

Everything above the ``Qt`` section is plain Python so it can be tested
without Maya.
"""

import datetime
import html
import os
import re

REPO_URL = "https://github.com/dshepstone/Animation-Tool-Kit"
WEBSITE_URL = "https://shepstone.ca/software"
WEBSITE_LABEL = "shepstone.ca/software"

NOTES_PATTERN = "Animation_Tool_Kit_v{0}_Release_Notes.md"

# Colours taken from the ATK logo.
ACCENT = "#19d6e8"      # cyan
ACCENT_DARK = "#1257e6"  # blue
BG = "#1b2028"
PANEL_BG = "#161a21"
TEXT = "#eef1f5"
MUTED = "#b4bcc8"


# ---------------------------------------------------------------------------
# Plain-Python helpers (no Maya, no Qt)
# ---------------------------------------------------------------------------
def package_version():
    from . import __version__
    return __version__


def package_release_date():
    from . import __release_date__
    return __release_date__


def release_url(version):
    """GitHub page of the release, tagged ATK_X.Y.Z."""
    return "{0}/releases/tag/ATK_{1}".format(REPO_URL, version)


def format_release_date(value):
    """'2026-11-25' -> 'November 25, 2026'.  Anything else is returned as is."""
    try:
        day = datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return value or ""
    return "{0} {1}, {2}".format(day.strftime("%B"), day.day, day.year)


def find_release_notes(version, search_dirs):
    """Path of this version's release notes in the first folder that has them."""
    name = NOTES_PATTERN.format(version)
    for folder in search_dirs:
        if not folder:
            continue
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return None


def split_release_notes(text):
    """Split notes into (release name, body).

    The first ``# Animation Tool Kit 1.1.34 — Mirror Pose`` heading becomes
    the release name ("Mirror Pose"); the dialog shows the version itself, so
    the heading is dropped from the body.
    """
    lines = text.splitlines()
    name = ""
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        match = re.match(r"#\s+(.*)$", line.strip())
        if match:
            title = match.group(1).strip()
            parts = re.split(r"\s+[—–-]\s+", title, maxsplit=1)
            name = parts[1].strip() if len(parts) == 2 else ""
            lines = lines[index + 1:]
        break
    return name, "\n".join(lines).strip()


_INLINE_CODE = re.compile(r"`([^`]+)`")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")


def _inline(text):
    """Markdown inline markup -> HTML (code, links, bold, italic)."""
    pieces = []
    last = 0
    for match in _INLINE_CODE.finditer(text):
        pieces.append(_inline_plain(text[last:match.start()]))
        pieces.append('<code style="color:%s;">%s</code>' % (ACCENT, html.escape(match.group(1))))
        last = match.end()
    pieces.append(_inline_plain(text[last:]))
    return "".join(pieces)


def _inline_plain(text):
    text = html.escape(text, quote=False)
    text = _LINK.sub(lambda m: '<a href="%s" style="color:%s;">%s</a>' % (
        html.escape(m.group(2), quote=True), ACCENT, m.group(1)), text)
    text = _BOLD.sub(r"<b>\1</b>", text)
    text = _ITALIC.sub(r"<i>\1</i>", text)
    return text


# Heading sizes in the dialog, by markdown level (# is dropped by
# split_release_notes, so ## is the top level inside the notes).
_HEADING_STYLE = {
    1: "font-size:17px; font-weight:700; margin-top:16px; margin-bottom:4px;",
    2: "font-size:16px; font-weight:700; margin-top:14px; margin-bottom:4px;",
    3: "font-size:14px; font-weight:700; margin-top:10px; margin-bottom:2px;",
}


def markdown_to_html(text):
    """Small markdown -> HTML converter for release notes.

    Covers what the notes use: headings, paragraphs, bullet and numbered
    lists (with wrapped lines), bold, italic, inline code and links.
    """
    out = []
    para = []
    items = []
    list_tag = [None]

    def flush_para():
        if para:
            out.append('<p style="margin-top:4px; margin-bottom:6px;">%s</p>'
                       % _inline(" ".join(para)))
            del para[:]

    def flush_list():
        if items:
            tag = list_tag[0]
            out.append('<%s style="margin-top:2px; margin-bottom:6px;">%s</%s>' % (
                tag,
                "".join('<li style="margin-bottom:3px;">%s</li>' % _inline(i) for i in items),
                tag))
            del items[:]
        list_tag[0] = None

    in_code = False
    code_lines = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                out.append('<pre style="color:%s;">%s</pre>' % (MUTED, html.escape("\n".join(code_lines))))
                code_lines = []
                in_code = False
            else:
                flush_para()
                flush_list()
                in_code = True
            continue
        if in_code:
            code_lines.append(raw)
            continue

        stripped = line.strip()
        if not stripped:
            flush_para()
            if not items:
                flush_list()
            continue

        heading = re.match(r"(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_para()
            flush_list()
            level = min(max(len(heading.group(1)) - 1, 1), 3)
            out.append('<p style="%s">%s</p>' % (_HEADING_STYLE[level], _inline(heading.group(2))))
            continue

        bullet = re.match(r"[-*+]\s+(.*)$", stripped)
        number = re.match(r"\d+[.)]\s+(.*)$", stripped)
        if bullet or number:
            tag = "ul" if bullet else "ol"
            flush_para()
            if items and list_tag[0] != tag:
                flush_list()
            list_tag[0] = tag
            items.append((bullet or number).group(1))
            continue

        if items and raw[:1] in (" ", "\t"):
            items[-1] += " " + stripped     # wrapped list item
            continue

        flush_list()
        para.append(stripped)

    if in_code and code_lines:
        out.append('<pre>%s</pre>' % html.escape("\n".join(code_lines)))
    flush_para()
    flush_list()
    return "\n".join(out)


def build_notes_html(version, release_date, notes_text):
    """The scrolling body of the dialog: version, date and the notes."""
    name, body = split_release_notes(notes_text or "")
    parts = ['<div style="color:%s; font-size:14px;">' % TEXT]
    parts.append('<p style="font-size:22px; font-weight:700; margin:0;">Version %s</p>'
                 % html.escape(version))
    date_text = format_release_date(release_date)
    if date_text:
        parts.append('<p style="color:%s; margin-top:0; margin-bottom:10px;">Released %s</p>'
                     % (MUTED, html.escape(date_text)))
    parts.append('<p style="font-size:19px; font-weight:700; margin-top:14px; margin-bottom:2px;">'
                 'New in this release</p>')
    if name:
        parts.append('<p style="color:%s; font-size:15px; font-weight:700; margin-top:2px;">%s</p>'
                     % (ACCENT, html.escape(name)))
    if body:
        parts.append(markdown_to_html(body))
    else:
        parts.append('<p style="color:%s;">The release notes for this version were not found. '
                     'See <a href="%s" style="color:%s;">the GitHub release notes</a>.</p>'
                     % (MUTED, release_url(version), ACCENT))
    parts.append("</div>")
    return "\n".join(parts)


def _notes_search_dirs(extra_dirs=()):
    here = os.path.dirname(os.path.abspath(__file__))
    return list(extra_dirs) + [here, os.path.dirname(here)]


# ---------------------------------------------------------------------------
# Qt dialog
# ---------------------------------------------------------------------------
_dialog = None


def _qt():
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtGui, QtWidgets
    return QtCore, QtGui, QtWidgets


def _maya_main_window():
    try:
        from maya import OpenMayaUI as omui
        try:
            from shiboken6 import wrapInstance
        except ImportError:
            from shiboken2 import wrapInstance
        _, _, QtWidgets = _qt()
        ptr = omui.MQtUtil.mainWindow()
        if ptr:
            return wrapInstance(int(ptr), QtWidgets.QWidget)
    except Exception:
        pass
    return None


def _logo_path():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.path.join(here, "icons", "ATK_Logo.png")]
    try:
        import maya.cmds as cmds
        candidates.append(os.path.join(cmds.internalVar(userPrefDir=True), "icons", "ATK_Logo.png"))
    except Exception:
        pass
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


_STYLE = """
QDialog#ATKWhatsNew {{ background: {bg}; }}
QFrame#ATKAccentLine {{ background: {accent}; border: none; }}
QLabel {{ color: {text}; background: transparent; }}
QLabel#ATKTitle {{ font-size: 30px; font-weight: 700; }}
QLabel#ATKSubtitle {{ color: {muted}; font-size: 16px; }}
QLabel#ATKHint {{ color: {muted}; font-size: 12px; }}
QTextBrowser {{
    background: {panel}; color: {text};
    border: 1px solid #3a414d; border-radius: 2px;
    padding: 14px 18px;
    selection-background-color: {accent_dark};
}}
QScrollBar:vertical {{ background: {panel}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #4a525e; border-radius: 4px; min-height: 30px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: #5d6673; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QPushButton#ATKClose {{
    color: {text}; background: transparent;
    border: 2px solid {accent}; border-radius: 2px;
    font-size: 15px; font-weight: 600;
    padding: 7px 34px; min-width: 110px;
}}
QPushButton#ATKClose:hover {{ background: rgba(25, 214, 232, 40); }}
QPushButton#ATKClose:pressed {{ background: rgba(25, 214, 232, 80); }}
""".format(bg=BG, panel=PANEL_BG, text=TEXT, muted=MUTED,
           accent=ACCENT, accent_dark=ACCENT_DARK)


def _link_html(url, label):
    return ('<a href="%s" style="color:%s; text-decoration:underline;">%s</a>'
            % (html.escape(url, quote=True), ACCENT, html.escape(label)))


def show(version=None, release_date=None, notes_path=None, search_dirs=(),
         installed=True, shelf=None, parent=None):
    """Open the dialog.  Returns it (non-modal; kept alive in ``_dialog``).

    installed:  True for the "Installation complete" header shown after an
                install, False for the plain "What's New" header.
    shelf:      name of the shelf the ATK button was added to, for the hint.
    """
    global _dialog
    QtCore, QtGui, QtWidgets = _qt()

    version = version or package_version()
    if release_date is None:
        try:
            release_date = package_release_date()
        except ImportError:
            release_date = ""
    if notes_path is None:
        notes_path = find_release_notes(version, _notes_search_dirs(search_dirs))
    notes_text = ""
    if notes_path and os.path.isfile(notes_path):
        with open(notes_path, "r", encoding="utf-8") as handle:
            notes_text = handle.read()

    if _dialog is not None:
        try:
            _dialog.close()
            _dialog.deleteLater()
        except RuntimeError:
            pass
        _dialog = None

    dlg = QtWidgets.QDialog(parent or _maya_main_window())
    dlg.setObjectName("ATKWhatsNew")
    dlg.setWindowTitle("Animation Tool Kit for Maya")
    dlg.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)  # keeps the close button
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
    dlg.setStyleSheet(_STYLE)
    dlg.resize(720, 560)
    dlg.setMinimumSize(520, 400)

    root = QtWidgets.QVBoxLayout(dlg)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    accent = QtWidgets.QFrame()
    accent.setObjectName("ATKAccentLine")
    accent.setFixedHeight(2)
    root.addWidget(accent)

    body = QtWidgets.QVBoxLayout()
    body.setContentsMargins(20, 14, 20, 18)
    body.setSpacing(12)
    root.addLayout(body)

    # Header: logo + title + subtitle
    header = QtWidgets.QHBoxLayout()
    header.setSpacing(22)
    logo = QtWidgets.QLabel()
    logo_file = _logo_path()
    if logo_file:
        pix = QtGui.QPixmap(logo_file)
        if not pix.isNull():
            logo.setPixmap(pix.scaled(132, 132, QtCore.Qt.KeepAspectRatio,
                                      QtCore.Qt.SmoothTransformation))
    logo.setFixedSize(132, 132)
    logo.setAlignment(QtCore.Qt.AlignCenter)
    header.addWidget(logo)

    titles = QtWidgets.QVBoxLayout()
    titles.setSpacing(2)
    titles.addStretch(1)
    title = QtWidgets.QLabel("Installation complete" if installed else "What's new in ATK")
    title.setObjectName("ATKTitle")
    titles.addWidget(title)
    subtitle = QtWidgets.QLabel(
        "ATK {0} is ready to use in Maya.".format(version) if installed
        else "You are running ATK {0}.".format(version))
    subtitle.setObjectName("ATKSubtitle")
    titles.addWidget(subtitle)
    if installed:
        where = 'the "{0}" shelf'.format(shelf) if shelf else "your shelf"
        hint = QtWidgets.QLabel(
            "Click the ATK button on {0} to show or hide the toolbar.".format(where))
        hint.setObjectName("ATKHint")
        hint.setWordWrap(True)
        titles.addWidget(hint)
    titles.addStretch(1)
    header.addLayout(titles, 1)
    body.addLayout(header)

    # Release notes
    notes = QtWidgets.QTextBrowser()
    notes.setOpenExternalLinks(True)
    notes.document().setDocumentMargin(4)
    notes.setHtml(build_notes_html(version, release_date, notes_text))
    body.addWidget(notes, 1)

    # Footer: links + Close
    footer = QtWidgets.QHBoxLayout()
    footer.setSpacing(18)
    links = QtWidgets.QLabel(
        _link_html(release_url(version), "View GitHub release notes")
        + '&nbsp;&nbsp;<span style="color:#4a525e;">|</span>&nbsp;&nbsp;'
        + _link_html(WEBSITE_URL, WEBSITE_LABEL))
    links.setTextFormat(QtCore.Qt.RichText)
    links.setOpenExternalLinks(True)
    links.setStyleSheet("font-size: 15px;")
    footer.addWidget(links)
    footer.addStretch(1)
    close_btn = QtWidgets.QPushButton("Close")
    close_btn.setObjectName("ATKClose")
    close_btn.setCursor(QtCore.Qt.PointingHandCursor)
    close_btn.setDefault(True)
    close_btn.clicked.connect(dlg.accept)
    footer.addWidget(close_btn)
    body.addLayout(footer)

    _dialog = dlg
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg
