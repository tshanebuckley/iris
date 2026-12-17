"""Connect AI apps and tools (Assistant window > Connect...; Menu > Connect AI apps...).

Two directions, one tab each:

    Use recap from an AI app      One button per app. Claude Desktop (the default): recap writes an
                                  extension file and opens it, Claude Desktop shows Install
                                  (recap.mcp_server.add_to_claude_desktop). OpenCode: recap writes its
                                  settings file (mcp_server.connect). Claude Code, VS Code: the command
                                  or entry is copied. The entry itself is shown only on request.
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


PRIMARY = {  # the one button of each AI app: what it says, and what it does (its tooltip)
    "claude-desktop": (
        "Add recap to Claude Desktop",
        "Claude Desktop opens its Install window for recap: press Install there",
    ),
    "opencode": (
        "Add recap to OpenCode",
        "Write recap into OpenCode's own settings file, keeping everything else in it",
    ),
    "claude-code": ("Copy the command", "Copy the command that adds recap to Claude Code, to run in a terminal"),
    "vscode": ("Copy the entry", "Copy recap's entry, to paste into .vscode/mcp.json"),
}
BEFORE = {
    "claude-desktop": "One step: Claude Desktop shows recap with an Install button. Nothing to edit or paste.",
    "opencode": "One step: recap adds itself to OpenCode's settings and keeps the rest. Then start OpenCode again.",
    "claude-code": "Claude Code adds servers with a command: recap copies it, you run it in a terminal.",
    "vscode": "VS Code keeps servers per project: recap copies the entry, you paste it into .vscode/mcp.json.",
}


class AppsTab(QWidget):
    """recap as a tool of another AI app: one button per app; the entry itself only on request."""

    def __init__(self, parent=None, opener=None):
        super().__init__(parent)
        self.opener = opener  # (opens the extension file; tests give their own)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "An AI app can work with your workspace through recap: look at images and results, change settings, "
            "run images and analyses. It starts recap on this computer when it needs it and asks you before each "
            "change. What it may see follows your data policy (numbers only unless you chose more)."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.app = QComboBox()
        self.app.setToolTip("The AI app that should use recap")
        for key, label in mcp_server.CLIENTS.items():
            self.app.addItem(label, key)
        self.app.setCurrentIndex(self.app.findData(mcp_server.DEFAULT_CLIENT))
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
        row = QHBoxLayout()
        self.connect_btn = _button("", "", self.connect)
        self.connect_btn.setObjectName("primary")
        self.connect_btn.setMinimumHeight(34)
        row.addWidget(self.connect_btn)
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
        lay.addStretch(0)
        self.details.setVisible(False)
        self.more_btn.toggled.connect(self.details.setVisible)
        for w in (self.app.currentIndexChanged, self.with_ws.toggled, self.read_only.toggled):
            w.connect(lambda *_: self.refresh())
        self.refresh()

    def _root(self) -> Path | None:
        ws = C.STATE.workspace
        return ws.root if ws is not None and self.with_ws.isChecked() else None

    def _in_file(self, client: str) -> list:
        try:
            return mcp_server.connected(client) if client in mcp_server.CONNECT else []
        except RecapError:
            return []

    def refresh(self, said: str | None = None) -> None:
        client = self.app.currentData()
        label, tip = PRIMARY[client]
        has = self._in_file(client)
        self.connect_btn.setText(label + (" again" if has and client == "opencode" else ""))
        self.connect_btn.setToolTip(tip)
        try:
            self.text.setPlainText(mcp_server.client_text(client, self._root(), self.read_only.isChecked()))
        except RecapError as e:
            self.text.setPlainText(str(e))
        self.settings_btn.setVisible(client == "claude-desktop")
        self.disconnect_btn.setVisible(client in mcp_server.CONNECT)
        self.disconnect_btn.setEnabled(bool(has))
        if said is None:
            said = BEFORE[client]
            if has:
                said = "In its settings file already: " + "; ".join(str(f) for f, _ in has) + ". " + said
        self.state.setText(said)

    def connect(self) -> None:
        """The app's one button."""
        client = self.app.currentData()
        name = mcp_server.CLIENTS[client]
        try:
            if client == "claude-desktop":
                path, opened = mcp_server.add_to_claude_desktop(self._root(), self.read_only.isChecked(), self.opener)
                if opened:
                    self.refresh(
                        "Claude Desktop is opening recap: press <b>Install</b> there, then ask it about your "
                        "workspace. To change the workspace or remove recap later: Claude Desktop > Settings > "
                        "Extensions > recap."
                    )
                else:
                    self.more_btn.setChecked(True)
                    self.refresh(
                        f"Nothing on this computer opened recap's extension file ({path}). Is Claude Desktop "
                        "installed (claude.ai/download)? With it installed: drag that file into Claude Desktop's "
                        "window, or press <b>Write its settings file instead</b> below."
                    )
            elif client == "opencode":
                files = mcp_server.connect(client, self._root(), self.read_only.isChecked())
                self.refresh(f"Done: recap is in {', '.join(str(f) for f in files)}. Quit OpenCode and start it again.")
            else:
                c = mcp_server.client_config(self._root(), self.read_only.isChecked())
                if client == "claude-code":
                    import json

                    words = " ".join(json.dumps(a) for a in [c["command"], *c["args"]])
                    QApplication.clipboard().setText(f"claude mcp add recap -- {words}")
                    self.refresh("Copied. Paste it into a terminal and press Enter; Claude Code then has recap.")
                else:
                    import json

                    entry = mcp_server.client_entry(client, self._root(), self.read_only.isChecked())
                    QApplication.clipboard().setText(json.dumps(entry, indent=2))
                    self.refresh(
                        "Copied. Paste it into .vscode/mcp.json of your project (merge it with what is there)."
                    )
        except RecapError as e:
            messages.warning(self, "recap", str(e))
            self.refresh(f"{name}: {e}")

    def write_settings(self) -> None:
        """Claude Desktop the other way: its settings file."""
        try:
            files = mcp_server.connect("claude-desktop", self._root(), self.read_only.isChecked())
        except RecapError as e:
            messages.warning(self, "recap", str(e))
            return
        self.refresh(
            f"recap is in Claude Desktop's settings ({', '.join(str(f) for f in files)}). Quit Claude Desktop "
            "completely (also from the system tray) and start it again."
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
    def __init__(self, parent=None, changed=None, opener=None):
        super().__init__(parent)
        self.setWindowTitle("recap: connect AI apps and tools")
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.apps = AppsTab(self, opener)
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
