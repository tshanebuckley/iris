"""The agent's work on the open image, in the image window: a bar above the steps that says what an
AI agent is doing (iris.agentwork), locks the image while it works, shows its masks as they change,
and carries the person's side of the loop: Stop, Send back, the list of what it did. Accepting is the
Masks step's own Accept button: only a person presses it."""

from __future__ import annotations

from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QFrame, QHBoxLayout, QInputDialog, QLabel, QPushButton, QVBoxLayout

from iris import agentwork
from iris.errors import IrisError
from iris.gui import common as C

# (the text's own colour too: the bars are dark whatever the app's look, and a light one has black text)
STYLE = {
    kind: f"QFrame#agent {{ background: {back}; border: 1px solid {edge}; border-radius: 4px; }} "
    "QFrame#agent QLabel { color: #f0f1f2; }"
    for kind, back, edge in (
        ("working", "#4a3a12", "#e8a33d"),
        ("review", "#14405a", "#5aa9e6"),
        ("stopped", "#3a3d44", "#7d828c"),
    )  # fmt: skip
}
SYMBOL = {"working": "\U0001f512", "review": "\U0001f441", "stopped": "\u25a0"}


class AgentBar(QFrame):
    """Hidden unless an agent works (or worked) on the open image."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("agent")
        self.d: dict | None = None  # the agent's state for the open image
        self.busy: dict | None = None  # another process is changing the open image now (iris.busy.holder)
        # what this window started that takes a while, by name (a run: StarDist loads, then finds the
        # nuclei; the analyses): {"what": words, "cancel": a function or None, "shas": its images,
        # "stopping": Cancel was pressed}. Several can go on, on different images. Locked like the rest.
        self.tasks: dict[str, dict] = {}
        self._changed: float | None = None  # the open image's busy.changed_stamp as last acted on
        self._stamp = 0.0
        self._masks = None  # what the image's masks were when last shown (they are shown again when it changes)
        self._told: set[tuple[str, str]] = set()  # (sha, step) of other images said to wait for review
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.stop_btn = QPushButton("Stop the agent")
        self.stop_btn.setToolTip(
            "The agent stops working on this image at once; the image is yours again, with its masks so far as a draft"
        )
        self.stop_btn.clicked.connect(self.stop)
        self.back_btn = QPushButton("Send back...")
        self.back_btn.setToolTip("Tell the agent what to fix in this step; it works on it again (the image is locked)")
        self.back_btn.clicked.connect(self.send_back)
        self.wake_btn = QPushButton("Open the assistant")
        self.wake_btn.setToolTip(
            "Nothing happens in the assistant's chat after you wrote go? This opens a new chat with what to go on "
            "with written in its box (also copied): press Enter there"
        )
        self.wake_btn.clicked.connect(lambda: self.wake(asked=True))
        self.log_btn = QPushButton("What it did")
        self.log_btn.setToolTip("Every step the agent took on this image, in order")
        self.log_btn.clicked.connect(self.show_log)
        self.dismiss_btn = QPushButton("Close")
        self.dismiss_btn.setToolTip("Put this note away (the masks stay as they are)")
        self.dismiss_btn.clicked.connect(self.dismiss)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setToolTip("Stop what is going on (a run stops after the image it is at)")
        self.cancel_btn.clicked.connect(self._cancel_task)
        self.cancel_btn.hide()
        for b in (self.stop_btn, self.back_btn, self.wake_btn, self.log_btn, self.dismiss_btn, self.cancel_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        from qtpy.QtWidgets import QProgressBar

        self.progress = QProgressBar()  # (moving while a task of this window goes on: no end is known)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.hide()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    # ---- what the image's state is ----------------------------------------------------------------
    @property
    def locked(self) -> bool:
        """The agent is working on the open image, or another process is changing it (a run or a
        settings change started by the assistant or in a terminal): the person does not edit, run
        or accept it."""
        return (bool(self.d) and self.d["status"] == "working") or self.busy is not None or self.task_here is not None

    @property
    def reviewing(self) -> str | None:
        """The sub-step the agent submitted and waits for, or None."""
        return self.d["step"] if self.d and self.d["status"] == "review" else None

    def _mask_key(self, ws, sha: str):
        """What the image's masks are made of now: when it changes, they are shown again. The files'
        own times are part of it: an agent writes over its draft, and two edits within a second have
        the same `edited_at` (it is kept to the second)."""
        from pathlib import Path

        try:
            info = ws.image(sha)
        except IrisError:
            return None

        def changed(path) -> int:
            try:
                return Path(path).stat().st_mtime_ns
            except (OSError, TypeError):
                return 0

        last = info["masks"][-1] if info["masks"] else {}
        run = info["results"][-1] if info["results"] else {}
        file = ws.abs(last["path"]) if last.get("path") else None
        steps = ws.method_folder(sha) / "steps"  # (the masks of steps that modules add)
        made = tuple(sorted((f.name, changed(f)) for f in steps.glob("*.tif"))) if steps.is_dir() else ()
        return (len(info["masks"]), last.get("edited_at"), changed(file), run.get("run_id"),
                changed(ws.image_settings_file(sha)), made)  # fmt: skip

    def image_opened(self, sha: str | None = None) -> None:
        from iris import busy

        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is not None and getattr(self, "_shown", None) not in (None, sha):
            busy.close(ws, self._shown)  # (the image shown before is no longer open here)
        self._shown = sha
        self._stamp, self.d, self.busy = -1.0, None, None
        self._changed = busy.changed_stamp(ws, sha) if ws is not None and sha else None
        self._masks = self._mask_key(ws, sha) if ws is not None and sha else None
        self.tick()
        self.win.regions.refresh(force=True)

    def tick(self) -> None:
        """Once a second: has the agent's record of the open image changed, or its masks? Then the
        app says that it has the image open, and what it has acted on (iris.busy)."""
        self._tick()
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is not None and sha is not None:
            self._say_open(ws, sha)

    def _tick(self) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        self.win.regions.refresh()  # (the regions to check: listed when the agent hands a step over)
        if ws is None or sha is None:
            if self.d is not None:
                self.d = None
                self.show_state()
            if ws is not None:
                self._elsewhere(ws)  # (on Home too: images counted or added by an assistant are listed)
            return
        self._others(ws, sha)
        self._outside(ws, sha)
        self._elsewhere(ws)
        stamp = agentwork.stamp(ws, sha)
        if stamp == self._stamp:
            if self.locked:
                self.text.setText(self._headline())  # ("last activity ... ago" moves on)
            return
        self._stamp = stamp
        was, self.d = self.d, agentwork.state(ws, sha)
        if self.d is not None and self.d["status"] == "done":
            self.d = None
        if self.locked and (was is None or was["status"] != "working"):
            self._lock_begins()
        key = self._mask_key(ws, sha)
        if self.d is not None and key != self._masks:
            self._masks = key
            self.reload()
        self.show_state()
        now, before = (self.d or {}).get("status"), (was or {}).get("status")
        if now == "review" and before != "review":
            self.win.masks_step.show_sub(self.d["step"])
            self.win.say(f"{self.d.get('agent') or 'The agent'} finished {agentwork.lab(self.d)}: your review.")
        elif was is not None and self.d is None:
            self.win.say("The agent's work on this image is done.")

    def _say_open(self, ws, sha: str) -> None:
        """The other half of the lock: IRIS's other processes learn that this image is open here,
        whether the person has corrections that are not saved (it is then not changed from
        outside), and which state of the agent's record the app has acted on."""
        from iris import busy

        try:
            unsaved = bool(self.win.outlines.unsaved()) and not self.locked
        except (AttributeError, RuntimeError):
            unsaved = False
        busy.show_open(ws, sha, _who() or "A person", unsaved, max(self._stamp, 0.0))

    def _outside(self, ws, sha: str) -> None:
        """Another process is changing the open image (iris.busy): it is locked for as long as
        that takes, and shown as it is afterwards."""
        from iris import busy

        h = busy.holder(ws, sha)
        h = None if busy.mine(h) else h
        if (h is None) != (self.busy is None):
            began = self.busy is None
            self.busy = h
            if began:
                self._lock_begins()
            self.show_state()
        elif h is not None:
            self.busy = h
        if self.busy is not None:
            return
        now = busy.changed_stamp(ws, sha)
        if now == self._changed:
            return
        self._changed = now
        last = busy.last_change(ws, sha)
        if last is None or busy.mine(last):
            return  # (the app's own run or settings: shown already)
        who, what = last.get("who") or "Another IRIS", last.get("what") or "changing it"
        if self.win.outlines.unsaved():
            return self.win.say(
                f"{who} finished {what} while you have corrections that are not saved. Save draft keeps yours; "
                "close and open the image to see its masks as they are now."
            )
        if self.win.settings.unsaved():  # (settings the person is changing are theirs: kept as they are)
            return self.win.say(
                f"{who} finished {what} while you have settings that are not saved: they are kept as you set "
                "them. Discard them, or close and open the image, to see it as it is now."
            )
        self.reload()
        self.win.settings.load(sha, force=True)
        self.win.say(f"{who} finished {what}: the image is shown as it is now.")

    def _elsewhere(self, ws) -> None:
        """Another process (an assistant, a terminal) changed something in the workspace that is not
        the open image's masks or settings: what is ticked, an analysis that was run, a module,
        images counted or added (iris.busy.note_change). The app shows things as they are now."""
        from iris import busy

        now = busy.workspace_stamp(ws)
        key = (str(ws.root), now)
        if getattr(self, "_ws_seen", None) is None or self._ws_seen[0] != key[0]:
            self._ws_seen = key  # (a workspace just opened: what was done before is shown already)
            return
        if key == self._ws_seen:
            return
        self._ws_seen = key
        last = busy.last_workspace_change(ws)
        if last is None or busy.mine(last):
            return
        self.win.follow_outside(last)

    def follow_image(self) -> None:
        """The open image's settings and masks as they are on disk now, after a change from outside
        that held no lock (a command in a terminal: iris settings set). Only what the person has
        not changed: unsaved settings or corrections stay as they are, and an image an agent works
        on has its own way (its record)."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None or self.locked or self.busy is not None:
            return
        try:
            if self.win.outlines.unsaved() or self.win.settings.unsaved():
                return  # (showing the image again would take what the person has not saved)
            key = self._mask_key(ws, sha)
            if key != self._masks:
                self._masks = key
                self.reload()
            self.win.settings.load(sha, force=True)
        except (IrisError, OSError, ValueError, AttributeError, RuntimeError):
            pass

    def _others(self, ws, sha: str) -> None:
        """Say once when another image's step waits for the person."""
        for other, d in agentwork.all_states(ws).items():
            key = (other, d.get("step"))
            if other != sha and d["status"] == "review" and key not in self._told:
                self._told.add(key)
                self.win.say(f"{d['image']}: {d.get('agent') or 'the agent'} waits for your review.")

    def _lock_begins(self) -> None:
        """The agent took the image: what the person had not saved is kept as a draft it starts from."""
        o = self.win.outlines
        if o.unsaved():
            try:
                o.save(approve=False)
            except IrisError as e:
                self.win.say(str(e))
        o.cancel()
        o.select(None)
        try:
            lost = self.win.settings.unsaved()
        except (AttributeError, RuntimeError):
            lost = []
        if lost:  # (said, not dropped without a word: the image is counted with its saved settings)
            self.win.say(
                f"Settings you had not saved ({', '.join(str(k) for k in lost[:3])}{', ...' if len(lost) > 3 else ''}) "
                "are not used while the image is being changed from outside: it has its saved settings."
            )

    def reload(self) -> None:
        """Show the image's masks as they are on disk now, keeping the view and the step shown."""
        from iris.gui.window import camera

        win, sha = self.win, C.STATE.sha
        cam = camera(win.viewer)
        centre, zoom, tab, sub = tuple(cam.center), cam.zoom, win.current_tab(), win.masks_step.sub
        stamp, d, masks = self._stamp, self.d, self._masks
        try:
            win.images.open_image(sha)
        except (IrisError, OSError, ValueError) as e:
            return win.say(f"The agent's masks could not be shown: {e}")
        self._stamp, self.d, self._masks = stamp, d, masks  # (image_opened started over: this is still that work)
        cam.center, cam.zoom = centre, zoom
        if tab == "masks" or self.d is not None:
            win.show_tab("masks")
            want = self.d["step"] if self.d is not None else sub
            if win.masks_step.state.get(want, "locked") != "locked":
                win.masks_step.show_sub(want)

    # ---- something this window does on the open image that takes a while ---------------------------
    def begin_task(self, what, cancel=None, shas: list[str] | None = None, key: str = "task") -> None:
        """Lock the open image and say why, until end_task: `what` goes on (a sentence without its
        full stop, e.g. "Finding the nuclei (StarDist)"; or a function that gives it, asked again every
        second). cancel: what a Cancel button calls. shas:
        the images it works on (default: the open one); another image opened meanwhile is not locked.
        key: its name, for end_task (one task of a name at a time; tasks of other names go on)."""
        self.tasks[key] = {"what": what, "cancel": cancel, "shas": list(shas) if shas else [C.STATE.sha],
                           "stopping": False}  # fmt: skip
        self.show_state()

    @property
    def task_here(self) -> dict | None:
        """The task of this window that works on the open image (None: none does)."""
        return next((t for t in self.tasks.values() if C.STATE.sha in t["shas"]), None)

    def end_task(self, key: str = "task") -> None:
        if self.tasks.pop(key, None) is not None:
            self.show_state()

    def _cancel_task(self) -> None:
        task = self.task_here
        if task is not None and task["cancel"] is not None and not task["stopping"]:
            task["stopping"] = True
            task["cancel"]()
            self.show_state()

    def _task_words(self) -> str:
        task = self.task_here
        if task["stopping"]:
            return f"{SYMBOL['working']} Stopping after what it is doing now... The image is locked until then."
        what = task["what"]() if callable(task["what"]) else task["what"]
        return f"{SYMBOL['working']} {what}... The image is locked until that is done."

    def _headline(self) -> str:
        if self.task_here is not None and not (self.d and self.d["status"] == "working"):
            return self._task_words()
        if self.busy is not None and not (self.d and self.d["status"] == "working"):
            b = self.busy
            who, what = b.get("who") or "Another IRIS", b.get("what") or "changing this image"
            return (f"{SYMBOL['working']} {who} is {what} (since {str(b.get('since', ''))[11:16]}). The image is "
                    "locked until that is done.")  # fmt: skip
        return f"{SYMBOL.get(self.d['status'], '')} {agentwork.headline(self.d)}"

    def show_state(self) -> None:
        """The bar, and what of the window is locked while the agent works."""
        d = self.d
        self.setVisible(d is not None or self.busy is not None or self.task_here is not None)
        win = self.win
        locked = self.locked
        for key in ("image", "masks"):
            from iris.gui.window import TABS

            page = win.tabs.widget(TABS.index(key))
            if page is not None and page.isEnabled() == locked:
                page.setEnabled(not locked)
        win.drawing_tool_changed()
        mine = self.task_here is not None and not (d and d["status"] == "working")
        self.progress.setVisible(mine)
        self.cancel_btn.setVisible(mine and self.task_here["cancel"] is not None)
        if mine:
            self.setStyleSheet(STYLE["working"])
            self.text.setText(self._task_words())
            self.text.setToolTip("Started in this window. The image's pages are locked while it goes on, so that "
                                 "nothing is changed under it; they open again by themselves.")  # fmt: skip
            self.cancel_btn.setEnabled(not self.task_here["stopping"])
            for b in (self.stop_btn, self.back_btn, self.wake_btn, self.log_btn, self.dismiss_btn):
                b.setVisible(False)
            return
        if self.busy is not None and not (d and d["status"] == "working"):
            self.setStyleSheet(STYLE["working"])
            self.text.setText(self._headline())
            self.text.setToolTip("A run or a settings change started outside this window (by the assistant, or "
                                 "in a terminal). It ends by itself; if its process ended, the lock goes within "
                                 "15 seconds.")  # fmt: skip
            for b in (self.stop_btn, self.back_btn, self.wake_btn, self.log_btn, self.dismiss_btn):
                b.setVisible(False)
            return
        self.log_btn.setVisible(True)
        if d is None:
            return
        self.setStyleSheet(STYLE.get(d["status"], STYLE["stopped"]))
        self.text.setText(self._headline())
        self.stop_btn.setVisible(d["status"] in ("working", "review"))
        self.stop_btn.setText("Stop the agent" if d["status"] == "working" else "Take over")
        self.back_btn.setVisible(d["status"] == "review")
        self.wake_btn.setVisible(d["status"] == "working")
        self.dismiss_btn.setVisible(d["status"] == "stopped")
        last = (d.get("log") or [{}])[-1].get("text", "")
        self.text.setToolTip(f"Last: {last}" if last else "")

    # ---- the person's side --------------------------------------------------------------------------
    def stop(self) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None:
            return
        agentwork.stop(ws, sha, _who())
        self.tick()
        self.win.say("The agent is stopped on this image: it is yours again, with its masks so far as a draft.")

    def send_back(self, note: str | None = None) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None or not self.reviewing:
            return
        if not isinstance(note, str):
            note, ok = QInputDialog.getMultiLineText(
                self, "IRIS: send back", f"What should the agent fix in {agentwork.lab(self.d)}?"
            )
            if not ok:
                return
        o = self.win.outlines
        if o.unsaved():  # (what the person corrected meanwhile: the agent goes on from it)
            o.save(approve=False)
        agentwork.answer(ws, sha, False, note.strip(), _who())
        self.tick()
        self.win.say("Sent back: the agent works on it again.")
        self.wake()

    def accepted(self, sub: str) -> bool:
        """The person accepted a sub-step (MasksStep.accept): the answer to the agent, if it waits for
        it. True when the agent has a next step and was not waiting: its chat was brought forward
        for the person to write "go" (the caller says so after its own message)."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is not None and sha is not None and self.reviewing == sub:
            agentwork.answer(ws, sha, True, "", _who())
            self.tick()
            if self.locked:  # (it has a next step to do)
                return self.wake()
        return False

    def wake(self, asked: bool = False, starter=None) -> bool:
        """The person answered (accepted a step, sent one back, sent a region) and the assistant has
        work to do. An assistant in a chat hears of it only while it is waiting (wait_for_review);
        it waits once after it submits and then ends its turn (it does not spend turns asking), so
        most answers find it not waiting. Then its chat is brought to the front for the person to
        write "go" (what to go on with is copied). asked (the bar's button, for a chat that stays
        silent): a new chat is opened with what to go on with written in its box. True if done."""
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is None or sha is None or not self.locked:
            return False
        if not asked and agentwork.listening(ws, sha):
            return False
        self.win.wake_assistant(agentwork.go_on(ws, sha), starter, new_chat=asked)
        return True

    def show_log(self) -> None:
        from iris.gui.dialogs import text_dialog

        lines = [f"{e.get('at', '')}  {e.get('text', '')}" for e in (self.d or {}).get("log", [])]
        text_dialog(self, "IRIS: what the agent did", "\n".join(lines) or "(nothing yet)")

    def dismiss(self) -> None:
        ws, sha = C.STATE.workspace, C.STATE.sha
        if ws is not None and sha is not None:
            agentwork.clear(ws, sha)
        self.tick()


def _who() -> str | None:
    from iris.usersettings import default_counter_name

    return default_counter_name()
