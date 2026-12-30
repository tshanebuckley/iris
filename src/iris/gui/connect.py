"""AI setup (Menu > AI setup...; the Assistant button until an assistant is ready).

One page: which assistant the Assistant button opens (Claude, the default; OpenCode; Claude Code),
and adding IRIS to it.

    Claude        IRIS saves a plugin file (iris.plugin, in Downloads) and shows it in its folder; the
                  person uploads it in Claude (Customize > Plugins > Add plugin > Upload plugin). Nothing of
                  Claude's is opened or edited by IRIS. The older ways (an extension file, its settings
                  file) are under "the other ways".
    OpenCode      IRIS writes its settings file
    Claude Code   `claude mcp add`

Everything uses the Model Context Protocol over stdio: IRIS is started by the AI app on this
computer. IRIS does not listen on the network. (IRIS's own chat was removed in 5.17.)
"""

from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from iris import mcp_server
from iris.ai import launch
from iris.errors import IrisError
from iris.gui import common as C
from iris.gui import messages


def _button(text: str, tip: str, fn) -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


BY_HAND = {"claude-desktop": "claude-desktop", "copilot": "copilot", "opencode": "opencode",
           "claude-code": "claude-code"}  # fmt: skip


class AssistantTab(QWidget):
    """Which assistant the Assistant button opens, and adding IRIS to it: one choice, one button."""

    def __init__(self, parent=None, changed=None, opener=None, runner=None, starter=None):
        super().__init__(parent)
        self.changed, self.opener, self.runner, self.starter = changed, opener, runner, starter
        self.downloader = None  # (how the science skills' archive is fetched: iris.ai.science.fetch's default)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.app = QComboBox()
        self.app.setToolTip("What the Assistant button opens")
        for key, label in launch.ASSISTANTS.items():
            self.app.addItem(label, key)
        self.app.setCurrentIndex(self.app.findData(launch.chosen()))
        form.addRow("The Assistant button opens:", self.app)
        self.install = QComboBox()
        self.install.setToolTip(
            "Every Claude Desktop IRIS found on this computer, the one last used first. IRIS is added to the "
            "one chosen here; choose another if Claude does not show IRIS after you start it again"
        )
        self.install.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.install.setMinimumContentsLength(40)  # (a long folder does not widen the window: see its tooltip)
        self.install_label = QLabel("Add IRIS to this Claude:")
        form.addRow(self.install_label, self.install)
        self.install.activated.connect(self._install_chosen)
        from qtpy.QtWidgets import QMenu

        self.elsewhere_btn = QPushButton("Claude is somewhere else...")
        self.elsewhere_btn.setToolTip(
            "For a Claude Desktop IRIS does not find by itself (installed to another folder or drive, a "
            "portable copy, a Linux package): say where its settings folder is, so IRIS can be added to it, "
            "and where its program is, so the Assistant button can open it"
        )
        menu = QMenu(self.elsewhere_btn)
        menu.setToolTipsVisible(True)
        for text, fn, tip in (
            ("Its settings folder (where claude_desktop_config.json is)...", self._say_settings,
             "Choose the folder Claude Desktop keeps its settings in: IRIS is added to the file there"),
            ("Its program (what starts Claude)...", self._say_program,
             "Choose Claude.exe, Claude.app, a shortcut or an AppImage: the Assistant button opens it"),
            ("Forget both: look in the usual places only", self._forget_places,
             "Drop what was chosen here; IRIS looks where Claude Desktop is usually installed"),
        ):  # fmt: skip
            menu.addAction(text, fn).setToolTip(tip)
        self.elsewhere_btn.setMenu(menu)
        form.addRow("", self.elsewhere_btn)
        lay.addLayout(form)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        lay.addWidget(self.about)
        self.read_only = QCheckBox("Only look (no settings changes, no runs)")
        self.read_only.setToolTip("Leave out IRIS's tools that change the workspace when it is added")
        lay.addWidget(self.read_only)
        self.pictures = QCheckBox("Draw IRIS's pictures in OpenCode's chat (experimental, OpenCode 2.5 or newer)")
        self.pictures.setToolTip(
            "OpenCode's desktop app does not show a picture a tool returns. Ticked (as it comes), adding IRIS also "
            "switches on OpenCode's experimental setting mcp_apps, with which it draws IRIS's snapshots and regions "
            "to check in the chat, as Claude does. An OpenCode 2 older than 2.5 ignores the setting (the pictures "
            "are then only files in the snapshots folder). Unticked and added again, IRIS takes the setting out "
            "(if IRIS put it in)."
        )
        self.pictures.setChecked(mcp_server.opencode_pictures())
        self.pictures.toggled.connect(mcp_server.set_opencode_pictures)
        self.pictures.toggled.connect(lambda *_: self.refresh())  # (the entry shown under the other ways follows)
        lay.addWidget(self.pictures)
        row = QHBoxLayout()
        self.connect_btn = _button("", "", self.connect)
        self.connect_btn.setObjectName("primary")
        self.connect_btn.setMinimumHeight(34)
        row.addWidget(self.connect_btn)
        self.open_btn = _button("", "Open this assistant now, as the Assistant button does", self.open_now)
        self.open_btn.setMinimumHeight(34)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        self.more_btn = QCheckBox("Show the other ways (by hand)")
        self.more_btn.setToolTip("The entry itself, to copy; for Claude also its plugin file and its extension file")
        lay.addWidget(self.more_btn)
        self.details = QWidget()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setToolTip("What the AI app needs to start IRIS, for doing it by hand")
        dl.addWidget(self.text, 1)
        drow = QHBoxLayout()
        drow.addWidget(_button("Copy", "Copy the text above", self.copy))
        self.extension_btn = _button(
            "Open its extension file instead",
            "The older way: IRIS writes an extension file (.mcpb) and opens it; Claude Desktop shows Install",
            self.open_extension,
        )
        drow.addWidget(self.extension_btn)
        self.plugin_btn = _button(
            "Save its plugin file instead",
            "The other way: IRIS saves iris.plugin and you upload it in Claude (Customize > Plugins). An "
            "organization can switch plugin uploads off",
            self.save_plugin,
        )
        drow.addWidget(self.plugin_btn)
        self.skills_btn = _button(
            "Save its skills files",
            "IRIS's skills (how to make masks, write a module, write a notebook) as files to upload in Claude: "
            "Settings > Capabilities > Skills. Optional: the assistant also reads them through IRIS's tools",
            self.save_skills,
        )
        drow.addWidget(self.skills_btn)
        self.science_btn = _button(
            "Get all science skills",
            "IRIS comes with 17 general science skills for the assistant (statistics, plots, experimental design, "
            "image analysis, writing; Scientific Agent Skills by K-Dense, MIT). This downloads the whole collection "
            "(177 skills, about 27 MB) from GitHub into IRIS's settings folder",
            self.fetch_science,
        )
        drow.addWidget(self.science_btn)
        self.folder_btn = _button(
            "Show its settings file", "Open the folder of this AI app's settings file (with the copies IRIS kept)",
            self.show_file,
        )  # fmt: skip
        drow.addWidget(self.folder_btn)
        self.disconnect_btn = _button("Remove from its settings file", "Take IRIS out of this AI app's settings file",
                                      self.disconnect)  # fmt: skip
        drow.addWidget(self.disconnect_btn)
        drow.addStretch(1)
        dl.addLayout(drow)
        lay.addWidget(self.details, 1)
        self.details.setVisible(False)
        self.more_btn.toggled.connect(self.details.setVisible)
        lay.addStretch(0)
        self.ask_first = QCheckBox("Ask me before a module the assistant wrote is enabled")
        self.ask_first.setToolTip(
            "Off (default): a module an assistant writes is enabled as soon as its tests pass. On: it stays a "
            "draft until you review and enable it (Modules > Drafts)"
        )
        from iris.ai import config as _config

        self.ask_first.setChecked(_config.load().ask_before_enabling)
        self.ask_first.toggled.connect(self._ask_first)
        lay.addWidget(self.ask_first)
        self.sees = QLabel(
            "An assistant can look at pictures of your images and masks and edit masks as drafts; what it reads "
            "goes to the AI provider of the app you chose. Only you accept masks, in IRIS."
        )
        self.sees.setWordWrap(True)
        self.sees.setStyleSheet("color: gray")
        lay.addWidget(self.sees)
        self.app.currentIndexChanged.connect(self._chosen)
        self.read_only.toggled.connect(lambda *_: self.refresh())
        self.refresh()

    def _chosen(self, *_) -> None:
        launch.choose(self.app.currentData())
        self.refresh()
        if self.changed:
            self.changed()

    def _fill_installs(self) -> None:
        """The Claude Desktops found here: the one chosen before if it is still there, else the one last used."""
        from iris.ai import config

        files = mcp_server.claude_desktop_installs()
        kept = config.load().extra.get("claude_desktop_file")
        self.install.blockSignals(True)
        self.install.clear()
        for f in files:
            self.install.addItem(f"{mcp_server.claude_desktop_label(f)}: {f.parent}", str(f))
            self.install.setItemData(self.install.count() - 1, str(f), Qt.ItemDataRole.ToolTipRole)
        if len(files) > 1:
            self.install.addItem(f"Every one found ({len(files)})", "")
        at = self.install.findData("" if kept == "all" else kept) if kept else -1
        self.install.setCurrentIndex(max(at, 0))
        self.install.blockSignals(False)
        self.elsewhere_btn.setVisible(self.app.currentData() == "claude-desktop")
        show = self.app.currentData() == "claude-desktop" and bool(files)
        self.install.setVisible(show)
        self.install_label.setVisible(show)

    def claude_file(self):
        """The settings file of the Claude Desktop chosen in the list (None: every one found, or none)."""
        from pathlib import Path

        data = self.install.currentData()
        return Path(data) if data else None

    # ---- a Claude Desktop that IRIS does not find by itself ------------------------------------------
    def _say_settings(self) -> None:
        """The person shows the folder Claude Desktop keeps its settings in; IRIS is added there."""
        folder = messages.open_folder(self, "The folder with Claude Desktop's settings (claude_desktop_config.json)")
        if not folder:
            return
        try:
            file = mcp_server.set_claude_desktop_place(folder)
        except (IrisError, OSError) as e:
            return self.refresh(str(e))
        self._fill_installs()
        self.install.setCurrentIndex(max(self.install.findData(str(file)), 0))
        launch.choose_claude_file(file)
        said = self._found("claude-desktop") + " Press <b>Add IRIS to Claude</b> to write it there."
        if not file.is_file():  # (the wrong folder looks the same as a Claude that was never configured)
            said += (f" There is no {file.name} in that folder yet: if Claude has been used on this computer, "
                     "check that it is the right one (in Claude: Settings > Developer > Edit Config).")  # fmt: skip
        self.refresh(said)

    def _say_program(self) -> None:
        """The person shows what starts Claude Desktop; the Assistant button opens that from now on."""
        files = messages.open_files(self, "Claude Desktop's program (Claude.exe, Claude.app, a shortcut, an AppImage)")
        if not files:
            return
        try:
            launch.set_claude_desktop_program(files[0])
        except (IrisError, OSError) as e:
            return self.refresh(str(e))
        self.refresh(f"The Assistant button opens Claude from <b>{files[0]}</b>.")

    def _forget_places(self) -> None:
        mcp_server.set_claude_desktop_place(None)
        launch.set_claude_desktop_program(None)
        self._fill_installs()
        self.refresh("IRIS looks for Claude Desktop in the usual places only.")

    def _install_chosen(self, *_) -> None:
        launch.choose_claude_file(self.claude_file())
        again = " again" if launch.is_added("claude-desktop") else ""
        self.refresh(self._found("claude-desktop") + f" Press <b>Add IRIS to Claude{again}</b> to write it there.")

    def _in_file(self, client: str) -> list:
        try:
            return mcp_server.connected(client) if client in mcp_server.CONNECT else []
        except IrisError:
            return []

    def refresh(self, said: str | None = None) -> None:
        name = self.app.currentData()
        label = launch.ASSISTANTS[name]
        claude = name == "claude-desktop"
        added = launch.is_added(name)
        self.about.setText(launch.ABOUT[name])
        self.connect_btn.setText(f"Add IRIS to {label}" + (" again" if added else ""))
        self.connect_btn.setToolTip(
            f"Add IRIS to {label}'s own settings file: a copy of the file is kept beside it, old IRIS entries "
            "are taken out, everything else in it stays"
        )
        self.open_btn.setText(f"Open {label}")
        self._fill_installs()
        self.details.setVisible(self.more_btn.isChecked())
        try:
            self.text.setPlainText(mcp_server.client_text(BY_HAND[name], None, self.read_only.isChecked()))
        except IrisError as e:
            self.text.setPlainText(str(e))
        self.pictures.setVisible(name == "opencode")
        self.extension_btn.setVisible(claude)
        self.plugin_btn.setVisible(claude)
        self.skills_btn.setVisible(claude)
        self.folder_btn.setVisible(name in mcp_server.CONNECT)
        self.disconnect_btn.setVisible(name in mcp_server.CONNECT)
        self.disconnect_btn.setEnabled(bool(self._in_file(name)))
        if said is None:
            if added:
                said = f"IRIS was added to {label} from here. The Assistant button opens {label}."
            elif name in mcp_server.CONNECT:
                said = self._found(name) + " Press the button. Until then the Assistant button brings you here."
            else:
                said = "One step: press the button. Until then the Assistant button brings you here."
        self.state.setText(said)

    def _ask_first(self, on: bool) -> None:
        from iris.ai import config

        s = config.load()
        s.ask_before_enabling = bool(on)
        config.save(s)

    def _found(self, name: str) -> str:
        """What IRIS found of this app's settings file, before anything is written."""
        try:
            if name == "claude-desktop":
                active = self.claude_file() or mcp_server.claude_desktop_active()
                if active is None:
                    return ("IRIS found no Claude Desktop in the places it is usually installed to. If it is "
                            "on this computer: <b>Claude is somewhere else...</b> (above), and show its "
                            "settings folder. Else install it and start it once.")  # fmt: skip
                old = [k for k, v in (mcp_server._read_json(active).get("mcpServers") or {}).items()
                       if mcp_server._is_iris(k, v)]  # fmt: skip
                has = f" It holds IRIS already ({', '.join(old)}): that is replaced." if old else ""
                every = self.install.count() > 1 and self.claude_file() is None
                which = "Every Claude Desktop found is written; the one last used has" if every else "Claude Desktop's"
                return f"{which} settings file: <b>{active}</b>." + has
            file = mcp_server.client_files(name)[0]
            return f"{launch.ASSISTANTS[name]}'s settings file: <b>{file}</b>" + ("." if file.is_file() else " (new).")
        except IrisError as e:
            return str(e)

    def show_file(self) -> None:
        name = self.app.currentData()
        mine = (self.claude_file() or mcp_server.claude_desktop_active()) if name == "claude-desktop" else None
        file = mine or mcp_server.client_files(name)[0]
        target = file if file.exists() else file.parent
        if not target.exists() or not (self.opener or mcp_server.show_in_folder)(target):
            self.refresh(f"Its settings file would be {file}; that folder does not exist yet.")

    def save_plugin(self) -> None:
        self.refresh(launch.save_plugin(self.read_only.isChecked(), self.opener))

    def save_skills(self) -> None:
        self.refresh(launch.save_skills(self.opener))

    def fetch_science(self) -> None:
        """Download the whole collection of science skills (asked first: about 27 MB from GitHub)."""
        from iris.ai import science

        if science.is_fetched():
            return self.refresh(launch.science_skills_state())
        from qtpy.QtWidgets import QApplication, QMessageBox

        asked = messages.question(
            self, "IRIS: science skills",
            f"{launch.science_skills_state()}\n\nDownload the whole collection too (177 skills, about 27 MB, from "
            "github.com/K-Dense-AI/scientific-agent-skills)? It goes into IRIS's settings folder.",
        )  # fmt: skip
        if asked != QMessageBox.StandardButton.Yes:
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.refresh(launch.fetch_science_skills(self.downloader))
        except IrisError as e:
            self.refresh(str(e))
        finally:
            QApplication.restoreOverrideCursor()
        return None

    def connect(self) -> None:
        """Add IRIS to the chosen app."""
        name = self.app.currentData()
        try:
            only = self.claude_file() if name == "claude-desktop" else None
            said = launch.add(name, self.read_only.isChecked(), self.opener, self.runner, only=only)
        except IrisError as e:
            self.more_btn.setChecked(True)
            return self.refresh(str(e))
        self.refresh(said)
        if self.changed:
            self.changed()

    def open_now(self) -> None:
        name = self.app.currentData()
        ws = C.STATE.workspace
        try:
            self.refresh(launch.open_app(name, ws.root if ws is not None else None, self.starter))
        except IrisError as e:
            self.refresh(str(e))

    def open_extension(self) -> None:
        """Claude Desktop the older way: its extension file (.mcpb), opened so it shows Install."""
        path, opened = mcp_server.add_to_claude_desktop(None, self.read_only.isChecked(), self.opener)
        if opened:
            launch.mark_added("claude-desktop")
            self.refresh(f"Claude Desktop is opening IRIS's extension ({path}): press <b>Install</b> there.")
        else:
            self.refresh(
                f"Nothing on this computer opened {path}. In Claude Desktop: Settings > Extensions > Advanced "
                "settings > Install Extension..., and choose that file."
            )

    def disconnect(self) -> None:
        name = self.app.currentData()
        try:
            mcp_server.disconnect(name)
        except IrisError as e:
            messages.warning(self, "IRIS", str(e))
        launch.mark_added(name, False)
        self.refresh()

    def copy(self) -> None:
        QApplication.clipboard().setText(self.text.toPlainText())


class ConnectDialog(QDialog):
    """AI setup: the assistant the Assistant button opens, adding IRIS to it, what it may see."""

    def __init__(self, parent=None, changed=None, opener=None, runner=None, starter=None):
        super().__init__(parent)
        self.setWindowTitle("IRIS: AI setup")
        lay = QVBoxLayout(self)
        self.apps = AssistantTab(self, changed, opener, runner, starter)
        lay.addWidget(self.apps)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        lay.addWidget(close)
        self.resize(760, 480)
