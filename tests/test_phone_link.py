"""The phone link: metadata sent from a phone app after it scans IRIS's QR code (iris.phone_link,
iris.gui.phone). The Bluetooth side is lablink's; here a phone in memory stands in for it."""

import threading

import pytest

lablink = pytest.importorskip("lablink")

from helpers import make_ws, run_cli  # noqa: E402
from iris import notebook_data as nd  # noqa: E402
from iris import phone_link  # noqa: E402
from iris.errors import IrisError  # noqa: E402


def message(**over):
    fields = {"Viral-Strain": "KOS", "moi": 1, "organoid_age_days": 79, "treatment": None}
    docs = {"Viral-Strain": "Virus strain the culture was infected with.", "moi": "Multiplicity of\ninfection."}
    kind, fields = over.pop("kind", "iris.metadata"), over.pop("fields", fields)
    return lablink.compose(kind, fields, docs=docs, sent_by="LabelForge 0.3",
                           description="Slide metadata scanned at the microscope.")  # fmt: skip


def phone(text, replies):
    """A lablink.ble.receive whose phone scans the code at once, sends `text` and hangs up after the answer."""

    async def receive(session, on_message=None, tick=0.5):
        sender = lablink.Session.sender(session.qr_text)
        session.start()
        lablink.pump(session, sender)
        for event in session.events():
            yield event
        sender.send(text)
        lablink.pump(session, sender)
        for event in session.events():
            accepted, note = await on_message(event)
            session.reply(accepted, note)
            yield event
        lablink.pump(session, sender)
        replies.extend(e for e in sender.events() if isinstance(e, lablink.Reply))
        sender.close()
        lablink.pump(session, sender)
        for event in session.events():
            yield event

    return receive


def test_a_message_is_checked_before_anything_is_offered():
    got = phone_link.read(message())
    assert got.values == {"viral_strain": "KOS", "moi": 1, "organoid_age_days": 79}  # (names as stored; empty left out)
    assert got.docs == {
        "viral_strain": "Virus strain the culture was infected with.",
        "moi": "Multiplicity of infection.",
    }
    assert (got.description, got.sent_by, got.problems) == (
        "Slide metadata scanned at the microscope.",
        "LabelForge 0.3",
        [],
    )
    odd = phone_link.read(message(fields={"a" * 41: 1, "moi": 2, "MOI": 3, "note": "x" * 501}))
    assert odd.values == {"moi": 2} and len(odd.problems) == 3
    for bad in ("not: a message", message(kind="labelforge.print"), message(fields={"a" * 41: 1})):
        with pytest.raises(IrisError):
            phone_link.read(bad)


def test_the_link_asks_before_applying_and_tells_the_phone(synth_dir):
    make_ws(synth_dir)
    assert run_cli("run", synth_dir).exit_code == 0
    ws = nd.find_workspace(str(synth_dir))
    sha = next(r["sha256"] for r in ws.status() if r["name"] == "img1.tif")
    replies, states, closed, done = [], [], [], threading.Event()

    def on_message(received, answer):
        said = phone_link.apply(ws, [sha], received.values)
        answer(True, said[0])

    link = phone_link.Link(states.append, on_message, lambda why: (closed.append(why), done.set()),
                           receive=phone(message(), replies))  # fmt: skip
    # Both kinds are offered, the document first: a sender that can give the whole thing should.
    assert link.qr_text.startswith("LABLINK1:")
    assert f"kinds={phone_link.LAB_KIND},{phone_link.KIND}" in link.qr_text
    assert link.qr_png()[:4] == b"\x89PNG"
    link.start()
    assert done.wait(10) and closed == ["done"]
    assert ws.metadata([sha])[sha] == {"viral_strain": "KOS", "moi": 1, "organoid_age_days": 79}
    assert replies[0].accepted and "viral_strain = KOS" in replies[0].note
    assert any("Connected to the mobile device" in s for s in states)

    # a message IRIS cannot use is refused without asking anyone
    replies2, asked, done2 = [], [], threading.Event()
    link = phone_link.Link(lambda s: None, lambda r, a: asked.append(r), lambda why: done2.set(),
                           receive=phone(message(kind="labelforge.print"), replies2))  # fmt: skip
    link.start()
    assert done2.wait(10) and not asked
    assert not replies2[0].accepted and "iris.metadata" in replies2[0].note

    # closing here ends a link that is still waiting
    async def never(session, on_message=None, tick=0.5):
        import asyncio

        await asyncio.sleep(60)
        yield None

    ended, done3 = [], threading.Event()
    link = phone_link.Link(
        lambda s: None, lambda r, a: None, lambda why: (ended.append(why), done3.set()), receive=never
    )
    link.start()
    link.stop()
    assert done3.wait(10) and ended == ["closed here"]


