"""AI setup (Menu > AI setup...; the chat window's AI setup...; the Assistant button until an assistant is ready).

    Assistant                    what the Assistant button opens: Claude Desktop (the default), OpenCode,
                                 Claude Code, or recap's own chat; and adding recap to the chosen app in
                                 one step (recap.ai.launch.add). The entry itself only on request.
    recap's own chat             the AI of recap's chat window: which one, its settings, its sign-in
                                 (recap.gui.assistant.OwnChatSetup)
    Tools for recap's own chat   programs on this computer whose tools that chat may use
                                 (recap.ai.mcp_clients), asked before each call

Everything uses the Model Context Protocol over stdio: programs started on this computer. recap does
not listen on the network.
"""

from __future__ import annotations

import os
import shlex
from pathlib import Path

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
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from recap import mcp_server
from recap.ai import config, launch, mcp_clients
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages


def _button(text: str, tip: str, fn) -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


BY_HAND = {"claude-desktop": "claude-desktop", "opencode": "opencode", "claude-code": "claude-code"}


class AssistantTab(QWidget):
    """Which assistant the Assistant button opens, and adding recap to it: one choice, one button."""

    def __init__(self, parent=None, changed=None, opener=None, runner=None, starter=None, open_chat=None):
        super().__init__(parent)
        self.changed, self.opener, self.runner, self.starter = changed, opener, runner, starter
        self.open_chat = open_chat  # (shows recap's own chat window)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.app = QComboBox()
        self.app.setToolTip("What the Assistant button opens")
        for key, label in launch.ASSISTANTS.items():
            self.app.addItem(label, key)
        self.app.setCurrentIndex(self.app.findData(launch.chosen()))
        form.addRow("The Assistant button opens:", self.app)
        lay.addLayout(form)
        self.about = QLabel("")
        self.about.setWordWrap(True)
        lay.addWidget(self.about)
        self.read_only = QCheckBox("Only look (no settings changes, no runs)")
        self.read_only.setToolTip("Leave out recap's tools that change the workspace when it is added")
        lay.addWidget(self.read_only)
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
        self.more_btn.setToolTip("The entry itself, to copy, and for Claude Desktop writing its settings file instead")
        lay.addWidget(self.more_btn)
        self.details = QWidget()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setToolTip("What the AI app needs to start recap, for doing it by hand")
        dl.addWidget(self.text, 1)
        drow = QHBoxLayout()
        drow.addWidget(_button("Copy", "Copy the text above", self.copy))
        self.settings_btn = _button(
            "Write its settings file instead",
            "Put recap into Claude Desktop's settings file (the file as it was is kept beside it); for when the "
            "Install window does not come up",
            self.write_settings,
        )
        drow.addWidget(self.settings_btn)
        self.disconnect_btn = _button("Remove from its settings file", "Take recap out of this AI app's settings file",
                                      self.disconnect)  # fmt: skip
        drow.addWidget(self.disconnect_btn)
        drow.addStretch(1)
        dl.addLayout(drow)
        lay.addWidget(self.details, 1)
        self.details.setVisible(False)
        self.more_btn.toggled.connect(self.details.setVisible)
        lay.addStretch(0)
        line = QHBoxLayout()
        self.policy = QLabel("")
        self.policy.setWordWrap(True)
        self.policy.setStyleSheet("color: gray")
        line.addWidget(self.policy, 1)
        line.addWidget(
            _button(
                "What it may see...",
                "What any assistant may see of your images: numbers only, previews, or anything",
                self.edit_policy,
            )  # fmt: skip
        )
        lay.addLayout(line)
        self.app.currentIndexChanged.connect(self._chosen)
        self.read_only.toggled.connect(lambda *_: self.refresh())
        self.refresh()

    def _chosen(self, *_) -> None:
        launch.choose(self.app.currentData())
        self.refresh()
        if self.changed:
            self.changed()

    def _in_file(self, client: str) -> list:
        try:
            return mcp_server.connected(client) if client in mcp_server.CONNECT else []
        except RecapError:
            return []

    def refresh(self, said: str | None = None) -> None:
        name = self.app.currentData()
        label = launch.ASSISTANTS[name]
        own = name == "recap"
        added = launch.is_added(name)
        self.about.setText(launch.ABOUT[name])
        self.read_only.setVisible(not own)
        self.connect_btn.setVisible(not own)
        self.connect_btn.setText(f"Add recap to {label}" + (" again" if added else ""))
        self.connect_btn.setToolTip(
            "Claude Desktop opens its Install window for recap: press Install there"
            if name == "claude-desktop"
            else f"Add recap to {label}'s own settings, keeping everything else in them"
        )
        self.open_btn.setText("Open the chat" if own else f"Open {label}")
        self.more_btn.setVisible(not own)
        self.details.setVisible(not own and self.more_btn.isChecked())
        if not own:
            try:
                self.text.setPlainText(mcp_server.client_text(BY_HAND[name], None, self.read_only.isChecked()))
            except RecapError as e:
                self.text.setPlainText(str(e))
            self.settings_btn.setVisible(name == "claude-desktop")
            self.disconnect_btn.setVisible(name in mcp_server.CONNECT)
            self.disconnect_btn.setEnabled(bool(self._in_file(name)))
        if said is None:
            if own:
                said = "Nothing to add. The AI that answers there is chosen in the next tab."
            elif added:
                said = f"recap was added to {label} from here. The Assistant button opens {label}."
            else:
                said = "One step: press the button. Until then the Assistant button brings you here."
        self.state.setText(said)
        s = config.load()
        self.policy.setText(
            "What any assistant may see: "
            + (config.POLICY_TEXT[s.policy].lower() if s.policy else "numbers only (not chosen yet)")
        )

    def connect(self) -> None:
        """Add recap to the chosen app."""
        name = self.app.currentData()
        try:
            said = launch.add(name, self.read_only.isChecked(), self.opener, self.runner)
        except RecapError as e:
            self.more_btn.setChecked(True)
            return self.refresh(str(e))
        self.refresh(said)
        if self.changed:
            self.changed()

    def open_now(self) -> None:
        name = self.app.currentData()
        if name == "recap":
            if self.open_chat:
                self.open_chat()
            return
        ws = C.STATE.workspace
        try:
            self.refresh(launch.open_app(name, ws.root if ws is not None else None, self.starter))
        except RecapError as e:
            self.refresh(str(e))

    def write_settings(self) -> None:
        """Claude Desktop the other way: its settings file."""
        try:
            files = mcp_server.connect("claude-desktop", None, self.read_only.isChecked())
        except RecapError as e:
            messages.warning(self, "recap", str(e))
            return
        launch.mark_added("claude-desktop")
        self.refresh(
            f"recap is in Claude Desktop's settings ({', '.join(str(f) for f in files)}). Quit Claude Desktop "
            "completely (also from the system tray) and start it again."
        )

    def disconnect(self) -> None:
        name = self.app.currentData()
        try:
            mcp_server.disconnect(name)
        except RecapError as e:
            messages.warning(self, "recap", str(e))
        launch.mark_added(name, False)
        self.refresh()

    def edit_policy(self) -> None:
        from recap.gui.assistant import ask_policy

        ask_policy(self)
        self.refresh()
        if self.changed:
            self.changed()

    def copy(self) -> None:
        QApplication.clipboard().setText(self.text.toPlainText())


