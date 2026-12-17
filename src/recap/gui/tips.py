"""Tooltips for every control: what it does, in a sentence.

Most controls get their tooltip where they are made. This is the net under them: a control that
has none (and whose surroundings have none: Qt shows a row's or group's tooltip on its parts) gets
one from the tables below, by its text; comboboxes by their first entry; tabs and menu entries by
their name. apply(window) fills them in; install(app) does so whenever a window or a part of one is
shown, and makes menus show their entries' tooltips. tests/test_tooltips.py fails when a control of
the app's windows still has none, so a new button needs a tooltip here or where it is made.
"""

from __future__ import annotations

from qtpy.QtCore import QEvent, QObject
from qtpy.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QMenu, QTabBar, QTabWidget, QWidget

# buttons, checkboxes, radio buttons: by the start of their text
BUTTONS = {
    # the image list
    "Cancel": "Stop the run after the image that is being counted",
    "More": "Less common actions: rescan the folder, edit the settings file, ignore images, the report",
    "Run this image": "Count this image again with its current settings (its counts shown are from before)",
    # views
    "show the merged channel": "Show the weighted merge of the chosen channels that objects are found in",
    "show the objects (yellow outlines)": "Show or hide the outlines of the objects that were found",
    "split touching objects (watershed)": "Separate objects that touch, as recap's classical method does",
    "Find objects": "Find objects in the chosen channel(s) with these settings and outline them (not saved: a "
    "quick look at any stain)",  # fmt: skip
    "Only the nuclei and what is inside them": "Black out everything outside the counted nuclei",
    "Outlines over the whole image": "Show the whole image with the nuclei outlined",
    "ICP8+ nuclei": "Show or hide the nuclei called infected (ICP8+)",
    "ICP8- nuclei": "Show or hide the nuclei called not infected (ICP8-)",
    "DAPI (ch": "Show or hide the DAPI channel",
    "ICP8 (ch": "Show or hide the ICP8 channel",
    "marker (ch": "Show or hide the marker channel",
    "ch ": "Show or hide this channel in the view",
    # counting by hand, fixing outlines
    "Continue my last count": "Put the points of your latest manual count of this image back, to go on with it",
    "Save count": "Save the points as a manual count of this image, under your name",
    "Clear": "Remove every point you clicked on this image (not saved counts)",
    "Undo": "Take back the last change in this tab",
    # settings
    "Save": "Save these settings at the chosen level (workspace, batch or image); images they change become out of "
    "date",  # fmt: skip
    # measure
    "Export table CSV...": "Save the table below as a CSV file (its data dictionary is saved with results kept by "
    "Save for this image)",  # fmt: skip
    "Open Settings": "Go to the Settings tab, where the image's channels and stains are set",
    "Open Masks": "Go to the Masks tab, where a corrected mask is made",
    "Run the counting on this image": "Count this image now with the active counting method; Measure comes back on "
    "when it has finished",  # fmt: skip
    # modules window
    "Add": "Add a module to this workspace: one that comes with recap, from GitHub, a git address, a folder or a "
    ".recapmod file",  # fmt: skip
    "Run": "Run the chosen analysis on the chosen images and save each result next to the image's results",
    "Review": "Read the draft's files and what it changes before enabling it",
    "Enable...": "Run the draft's tests and, if they pass, add it to the workspace's modules",
    "Discard": "Delete the draft (nothing else changes)",
    # tuning and training
    "Run tuning": "Try the listed setting values on the images with manual counts and rank them by how close the "
    "counts are",  # fmt: skip
    "Apply": "Save the selected trial's settings at the chosen level",
    "Train new version": "Train a new version of the model on the corrected masks; the model in use stays until "
    "you choose the new one",  # fmt: skip
    # assistant
    "New chat": "Start a new conversation (the AI forgets this one)",
    "Send": "Send your message to the AI (Ctrl+Enter)",
    "Set up the model...": "Install, check or remove the built-in model, and choose what runs it (graphics card or "
    "processor)",  # fmt: skip
    "Settings...": "This AI's settings: its address, model name or tenant",
    "Sign in...": "Sign in to this AI (an API key, or a Microsoft sign-in)",
    "What it may see...": "The data policy: numbers only (default), previews, or anything",
    # the built-in model
    "From a file...": "Install the model from its file, or the first part of a release's parts (e.g. on a USB stick)",
    "Download (": "Download the model once (about 3 GB); its SHA-256 is checked",
    "Remove it": "Delete llama.cpp's GPU build; the model then runs on the processor",
    "Remove": "Delete the model file from this computer (about 3 GB)",
    "Check it works": "Start the model and ask it one question that needs one of recap's tools; says what it ran on "
    "and how fast",  # fmt: skip
    "GPU build from a file...": "Install llama.cpp's GPU build from its release file (e.g. from recap Setup's kit)",
    "Download it": "Download llama.cpp's GPU build (about 30 MB), so the model runs on the graphics card",
    # channels dialog
    "Every image": "Save these channels in recap.yaml, for every image of the workspace",
    "These images only": "Save these channels for the selected images only (say why below)",
    "Their batch": "Save these channels for the staining batch(es) of the selected images",
    "The batch": "Save these channels for the staining batch(es) of the selected images",
}
# comboboxes: by the start of their first entry
COMBOS = {
    "all images": "Which images the table lists: all, those out of date or not run, those with or without manual "
    "counts, ...",  # fmt: skip
    "gray": "The colour this channel is shown in",
    "workspace": "The level the changed settings are saved at: the workspace, the image's batch, or this image only",
    "the workspace": "The level the changed settings are saved at: the workspace, the image's batch, or this image "
    "only",  # fmt: skip
    "hsv1-nuclei": "The module whose analysis to run",
    "the open image": "Which images to run the analysis on: the open one, the selected ones, or every image with "
    "results",  # fmt: skip
    "stardist": "The kind of model to train: StarDist or Cellpose",
    "Built-in model": "The AI the assistant uses: the built-in model on this computer, or an online one you sign "
    "in to",  # fmt: skip
    "Automatic (the graphics card": "What runs the built-in model: the graphics card when it can, the graphics card, "
    "or the processor only",  # fmt: skip
    "channel 0": "The channel that holds this stain",
    "none": "The channel that holds this stain (none: the images have no such stain)",
}
# comboboxes with no entries yet, text and number fields: by the class that holds them
BY_OWNER = {
    ("QComboBox", "MethodSettingsPage"): "A setting of this counting method; its row's label says which",
    ("QComboBox", "MeasureTab"): "The analysis to run on the open image; greyed: the image lacks a stain it needs",
    ("QComboBox", "QGroupBox"): "Choose from the list; the box's title says what it is for",
    ("QLineEdit", "TrainingPanel"): "Text for this training run; the label beside it says what",
    ("QSpinBox", "TrainingPanel"): "A number for this training run (e.g. epochs); the label beside it says what",
    ("QSpinBox", "TuningPanel"): "How many setting combinations the tuning tries",
    ("QDoubleSpinBox", "QWidget"): "A number for this view; the label beside it says what",
}
FIELDS = {  # text fields: by the start of their placeholder
    "parameters (JSON)": 'The analysis\'s options as JSON, e.g. {"channel": "icp8"}; empty: its defaults',
    "the model in use": "The model version to start training from: the one in use, or v1, v2, ...",
    "why (needed for these images only)": "Why these images have channels of their own; kept in recap.yaml",
}
TABS = {
    "Images": "The workspace's images, their counts and states; run, batch, add and ignore images here",
    "Raw image": "The open image's channels as acquired: colours, brightness, and a quick object finder for any stain",
    "Masks": "The nuclei recap found in the open image: outlines or content only, ICP8+ and ICP8-, excluded nuclei",
    "Count": "Count the open image's nuclei by hand, here or in Fiji; manual counts check recap's counts",
    "Fix outlines": "Correct the open image's outlines and ICP8 calls; corrected masks are the reference for tuning "
    "and training",  # fmt: skip
    "Settings": "The counting method's settings for the open image, step by step, with a live preview",
    "Measure": "Run an analysis on the open image (spots, colocalization, ICP8 per nucleus, NPCs, ...) and see it "
    "on the image",  # fmt: skip
    "Tuning": "Try setting values against your manual counts and keep the best",
    "Training": "Train a new version of the segmentation model on your corrected masks",
}
MENUS = {
    "Open selected image": "Open the selected image in the view",
    "Run selected images": "Count the selected images with the active counting method",
    "Run out-of-date images": "Count the images not run yet or whose settings or counting module changed since",
    "Run all images": "Count every image; with the spot check on, it first asks you to count a few by hand",
    "Add to the open images": "Add the selected images to the open images above the image, to compare or switch to",
    "Metadata table": "Every image's metadata as a table: type or paste from a spreadsheet, import or export YAML",
    "Set metadata": "Record what is known about the selected images (viral strain, MOI, organoid age... any fields)",
    "Rescan folder": "Look for new or changed images and runs in the workspace's folder",
    "Edit settings file": "Open recap.yaml, the workspace's settings, in your text editor",
    "Ignore selected images": "Leave the selected images out of runs, counts, tuning and training (.recapignore)",
    "Stop ignoring selected images": "Take the selected images out of .recapignore",
    "Report: recap vs manual counts": "Make the report that compares recap's counts with the manual counts",
    "Results notebook": "Open the workspace's results (every image, every saved analysis) as a marimo notebook",
    "Measure notebook": "Open the analyses as a marimo notebook you can change",
    "All the workspace's notebooks": "Open the list of this workspace's notebooks",
    "Image files...": "Copy image files (TIFF, ND2) into this workspace",
    "A folder of images...": "Copy every image of a folder into this workspace",
    "Tuning and training...": "Open the tuning and training window for the active counting method",
    "Modules": "The workspace's modules: add, remove, update, run analyses, review the assistant's drafts",
    "Edit or write a notebook...": "Open one of your notebooks to edit, or start a new one from the template",
}