# ---- the Bluetooth side with every step reported, the check of this computer's Bluetooth, the window ----
class FakeBleak:
    """A stand-in for bleak: a scanner that sees other devices and then (if it advertises) the mobile
    device; a client whose other end is a lablink sender in memory."""

    class BleakError(Exception):
        pass

    def __init__(self, session, text=None, advertises=True, off=None, fail_first=0):
        self.session, self.text, self.advertises, self.off = session, text, advertises, off
        self.fail_first, self.connects, self.replies = fail_first, 0, []
        self.winrt = None
        outer = self

        class Scanner:
            def __init__(self, detection_callback=None):
                # as bleak 3 does: the callback must take exactly two parameters (device, advertisement)
                import inspect

                if detection_callback is not None and len(inspect.signature(detection_callback).parameters) != 2:
                    raise TypeError("callback must be callable with 2 parameters")
                self.cb = detection_callback

            async def start(self):
                if outer.off:
                    raise outer.BleakError(outer.off)
                from types import SimpleNamespace as NS

                for k in range(2):  # (other devices in range: Bluetooth works here)
                    self.cb(NS(address=f"AA:{k}", name="headphones"), NS(service_uuids=[], service_data={}, rssi=-70))
                if outer.advertises:
                    adv = NS(service_uuids=[str(outer.session.service_uuid).upper()], service_data={}, rssi=-48,
                             local_name="Lab tablet")  # fmt: skip
                    self.cb(NS(address="BB:1", name="Lab tablet"), adv)

            async def stop(self):
                pass

            @staticmethod
            async def discover(timeout=1.0):
                if outer.off:
                    raise outer.BleakError(outer.off)
                return []

        class Client:
            mtu_size = 185

            def __init__(self, device, disconnected_callback=None, winrt=None):
                outer.winrt = winrt
                self.sender = lablink.Session.sender(outer.session.qr_text)
                self.notify, self.sent = None, False

            async def connect(self):
                outer.connects += 1
                if outer.connects <= outer.fail_first:
                    raise outer.BleakError("connection refused")

            async def disconnect(self):
                pass

            async def start_notify(self, char, cb):
                self.notify = cb

            async def write_gatt_char(self, char, packet, response=True):
                self.sender.feed(packet)
                for e in self.sender.events():
                    if isinstance(e, lablink.Connected) and outer.text and not self.sent:
                        self.sent = True
                        self.sender.send(outer.text)
                    elif isinstance(e, lablink.Reply):
                        outer.replies.append(e)
                        self.sender.close()
                for out in self.sender.outputs():
                    self.notify(None, out)

        self.BleakScanner, self.BleakClient = Scanner, Client


def test_the_bluetooth_side_reports_each_step_until_connected():
    """IRIS looks for the mobile device, says when it is found, when the Bluetooth connection is made
    and when the code's key is checked (Connected); a connection that fails is tried again."""
    import asyncio

    session = lablink.Session.receiver("iris", ["iris.metadata"], 300)
    fake = FakeBleak(session, message(), fail_first=1)
    stages, events = [], []

    async def decide(m):
        return True, "saved"

    async def run():
        async for e in phone_link.receive(session, decide, lambda k, t: stages.append((k, t)), tick=0.01, bleak=fake):
            events.append(type(e).__name__)

    asyncio.run(run())
    kinds = [k for k, _ in stages]
    assert kinds == ["looking", "found", "problem", "looking", "found", "linked"], stages
    assert "2 other device(s) in range" in stages[0][1]  # (so Bluetooth itself works on this computer)
    assert "Found Lab tablet (signal -48 dBm)" in stages[1][1] and "did not come about" in stages[2][1]
    assert "Bluetooth connection made with Lab tablet" in stages[-1][1]
    assert events == ["Connected", "Message", "Closed"] and fake.replies[0].accepted and fake.connects == 2
    # Windows is asked for the device's services afresh (each code has its own service)
    assert fake.winrt == {"use_cached_services": False}