class AddServerDialog(QDialog):
    """A server for the assistant: a short name and the command that starts it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("recap: add an MCP server")
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText("files")
        self.name.setToolTip("A short name (lower-case letters, digits, - and _); its tools are named NAME_tool")
        self.command = QLineEdit()
        self.command.setPlaceholderText("npx -y @modelcontextprotocol/server-filesystem C:/data")
        self.command.setToolTip("The command that starts the server on this computer, as its instructions give it")
        self.command.setMinimumWidth(460)
        form.addRow("Name:", self.name)
        form.addRow("Command:", self.command)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def words(self) -> list[str]:
        """The command split into words (quotes kept together; Windows paths keep their backslashes)."""
        return [w.strip('"') for w in shlex.split(self.command.text().strip(), posix=os.name != "nt")]


class ToolsTab(QWidget):
    """Other programs' tools for recap's own assistant."""

    def __init__(self, parent=None, changed=None):
        super().__init__(parent)
        self.changed = changed
        lay = QVBoxLayout(self)
        intro = QLabel(
            "recap's assistant can also use tools of other programs on this computer (MCP servers): a file or "
            "literature search, the lab's own tools. recap starts them with the command you give. The assistant "
            "asks you before each call of one of their tools; what it passes to them leaves recap."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.table = C.table(["name", "in use", "command", "check"])
        self.table.setToolTip("The servers you connected; Check starts each one and counts its tools")
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addWidget(_button("Add...", "Connect a server: a name and the command that starts it", self.add))
        row.addWidget(_button("Remove", "Disconnect the selected server", self.remove))
        row.addWidget(_button("On / off", "Use the selected server, or keep it in the list unused", self.toggle))
        row.addWidget(_button("Check", "Start every server and list its tools", self.check))
        row.addWidget(
            _button(
                "Import...",
                "Add the servers of another AI app's settings file (e.g. claude_desktop_config.json)",
                self.import_file,
            )
        )
        row.addStretch(1)
        lay.addLayout(row)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: gray")
        lay.addWidget(self.note)
        self.results: dict[str, str] = {}
        self.refresh()

    def refresh(self) -> None:
        servers = config.load().mcp_servers
        C.fill(
            self.table,
            [[n, "yes" if e.enabled else "no", e.line(), self.results.get(n, "")] for n, e in servers.items()],
            keys=list(servers),
            sortable=False,
        )
        self.note.setText(
            "" if servers else "None yet. Example: Add..., name files, command npx -y @modelcontextprotocol/"
            "server-filesystem and a folder."
        )  # fmt: skip

    def _selected(self) -> str | None:
        rows = self.table.selectionModel().selectedRows()
        names = list(config.load().mcp_servers)
        return names[rows[0].row()] if rows and rows[0].row() < len(names) else None

    def _done(self) -> None:
        self.refresh()
        if self.changed:
            self.changed()

    def add(self) -> None:
        d = AddServerDialog(self)
        if messages.run(d) != QDialog.DialogCode.Accepted:
            return
        try:
            words = d.words()
            if not words:
                raise RecapError("give the command that starts the server")
            name = d.name.text().strip()
            entry = mcp_clients.add(name, words[0], words[1:])
        except (RecapError, ValueError) as e:
            messages.warning(self, "recap", str(e))
            return
        self._check_one(name, entry)
        self._done()

    def _check_one(self, name: str, entry) -> None:
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                tools = mcp_clients.tools_of(entry)
            finally:
                QApplication.restoreOverrideCursor()
            self.results[name] = f"works: {len(tools)} tool(s)"
        except RecapError as e:
            self.results[name] = f"problem: {e}"

    def remove(self) -> None:
        name = self._selected()
        if name is None:
            return
        mcp_clients.remove(name)
        self.results.pop(name, None)
        self._done()

    def toggle(self) -> None:
        name = self._selected()
        if name is None:
            return
        mcp_clients.enable(name, not config.load().mcp_servers[name].enabled)
        self._done()

    def check(self) -> None:
        for name, entry in config.load().mcp_servers.items():
            self._check_one(name, entry)
        self.refresh()

    def import_file(self) -> None:
        start = mcp_server.client_files("claude-desktop")[0]
        path = messages.open_file(
            self,
            "An AI app's settings with mcpServers",
            str(start if start.is_file() else Path.home()),
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            added = mcp_clients.import_file(Path(path))
        except RecapError as e:
            messages.warning(self, "recap", str(e))
            return
        messages.information(
            self, "recap", f"Added: {', '.join(added)}" if added else "No server started by a command there."
        )
        self._done()


class ConnectDialog(QDialog):
    """AI setup: the assistant the Assistant button opens, the AI of recap's own chat, and its tools."""

    def __init__(self, parent=None, changed=None, opener=None, runner=None, starter=None, open_chat=None):
        from recap.gui.assistant import OwnChatSetup

        super().__init__(parent)
        self.setWindowTitle("recap: AI setup")
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.apps = AssistantTab(self, changed, opener, runner, starter, open_chat)
        self.own = OwnChatSetup(self, changed)
        self.tools = ToolsTab(self, changed)
        self.tabs.addTab(self.apps, "Assistant")
        self.tabs.addTab(self.own, "recap's own chat")
        self.tabs.addTab(self.tools, "Tools for recap's own chat")
        self.tabs.setTabToolTip(0, "Which assistant the Assistant button opens, and adding recap to it")
        self.tabs.setTabToolTip(1, "The AI that answers in recap's own chat window, and its sign-in")
        self.tabs.setTabToolTip(2, "Let recap's own chat use tools of other programs on this computer (MCP servers)")
        lay.addWidget(self.tabs)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        lay.addWidget(close)
        self.resize(760, 520)
