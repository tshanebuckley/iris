"""Connect AI apps and tools (Assistant window > Connect...; Menu > Connect AI apps...).

Two directions, one tab each:

    Use recap from an AI app      Claude Desktop, OpenCode (with whichever model you use there), Claude
                                  Code, VS Code: the app starts recap on this computer and uses its
                                  tools. "Connect" writes recap into the app's own settings
                                  (recap.mcp_server.connect); for the others the entry is shown to paste.
    Tools for recap's assistant   programs on this computer whose tools recap's own assistant may
                                  use (recap.ai.mcp_clients), asked before each call.

Both use the Model Context Protocol over stdio: programs started on this computer. recap does not
listen on the network.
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
from recap.ai import config, mcp_clients
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages


def _button(text: str, tip: str, fn) -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


class AppsTab(QWidget):
    """recap as a tool of another AI app."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Another AI app can work with your workspace through recap: look at images and results, change "
            "settings, run images and analyses. The app starts recap on this computer when it needs it, and asks "
            "you before each change. What it may see follows your data policy (numbers only unless you chose more)."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.app = QComboBox()
        self.app.setToolTip("The AI app that should use recap")
        for key, label in mcp_server.CLIENTS.items():
            self.app.addItem(label, key)
        form.addRow("AI app:", self.app)
        ws = C.STATE.workspace
        self.with_ws = QCheckBox(f"Open this workspace ({ws.root.name})" if ws is not None else "Open a workspace")
        self.with_ws.setToolTip("Start recap on the open workspace; off: you tell the AI app which workspace to open")
        self.with_ws.setChecked(ws is not None)
        self.with_ws.setEnabled(ws is not None)
        form.addRow("", self.with_ws)
        self.read_only = QCheckBox("Only look (no settings changes, no runs)")
        self.read_only.setToolTip("Leave out recap's tools that change the workspace")
        form.addRow("", self.read_only)
        lay.addLayout(form)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setToolTip("What goes into the AI app's settings (Connect writes it for you where it can)")
        lay.addWidget(self.text, 1)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        row = QHBoxLayout()
        self.connect_btn = _button("Connect", "Write recap into this AI app's own settings file", self.connect)
        self.connect_btn.setObjectName("primary")
        self.disconnect_btn = _button("Disconnect", "Take recap out of this AI app's settings", self.disconnect)
        row.addWidget(self.connect_btn)
        row.addWidget(self.disconnect_btn)
        row.addWidget(_button("Copy", "Copy the text above, to paste into the AI app's settings yourself", self.copy))
        row.addStretch(1)
        lay.addLayout(row)
        for w in (self.app.currentIndexChanged, self.with_ws.toggled, self.read_only.toggled):
            w.connect(lambda *_: self.refresh())
        self.refresh()

    def _root(self) -> Path | None:
        ws = C.STATE.workspace
        return ws.root if ws is not None and self.with_ws.isChecked() else None

    def refresh(self) -> None:
        client = self.app.currentData()
        can = client in mcp_server.CONNECT
        try:
            self.text.setPlainText(mcp_server.client_text(client, self._root(), self.read_only.isChecked()))
            has = mcp_server.connected(client) if can else []
        except RecapError as e:
            self.text.setPlainText(str(e))
            has = []
        self.connect_btn.setEnabled(can)
        self.connect_btn.setText("Connect again" if has else "Connect")
        self.disconnect_btn.setEnabled(bool(has))
        name = mcp_server.CLIENTS[client]
        if not can:
            self.state.setText(f"recap does not write {name}'s settings: copy the text above into them.")
        elif has:
            self.state.setText("Connected: " + "; ".join(f"{f} starts `{cmd}`" for f, cmd in has))
        else:
            self.state.setText(f"Not connected. Connect writes recap into {name}'s settings and keeps the rest.")

    def connect(self) -> None:
        client = self.app.currentData()
        try:
            files = mcp_server.connect(client, self._root(), self.read_only.isChecked())
        except RecapError as e:
            messages.warning(self, "recap", str(e))
            return
        self.refresh()
        name = mcp_server.CLIENTS[client]
        messages.information(
            self,
            "recap",
            f"recap is in {name}'s settings ({', '.join(str(f) for f in files)}).\n\n"
            f"Quit {name} completely and start it again: recap's tools are then in its list.",
        )

    def disconnect(self) -> None:
        try:
            mcp_server.disconnect(self.app.currentData())
        except RecapError as e:
            messages.warning(self, "recap", str(e))
        self.refresh()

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
    def __init__(self, parent=None, changed=None):
        super().__init__(parent)
        self.setWindowTitle("recap: connect AI apps and tools")
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.apps = AppsTab(self)
        self.tools = ToolsTab(self, changed)
        self.tabs.addTab(self.apps, "Use recap from an AI app")
        self.tabs.addTab(self.tools, "Tools for recap's assistant")
        self.tabs.setTabToolTip(0, "Let Claude Desktop, OpenCode or another AI app work with your workspace")
        self.tabs.setTabToolTip(1, "Let recap's own assistant use tools of other programs on this computer")
        lay.addWidget(self.tabs)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        lay.addWidget(close)
        self.resize(760, 560)