def test_a_mobile_device_that_never_advertises_is_said_with_what_to_check():
    import asyncio

    clock = [1000.0]
    session = lablink.Session.receiver("iris", ["iris.metadata"], 30, clock=lambda: clock[0])
    fake = FakeBleak(session, advertises=False)
    stages, ended = [], []

    waited = [0.0]

    def later() -> float:  # (six seconds pass with each look)
        waited[0] += 6
        return waited[0]

    async def run():
        steps = phone_link.receive(session, None, lambda k, t: stages.append(t), tick=0.001, bleak=fake, clock=later)
        async for e in steps:
            ended.append(e.reason)

    async def expire():
        await asyncio.sleep(0.05)
        clock[0] += 100  # (the code's time is up)

    async def both():
        await asyncio.gather(run(), expire())

    asyncio.run(both())
    assert ended == ["expired"] and all("Looking for the mobile device" in s for s in stages)
    assert any("keep the lablink screen open" in s and "allowed to use Bluetooth" in s for s in stages)


def test_this_computers_bluetooth_is_checked_first():
    session = lablink.Session.receiver("iris", ["iris.metadata"], 300)
    assert phone_link.bluetooth_problem(FakeBleak(session), timeout=0.01) is None
    off = phone_link.bluetooth_problem(FakeBleak(session, off="Bluetooth device is turned off"), timeout=0.01)
    assert off.startswith("Bluetooth is switched off on this computer")
    none = phone_link.bluetooth_problem(FakeBleak(session, off="No Bluetooth adapters found."), timeout=0.01)
    assert "no Bluetooth adapter" in none
    other = phone_link.bluetooth_problem(FakeBleak(session, off="org.bluez.Error.Failed"), timeout=0.01)
    assert other == "Bluetooth cannot be used on this computer: org.bluez.Error.Failed"


def test_the_window_shows_no_code_without_bluetooth_and_says_when_it_is_connected(synth_dir, monkeypatch):
    QtWidgets = pytest.importorskip("qtpy.QtWidgets")
    import time

    from iris.gui import phone as gui_phone
    from iris.workspace import Workspace

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    make_ws(synth_dir)
    ws = Workspace(synth_dir)
    ws.scan()
    sha = ws.status()[0]["sha256"]

    def pump(until, sec=10):
        end = time.time() + sec
        while time.time() < end and not until():
            app.processEvents()
            time.sleep(0.01)
        return until()

    # this computer has no usable Bluetooth: no code, the reason instead, and a way to check again
    problems = ["Bluetooth is switched off on this computer. Switch it on, then try again.", None]
    replies = []
    d = gui_phone.PhoneLinkDialog(ws, [sha], receive=phone(message(), replies), check=lambda: problems.pop(0))
    assert "mobile device link" in d.windowTitle()
    assert pump(lambda: d.stage == "none")
    assert d.link is None and d.code.isHidden() and not d.missing.isHidden()
    assert "switched off" in d.missing.text() and "No code is shown" in d.missing.text()
    assert "Bluetooth cannot be used" in d.conn.text() and d.again.text() == "Check again"
    assert "switched off" in d.steps.toPlainText()
    # Bluetooth switched on, Check again: the code, and the link; the stand-in device connects and sends
    d.restart()
    assert pump(lambda: d.pending is not None)
    assert not d.code.isHidden() and d.missing.isHidden() and d.again.text() == "New code"
    assert d.stage == "connected" and "Connected to the mobile device" in d.conn.text()
    steps = d.steps.toPlainText()
    assert "Bluetooth on this computer: ready." in steps and "Connected to the mobile device" in steps
    assert "Received 3 field(s) from LabelForge 0.3." in steps
    assert d.table.horizontalHeaderItem(1).text() == "From the mobile device"
    d.apply()
    assert d.applied and "Saved for" in d.steps.toPlainText()
    assert pump(lambda: bool(replies)) and replies[0].accepted
    d.close()


