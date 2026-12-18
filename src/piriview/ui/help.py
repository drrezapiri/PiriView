"""Account-independent Help actions and a local, selectable document reader."""
from html import escape
from importlib import metadata, resources
from pathlib import Path
import json
import posixpath
import re
import textwrap

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QImage, QPixmap, QTextImageFormat, QKeySequence, QPalette, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLineEdit,
    QMessageBox, QPushButton, QTextBrowser, QVBoxLayout, QTreeWidget, QTreeWidgetItem, QLabel, QScrollArea,
)

import piriview
from piriview.ui.splash import splash_pixmap

REPOSITORY = "https://github.com/drrezapiri/PiriView"
ISSUES = REPOSITORY + "/issues/new"
GUIDE = "docs/USER_GUIDE.md"
CITATION = "CITATION.cff"
NOTICES = "THIRD_PARTY_NOTICES.md"
ABOUT = "about"
PAGES = {
    GUIDE: "User Guide",
    "FAQ.md": "Frequently Asked Questions",
    "docs/INSTALLATION.md": "Installation",
    "docs/ACCOUNTS.md": "Optional collaboration",
    "account.example.json": "Account configuration example",
    "docs/OPEN_IMPORT.md": "Open images and segmentations",
    "docs/PROJECT_FORMAT.md": "Project storage and access",
    "docs/SELECTIVE_EXPORT.md": "Image and segmentation export",
    "docs/STATISTICS_SPEC.md": "Statistics",
    "docs/LARGE_HEATMAPS.md": "Large heatmaps",
    "docs/EXTERNAL_NNUNET_IMPORT.md": "External nnU-Net models",
    "docs/ai/MODEL_REGISTRY.md": "AI model registry",
    CITATION: "Cite PiriView",
    "LICENSE": "License",
    NOTICES: "Third-Party Notices",
    "licenses/Apache-2.0.txt": "Apache License 2.0",
    "licenses/nnUNet-2.8.1.txt": "nnU-Net licensing and attribution",
    "COPYRIGHT.md": "Copyright and provenance",
    "DISCLAIMER.md": "Research use and validation",
    "SECURITY.md": "Security and privacy",
    "CONTRIBUTING.md": "Contributing",
    ABOUT: "About PiriView",
}
DISCLAIMER = (
    "PiriView is developed for medical imaging research and educational purposes. "
    "It has not been validated for clinical diagnostic use. Users are responsible for "
    "independently verifying results and determining suitability for their intended application."
)


def application_version():
    try:
        return metadata.version("piriview")
    except metadata.PackageNotFoundError:
        return piriview.__version__


def _root():
    root = resources.files("piriview").joinpath("help_data")
    if not root.is_dir():
        # A source or editable install reads the same originals as the wheel builder.
        checkout = Path(__file__).resolve().parents[3]
        if (checkout / "src/piriview/ui/help.py").resolve() == Path(__file__).resolve():
            root = checkout
    return root


def _catalogue():
    try:
        data = json.loads(_root().joinpath("docs", "catalogue.json").read_text(encoding="utf-8"))
        if not isinstance(data["topics"], dict) or not isinstance(data["synonyms"], list):
            raise ValueError()
        if not all(isinstance(group, list) and all(isinstance(s, str) for s in group)
                   for group in data["synonyms"]):
            raise ValueError()
        for key, entry in data["topics"].items():
            if (not re.fullmatch(r"[a-z0-9-]+", key)
                    or entry["path"] not in (f"docs/manual/{key}.md", f"docs/reference/{key}.md")
                    or not all(isinstance(entry[name], str) for name in ("title", "group", "keywords"))
                    or not isinstance(entry["related"], list)
                    or not all(isinstance(k, str) for k in entry["related"])
                    or not all(re.fullmatch(r"[a-z0-9-]+", fig) for fig in entry["figures"])):
                raise ValueError()
        return data
    except (OSError, ValueError, TypeError, KeyError):
        return {"topics": {}, "synonyms": []}


CATALOGUE = _catalogue()
TOPICS = CATALOGUE["topics"]
BY_PATH = {entry["path"]: entry for entry in TOPICS.values()}
PAGES.update({path: entry["title"] for path, entry in BY_PATH.items()})
FIGURES = {name for entry in TOPICS.values() for name in entry["figures"]}
IMAGE = re.compile(r"^!\[([^\]]+)\]\(\.\./assets/manual/([a-z0-9-]+)\.png\)$", re.M)


