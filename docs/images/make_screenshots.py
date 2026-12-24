"""Make the pictures in docs/images/ from the app itself.

    xvfb-run -a -s "-screen 0 1700x1100x24" python docs/images/make_screenshots.py [IMAGE]

(or without xvfb-run on a desktop: recap's windows open and close by themselves). Without IMAGE the
pictures show a made-up example image (drawn by this script: round nuclei, some with ICP8 and bright
compartments, a marker around some). With IMAGE (a 3-channel image: marker, ICP8, DAPI) they show
that image; it is not copied into the repository.

The script builds a demo workspace in a temporary folder (the image and three more, their stains
chosen, a run, an assistant's hand-over with regions to check), opens the app on it and saves a
picture of each window and step. Only PNG files are written, to docs/images/; the temporary folder
is deleted. recovery.png (docs/pipeline.md) is not made here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import tifffile

HERE = Path(__file__).resolve().parent
NAMES = ("organoid_day79_01.tif", "organoid_day79_02.tif", "organoid_day79_03.tif", "organoid_day79_04.tif")
SIZE = 1100


# ----------------------------------------------------------------------------- the example image
def example_image(seed: int, size: int = SIZE, n: int = 170) -> np.ndarray:
    """A made-up fluorescence image, (3, size, size) uint16: marker (fibres around some nuclei),
    ICP8 (in about a third of the nuclei, with bright compartments in some), DAPI (every nucleus)."""
    from scipy import ndimage as ndi

    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:size, :size].astype(np.float32)
    dapi = np.zeros((size, size), np.float32)
    icp8 = np.zeros_like(dapi)
    marker = np.zeros_like(dapi)
    centres: list[tuple[float, float, float]] = []
    tries = 0
    while len(centres) < n and tries < 20000:
        tries += 1
        cy, cx = rng.uniform(30, size - 30, 2)
        r = rng.uniform(15, 24)
        near = [np.hypot(cy - y, cx - x) / (r + q) for y, x, q in centres]
        if near and min(near) < (0.72 if rng.random() < 0.12 else 1.05):  # (a few touch or overlap a little)
            continue
        centres.append((cy, cx, r))
        a, b, t = r * rng.uniform(0.85, 1.2), r * rng.uniform(0.8, 1.0), rng.uniform(0, np.pi)
        u = (xx - cx) * np.cos(t) + (yy - cy) * np.sin(t)
        v = -(xx - cx) * np.sin(t) + (yy - cy) * np.cos(t)
        inside = (u / a) ** 2 + (v / b) ** 2 < 1
        level = rng.uniform(0.55, 1.0)
        dapi[inside] = np.maximum(dapi[inside], level)
        kind = rng.random()
        if kind < 0.36:  # infected: ICP8 across the nucleus, and bright compartments in most of them
            icp8[inside] = np.maximum(icp8[inside], rng.uniform(0.18, 0.4))
            if kind < 0.27:
                for _ in range(int(rng.integers(1, 4))):
                    oy, ox = rng.uniform(-0.45, 0.45, 2) * r
                    spot = (yy - cy - oy) ** 2 + (xx - cx - ox) ** 2 < (r * rng.uniform(0.25, 0.42)) ** 2
                    icp8[spot & inside] = rng.uniform(0.7, 1.0)
                dapi[inside] *= 0.75  # (chromatin pushed aside in late infection)
        if rng.random() < 0.4:  # a marker-positive cell: fibres around its nucleus
            ring = ((u / (a * 1.9)) ** 2 + (v / (b * 1.9)) ** 2 < 1) & ~inside
            marker[ring] = np.maximum(marker[ring], rng.uniform(0.3, 0.8))
    texture = ndi.gaussian_filter(rng.normal(0, 1, (size, size)).astype(np.float32), 2.5)
    dapi = ndi.gaussian_filter(dapi, 1.6) * (1 + 0.5 * texture)
    icp8 = ndi.gaussian_filter(icp8, 1.4) * (1 + 0.3 * texture)
    fibres = np.abs(ndi.gaussian_filter(rng.normal(0, 1, (size, size)).astype(np.float32), (1.2, 6)))
    marker = ndi.gaussian_filter(marker, 3) * fibres / max(float(fibres.max()), 1e-6) * 3
    out = []
    for ch, gain in ((marker, 2200), (icp8, 2600), (dapi, 3000)):
        noisy = np.clip(ch, 0, None) * gain + 180 + rng.normal(0, 7, ch.shape)
        out.append(np.clip(noisy, 0, 65535).astype(np.uint16))
    return np.stack(out)


# ----------------------------------------------------------------------------- the workspace
def recap(*args: str, cwd: Path) -> None:
    subprocess.run([sys.executable, "-m", "recap", *args], cwd=cwd, check=True, capture_output=True)


def build_workspace(image: Path | None, root: Path) -> None:
    """Four images; the stains of three are chosen and they are counted, the fourth is left as it
    arrives (its channels are "?")."""
    root.mkdir(parents=True)
    for k, name in enumerate(NAMES):
        if k == 0 and image is not None:
            shutil.copy(image, root / name)
        else:
            tifffile.imwrite(root / name, example_image(7 + k))
    recap("init", ".", cwd=root)
    recap("channels", *NAMES[:3], "dapi=2", "icp8=1", "vimentin=0", "--marker", "vimentin", "--by", "ana", cwd=root)
    recap("batch", "assign", "stained 2026-12-01", *NAMES[:3], cwd=root)
    recap("plan", NAMES[0], "-a", "hsv1-nuclei/infection_summary", "-a", "quantify/icp8_signal", cwd=root)
    recap("run", "--all", cwd=root)


# ----------------------------------------------------------------------------- pictures
class Shooter:
    def __init__(self, out: Path):
        self.out = out
        self.made: list[str] = []

    def wait(self, ms: int = 700) -> None:
        from qtpy.QtTest import QTest

        QTest.qWait(ms)

    def shoot(self, name: str, widget, crop=None) -> None:
        """A picture of a window or of one widget (as it is on the screen). crop: a QRect of it."""
        from qtpy.QtCore import QPoint

        from recap.gui import notify

        self.wait()
        for toast in list(getattr(notify.toaster(widget.window()), "toasts", [])):
            toast.dismiss()  # (a passing message would cover part of the picture)
        self.wait(150)
        at = widget.mapToGlobal(QPoint(0, 0))
        pix = widget.screen().grabWindow(0, at.x(), at.y(), widget.width(), widget.height())
        if crop is not None:
            pix = pix.copy(crop)
        pix.save(str(self.out / name))
        self.made.append(name)
        print("wrote", name)

    def shrink(self) -> None:
        """Save every picture again with 256 colours (about a quarter of the size; they look the same)."""
        try:
            from PIL import Image
        except ImportError:
            return
        for name in self.made:
            f = self.out / name
            Image.open(f).convert("RGB").quantize(256, method=Image.Quantize.FASTOCTREE).save(f, optimize=False)


def capture(root: Path, out: Path) -> None:
    from types import SimpleNamespace

    from qtpy.QtCore import QRect
    from qtpy.QtWidgets import QMessageBox

    from recap import agentwork, regions
    from recap.ai import launch, tools
    from recap.gui import common as C
    from recap.gui.app import keep_tensorflow_out
    from recap.gui.window import camera, open_window, start

    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)  # (no prompts)
    keep_tensorflow_out()
    from recap.gui.steps import ResultsPage

    ResultsPage.AUTO_OPEN = False  # (the report is pictured by itself: notebook_picture)
    app, win = open_window(root)
    win.resize(1480, 900)
    win.move(0, 0)
    start(win, root)
    s = Shooter(out)
    s.wait(2500)
    ws = C.STATE.workspace
    rows = {r["name"]: r["sha256"] for r in ws.status()}
    first, new = rows[NAMES[0]], rows[NAMES[3]]
    side = win.split.widget(1)

    def open_image(sha, tab, zoom=None, centre=None):
        win.images.open_image(sha)
        win.show()
        win.raise_()
        s.wait(1800)
        win.show_tab(tab)
        cam = camera(win.viewer)
        if zoom:
            cam.zoom = zoom
        if centre:
            c = list(cam.center)
            c[-2], c[-1] = centre
            cam.center = tuple(c)
        s.wait(900)

    # Home: the workspace and its images
    home = win.home
    home.resize(1100, 620)
    home.move(40, 40)
    home.show()
    home.raise_()
    s.shoot("home.png", home)
    home.hide()

    # an image as it arrives: its channels are "?" until a person chooses the stains
    open_image(new, "channels")
    s.shoot("step2_channels_unknown.png", win)
    from recap.gui.dialogs import ChannelsDialog

    d = ChannelsDialog(ws, [new], win)
    d.move(120, 80)
    d.show()
    s.wait(1200)
    picks = list(d.picks.values()) if isinstance(d.picks, dict) else list(d.picks)
    for box, stain in zip(picks, ("vimentin", "icp8", "dapi"), strict=False):
        box.setCurrentText(stain)
    s.shoot("channels_dialog.png", d)
    d.close()

    # the four steps on a counted image
    open_image(first, "image")
    s.shoot("step1_image.png", win)
    win.show_tab("channels")
    s.shoot("step2_channels.png", win)
    s.shoot("plan_box.png", win.plan_box)
    open_image(first, "masks")
    s.shoot("window.png", win)
    s.shoot("step3_nuclei.png", side)
    open_image(first, "masks", zoom=2.2, centre=(SIZE * 0.45, SIZE * 0.5))
    s.shoot("masks_close.png", win)

    # the Ask the assistant menu, and AI setup
    win.fill_ask_menu(win.ask_menu)
    from qtpy.QtCore import QPoint

    win.ask_menu.popup(win.mapToGlobal(QPoint(900, 200)))
    s.shoot("ask_menu.png", win.ask_menu)
    win.ask_menu.close()
    for name, file in (("claude-desktop", "ai_setup.png"), ("opencode", "ai_setup_opencode.png")):
        launch.choose(name)
        c = win.show_connect()
        c.move(100, 60)
        c.apps.app.setCurrentIndex(c.apps.app.findData(name))
        c.apps.refresh()
        s.shoot(file, c)
        c.close()
    launch.choose("claude-desktop")

    # an assistant works on the image: locked, then its hand-over with the regions to check
    ctx = SimpleNamespace(deps=tools.Deps(ws=ws, who="ana"), tool_call_approved=True)
    open_image(first, "masks")
    tools.start_mask_work(ctx, NAMES[0], "Claude")
    win.agent.tick()
    s.shoot("agent_working.png", win)
    ids = [r["id"] for r in tools.list_nuclei(ctx, NAMES[0], "all")["nuclei"]]
    tools.submit_step(ctx, NAMES[0], "Segmented with diameter 40; split two merged pairs.", unsure=[
        {"nuclei": [ids[len(ids) // 3]], "reason": "may be two nuclei drawn as one",
         "question": "How many nuclei are here?"},
        {"nuclei": [ids[len(ids) // 2]], "reason": "its border on the left is unclear"},
    ])  # fmt: skip
    win.agent.tick()
    s.wait(1500)
    s.shoot("agent_review.png", win)
    s.shoot("regions_strip.png", win.regions)
    listed = regions.listing(ws, first)
    d = win.regions.open(listed[0]["id"])
    d.move(200, 120)
    s.shoot("region_window.png", d)
    d.goto_btn.click()
    s.wait(1200)
    s.shoot("region_go_to.png", win)
    late = win.regions.open(listed[1]["id"])
    late.note.setText("these are two nuclei")
    launch.mark_added("claude-desktop")
    late.ai_btn.click()
    win.agent.tick()
    s.shoot("agent_region.png", side, QRect(0, 0, side.width(), 230))
    agentwork.stop(ws, first, "ana")
    win.agent.tick()
    win.agent.dismiss()
    regions.forget(ws, first)
    win.regions.refresh(force=True)

    # a snapshot, as the assistant takes one (the PNG it keeps in the workspace's snapshots folder)
    snap = agentwork.snapshot(ws, first, ["dapi", "icp8"], ["nuclei", "vrc"],
                              [SIZE * 0.3, SIZE * 0.3, SIZE * 0.7, SIZE * 0.6], 900, False)  # fmt: skip
    (out / "snapshot.png").write_bytes(snap["png"])
    s.made.append("snapshot.png")

    # the sub-steps of Masks, each accepted in turn; then the results
    C.counter_name = lambda parent, ask=False: "ana"
    open_image(first, "masks", zoom=2.2, centre=(SIZE * 0.45, SIZE * 0.5))
    for sub, name in (("nuclei", None), ("icp8", "step3_icp8.png"), ("vrc", "step3_vrc.png"),
                      ("marker", "step3_marker.png")):  # fmt: skip
        if sub not in win.masks_step.state:
            continue
        win.masks_step.show_sub(sub)
        s.wait(900)
        if name:
            s.shoot(name, win)
        win.masks_step.accept()
        s.wait(1200)
    open_image(first, "results")
    s.shoot("step4_results.png", win)
    g = win.show_graph()  # (what the image's results are made of, as a picture)
    g.resize(1040, 620)
    s.wait(400)
    g.fit()
    s.shoot("graph_window.png", g)
    g.close()

    # other windows: modules, the counting method, comparing images
    for name, call in (("modules_window.png", win.show_modules), ("method_window.png", win.show_method),
                       ("training_window.png", win.show_jobs), ("compare_window.png", win.show_compare)):  # fmt: skip
        try:
            w = call()
            if w is None:
                continue
            w.move(60, 40)
            s.wait(1500)
            s.shoot(name, w)
            w.close()
        except Exception as e:  # noqa: BLE001
            print("skipped", name, e)
    notebook_picture(ws.root, out, s)
    s.shrink()
    win.close()
    app.quit()


def notebook_picture(root: Path, out: Path, s: Shooter) -> None:
    """The image's report as recap opens it (a marimo notebook, the code hidden), pictured with a
    browser (needs the playwright package and Chrome or Edge; left out without them)."""
    from recap import notebook

    exe = next((p for p in (shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser", "msedge")) if p),
               None)  # fmt: skip
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        exe = None
    if exe is None:
        print("skipped notebook_report.png: playwright, or Chrome / Edge, is not here")
        return
    name = notebook.prepare_analysis(root, "hsv1-nuclei", "infection_summary").stem
    url = notebook.serve(root, name, quiet=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox", "--no-proxy-server"])
            page = browser.new_page(viewport={"width": 1100, "height": 2250})
            page.goto(url)
            page.wait_for_selector("img, canvas, table", timeout=120000)
            page.wait_for_timeout(15000)  # (the cells run: the tables, then the picture)
            page.screenshot(path=str(out / "notebook_report.png"))
            browser.close()
        s.made.append("notebook_report.png")
        print("wrote notebook_report.png")
    finally:
        notebook.stop_all()


def main() -> None:
    image = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None
    if len(sys.argv) > 2 or (image is not None and not image.is_file()):
        sys.exit(__doc__)
    tmp = Path(tempfile.mkdtemp(prefix="recap-docs-"))
    os.environ["RECAP_CONFIG_DIR"] = str(tmp / "user-settings")  # leave your own recap settings alone
    os.environ["RECAP_SECRETS_FILE"] = str(tmp / "user-settings" / "secrets.json")
    os.environ["RECAP_MODULE_CACHE"] = str(tmp / "module-cache")
    os.environ["USER"] = os.environ["LOGNAME"] = os.environ["USERNAME"] = "ana"  # the name shown in the app
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(tmp / "ana")  # (AI apps' settings files: not yours)
    os.environ.pop("XDG_CONFIG_HOME", None)
    (tmp / "ana").mkdir()
    for folder in (tmp / "ana" / ".config" / "Claude", tmp / "ana" / "Library" / "Application Support" / "Claude",
                   tmp / "ana" / "AppData" / "Roaming" / "Claude"):  # fmt: skip
        folder.mkdir(parents=True)  # (a Claude Desktop that was started once: AI setup names its settings file)
        (folder / "claude_desktop_config.json").write_text("{}", encoding="utf-8")
    os.environ["APPDATA"] = str(tmp / "ana" / "AppData" / "Roaming")
    root = tmp / "my-experiment"
    try:
        build_workspace(image, root)
        capture(root, Path(os.environ.get("RECAP_SHOTS_TO") or HERE))  # (RECAP_SHOTS_TO: another folder, to try it)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)  # the copies of the image go with it


if __name__ == "__main__":
    main()