labdomain = pytest.importorskip("labdomain")

#: One slide as labtrack writes it: a document, not flat fields. The stains are what the Channels
#: list puts first, and they are nested two deep, which is why a message carries the compact code
#: and not the document itself (a lablink field value is a scalar).
SLIDE = {
    "lab": 1,
    "kind": "labels",
    "from": "labtrack 0.11.0",
    "items": [
        {
            "what": "slide",
            "code": "SL-0004",
            "of": {"cell_line": "H9", "organoid_type": "Cortical"},
            "age_days": 71,
            "fixed": "2026-12-16T16:28",
            "exposures": [
                {
                    "condition": "virus_infection",
                    "record": {"virus": "Herpes simplex virus 1", "strain": "KOS", "moi": "0.1"},
                    "from": "2026-12-12T16:28",
                }
            ],
            "stains": [
                {
                    "condition": "panel",
                    "record": {
                        "sections": [
                            {"position": "Left", "stains": [{"target": "ICP8"}, {"target": "SOX2"}]},
                            {"position": "Right", "stains": [{"target": "No primary"}]},
                        ]
                    },
                    "from": "2026-12-22T16:28",
                }
            ],
        }
    ],
}


def document_message(doc=None, kind=phone_link.LAB_KIND, field=phone_link.LAB_FIELD):
    """A lablink message carrying a labdomain document as its one field."""
    return lablink.compose(kind, {field: labdomain.code(doc or SLIDE)}, sent_by="LabelForge 0.0.26")


def test_a_labdomain_document_over_the_link_becomes_fields():
    got = phone_link.read(document_message())
    assert got.usable and not got.problems
    assert got.values["code"] == "SL-0004" and got.values["age_days"] == 71
    assert got.values["cell_line"] == "H9" and got.values["virus_infection_strain"] == "KOS"
    # Both ends of the infection, so IRIS can count the days itself rather than be handed them.
    assert got.values["virus_infection_from"] == "2026-12-12T16:28"
    assert got.values["fixed"] == "2026-12-16T16:28"
    # The proteins the Channels list puts first, the control left out.
    assert got.values["stained_for"] == "icp8, sox2"
    assert "Offered first" in got.docs["stained_for"]
    assert got.sent_by == "LabelForge 0.0.26" and "SL-0004" in got.description


def test_a_document_is_known_by_its_code_not_by_the_kind_name():
    """labdomain says whether text is one of its codes, so a sender that names the kind differently is
    still understood, and IRIS does not depend on anyone agreeing a name with it."""
    got = phone_link.read(document_message(kind="iris.metadata", field="anything"))
    assert got.values["code"] == "SL-0004"


def test_several_things_in_one_document_are_refused():
    """The images on screen are one slide's. Writing another's details onto them is worse than nothing."""
    two = {**SLIDE, "items": [SLIDE["items"][0], {**SLIDE["items"][0], "code": "SL-0005"}]}
    with pytest.raises(IrisError, match="one at a time"):
        phone_link.read(document_message(two))


def test_a_document_that_cannot_be_read_says_so():
    with pytest.raises(IrisError, match="cannot read"):
        phone_link.read(lablink.compose(phone_link.LAB_KIND, {"document": "LABDOMAIN1:nonsense"}))
    with pytest.raises(IrisError, match="nothing in it"):
        phone_link.read(lablink.compose(phone_link.LAB_KIND, {"document": "   "}))


def test_the_link_offers_the_document_kind_first():
    """A sender that can give the whole document should, rather than flat fields; the QR code says so."""
    link = phone_link.Link(lambda *a: None, lambda *a: None, lambda *a: None)
    assert link.session.kinds[:2] == [phone_link.LAB_KIND, phone_link.KIND]


def test_the_kind_is_labdomains_own_name_not_a_name_iris_invented():
    """Both ends agree by using labdomain, not by agreeing with each other: if IRIS kept its own copy of
    the name, a labdomain that changed it would leave the two silently unable to talk."""
    assert phone_link.LAB_KIND == labdomain.LINK_KIND
    assert phone_link.LAB_FIELD == labdomain.LINK_FIELD
