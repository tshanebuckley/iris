"""The phone link: metadata sent from a phone app after it scans recap's QR code (recap.phone_link,
recap.gui.phone). The Bluetooth side is lablink's; here a phone in memory stands in for it."""

import threading

import pytest

lablink = pytest.importorskip("lablink")

from helpers import make_ws, run_cli  # noqa: E402
from recap import notebook_data as nd  # noqa: E402
from recap import phone_link  # noqa: E402
from recap.errors import RecapError  # noqa: E402


def message(**over):
    fields = {"Viral-Strain": "KOS", "moi": 1, "organoid_age_days": 79, "treatment": None}
    docs = {"Viral-Strain": "Virus strain the culture was infected with.", "moi": "Multiplicity of\ninfection."}
    kind, fields = over.pop("kind", "recap.metadata"), over.pop("fields", fields)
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
        with pytest.raises(RecapError):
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
    assert link.qr_text.startswith("LABLINK1:") and "kinds=recap.metadata" in link.qr_text
    assert link.qr_png()[:4] == b"\x89PNG"
    link.start()
    assert done.wait(10) and closed == ["done"]
    assert ws.metadata([sha])[sha] == {"viral_strain": "KOS", "moi": 1, "organoid_age_days": 79}
    assert replies[0].accepted and "viral_strain = KOS" in replies[0].note
    assert any("connected" in s for s in states)

    # a message recap cannot use is refused without asking anyone
    replies2, asked, done2 = [], [], threading.Event()
    link = phone_link.Link(lambda s: None, lambda r, a: asked.append(r), lambda why: done2.set(),
                           receive=phone(message(kind="labelforge.print"), replies2))  # fmt: skip
    link.start()
    assert done2.wait(10) and not asked
    assert not replies2[0].accepted and "recap.metadata" in replies2[0].note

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