def topic_page(key):
    """Stable route for callers, including future per-tool Help."""
    return TOPICS.get(key, {}).get("path", GUIDE)


def read_page(page):
    if page not in PAGES or page == ABOUT:
        raise FileNotFoundError(page)
    return _root().joinpath(*page.split("/")).read_text(encoding="utf-8")


def read_figure(name):
    if name not in FIGURES:
        raise FileNotFoundError(name)
    data = _root().joinpath("docs", "assets", "manual", name + ".png").read_bytes()
    image = QImage.fromData(data)
    if image.isNull():
        raise ValueError(name)
    return image


def search_sections(page, text, query):
    """Rank matches by section. Keep a visible phrase for the reader cursor."""
    query = query.strip().casefold()
    variants = next((group for group in CATALOGUE["synonyms"] if query in group), ())
    terms = list(dict.fromkeys([query, *variants]))
    entry = BY_PATH.get(page, {})
    parts = re.split(r"(?m)^#{1,3} +", text) if page.endswith(".md") else [text]
    for i, section in enumerate(parts):
        if not section.strip():
            continue
        plain = re.sub(r"!?\[([^\]]+)\]\([^)]+\)", r"\1", section).replace("**", "").replace("`", "")
        heading = plain.splitlines()[0].strip() if i else PAGES[page]
        body = plain.casefold()
        for term in terms:
            if (term in body and (len(term) > 2
                                  or re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", body))):
                rank = (0 if term in heading.casefold() else 2) + int(term != query)
                yield rank, heading, term
                break
        else:
            if i == 1 and any(t in entry.get("keywords", "") for t in terms):
                yield 4, heading, ""


class IllustratedReader(QTextBrowser):
    """Only registered packaged images are inserted. Never resolve arbitrary URLs."""
    def loadResource(self, kind, url):
        return None

    def render(self, page, text):
        pictures = {}

        def figure(match):
            caption, name = match.groups()
            try:
                pictures[name] = read_figure(name)
            except (OSError, ValueError):
                return f"**Figure unavailable. Repair the installation.** {caption}"
            return f"PVIMAGE-{name}-END\n\n{caption} · [Enlarge figure](figure:{name})"

        rendered = IMAGE.sub(figure, text)
        if page == GUIDE and not TOPICS:
            rendered = "**Manual catalogue unavailable. Repair the installation.**\n\n" + rendered
        related = BY_PATH.get(page, {}).get("related", [])
        if related:
            rendered += "\n\n### Related topics\n\n" + " · ".join(
                f"[{TOPICS[k]['title']}](topic:{k})" for k in dict.fromkeys(related) if k in TOPICS)
        self.setMarkdown(rendered)
        for name, image in pictures.items():
            cursor = self.document().find(f"PVIMAGE-{name}-END")
            if cursor.isNull():
                continue
            url = "picture:" + name
            self.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), image)
            fmt = QTextImageFormat()
            fmt.setName(url)
            fmt.setWidth(min(image.width(), max(60, self.viewport().width() - 48)))
            cursor.insertImage(fmt)
        self.document().setModified(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        doc = self.document()
        cursor = doc.find("\ufffc")
        while not cursor.isNull():
            fmt = cursor.charFormat().toImageFormat()
            if fmt.isValid() and fmt.name().startswith("picture:"):
                image = doc.resource(QTextDocument.ResourceType.ImageResource, QUrl(fmt.name()))
                if isinstance(image, QImage):
                    width = min(image.width(), max(60, event.size().width() - 48))
                    if fmt.width() != width:
                        fmt.setWidth(width)
                        cursor.setCharFormat(fmt)
            cursor = doc.find("\ufffc", cursor)


def open_web(parent, url):
    if not QDesktopServices.openUrl(QUrl(url)):
        QMessageBox.warning(parent, "PiriView", f"Could not open the browser.\n{url}")


def report_issue(parent):
    answer = QMessageBox.warning(
        parent, "Report an Issue",
        "GitHub Issues is for ordinary bugs. Use synthetic examples only. Never submit "
        "patient data, identifiable screenshots, credentials or sensitive project files. "
        "Omit confidential institutional information, raw logs and private links.\n\n"
        "For security vulnerabilities, cancel. "
        "Use GitHub private vulnerability reporting when enabled. If unavailable, keep details private. See Security and privacy in Help for private reporting.\n\nOpen GitHub Issues?",
        QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    if answer == QMessageBox.StandardButton.Open:
        open_web(parent, ISSUES)


class TopicTree(QTreeWidget):
    """Qt elides long tree labels even when wordWrap is set on some platforms."""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.wrap_labels()

    def wrap_labels(self):
        for i in range(self.topLevelItemCount()):
            group = self.topLevelItem(i)
            for item in [group] + [group.child(j) for j in range(group.childCount())]:
                label = item.toolTip(0) or item.text(0)
                item.setToolTip(0, label)
                width = self.viewport().width() - (2 if item.parent() else 1)*self.indentation() - 12
                chars = max(10, int(width / max(1, self.fontMetrics().averageCharWidth()+1)))
                item.setText(0, textwrap.fill(label, width=chars))


class HelpDialog(QDialog):
    def __init__(self, parent, page):
        super().__init__(parent)
        self.history = []
        self.future = []
        self.documents = {}
        self.page = None
        layout = QVBoxLayout(self)
        navigation = QHBoxLayout()
        self.back = QPushButton("Back")
        self.back.clicked.connect(self.go_back)
        navigation.addWidget(self.back)
        self.forward = QPushButton("Forward")
        self.forward.clicked.connect(self.go_forward)
        navigation.addWidget(self.forward)
        self.browse = QPushButton("Browse")
        self.browse.setCheckable(True)
        self.browse.toggled.connect(self.toggle_tree)
        navigation.addWidget(self.browse)
        self.topics = QComboBox()
        self.topics.setAccessibleName("Help topic")
        self.topics.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for key, title in PAGES.items():
            self.topics.addItem(title, key)
        self.topics.activated.connect(lambda i: self.show_page(self.topics.itemData(i)))
        navigation.addWidget(self.topics, 1)
        layout.addLayout(navigation)
        self.global_search = QLineEdit()
        self.global_search.setPlaceholderText("Search all Help")
        self.global_search.setAccessibleName("Search all Help")
        self.global_search.setClearButtonEnabled(True)
        self.global_search.returnPressed.connect(self.show_results)
        self.global_search.textChanged.connect(self.clear_results)
        search_row = QHBoxLayout()
        search_row.addWidget(self.global_search, 1)
        submit = QPushButton("Search")
        submit.clicked.connect(self.show_results)
        search_row.addWidget(submit)
        layout.addLayout(search_row)
        self.tree = TopicTree()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName("Chapters and search results")
        self.tree.setMinimumWidth(100)
        self.tree.setWordWrap(True)
        self.tree.setIndentation(14)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree.setUniformRowHeights(False)
        self.tree.itemClicked.connect(self.choose)
        self.tree.itemActivated.connect(self.choose)
        self.body = QHBoxLayout()
        self.body.addWidget(self.tree, 2)
        self.tree.hide()
        self.fill_tree()
        self.reader = IllustratedReader()
        self.reader.setOpenLinks(False)
        self.reader.setOpenExternalLinks(False)
        self.reader.anchorClicked.connect(self.follow_link)
        self.reader.document().setDocumentMargin(16)
        self.reader.setMinimumWidth(100)
        self.body.addWidget(self.reader, 5)
        layout.addLayout(self.body, 1)
        find_bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find in page")
        self.search.setAccessibleName("Find in page")
        self.search.returnPressed.connect(self.find_next)
        find_bar.addWidget(self.search)
        find = QPushButton("Find next")
        find.clicked.connect(self.find_next)
        find.setAutoDefault(False)
        find_bar.addWidget(find)
        layout.addLayout(find_bar)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self.copy = buttons.addButton("Copy citation", QDialogButtonBox.ButtonRole.ActionRole)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.citation))
        layout.addWidget(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.show_page(page)
        area = parent.screen().availableGeometry()
        width, height = (590, 685) if page == ABOUT else (990, 760)
        self.resize(min(width, int(area.width() * .9)), min(height, int(area.height() * .88)))
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        self.move(frame.topLeft())

    def toggle_tree(self, visible):
        self.tree.setVisible(visible)
        if visible and not self.global_search.text().strip():
            self.fill_tree()

    def clear_results(self, text):
        if not text.strip():
            self.fill_tree()

    def fill_tree(self):
        self.tree.clear()
        groups = {}
        for page, title in PAGES.items():
            entry = BY_PATH.get(page)
            if entry:
                group = entry["group"]
            elif page in (GUIDE, "FAQ.md"):
                group = "Start here"
            elif page in (ABOUT, CITATION, NOTICES, "LICENSE") or page.startswith("licenses/"):
                group = "About and terms"
            else:
                group = "Further reading"
            if group not in groups:
                groups[group] = QTreeWidgetItem(self.tree, [group])
            child = QTreeWidgetItem(groups[group], [title])
            child.setData(0, Qt.ItemDataRole.UserRole, (page, "", ""))
            if page == self.page or group == "Start here":
                groups[group].setExpanded(True)

        self.tree.wrap_labels()

    def show_results(self):
        query = self.global_search.text().strip()
        self.browse.setChecked(True)
        if not query:
            self.fill_tree()
            return
        self.tree.clear()
        hits = []
        for page in PAGES:
            if page == ABOUT:
                continue
            try:
                if page not in self.documents:
                    self.documents[page] = read_page(page)
                for rank, title, phrase in search_sections(page, self.documents[page], query):
                    hits.append((rank, page, title, phrase))
            except (OSError, UnicodeError, RuntimeError):
                continue
        for _, page, heading, phrase in sorted(hits, key=lambda x: x[0]):
            label = heading if heading == PAGES[page] else PAGES[page] + " — " + heading
            if page == "FAQ.md":
                label = "FAQ — " + heading
            item = QTreeWidgetItem(self.tree, [label])
            item.setData(0, Qt.ItemDataRole.UserRole, (page, heading, phrase))
            item.setToolTip(0, label)
        if not hits:
            QTreeWidgetItem(self.tree, ["No results. Try a shorter search."])
        self.tree.wrap_labels()
        self.tree.scrollToTop()

    def choose(self, item, column=0):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        page, heading, phrase = data
        if self.width() < 660:
            self.browse.setChecked(False)
        self.show_page(page)
        if heading:
            doc = self.reader.document()
            cursor = doc.find(heading)
            match = doc.find(phrase, max(0, cursor.selectionStart())) if phrase else cursor
            if not match.isNull():
                self.reader.setTextCursor(match)
                self.reader.ensureCursorVisible()
                self.reader.setFocus()

    def enlarge(self, name):
        try:
            image = read_figure(name)
        except (OSError, ValueError):
            QMessageBox.warning(self, "Figure unavailable", "Repair the installation to restore this illustration.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Figure · " + PAGES[self.page])
        layout = QVBoxLayout(dialog)
        area = QScrollArea()
        label = QLabel()
        label.setPixmap(QPixmap.fromImage(image))
        label.adjustSize()
        area.setWidget(label)
        area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(area)
        bounds = self.screen().availableGeometry()
        dialog.resize(min(image.width()+52, int(bounds.width()*.9)),
                      min(image.height()+52, int(bounds.height()*.9)))
        dialog.exec()
        dialog.deleteLater()

    def find_next(self):
        query = self.search.text()
        if query and not self.reader.find(query):
            self.reader.moveCursor(QTextCursor.MoveOperation.Start)
            if not self.reader.find(query):
                self.search.selectAll()
                QApplication.beep()

    def go_back(self):
        self.travel(self.history, self.future)

    def go_forward(self):
        self.travel(self.future, self.history)

    def travel(self, source, destination):
        if not source:
            return
        destination.append((self.page, self.reader.verticalScrollBar().value()))
        page, scroll = source.pop()
        self.show_page(page, remember=False)
        self.reader.verticalScrollBar().setValue(scroll)

    def follow_link(self, url):
        if url.scheme() == "figure":
            self.enlarge(url.path())
        elif url.scheme() == "topic":
            self.show_page(topic_page(url.path()))
        elif url.scheme() == "https":
            open_web(self, url.toString())
        elif url.isRelative():
            key = posixpath.normpath(posixpath.join(posixpath.dirname(self.page), url.path()))
            if key in PAGES:
                self.show_page(key)
            else:
                QMessageBox.information(self, "Source reference",
                                        "This operator file is in the source repository. "
                                        "Use Help → GitHub Repository to view it online.")

    def show_page(self, page, remember=True):
        if page not in PAGES:
            page = GUIDE
        if self.page and remember and page != self.page:
            self.history.append((self.page, self.reader.verticalScrollBar().value()))
            self.future.clear()
        self.forward.setEnabled(bool(self.future))
        self.back.setEnabled(bool(self.history))
        self.page = page
        self.topics.setCurrentIndex(self.topics.findData(page))
        self.setWindowTitle(PAGES[page])
        self.copy.hide()
        self.reader.clear()
        if self.tree.topLevelItemCount() and self.tree.topLevelItem(0).childCount():
            self.tree.collapseAll()
            for i in range(self.tree.topLevelItemCount()):
                group = self.tree.topLevelItem(i)
                for j in range(group.childCount()):
                    child = group.child(j)
                    if child.data(0, Qt.ItemDataRole.UserRole)[0] == page:
                        group.setExpanded(True)
                        self.tree.setCurrentItem(child)
        self.search.clear()
        try:
            if page == ABOUT:
                self.show_about()
            else:
                text = read_page(page)
                if page == CITATION:
                    self.citation = f"Piri R. PiriView (version {application_version()}) [Software]. {REPOSITORY}"
                    self.reader.setPlainText(self.citation + "\n\nCitation is appreciated and optional.\n\n" + text)
                    self.copy.show()
                elif page.endswith(".md"):
                    self.reader.render(page, text)
                else:
                    self.reader.setPlainText(text)
        except (OSError, UnicodeError, RuntimeError):
            self.reader.setPlainText(f"Could not load {PAGES[page]}. The installed resource is missing "
                                     "or unreadable. Reinstall PiriView or select another topic.")
        self.reader.moveCursor(QTextCursor.MoveOperation.Start)

    def show_about(self):
        logo = splash_pixmap(None).scaledToWidth(440, Qt.TransformationMode.SmoothTransformation)
        self.reader.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl("logo"), logo)
        link = self.palette().color(QPalette.ColorRole.Link).name()
        self.reader.setHtml(f"""
            <style>a {{color: {link}}}</style>
            <center><img src="logo" width="220" height="165" alt="PiriView">
            <h2>PiriView</h2>Medical Imaging Research Platform<br>
            Version {escape(application_version())}<p>Developed by Reza Piri<br>
            Copyright © 2026 Reza Piri</p></center>
            <p>PiriView is an open-source medical imaging platform for image visualization,
            segmentation, quantitative analysis, specialized imaging workflows and artificial
            intelligence research.</p>
            <p>Licensed under the GNU General Public License, version 3 only (GPL-3.0-only).</p>
            <p><a href="{REPOSITORY}">GitHub Repository</a> · <a href="LICENSE">License</a> ·
            <a href="{NOTICES}">Third-Party Notices</a> · <a href="{CITATION}">Cite PiriView</a></p>
            <p><b>Research use and validation</b><br>{DISCLAIMER}</p>
            <a href="DISCLAIMER.md">Read the full disclaimer</a>""")


def add_help_menu(window):
    menu = window.menuBar().addMenu("&Help")

    def show(page):
        dialog = HelpDialog(window, page)
        dialog.exec()
        dialog.deleteLater()

    for item in (GUIDE, "FAQ.md", None, "GitHub Repository", "Report an Issue",
                 None, CITATION, "LICENSE", NOTICES, None, ABOUT):
        if item is None:
            menu.addSeparator()
            continue
        action = QAction(PAGES.get(item, item), window)
        action.setMenuRole(QAction.MenuRole.NoRole)
        if item == GUIDE:
            action.setShortcut(QKeySequence.StandardKey.HelpContents)
        if item == "GitHub Repository":
            action.triggered.connect(lambda: open_web(window, REPOSITORY))
        elif item == "Report an Issue":
            action.triggered.connect(lambda: report_issue(window))
        else:
            action.triggered.connect(lambda checked=False, key=item: show(key))
        menu.addAction(action)
    return menu
