"""AI setup (Menu > AI setup...; the Assistant button until an assistant is ready).

One page: which assistant the Assistant button opens (Claude, the default; OpenCode; Claude Code),
adding recap to it, and what any AI app may see of the images (the data policy).

    Claude        recap saves a plugin file (recap.plugin, in Downloads) and shows it in its folder; the
                  person uploads it in Claude (Customize > Plugins > Add plugin > Upload plugin). Nothing of
                  Claude's is opened or edited by recap. The older ways (an extension file, its settings
                  file) are under "the other ways".
    OpenCode      recap writes its settings file
    Claude Code   `claude mcp add`

Everything uses the Model Context Protocol over stdio: recap is started by the AI app on this
computer. recap does not listen on the network. (recap's own chat was removed in 5.17.)
"""

from __future__ import annotations

from qtpy.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from recap import mcp_server
from recap.ai import config, launch
from recap.errors import RecapError
from recap.gui import common as C
from recap.gui import messages


def _button(text: str, tip: str, fn) -> QPushButton:
    b = QPushButton(text)
    b.setToolTip(tip)
    b.clicked.connect(fn)
    return b


class PolicyDialog(QDialog):
    """What AI apps may see of the images (changeable any time)."""

    def __init__(self, current: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("recap: what may the AI see?")
        lay = QVBoxLayout(self)
        intro = QLabel(
            "An AI app sends what it reads through recap to its AI provider. Choose what it may read. recap "
            "enforces this in its tools."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.group = QButtonGroup(self)
        for k, text in config.POLICY_TEXT.items():
            b = QRadioButton(text + (" (recommended)" if k == "numbers" else ""))
            b.setToolTip(text)
            b.setProperty("policy", k)
            b.setChecked(k == (current or "numbers"))
            self.group.addButton(b)
            lay.addWidget(b)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def choice(self) -> str:
        return self.group.checkedButton().property("policy")


def ask_policy(parent) -> bool:
    """Ask what the AI may see (the data policy) and save it. False if the person cancelled."""
    s = config.load()
    d = PolicyDialog(s.policy, parent)
    if not messages.run(d):
        return False
    s.policy = d.choice()
    config.save(s)
    return True


BY_HAND = {"claude-desktop": "claude-desktop", "copilot": "copilot", "opencode": "opencode",
           "claude-code": "claude-code"}  # fmt: skip


class AssistantTab(QWidget):
    """Which assistant the Assistant button opens, and adding recap to it: one choice, one button."""

    def __init__(self, parent=None, changed=None, opener=None, runner=None, starter=None):
        super().__init__(parent)
        self.changed, self.opener, self.runner, self.starter = changed, opener, runner, starter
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
        self.more_btn.setToolTip("The entry itself, to copy; for Claude also its plugin file and its extension file")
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
        self.extension_btn = _button(
            "Open its extension file instead",
            "The older way: recap writes an extension file (.mcpb) and opens it; Claude Desktop shows Install",
            self.open_extension,
        )
        drow.addWidget(self.extension_btn)
        self.plugin_btn = _button(
            "Save its plugin file instead",
            "The other way: recap saves recap.plugin and you upload it in Claude (Customize > Plugins). An "
            "organization can switch plugin uploads off",
            self.save_plugin,
        )
        drow.addWidget(self.plugin_btn)
        self.folder_btn = _button(
            "Show its settings file", "Open the folder of this AI app's settings file (with the copies recap kept)",
            self.show_file,
        )  # fmt: skip
        drow.addWidget(self.folder_btn)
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
        claude = name == "claude-desktop"
        added = launch.is_added(name)
        self.about.setText(launch.ABOUT[name])
        self.connect_btn.setText(f"Add recap to {label}" + (" again" if added else ""))
        self.connect_btn.setToolTip(
            f"Add recap to {label}'s own settings file: a copy of the file is kept beside it, old recap entries "
            "are taken out, everything else in it stays"
        )
        self.open_btn.setText(f"Open {label}")
        self.details.setVisible(self.more_btn.isChecked())
        try:
            self.text.setPlainText(mcp_server.client_text(BY_HAND[name], None, self.read_only.isChecked()))
        except RecapError as e:
            self.text.setPlainText(str(e))
        self.extension_btn.setVisible(claude)
        self.plugin_btn.setVisible(claude)
        self.folder_btn.setVisible(name in mcp_server.CONNECT)
        self.disconnect_btn.setVisible(name in mcp_server.CONNECT)
        self.disconnect_btn.setEnabled(bool(self._in_file(name)))
        if said is None:
            if added:
                said = f"recap was added to {label} from here. The Assistant button opens {label}."
            elif name in mcp_server.CONNECT:
                said = self._found(name) + " Press the button. Until then the Assistant button brings you here."
            else:
                said = "One step: press the button. Until then the Assistant button brings you here."
        self.state.setText(said)
        s = config.load()
        self.policy.setText(
            "What any assistant may see: "
            + (config.POLICY_TEXT[s.policy].lower() if s.policy else "numbers only (not chosen yet)")
        )

    def _found(self, name: str) -> str:
        """What recap found of this app's settings file, before anything is written."""
        try:
            if name == "claude-desktop":
                active = mcp_server.claude_desktop_active()
                if active is None:
                    return "recap found no Claude Desktop on this computer: install it and start it once."
                old = [k for k, v in (mcp_server._read_json(active).get("mcpServers") or {}).items()
                       if mcp_server._is_recap(k, v)]  # fmt: skip
                has = f" It holds recap already ({', '.join(old)}): that is replaced." if old else ""
                return f"Claude Desktop's settings file: <b>{active}</b>." + has
            file = mcp_server.client_files(name)[0]
            return f"{launch.ASSISTANTS[name]}'s settings file: <b>{file}</b>" + ("." if file.is_file() else " (new).")
        except RecapError as e:
            return str(e)

    def show_file(self) -> None:
        name = self.app.currentData()
        file = (mcp_server.claude_desktop_active() if name == "claude-desktop" else None) or mcp_server.client_files(
            name
        )[0]
        target = file if file.exists() else file.parent
        if not target.exists() or not (self.opener or mcp_server.show_in_folder)(target):
            self.refresh(f"Its settings file would be {file}; that folder does not exist yet.")

    def save_plugin(self) -> None:
        self.refresh(launch.save_plugin(self.read_only.isChecked(), self.opener))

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
        ws = C.STATE.workspace
        try:
            self.refresh(launch.open_app(name, ws.root if ws is not None else None, self.starter))
        except RecapError as e:
            self.refresh(str(e))

    def open_extension(self) -> None:
        """Claude Desktop the older way: its extension file (.mcpb), opened so it shows Install."""
        path, opened = mcp_server.add_to_claude_desktop(None, self.read_only.isChecked(), self.opener)
        if opened:
            launch.mark_added("claude-desktop")
            self.refresh(f"Claude Desktop is opening recap's extension ({path}): press <b>Install</b> there.")
        else:
            self.refresh(
                f"Nothing on this computer opened {path}. In Claude Desktop: Settings > Extensions > Advanced "
                "settings > Install Extension..., and choose that file."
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
        ask_policy(self)
        self.refresh()
        if self.changed:
            self.changed()

    def copy(self) -> None:
        QApplication.clipboard().setText(self.text.toPlainText())


class ConnectDialog(QDialog):
    """AI setup: the assistant the Assistant button opens, adding recap to it, what it may see."""

    def __init__(self, parent=None, changed=None, opener=None, runner=None, starter=None):
        super().__init__(parent)
        self.setWindowTitle("recap: AI setup")
        lay = QVBoxLayout(self)
        self.apps = AssistantTab(self, changed, opener, runner, starter)
        lay.addWidget(self.apps)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        lay.addWidget(close)
        self.resize(760, 480)
