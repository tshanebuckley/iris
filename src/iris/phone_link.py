"""The mobile device link: an image's metadata sent from a phone or a tablet over Bluetooth.

IRIS shows a QR code; an app on a mobile device (LabelForge) scans it, connects, and sends what it
read off a slide's label as an `iris.metadata` message: fields with what each one means. IRIS shows
the fields; once accepted they become the image's own metadata (Workspace.set_metadata).

The link itself is the lablink package (https://github.com/tshanebuckley/lablink): short-lived,
encrypted with a key that is only in the QR code, no pairing and no network. Nothing but the
message's fields is taken from the device, and nothing is applied before the person accepts.

Bluetooth: the mobile device advertises (Bluetooth LE) once it has scanned the code; this computer
looks for it and connects. So this computer needs a Bluetooth LE adapter that is switched on:
bluetooth_problem() says whether it has one, before a code is shown. receive() is the Bluetooth
side (lablink.ble's, with each step reported: looking, found, connecting, connected, key checked),
so the window and the log say how far a link got.

This module has no Qt in it: `Link` runs the Bluetooth side in a thread of its own and reports
through plain callbacks (called in that thread). The window is iris.gui.phone.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from iris.config import metadata_field
from iris.errors import IrisError

log = logging.getLogger(__name__)

KIND = "iris.metadata"

#: The other kind IRIS accepts: labdomain's own document, as labtrack's QR codes hold it, carried in one
#: field because a lablink field value is a scalar and a document is not.
#:
#: The names are labdomain's own (`LINK_KIND`, `LINK_FIELD`, section 4 of its spec), not IRIS's and not
#: lablink's. IRIS and whatever sends to it therefore agree on them by both using labdomain, rather than
#: by agreeing anything with each other. The fallbacks are what labdomain 0.3 and earlier would have
#: used, so IRIS still lists a kind when labdomain is not installed at all.
try:  # pragma: no cover - depends on what is installed
    import labdomain as _labdomain

    LAB_KIND = _labdomain.LINK_KIND
    LAB_FIELD = _labdomain.LINK_FIELD
except (ImportError, AttributeError):  # pragma: no cover
    LAB_KIND = "labdomain.document"
    LAB_FIELD = "document"

APP = "iris"
MAX_FIELDS = 40


def unavailable() -> str | None:
    """Why the mobile device link cannot be used here (a sentence), or None if it can. (Whether this
    computer's Bluetooth can be used is bluetooth_problem(): that takes a second or two.)"""
    try:
        import lablink  # noqa: F401
        import lablink.qr  # noqa: F401
        import segno  # noqa: F401
    except (ImportError, OSError) as e:
        return f"The mobile device link is not installed here ({e}). Run: pixi install"
    try:
        import bleak  # noqa: F401
    except ImportError as e:
        return f"Bluetooth support is not installed here ({e}). Run: pixi install"
    return None


def bluetooth_problem(bleak=None, timeout: float = 1.5) -> str | None:
    """Whether this computer can look for a mobile device over Bluetooth LE: None if it can, else a
    sentence a person can act on (no adapter, switched off, not allowed). It asks Windows about the
    adapter where it can, then looks for any Bluetooth device for a moment, which fails when
    Bluetooth is off or missing. Takes about two seconds: call it outside the window's thread."""
    ask_windows = bleak is None  # (a stand-in for bleak, in tests, has no real adapter behind it)
    try:
        if bleak is None:
            import bleak
    except ImportError as e:
        return f"Bluetooth support is not installed here ({e}). Run: pixi install"

    async def probe() -> str | None:
        why = await _windows_adapter() if ask_windows else None
        if why:
            return why
        try:
            await bleak.BleakScanner.discover(timeout=timeout)
        except Exception as e:  # noqa: BLE001 (bleak's own errors, and the system's behind them)
            return _plain(e)
        return None

    try:
        why = asyncio.run(probe())
    except Exception as e:  # noqa: BLE001
        why = _plain(e)
    log.info("mobile device link: Bluetooth on this computer: %s", why or "ready")
    return why


async def _windows_adapter() -> str | None:
    """On Windows: what the system says about the Bluetooth adapter (None: nothing against it, or
    it cannot be asked here)."""
    import sys

    if sys.platform != "win32":
        return None
    try:
        from winrt.windows.devices.bluetooth import BluetoothAdapter
    except ImportError:
        return None
    try:
        adapter = await BluetoothAdapter.get_default_async()
    except Exception:  # noqa: BLE001
        return None
    if adapter is None:
        return (
            "This computer has no Bluetooth adapter (or Windows does not see one). The mobile device link needs "
            "Bluetooth: a built-in adapter or a USB Bluetooth 4.0 (or newer) dongle."
        )
    if not getattr(adapter, "is_low_energy_supported", True):
        return (
            "This computer's Bluetooth adapter is too old for the mobile device link: it does not do Bluetooth "
            "Low Energy (Bluetooth 4.0 or newer is needed). A USB Bluetooth dongle adds it."
        )
    if not getattr(adapter, "is_central_role_supported", True):
        return "This computer's Bluetooth adapter cannot connect to Bluetooth Low Energy devices (no central role)."
    return None


def _plain(e: BaseException) -> str:
    """A Bluetooth error in words a person can act on."""
    text = " ".join(str(e).split()) or type(e).__name__
    low = text.lower()
    if "turned off" in low or "not turned on" in low or "powered off" in low or "not ready" in low:
        return (
            "Bluetooth is switched off on this computer. Switch it on (the system's Bluetooth settings), then "
            "try again."
        )
    if "no bluetooth adapter" in low or "adapter" in low and ("not found" in low or "no " in low):
        return "This computer has no Bluetooth adapter that IRIS can use. The mobile device link needs Bluetooth."
    if "unauthorized" in low or "not authorized" in low or "access denied" in low or "permission" in low:
        return (
            "IRIS is not allowed to use Bluetooth on this computer. Allow it in the system's privacy settings "
            f"(Bluetooth), then try again. ({text})"
        )
    return f"Bluetooth cannot be used on this computer: {text}"


@dataclass
class Received:
    """One message from the phone, checked: the fields IRIS can take, and why not the others."""

    values: dict[str, Any] = field(default_factory=dict)  # field (as stored) -> value
    docs: dict[str, str] = field(default_factory=dict)  # field -> what it means, as the phone said
    description: str = ""
    sent_by: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return bool(self.values)


def read(text: str) -> Received:
    """Check a message's text. Raises IrisError when nothing in it can be used at all."""
    import lablink

    try:
        doc = lablink.parse(text)
    except lablink.MessageError as e:
        raise IrisError(f"The mobile device sent something IRIS cannot read: {e}") from e
    if doc.kind == LAB_KIND or (len(doc.fields) == 1 and _looks_like_a_document(doc.fields)):
        return _from_document(doc)
    if doc.kind != KIND:
        raise IrisError(f"The mobile device sent a {doc.kind!r} message; IRIS takes {KIND} and {LAB_KIND}.")
    out = Received(description=doc.description, sent_by=str(doc.sent_by or ""))
    for name, value in list(doc.fields.items())[:MAX_FIELDS]:
        try:
            key = metadata_field(name)
        except ValueError:
            out.problems.append(f"{name}: not a field name IRIS can store (letters, digits and _)")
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
        raise IrisError(
            "The mobile device's message has no field IRIS can use"
            + (": " + "; ".join(out.problems) if out.problems else ".")
        )
    return out


def _labdomain():
    """The labdomain package, imported when it is wanted and not before, as lablink is. IRIS reads the
    metadata file without it (`iris.metadata_io` only needs YAML); it is the compact code in a message
    that needs labdomain itself, so a computer with no labdomain still starts and still links."""
    try:
        import labdomain
    except ImportError as e:  # pragma: no cover - depends on what is installed
        raise IrisError(
            "The mobile device sent a labdomain document, which IRIS reads with the labdomain package. "
            "It is not installed here; install it, or have the device send plain fields instead."
        ) from e
    return labdomain


def _looks_like_a_document(fields: dict[str, Any]) -> bool:
    """Whether a message's one field holds a labdomain code. labdomain says so itself, so a sender that
    gets the kind name wrong is still understood, and a field that merely has that name is not."""
    value = next(iter(fields.values()), None)
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        return bool(_labdomain().is_code(value.strip()))
    except IrisError:
        return False


def _from_document(doc) -> Received:
    """A labdomain document as the fields IRIS can take. One scan is one thing, so a document holding
    several is refused rather than guessed at: the images on screen belong to one of them and writing
    another's details onto them would be worse than sending nothing."""
    from iris.metadata_io import from_labdomain

    text = str(next(iter(doc.fields.values()), "") or "").strip()
    if not text:
        raise IrisError("The mobile device sent a labdomain message with nothing in it.")
    labdomain = _labdomain()
    try:
        document = labdomain.read(text)
    except labdomain.LabDomainError as e:
        raise IrisError(f"The mobile device sent a labdomain document IRIS cannot read: {e}") from e

    out = Received(description=doc.description, sent_by=str(doc.sent_by or ""))
    images = from_labdomain(document).get("images") or {}
    if len(images) > 1:
        raise IrisError(
            f"The mobile device sent {len(images)} things in one document ("
            + ", ".join(sorted(p.strip("*") for p in images))
            + "). IRIS takes one at a time, so that one thing's details are not written onto another's."
        )
    if not images:
        raise IrisError("The mobile device's document has nothing in it that IRIS can use.")

    fields = next(iter(images.values()))
    for name, value in list(fields.items())[:MAX_FIELDS]:
        out.values[name] = value
        out.docs[name] = _SAYS.get(name, "From the slide's own record, sent by the mobile device.")
    if len(fields) > MAX_FIELDS:
        out.problems.append(f"only the first {MAX_FIELDS} fields are taken")
    if not out.description:
        out.description = f"A labdomain document for {fields.get('code', 'one thing')}, sent by the mobile device."
    return out


#: What a field means, for the few whose name does not say it. The rest are named after what the
#: document calls them, so IRIS says where they came from and leaves it at that.
_SAYS = {
    "stained_for": "The proteins this slide was stained for, every region of it. Offered first when a "
                   "channel's stain is chosen.",
    "code": "The code on the label, as labtrack gave it.",
    "made_from": "What it was made from, by the codes on those things: a plate's code and the well "
                 "within it, where it came from one well.",
    "age_days": "How many days old it was when it was fixed.",
    "fixed": "When it was fixed.",
}  # fmt: skip


def apply(ws, shas: list[str], values: dict[str, Any]) -> list[str]:
    """Make the fields the images' own metadata. Returns one line per image written."""
    if not shas:
        raise IrisError("No image is selected.")
    return ws.set_metadata(shas, "image", values)


def _watcher(service: str, found: asyncio.Future, others: set[str]):
    """The scanner's callback for one round of looking: it notes the device that advertises the code's
    service (found) and counts the others. bleak (3.x) takes only a callback of exactly two parameters
    (device, advertisement), so this one's own state is bound here, not as extra parameters."""

    def seen(device, adv) -> None:
        uuids = [str(u).lower() for u in (getattr(adv, "service_uuids", None) or [])]
        if service in uuids or service in [str(k).lower() for k in (getattr(adv, "service_data", None) or {})]:
            if not found.done():
                found.set_result((device, adv))
        else:
            others.add(str(getattr(device, "address", device)))

    return seen


async def receive(
    session,
    on_message=None,
    on_stage=None,
    tick: float = 0.5,
    bleak=None,
    connect_timeout: float = 20.0,
    clock=time.monotonic,
):
    """The Bluetooth side of a link, as lablink.ble.receive, with every step reported:

        on_stage("looking", text)     looking for the mobile device (again every few seconds, with how
                                      many other Bluetooth devices are in range: Bluetooth works here)
        on_stage("found", text)       the device that scanned the code is in range: connecting
        on_stage("linked", text)      the Bluetooth connection is made: the code's key is being checked
        on_stage("problem", text)     a connection that did not come about (it keeps looking)

    lablink's Connected event follows when both sides proved they hold the code's key. Yields the
    session's events until it closes. A connection that fails is tried again while the code is valid."""
    import lablink

    if bleak is None:
        import bleak
    say = on_stage or (lambda kind, text: None)
    service = str(session.service_uuid).lower()
    to_sender, to_receiver = str(lablink.CHAR_TO_SENDER), str(lablink.CHAR_TO_RECEIVER)
    loop = asyncio.get_running_loop()
    started = clock()
    tries = 0
    while True:
        # ---- look for the device that advertises this code's service
        found: asyncio.Future = loop.create_future()
        others: set[str] = set()

        try:
            scanner = bleak.BleakScanner(detection_callback=_watcher(service, found, others))
            await scanner.start()
        except Exception as e:  # noqa: BLE001
            raise IrisError(_plain(e)) from e
        last_said = 0.0
        try:
            while True:
                session.tick()
                for event in session.events():
                    yield event
                    if isinstance(event, lablink.Closed):
                        return
                waited = clock() - started
                if waited - last_said >= 5 or last_said == 0.0:
                    last_said = max(waited, 0.01)
                    near = (
                        f"Bluetooth works here: {len(others)} other device(s) in range, none of them the mobile "
                        "device yet."
                        if others
                        else "No Bluetooth device in range yet."
                    )
                    hint = (
                        " On the mobile device: keep the lablink screen open after scanning, with Bluetooth on and "
                        "the app allowed to use Bluetooth (nearby devices)."
                        if waited >= 15
                        else ""
                    )
                    say("looking", f"Looking for the mobile device over Bluetooth ({int(waited)} s). {near}{hint}")
                if found.done():
                    break
                try:
                    await asyncio.wait_for(asyncio.shield(found), tick)
                except TimeoutError:
                    pass
        finally:
            try:
                await scanner.stop()
            except Exception:  # noqa: BLE001
                pass
        device, adv = found.result()
        name = getattr(device, "name", None) or getattr(adv, "local_name", None) or "a mobile device"
        rssi = getattr(adv, "rssi", None)
        tries += 1
        say("found", f"Found {name}" + (f" (signal {rssi} dBm)" if rssi is not None else "") + ": connecting...")
        # ---- connect and carry the session's packets
        arrived: asyncio.Queue[bytes] = asyncio.Queue()
        dropped = asyncio.Event()
        try:
            gone = dropped.set  # (this connection's own flag)
            # Each code has its own service, and Windows may answer from its cache of the device's
            # services from an earlier code (an unpaired phone doesn't tell it they changed): ask fresh.
            client = bleak.BleakClient(
                device,
                disconnected_callback=lambda _c, gone=gone: loop.call_soon_threadsafe(gone),
                winrt={"use_cached_services": False},
            )
            await asyncio.wait_for(client.connect(), connect_timeout)
        except Exception as e:  # noqa: BLE001 (out of range again, refused, timed out)
            why = "it did not answer in time" if isinstance(e, asyncio.TimeoutError) else _plain(e)
            say("problem", f"Found {name}, but the Bluetooth connection did not come about ({why}). Looking again...")
            if tries >= 5:
                raise IrisError(f"The mobile device was found {tries} times but never connected: {why}") from e
            continue
        try:
            mtu = int(getattr(client, "mtu_size", 23))
            session.set_packet_size(max(20, min(mtu - 3, 509)))
            try:
                services = client.services
                have = service in {str(s.uuid).lower() for s in services}
            except Exception:  # noqa: BLE001 (a stand-in, or no services read)
                have = None
            log.info(
                "mobile device link: connected to %s (MTU %s); the code's service is %s",
                name,
                mtu,
                "there" if have else "MISSING" if have is False else "unknown",
            )
            put = arrived.put_nowait

            def note(_c, data, put=put) -> None:
                log.debug("mobile device link: received %d bytes (packet type %s)", len(data), data[0] if data else "-")
                put(bytes(data))

            await client.start_notify(to_receiver, note)
            log.info("mobile device link: subscribed to the mobile device's notifications")
            say("linked", f"Bluetooth connection made with {name}. Checking the code's key...")
            session.start()
            while True:
                for packet in session.outputs():
                    log.debug("mobile device link: writing %d bytes (packet type %s)", len(packet), packet[0])
                    await client.write_gatt_char(to_sender, packet, response=True)
                closed = False
                for event in session.events():
                    if isinstance(event, lablink.Message):
                        import inspect

                        answer = (True, "") if on_message is None else on_message(event)
                        if inspect.isawaitable(answer):
                            answer = await answer
                        if answer is not None:
                            session.reply(bool(answer[0]), str(answer[1]))
                    yield event
                    closed = closed or isinstance(event, lablink.Closed)
                if closed:
                    for packet in session.outputs():
                        await client.write_gatt_char(to_sender, packet, response=True)
                    return
                if dropped.is_set() and arrived.empty():
                    session.close()
                    continue
                try:
                    session.feed(await asyncio.wait_for(arrived.get(), tick))
                except TimeoutError:
                    session.tick()
        except IrisError:
            raise
        except Exception as e:  # noqa: BLE001 (bleak's errors: the device went away mid-way)
            if isinstance(e, (asyncio.CancelledError, GeneratorExit)):
                raise
            log.warning("mobile device link: lost after connecting: %r", e)
            raise IrisError(f"The link to the mobile device was lost: {_plain(e)}") from e
        finally:
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass


class Link:
    """One QR code's life: wait for the mobile device, take its messages, answer each.

    on_state(text): where the link is, for a status line.
    on_stage(kind, text): the same with what kind of step it is: "looking", "found", "linked" (the
        Bluetooth connection is made), "connected" (the code's key is checked: messages can flow),
        "problem". Optional. Every step is also written to IRIS's log.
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
        on_stage: Callable[[str, str], None] | None = None,
    ):
        import lablink

        # Richest first: a sender that can give the whole document should, rather than flat fields.
        self.session = lablink.Session.receiver(APP, [LAB_KIND, KIND], ttl)
        self.on_state, self.on_message, self.on_closed = on_state, on_message, on_closed
        self.on_stage = on_stage
        self._receive = receive
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None
        self._thread = threading.Thread(target=self._run, name="iris-phone-link", daemon=True)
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
            log.info("mobile device link: closed (%s)", reason)
            self.on_closed(reason)

    def _stage(self, kind: str, text: str) -> None:
        """One step of the link: logged, and shown."""
        log.info("mobile device link: %s: %s", kind, text)
        self.on_state(text)
        if self.on_stage is not None:
            self.on_stage(kind, text)

    async def _decide(self, message) -> tuple[bool, str]:
        try:
            received = read(message.text)
        except IrisError as e:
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

        self._stage("looking", "Waiting for the mobile device to scan the code...")
        if self._receive is None:
            events = receive(self.session, on_message=self._decide, on_stage=self._stage)
        else:  # (a stand-in for the Bluetooth side: tests)
            events = self._receive(self.session, on_message=self._decide)
        reason = "done"
        async for event in events:
            if isinstance(event, lablink.Connected):
                self._stage("connected", "Connected to the mobile device. Scan a slide's label with it.")
            elif isinstance(event, lablink.Closed):
                reason = event.reason
        return reason