def _starts(table: dict[str, str], text: str) -> str:
    text = text.replace("&", "")
    hit = [k for k in table if text.startswith(k)]
    return table[max(hit, key=len)] if hit else ""


def effective(w: QWidget) -> str:
    """The tooltip a person sees on w: its own, else its nearest surrounding widget's (not the window's)."""
    p = w
    while p is not None and not p.isWindow():
        if p.toolTip().strip():
            return p.toolTip()
        p = p.parentWidget()
    return ""


def tip_for(w: QWidget) -> str:
    """The tooltip the tables give a control (not looking at what it has)."""
    owner = type(w.parentWidget()).__name__ if w.parentWidget() is not None else ""
    if isinstance(w, QAbstractButton):
        if w.metaObject().className() == "QTableCornerButton":  # (a table's top-left corner)
            return "Select every cell of the table"
        if w.text().isdigit():  # (the object finder's channel boxes: 0, 1, 2)
            return f"Use channel {w.text()} when finding objects"
        return _starts(BUTTONS, w.text())
    if isinstance(w, QComboBox):
        return (_starts(COMBOS, w.itemText(0)) if w.count() else "") or BY_OWNER.get((type(w).__name__, owner), "")
    if isinstance(w, QLineEdit):
        return _starts(FIELDS, w.placeholderText()) or BY_OWNER.get(("QLineEdit", owner), "")
    if isinstance(w, QAbstractSpinBox):
        return BY_OWNER.get((type(w).__name__, owner), "")
    return ""


