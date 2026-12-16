"""The phone link: an image's metadata sent from a phone over Bluetooth.

recap shows a QR code; a phone app (LabelForge) scans it, connects, and sends what it read off a
slide's label as a `recap.metadata` message: fields with what each one means. recap shows the
fields; once accepted they become the selected images' own metadata (Workspace.set_metadata).

The link itself is the lablink package (https://github.com/tshanebuckley/lablink): short-lived,
encrypted with a key that is only in the QR code, no pairing and no network. Nothing but the
message's fields is taken from the phone, and nothing is applied before the person accepts.

This module has no Qt in it: `Link` runs the Bluetooth side in a thread of its own and reports
through plain callbacks (called in that thread). The window is recap.gui.phone.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from recap.config import metadata_field
from recap.errors import RecapError

KIND = "recap.metadata"
APP = "recap"
MAX_FIELDS = 40


def unavailable() -> str | None:
    """Why the phone link cannot be used here (a sentence), or None if it can."""
    try:
        import lablink  # noqa: F401
        import lablink.qr  # noqa: F401
        import segno  # noqa: F401
    except (ImportError, OSError) as e:
        return f"The phone link is not installed here ({e}). Run: pixi install"
    try:
        import bleak  # noqa: F401
    except ImportError as e:
        return f"Bluetooth support is not installed here ({e}). Run: pixi install"
    return None


@dataclass
class Received:
    """One message from the phone, checked: the fields recap can take, and why not the others."""

    values: dict[str, Any] = field(default_factory=dict)  # field (as stored) -> value
    docs: dict[str, str] = field(default_factory=dict)  # field -> what it means, as the phone said
    description: str = ""
    sent_by: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return bool(self.values)


def read(text: str) -> Received:
    """Check a message's text. Raises RecapError when nothing in it can be used at all."""
    import lablink

    try:
        doc = lablink.parse(text)
    except lablink.MessageError as e:
        raise RecapError(f"The phone sent something recap cannot read: {e}") from e
    if doc.kind != KIND:
        raise RecapError(f"The phone sent a {doc.kind!r} message; recap takes {KIND!r} only.")
    out = Received(description=doc.description, sent_by=str(doc.sent_by or ""))
    for name, value in list(doc.fields.items())[:MAX_FIELDS]:
        try:
            key = metadata_field(name)
        except ValueError:
            out.problems.append(f"{name}: not a field name recap can store (letters, digits and _)")
            continue
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            continue  # (an empty field on the label says nothing; it removes nothing here)
        if not isinstance(value, (str, int, float, bool)):
            out.problems.append(f"{name}: not a text, a number or yes / no")
            continue
        if isinstance(value, str) and len(value) > 500:
            out.problems.append(f"{name}: longer than 500 characters")
            continue
        if key in out.values:
            out.problems.append(f"{name}: the same field as another one sent ({key})")
            continue
        out.values[key] = value
        if doc.docs.get(name):
            out.docs[key] = " ".join(str(doc.docs[name]).split())[:300]
    if len(doc.fields) > MAX_FIELDS:
        out.problems.append(f"only the first {MAX_FIELDS} fields are taken")
    if not out.usable:
        raise RecapError(
            "The phone's message has no field recap can use" + (": " + "; ".join(out.problems) if out.problems else ".")
        )
    return out


def apply(ws, shas: list[str], values: dict[str, Any]) -> list[str]:
    """Make the fields the images' own metadata. Returns one line per image written."""
    if not shas:
        raise RecapError("No image is selected.")
    return ws.set_metadata(shas, "image", values)


class Link:
    """One QR code's life: wait for the phone, take its messages, answer each.

    on_state(text): where the link is, for a status line.
    on_message(received, answer): a checked message; call answer(True, note) or answer(False, note)
        from any thread, once. The phone waits for it.
    on_closed(reason): the link is over ("done", "expired", "idle", ... or what went wrong).
    Callbacks are called in the link's own thread."""

    def __init__(
        self,
        on_state: Callable[[str], None],
        on_message: Callable[[Received, Callable[[bool, str], None]], None],
        on_closed: Callable[[str], None],
        ttl: int = 300,
        receive=None,
    ):
        import lablink

        self.session = lablink.Session.receiver(APP, [KIND], ttl)
        self.on_state, self.on_message, self.on_closed = on_state, on_message, on_closed
        self._receive = receive
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None
        self._thread = threading.Thread(target=self._run, name="recap-phone-link", daemon=True)
        self._stopped = False

    @property
    def qr_text(self) -> str:
        return self.session.qr_text

    def qr_png(self, scale: int = 6) -> bytes:
        import lablink.qr

        return lablink.qr.png(self.session.qr_text, scale=scale)

    @property
    def expires(self) -> int:
        return int(self.session.expires)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """End the link (the phone is told if it is connected). Safe to call twice, from any thread."""
        self._stopped = True
        loop, task = self._loop, self._task
        if loop is not None and task is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass

    def join(self, timeout: float = 3.0) -> None:
        if self._thread.is_alive():
            self._thread.join(timeout)

    # ---- the link's thread ---------------------------------------------------------------------
    def _run(self) -> None:
        reason = "done"
        try:
            self._loop = asyncio.new_event_loop()
            self._task = self._loop.create_task(self._main())
            if self._stopped:
                self._task.cancel()
            reason = self._loop.run_until_complete(self._task)
        except asyncio.CancelledError:
            reason = "closed here"
        except Exception as e:  # noqa: BLE001 - Bluetooth off, no adapter, the phone gone: all end the link
            reason = str(e) or type(e).__name__
        finally:
            try:
                self.session.close()
            except Exception:  # noqa: BLE001
                pass
            if self._loop is not None:
                self._loop.close()
            self.on_closed(reason)

    async def _decide(self, message) -> tuple[bool, str]:
        try:
            received = read(message.text)
        except RecapError as e:
            self.on_state(str(e))
            return False, str(e)[:480]
        loop = asyncio.get_running_loop()
        answered: asyncio.Future = loop.create_future()

        def answer(accepted: bool, note: str = "") -> None:
            def put() -> None:
                if not answered.done():
                    answered.set_result((bool(accepted), str(note)[:480]))

            loop.call_soon_threadsafe(put)

        self.on_message(received, answer)
        return await answered

    async def _main(self) -> str:
        import lablink

        receive = self._receive
        if receive is None:
            import lablink.ble

            receive = lablink.ble.receive
        self.on_state("Waiting for the phone to scan the code...")
        reason = "done"
        async for event in receive(self.session, on_message=self._decide):
            if isinstance(event, lablink.Connected):
                self.on_state("The phone is connected. Scan a slide's label with it.")
            elif isinstance(event, lablink.Closed):
                reason = event.reason
        return reason