def apply(root: QWidget) -> None:
    """Give every control under root that has no tooltip (nor its surroundings) the tables' one; tabs
    and menu entries too."""
    widgets = [root, *root.findChildren(QWidget)]
    for w in widgets:
        if isinstance(w, QAbstractButton | QComboBox | QLineEdit | QAbstractSpinBox) and not effective(w):
            tip = tip_for(w)
            if tip:
                w.setToolTip(tip)
        elif isinstance(w, QTabBar):
            for i in range(w.count()):
                if not w.tabToolTip(i).strip() and w.tabText(i).replace("&", "") in TABS:
                    w.setTabToolTip(i, TABS[w.tabText(i).replace("&", "")])
        elif isinstance(w, QTabWidget):
            apply_tabs(w)
        elif isinstance(w, QMenu):
            apply_menu(w)


def apply_tabs(tabs: QTabWidget) -> None:
    for i in range(tabs.count()):
        if not tabs.tabToolTip(i).strip() and tabs.tabText(i).replace("&", "") in TABS:
            tabs.setTabToolTip(i, TABS[tabs.tabText(i).replace("&", "")])


def apply_menu(menu: QMenu) -> None:
    menu.setToolTipsVisible(True)  # (Qt hides menu entries' tooltips unless asked)
    for a in menu.actions():
        if not a.isSeparator() and (not a.toolTip().strip() or a.toolTip() == a.text().replace("&", "")):
            tip = _starts(MENUS, a.text())
            if tip:
                a.setToolTip(tip)


class _Filter(QObject):
    def eventFilter(self, obj, event):  # noqa: N802 (Qt name)
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget):
            try:
                if isinstance(obj, QMenu):
                    apply_menu(obj)
                elif obj.isWindow():
                    apply(obj)
                elif isinstance(obj, QAbstractButton | QComboBox | QLineEdit | QAbstractSpinBox | QTabWidget):
                    apply(obj)  # (a control made after its window was shown: a form's new rows)
            except RuntimeError:  # (a widget deleted while it was being shown)
                pass
        return False


_FILTER: list[_Filter] = []


def install(app) -> None:
    """Fill in tooltips whenever a window, a menu or a part of a window is shown."""
    if not _FILTER:
        _FILTER.append(_Filter(app))
        app.installEventFilter(_FILTER[0])
