# Changelog

## Unreleased

- **An image says what its slide was made from.** labdomain carries a thing's lineage as a list of
  codes now, where it used to be a line of text IRIS never read, so a slide's metadata can carry
  `made_from` — the plate's code and the well it came from, as in `P-0001 A5`, and all of them where
  it was pooled from several. Nothing is worked out from it: both ends are kept so the reader can
  say what they mean.
- labdomain 0.6.0 and lablink 0.1.5, both from their releases. labdomain's documents are unchanged
  (`lab: 1`) and IRIS reads them as before; the move brings the condition vocabulary that labtrack
  and LabelForge now share, and a YamlDotNet fix that mattered only to the .NET side — IRIS's YAML
  refuses the same malformed message cleanly either way.

## 7.0.0 — 2026-12-22

**Breaking.** An image is counted only once a person has chosen its stains; IRIS's nuclei / ICP8
module has one analysis instead of three (module hsv1-nuclei 2.0.0).

- **An image has three steps: Image, Masks, Results.** Channels, a step of its own, is part of
  Image: one page with what is known about the image, each channel as it is (on / off, colour,
  brightness), the stains, and what to run.
- **Nothing says DAPI or ICP8 before a person does.** An image whose stains nobody chose shows
  channel 0, 1, 2, on its page and in the picture (it showed IRIS's default channels as "DAPI"
  and "ICP8").
- **Choosing stains.** A channel that was not stained is set to **None**, and every channel is
  said before the choice is saved. A channel the file gives a colour (OME, ImageJ, ND2) is shown
  in it, with the colour named: how the file draws it, not which stain it is. The window no
  longer asks which stain the marker mask is made from: that is ticked under *Methods for this
  image*, on the same page (a marker chosen before is kept while its stain is; with several images
  selected, each keeps its own).
- **The window says when it is busy, and locks the image.** While a run counts the open image
  (StarDist loads, then finds the nuclei) and while analyses run, a bar above the steps says what
  goes on, with a moving line and, for a run, Cancel; the image's pages are locked until it is
  done. Anything else that takes a while can use the same (`ImageWindow.busy_with`).
  A run of one image and the analyses of another go on together, each with its own lock.
- **"none" is not a stain's name** (`iris channels IMAGE ... none=2`): a channel that was not
  stained is left out.
- **Two IRIS programs that open a workspace in the same moment** (the app and an assistant's
  connection) take turns. Now and then one stopped with "file not found" (Windows: both looked
  for new images together), or, in a new workspace, "no such table: meta" (it read the database
  while the other was still making it).
- **The graph window follows by itself.** While it is open it is worked out again every two
  seconds and drawn again when it changed: another image, a tick, a run, an accepted mask, stains
  chosen, a module added, in the app, by an assistant or in a terminal. A change to the same
  image leaves the view where it was put. (It followed some of what was done in the app only.)
- **Nothing is previewed on an image whose stains nobody chose.** A setting changed on one image
  is previewed a moment later; another image opened within that moment was segmented instead,
  with IRIS's default channels.
- **The first run no longer waits for StarDist to load.** The app has its helper process load
  TensorFlow and the workspace's model in the background as it starts (only the empty process was
  started before, when the first image was opened), and an image's own model when it is opened. A run
  asked for meanwhile goes on as soon as it is loaded, and the bar above the steps says what StarDist
  is doing and for how long. It takes about 700 MB of memory while the app is open;
  `IRIS_NO_PRELOAD=1` turns it off. Nothing is downloaded for it.
- **Large images open faster:** a channel's display brightness is read from an even sample of its
  pixels (for the screen only; no number changes).
- **The nuclei's tools wait for nuclei.** Before an image's first run they are greyed out, like
  the masks that are made from the nuclei.
- **A dialog asked for in the image window stays over it.** Change stains, Edit metadata and the
  mobile device link belonged to Home's panel and brought Home up over the image.
- **A Claude Desktop in another place is found.** IRIS looks in more places (a shortcut on the
  desktop or taskbar, what Windows has registered, installers' other folders, the copy that is
  running; a Mac app outside Applications; on Linux a desktop entry, an AppImage, a Flatpak or
  snap's settings folder), and where it still finds none, AI setup has **Claude is somewhere
  else...**: show its settings folder (IRIS is added there) and its program (the Assistant button
  opens it). Also `IRIS_CLAUDE_DESKTOP` and `IRIS_CLAUDE_DESKTOP_CONFIG`.
- **IRIS Setup for Windows is built so that Windows Defender is less likely to take it for
  something unwanted.** Defender guesses at a program it has not seen from what the file looks
  like, and Setup looked like every other one-file PyInstaller program, unwanted ones included:
  the same loader at its start and nothing in Properties > Details. The release now builds that
  loader itself, Setup carries its name, version and publisher, and the build scans it with
  Defender and stops if it names a threat. A new workflow (*Setup for Windows*) does the same
  without a release and keeps the program to try on a PC. Setup is still not signed, so
  SmartScreen's "Windows protected your PC" (More info > Run anyway) is as before, and a false
  alarm stays possible; `docs/install.md` says how to check a download and how to install
  without Setup.
- **IRIS installs with Nix, with nothing to set up.** `nix run github:tshanebuckley/iris` starts
  it and `nix profile install` adds the command, a desktop entry and the icon (Linux x86_64,
  Apple-silicon Mac). What Nix installs is a release's offline bundle unpacked into the Nix store:
  the same packages as on every other system, so the counts are the same, with the compiled steps
  in it. There is no pixi, no first run that installs anything, and on a NixOS no nix-ld or FHS
  environment (the bundle's programs are given Nix's loader when the package is built). The
  package `iris-pixi` is IRIS from the flake's own commit, installed by pixi on its first run;
  `nix develop` and `devenv shell` give the pixi CI uses. A release records its bundles for Nix
  itself (`nix/bundles.json`), and a Nix workflow builds both packages and runs IRIS from them. See `docs/install.md` (Nix).
- **The developer pages describe the program as it is.** CONTRIBUTING no longer describes the
  built-in AI model, the Cellpose add-on or Fiji (all removed earlier), and says what a release's
  bundle test does now; `iris settings show IMAGE` is written as it is typed; the module skill no
  longer suggests tuning. Notebooks are also started with `-P`.
- **A file called `iris.py` in a workspace is not run in IRIS's place.** Python looks in the folder
  a program is started in before anywhere else, and IRIS is started in workspace folders (by its
  launcher, by the app when it starts itself again, by the assistant's commands). IRIS and the
  launchers the installers write now start it with `-P`, which keeps that folder off the search
  path, and a notebook cannot be named `iris` (every notebook of the workspace would import it).
- **Adding IRIS to an AI app leaves other programs' entries alone.** An entry is IRIS's when it is
  named `iris` or starts IRIS; one whose name only begins with iris (another program's `iris-db`)
  is kept.
- A window that had been closed but was still listed to hear of changes could end the app with an error the next time something changed (seen when ticking a marker mask); it is now dropped from the list and the other parts of the app still hear of the change.
- **No stain is guessed.** Not from a file's name, not from what the file calls its channels
  (OME-TIFF, ImageJ, ND2), and iris.yaml gives no starting channels. A new image has every channel
  as **?** and is in Home's *Unknown* group until a person chooses its stains: the image window's
  step 2 (**Choose stains...**; right-click > Set channels... for several images), or
  `iris channels IMAGE... dapi=N icp8=M [STAIN=K ...] [--marker STAIN]`.
  - The dialog shows a preview of every channel, captioned `channel N: ?`, with a box under each:
    choose from **every stain the workspace has used**, or type a new name, which joins the list
    when you save. A channel left at ? is not used. DAPI and ICP8 are needed. What the file calls
    a channel is in the preview's tooltip, as a hint only.
  - **An image whose stains nobody chose is not counted**: `iris run`, the app and the assistant's
    tools refuse it by name (a run of every image counts the chosen ones and names the rest).
    Images counted before 7.0 keep the channels they were counted with.
  - An assistant cannot choose stains; it is told to ask the person.
- **What to run on an image is a graph of what needs what** (new: `iris.plan`, `iris.graph`):
  stains → methods → analyses. Dependencies are pulled, never pushed: ticking something ticks
  what it needs; unticking something unticks what needed it; nothing is ticked because something
  else was.
  - **Methods are ticked in step 2 only** (*Methods for this image*, under the channels). Offered:
    the counting methods the image's stains allow (hsv1-nuclei), a **mask of each other stain**
    (*vimentin mask*; one at a time: it is the image's marker), and **methods made of others**,
    which appear once what they need is ticked: with hsv1-nuclei and the vimentin mask ticked,
    *hsv1-nuclei + vimentin: NPCs and neurons by ICP8 status* appears (ticking it adds the module
    npc-neurons, which comes with IRIS, to the workspace). A module says what its method is made
    of in `iris-module.yaml`: `needs: [method:hsv1-nuclei, marker]` (npc-neurons 1.4.0). **Run
    the ticked methods** counts. Step 3's Method box is now a label of the method shown (a switch
    only when several counting methods are ticked); Menu > Methods is *About the methods*, Menu >
    Analyses is *Analyses of every image*.
  - **Analyses are ticked in step 4** (Results), which is now their list: each analysis of the
    modules in play with a tick box and where it stands (*ready*, *waits: accept the VRCs first*,
    *✓ done*). They are shown once a ticked method has been run. **Run ticked analyses** performs
    them, in the order they build on each other; **Open** shows the selected one's notebook. An
    analysis that builds on another (`needs=["analysis:..."]`) ticks it too.
  - **Results opens as soon as one analysis can be run** (after the nuclei are accepted, those
    that need only the nuclei), not only when every mask is approved.
  - **The graph as a picture**: Menu > **Graph of this image...** (also **Show as a graph...** on
    step 2 and **Graph...** on Results) opens a window with three columns, the image's stains, the
    methods and the analyses, and a line for what needs what. Each box says where it stands, in
    words and by its border: a stain chosen (or `?`), a method offered, chosen, run or out of
    date, an analysis waiting (with the reason), ready or done; what is not in play is dashed. It
    follows what you do in the app. It shows; ticking stays on steps 2 and 4.
    (`iris.graph.diagram` has the data, `iris.gui.graphview` draws it.)
  - What is counted by a marker mask (npc-neurons' analyses) also waits for that mask to be
    accepted (step 3 D). A change that is refused (a name IRIS does not know, a busy image)
    leaves the methods, the image's marker and the analyses as they were. Methods cannot be
    ticked while an AI agent works on the image or another IRIS is changing it.
  - **An analysis runs once a person accepted the masks it needs**, the same everywhere: the
    app's **Run ticked analyses** and `iris run` skip one that waits and say why (`skipped:
    accept the VRCs first (step 3)`), as `iris plan` lists it. Before, `iris run` performed
    ticked analyses on masks nobody had accepted. An analysis asked for by name
    (`iris modules run`, the assistant's `run_analysis`, a notebook) is unchanged.
  - Terminal: `iris plan IMAGE... [-m METHOD | marker:STAIN] [-a MODULE/ANALYSIS]`, and
    `iris run` does what is ticked. Tools: `image_plan`, `set_plan`. Nothing ticked: the
    workspace's own counting method and no analysis, as before.
- **An assistant makes masks in fewer turns.** IRIS's own work was never the slow part (under a
  second for most tool calls on a 2048 x 2048 image; finding the nuclei 6 s): every tool call is
  one turn of the assistant, and those take the time.
  - **What changes the masks answers with a picture of them**, so no `show_image` call follows
    (`look=false`: without it): `segment_nuclei` (the whole image), `edit_masks` (where the masks
    changed, a crop per place: `changed_boxes`), `set_icp8_threshold` (crops of the nuclei whose mean is close to the
    threshold: the ones the choice turns on). `start_mask_work`, and `wait_for_review` when you
    accepted or sent a step back, answer with what the next step needs: its operations, the
    counts, the doubtful nuclei, pictures.
  - **Crops where a decision is made, a small overview otherwise.** A picture of the whole image
    is 768 pixels a side (was 1024): to find one's way. After you accept a step or send one back,
    the assistant gets crops of that step's doubtful regions (the ones IRIS lists for you, at
    most 6), not the whole image again; the whole image only when none is listed.
  - **Pictures an assistant looks at are JPEGs** (thin outlines keep their colour: full colour
    resolution): a whole image is 243 KB, where the PNG at 1024 pixels was 2.3 MB; a crop about
    200 KB. Zipping would gain nothing (a PNG is compressed that way already) and an assistant
    cannot look into a zip. A snapshot, which is for you, and the files in `snapshots/` stay PNG.
  - **No asking again and again.** After `submit_step` the assistant waits for your answer once
    (up to 50 s), then ends its turn. When you answer after that, IRIS brings its chat to the
    front: type `go` there (what to go on with is copied). The bar's **Open the assistant** still
    opens a new chat with the request, for a chat that stays silent.
  - **An edit measures the masks once.** Saving the draft, counting it and drawing it each
    measured the same masks; the last few tables are now kept by what they were made from. With
    settings and module files read by the fast YAML reader (they are read some 45 times per
    edit), an edit on a 2048 x 2048 image with 240 nuclei takes 1.6 s instead of 2.2 s (2.3 s
    instead of 2.9 s with its picture).
  - **`list_nuclei` is short**: the counts, how areas and ICP8 means are spread, and only the
    doubtful nuclei, each with why (2,000 characters instead of 26,000 on that image).
    `which="all"`, `ids=[...]` or `region=[...]` give other rows.
- **Fixed: the masks could be hidden after opening another image.** If a settings preview had
  just been shown and you opened another image, its nuclei and VRCs were not drawn on the Masks
  page until the next update; and a preview that finished late could be drawn over the image
  opened meanwhile. (The cause of a test that failed now and then.)
- **Fixed: two copies of IRIS could both think they had an image.** Finding an image free and taking
  it were two steps; a run in a terminal and the assistant starting in the same moment could
  both go ahead (five processes at once all did, in a test). Taking it is now one step: one gets
  it, the others are told it is busy. On a network drive whose clock differs from the
  computer's, a live lock is no longer taken for a dead one (ages are measured by the drive's
  own clock). The small files the app and the assistant both read and write (an image's agent
  state, regions, plan, locks) are put in place in one step and, on Windows, tried again for up
  to a second when the other program has the file open that instant: before, an answer or a
  hand-over could be dropped without a word (`iris.safewrite`). A busy image says who has it
  (*A terminal is counting it again*). A module method's settings preview that finishes after another image was opened
  is no longer drawn over it.
- **Fixed: errors when the app and the assistant's connection start together.** After an
  update both often start on the same workspace in the same moment. Each of these could stop one
  of them with an error, and each is now done by one process while the others wait and then find
  it done:
  - upgrading the workspace's database (`table files already exists`);
  - bringing the modules' lock up to date for modules that come with IRIS, such as npc-neurons
    1.4.0 in this version (`iris-modules.yaml changed since iris-modules.lock was written`);
  - looking for new images and moving them into raw/ (an image added twice; a file the other had
    just moved).
- **Fixed: settings saved by two programs at once could be lost.** `iris.yaml` is changed by
  reading it, changing one thing and writing it all back; the app saving one image's settings
  while the assistant saved another's lost one of the two without a word (of 60 changes made by
  four programs at once, 15 were kept; now 60). One writer at a time. `iris.yaml`, your user
  settings, saved keys, an image's accepted steps, last-used settings, analysis records and the
  notebook server's record are also written in one step now: a program that read one of them
  while it was being written could take half a file for the whole (for the user settings: for
  empty, and what it then saved lost your name, recent workspaces and the assistant's setup).
- **Fixed: Stop could be undone by the assistant.** The app and the assistant's process both
  read an image's agent record, change it and write it back. A **Stop the agent** pressed in
  the instant between the assistant's reading and writing (it notes every edit) was overwritten:
  the image stayed locked and the assistant went on (4 times in 12 in a test that makes it write
  constantly). The record, and the image's list of regions, now change in one step: a Stop is
  kept, and the assistant's next call is told it was stopped. Your user settings are saved the
  same way: a save puts in only what that program changed, so it no longer undoes what another
  saved meanwhile.
- **Fixed: a hung app's watcher was not found** when the app had been silent for more than 20
  seconds: it started the app again after **Close it and start here**. It is now found by what
  the app last wrote of itself. `iris health` says *there but it has said nothing for N s: it
  hangs or is suspended* instead of *not running*.
- **What an assistant does is shown in the app without your doing anything.** The open
  image's masks, settings, lock and regions already followed. Now everything else does too:
  what it ticks for an image (step 2's methods, the Results list, the graph), an analysis it
  runs (*ready* becomes *✓ done*), images it counts (Home's list), a module or notebook it
  writes. Every tool that changes something says so when it is done (`iris.busy.note_change`),
  the app looks once a second and shows things as they are, with a line in the status bar (*The
  assistant ran the analysis quantify / spots: shown as it is now*). `iris plan` and `iris run`
  typed in a terminal are followed the same way, and so is every other command that changes a
  workspace (*A terminal ran `iris ignore`: shown as it is now*), with the open image's
  settings. A list that is not on screen is read again when it is shown.
- **Fixed: settings you had not saved could be taken by a change from outside.** When a run or a
  settings change from the assistant or a terminal ended, the open image was shown again, and
  sliders you had moved but not saved went back without a word (unsaved corrections of masks
  were already kept). They are now kept as you set them, with a line saying so; when an
  assistant takes the image, it says that unsaved settings are not used.
- **Faster with many images.** Listing the images worked every image's settings out three times
  and asked for the batches some ten times per image: 0.8 s for 120 images, at every step of the
  app (to find the open image's row) and in every tool call of an assistant (to find the image
  it named). A listing now works each out once (0.18 s); the open image's row is read alone (6
  ms); an image is found by its name straight from the database (1 ms). A picture of the whole
  image is made in 0.65 s instead of 1.05 s (the same picture, pixel for pixel).
- **Starting IRIS while it is running asks what to do.** *IRIS is already running (started at
  14:02 on plate1). Close it and start a new one here?* **Close it and start here** asks the
  running app to close (corrections that are not saved are kept as a draft first); one that does
  not answer within a few seconds, as a hung app would not, is ended together with the process
  that watches it. **Cancel** brings the running one to the front, as before.
- **One report for nuclei / ICP8.** `infection_summary` now holds what `nucleus_sizes` and
  `icp8_fractions` gave (area percentiles, the median ICP8+ fraction, a table of every nucleus
  with its area and ICP8+ fraction; option `min_area`); those two are gone. quantify's analyses
  are unchanged, in step 4's list.
- **The results are notebooks.** No table in the app: the image's report (the first analysis
  ticked for it, else its counting method's own) opens as a marimo notebook when you accept the
  image's last mask; **Open the report** opens it again, **Open** the analysis selected in the
  list; **All images...** opens the workspace's results notebook. *Export CSV* is gone (the
  notebook has the tables).
- **Snapshots** (tools `snapshot`, `snapshot_options`): the assistant takes a picture for you with
  the same switches as the app's boxes: each channel by its stain, each mask (nuclei, VRC, marker,
  a module step's), a region, the nuclei's ids; one at a time or together. It is kept as a PNG in
  the workspace's `snapshots` folder (Menu > Snapshots folder), at up to 4096 pixels, and drawn in
  the chat by AI apps that show MCP Apps (Claude Desktop), through a small self-contained view.
  IRIS cannot put a file into an assistant's cloud workspace; the file on your computer is the
  copy to keep.
- **Skills the assistant can read.** IRIS's skills were resources, which an AI app's model cannot
  open by itself, so it explored tool by tool. They are now also a tool, `read_skill`, and the
  server's instructions tell the assistant to read the one for its task first. `iris mcp
  --skills` (AI setup > Save its skills files) writes them as files to upload in Claude (Settings >
  Capabilities > Skills), which is optional.
- **General science skills** (`iris.ai.science`): 17 skills from Scientific Agent Skills by K-Dense
  (MIT; copied unchanged at a named commit, with its license and a NOTICE) come with IRIS:
  statistics, statistical power, experimental design, plots, exploratory data analysis, microscopy
  image analysis, scientific writing and review. The assistant reads them through `read_skill` as
  `science-NAME` (and a skill's reference files with `file=`). The whole collection (177 skills,
  about 27 MB) is fetched only on request: AI setup > Get all science skills, or
  `iris ai science-skills --fetch` (`--remove` takes it away). IRIS does not run their scripts.
- **Merging makes one nucleus shaped of its pieces.** Before, two pieces were joined by a bridge of
  a few pixels. Now they are joined by a closing sized to the smaller piece (and to the gap):
  touching pieces get a smooth waist, a small piece becomes a bump, fragments that cover less than
  60% of their convex hull (an infected nucleus's crescents) become the whole body, a ring with a
  piece inside becomes solid. No pixel of a piece is lost; no other nucleus is touched.
  **A nucleus inside or hidden under another can be merged with it** (before: both clicks landed
  on the outer one and nothing happened; a shape over it found one nucleus only).
- **Three results are kept per image and method**, by who made the masks: *automatic* (the
  method's own), *assistant* (an AI agent's, where one worked on the image) and *corrected* (what
  a person approved; the assistant's accepted unchanged counts as both). Each has its own mask
  file and its row of numbers, saved as `results_by_source.csv` beside the image's results after a
  run, when an assistant hands a step over and when a person accepts or approves
  (`iris.stats.by_source`, `record`). The workspace's results notebook shows them (*Results by
  source*); `notebook_data.results_by_source(ws)` gives the table.
- **Ask the assistant: requests ready worded** (`iris.ai.prompts`). The button on the Masks tab
  has an arrow, Results has the button, and Menu has the list: make this image's masks, check
  them, explain the results, a picture of..., an analysis that..., a module that..., a mask step
  that..., a plot or table that... (those with ... ask for the rest of the sentence). Each names
  the tools and the skill to use. The same are prompts of IRIS's server (in Claude: + > IRIS),
  with the skill's text attached.
- **lablink 0.1.4** (`pixi.toml`, `pixi.lock`): a label's date arrives. The mobile device wrote
  `date_collected: 2026-12-18` unquoted; IRIS's side of lablink read that as a date, not text,
  and refused the whole message (*sent something IRIS cannot read: field date_collected*). An
  unquoted value is now empty, true / false, a plain number or else text, the same on both sides,
  so a date, a time like `12:30` or the word `yes` stays text. This fixes it with any version of
  the mobile app; LabelForge after 1.0.18 also writes such text quoted.
- **AI setup lists the Claude Desktops it found**, the one last used first, and adds IRIS to the
  one chosen (before: to every one found). The choice is kept; if that install is gone, the one
  last used is offered again. *Every one found* writes them all, as before. If Claude does not
  show IRIS after you quit and start it again, choose the other one here.
- **One AI setup window.** The menu, Home and the Assistant button each opened another one. The
  same now holds for a Raw image or Masks page in its own window (one per kind), a comparison of
  the same images, and a draft's review: asked for again, the open window comes forward.
- **AI setup finds a packaged Claude Desktop that has no settings folder yet** (Windows: from the
  Microsoft Store, WinGet or `claude-setup.exe`). That app reads
  `%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\claude_desktop_config.json`, and the
  folder and the file may not exist until something writes them. IRIS took the package into
  account only when that folder was already there; otherwise it said it found no Claude Desktop,
  or wrote only the file in `%APPDATA%\Claude`, which that app does not read. The package's own
  folder is now enough: IRIS makes the folder and the file.
- **An agent's edits made within the same second are shown.** The app decided whether to show the
  masks again from the time of the last edit, which is kept to the second: an agent's second edit
  in that second stayed invisible until the next change (this failed the Mac test run). The mask
  files' own times now decide, and the masks of steps that modules add are watched too.
- **lablink 0.1.3** (`pixi.toml`, `pixi.lock`). Again a fix on the mobile device's side: its packets
  are at most 509 bytes whatever packet size (MTU) the two agreed. With a Windows computer the
  agreed size is usually 517, which gave 514-byte packets; Android refuses anything over 512, so
  the link connected but no label arrived and it closed as idle after a minute. The desktop's
  side is unchanged; the mobile app needs lablink 0.1.3 too (LabelForge after 1.0.17).
- **lablink 0.1.2** (was 0.1.1; `pixi.toml`, `pixi.lock`). The fix is on the mobile device's side:
  it now takes as the desktop the device that proves it holds the code's key, not the first
  Bluetooth device that connects, subscribes or writes (a phone's own printer or watch could be
  taken for it). The desktop's side is unchanged; the mobile app needs lablink 0.1.2 too.
- **Mobile device link:** Windows is asked for the phone's Bluetooth services afresh on every
  connection (each code has its own service; an answer from Windows' cache of an earlier code
  can lack it). IRIS's log now says the MTU, whether the code's service was found, the
  subscription, and why a link was lost after connecting.
- **Outlines in the notebooks are easy to see.** The images in the analysis notebooks (each
  analysis's notebook, Measure, and the clickable image views of the Analysis notebook) drew
  outlines one image pixel wide, which nearly vanish when a large image is shown small. The default
  width now follows the image: two to three pixels on screen (7 image pixels for a 2048 pixel
  image, 1 for a small one), drawn inside each object and never so thick that a typical nucleus is
  mostly outline. Each analysis's notebook and Measure have an **Outline width** slider;
  `notebook_data.outlines(labels, width)` and `widgets.image_view(..., outline_px=)` take a width
  (default: `notebook_data.outline_width`). Spot rings are a little heavier too.
- **Assistants open notebooks the way IRIS does.** A new tool, `open_notebook` (a notebook's name,
  or a module and an analysis for an image's report): the workspace's notebook server and a window
  of its own, as IRIS's app opens a report, in **report mode with the code hidden**; for editing
  only when the person asks for the code. The instructions and the skills (write-a-notebook,
  iris-basics) tell the assistant to use it after writing a notebook, never to start marimo itself
  and never to hand over a browser address; notebooks it writes fold their code away
  (`@app.cell(hide_code=True)`) and read as a report.
- **OpenCode 2 and its desktop app.** Everything built for Claude works there, so free models can be
  used. `iris mcp --connect opencode` (AI setup > Add IRIS to OpenCode) now also writes
  `"codemode": false` (IRIS's tools on the model's own tool list, so pictures reach the model) and
  IRIS's skills folder into `skills`; `--disconnect` takes both out. The Assistant button opens
  the desktop app on the workspace's folder when this computer has it (the terminal one otherwise).
  IRIS's requests are slash commands there (`/iris:masks`...). The guide has a table of what is
  the same and what differs (OpenCode does not draw the in-chat snapshot view; masks need a model
  that takes pictures).
- Fixed: `write_notebook` was not marked as needing approval and `data_dictionary` was (swapped).
- **Regions to check.** When an assistant hands a mask step over, IRIS lists the low-confidence
  places of that step: its own checks (a nucleus much larger or smaller than the others, an outline
  with deep dents, an ICP8 mean within 15% of the threshold), what the assistant says it guessed
  (`submit_step`'s new `unsure`, with a reason and a question), and places a person flags (**Ask the
  assistant > Flag a region to correct...**). In the app they are a row of small pictures above the
  steps; a click opens the region in a window of its own with **Correct with AI** (the assistant
  gets the region at once while it waits for the review, else the request is copied and it opens;
  it may ask in its chat first: how many nuclei are here?; the image is locked from that moment
  until the assistant hands the step over, or Stop), **Go to Section** (the main view shows
  it) and **Accept** (the region leaves the list). The pictures are sent to the assistant with
  `submit_step`'s answer and `regions_to_check`, and kept as PNGs in `snapshots/regions/`.
  Accepting a step with regions still listed asks once. (`iris.regions`.)
- **OpenCode compared with Claude, checked again.** OpenCode's desktop app does not show a picture
  a tool returns, and draws a tool's view only with an experimental setting, `experimental.mcp_apps`:
  IRIS switches it on when it adds itself (AI setup: **Draw IRIS's pictures in OpenCode's chat**,
  ticked as it comes; `--no-pictures-in-chat` switches it off; not written for an `opencode`
  command older than 2.5) and takes out only what IRIS put in.
  A settings file with commas before closing brackets is now read. IRIS's view now draws every
  picture of an answer, so the regions to check are drawn in the chat too (`submit_step`,
  `regions_to_check`), in Claude as well.
- Fixed: the snapshot view's script had a line break inside a string, so the view stopped before
  drawing anything (in every AI app). A test now checks the script.
- **Documentation rewritten, with pictures of the app.** The README is one page; the user guide's
  pages are short tables around 28 pictures made from the app itself by
  `docs/images/make_screenshots.py` (a made-up example image; give it an image of your own to
  picture that instead). The install details and the command list moved to `docs/install.md` and
  `docs/command-line.md`; `docs/gui.md` and the glossary describe the app as it is.
- Texts in the app and its help that still named earlier tabs (Images tab, Settings tab, step 4
  Masks, five steps) say what is there now.
- Reports show an analysis's parameters as a plain form (no braces or quoted names).
- A region's picture shows the nuclei and the mask of its own step only.
- Fixed: the segmentation helper was not started ahead of the first preview (the app asked it
  something it no longer answers), so the first preview waited for it.
- Fixed: **Ask the assistant** on the Masks step was cut short.
- **Go to Section** shows the region with what lies around it (it zoomed in so far that only the
  region itself was left).
- The Masks step's assistant button is **Ask AI**: with four sub-steps and their ticks the longer
  name pushed the page wider than its panel.
- The tick boxes of *What to run on this image* look like the app's other tick boxes.
- CI: the Mac tests run in a workflow of their own, CI (Mac), so a Mac runner that GitHub cannot
  give no longer turns CI red when Linux and Windows pass. A new workflow, Retry CI, runs the
  failed jobs of a CI, CI (Mac), iris-fast or release bundle run again, up to three attempts.
- **Compiled steps, optional (iris-fast).** A Rust package (`rust/iris-fast`, PyO3) that does
  IRIS's slowest steps faster with the same results; IRIS uses it when it is installed and its
  plain twin when it is not (`IRIS_FAST=0` switches it off). First step: the seeds of the classical
  segmentation's watershed (`h_maxima`), 2.6 s to 0.12 s on a 2048 px image, identical seeds; a
  whole run of that image 11.6 s to 9.1 s with the table and label image byte for byte the same.
  Second step (iris-fast 0.2.0): the distance transform (the watershed's distance image, the
  outlines of the notebooks, the margins and bands of the measurements, the brush and the merge
  of the editing tools), 0.6 s to 0.16 s at 2048 px, bit for bit what scipy gives.
  `docs/roadmap.md` has the profile and the plan.
- **Faster without changing a result.** (1) What IRIS works out from the image alone (the
  normalised channels, the smoothed ICP8 that puncta and VRCs are found in) is kept in memory
  between measurements (`iris.memo`, at most `IRIS_KEEP_MB` megabytes, default 256; 0 keeps
  nothing), so the table after a correction of a mask comes in about 0.45 s instead of 0.8 s on a
  2048 px image with 220 nuclei. (2) Every command starts about 0.3 s sooner (a pydantic plugin
  IRIS does not use is no longer loaded), a run another 0.4 s (scipy's statistics load only when
  a colocalisation needs them). (3) The QC and comparison pictures are written at PNG compression
  level 3: the same pixels, 0.4 s instead of 1.1 s, files about 4 % larger. (4) A run no longer
  slows down with the number of earlier runs in the workspace: their logs are read with libyaml
  (60 ms each before, 6 ms now). A whole run of the example image: about 8.5 s to about 6.5 s,
  with the table and the label images byte for byte the same.
- **iris-fast in the installers.** The bundle of each system now builds the iris-fast wheel
  (`packaging/build_bundle.py`, with the runner's Rust) and installs it with IRIS, so lab
  computers get the compiled steps. If it cannot be built the bundle is made without it and the
  release run shows a warning; IRIS then works as before with its plain steps. The first line
  of IRIS's log says which is in use (`steps='iris-fast 0.2.0 (compiled steps)'`).
- **The app no longer uninstalls IRIS.** Home > More > Uninstall IRIS... is gone (it could fail
  while the app it was removing was still open). Uninstall from Windows' Settings > Apps > IRIS,
  or with `iris uninstall` in a terminal; both work as before.
- **Fixed: the report opened whenever IRIS chose the Results step.** Opening an image whose masks
  were accepted already, or choosing another image while Results was shown, opened its notebook.
  The report now opens by itself only when you accept an image's last mask; otherwise with
  **Open the report**.
- **Locks where a change is made, not where an assistant asks for one.** An image was locked only
  when an agent called start_mask_work; the assistant's run_images and change_settings, a command
  it ran, or `iris run` in a terminal changed an open image without a word. Now a run and a
  settings change hold the image themselves (`iris.busy`): the app locks an open one for that
  long, says who is at it, and shows it again afterwards. The lock is two-way: an image open in
  the app with corrections that are not saved is not changed from outside. An agent that takes an
  image waits until the app has locked it. Home's Set channels and Delete are refused for a locked
  image, and an assistant can no longer run `iris channels` or `iris delete`. A lock whose
  process is gone frees itself within 15 seconds.
- **Health checks.** The app and each AI app's connection keep a heartbeat. `iris health` and
  Menu > **Health check...** say whether the app is up, whether the assistant's connection is
  open, on this workspace and of this version, which images are locked and by whom, and when the
  app last crashed, with what to do where something needs attention.
- **Crashes are caught and recorded.** (1) An error in a button's handler ended the app (Qt's
  way): it is now shown in a window and logged, and the app goes on. (2) `iris gui` starts the app
  as a process of its own and watches it: when the app ends without closing as it should, how it
  ended and what it printed last are written to the log, and the app is started again, once, with
  a notice. (3) A crash below Python (Qt, OpenGL, TensorFlow) leaves where every thread was in the
  log. The AI app's connection logs every tool call, and an internal error in one is logged with
  its traceback instead of ending the connection.
- **A log file per start, pruned by your settings.** Each start of the app, a run, a training and
  an AI app's connection has a file named by its date and time; short commands share `iris.log`.
  Files older than `logs.max_age_days` (7) are deleted at each start, then the oldest until all
  are under `logs.max_total_mb` (10); both are in IRIS's `settings.yaml`. `iris logs` lists the
  files, sets the limits and prunes.
- **Where files are, from the database.** `iris files [FOLDER] [-i IMAGE] [-k KIND] [--json]`
  lists every file IRIS knows with its full path and what it is: an image's own file, its
  per-nucleus table, masks, QC picture, settings as run, corrected masks, pictures; the
  workspace's settings, database, notebooks and latest run. It is answered from a new table of the
  workspace database (`files`; the database is backed up and upgraded when first opened), which is
  made again from a folder when that folder changed. AI apps have it as the tool `image_files`,
  and are told to use it instead of searching folders or running scripts to find files.
- **Fixed: an assistant offered Cellpose.** A skill still named Cellpose (removed in 5.14) as a way
  to segment. What assistants read now names the two models there are and says there is no
  Cellpose.
- **Fixed: Ask AI could lock the image with nothing starting in the assistant.** Two causes.
  (1) IRIS copied the request and brought Claude up, and nothing happened there until you
  pasted. Claude's desktop app now opens a new chat with the request written in its box (its
  `claude://` link): press Enter. (2) An assistant in a chat works only while its turn runs; after
  it stopped waiting, accepting a step, sending one back or sending it a region locked the image
  with nobody working. IRIS now sees whether the assistant is waiting, and if not opens it with
  what to go on with; **Open the assistant** on the bar does the same at any time.
- **Regions to check are listed as soon as the assistant made the masks** (when it segments, sets
  the threshold, or is stopped), not only when it hands the step over; the assistant is told how
  many there are and to look at them.
- **Save a mask, save a picture of the view.** Menu > **Save a mask as...** writes one mask of the
  open image alone, as it is now (nuclei, ICP8+ nuclei, VRCs, the marker mask, a module step's;
  TIFF). Menu > **Save a picture of this view...** writes the image as it is shown (PNG).
- **Fixed: the `recovered` and `excluded` tick boxes of step 3 showed nothing.** The recovered
  image was made only while a changed setting was previewed: it is now made when ticked.
  `excluded` had nothing behind it when the run dropped no nucleus: it is then greyed out, with a
  tooltip that says so.
- **Fixed: Save in Choose stains could do nothing.** Two ways. (1) With DAPI or ICP8 not yet
  chosen (two channels named, but not both of those), Save was greyed out, which looked much like
  a button that works: a click did nothing. Save can now always be pressed; with something
  missing it says what in a window of its own, and the dialog's first line says that dapi and
  icp8 are both needed. (2) Save asked for your name in a window of its own when IRIS did not
  know it yet; closed or not seen, Save neither saved nor said why. The name is now shown in the
  dialog (*Recorded as chosen by ...*, changed with **Your name...**) and Save asks nothing.
  Whatever else stops a save (a locked or read-only settings file, for one) is said in the dialog
  and written to the log.
- **Fixed: analyses opened as empty windows.** The notebook server serves the notebooks that were
  in the workspace when it started, so an analysis opened for the first time after another
  notebook (or a notebook an assistant had just written) answered "File not found". IRIS now
  starts a server that has it; windows already open keep working.
- A pandas warning in the measurement of overlapping nuclei is gone (the same values; the old
  line would have stopped working in a later pandas).

## 6.1.0 — 2026-12-18
- **An image keeps the module version its work started with.** When work on an image starts (an
  agent takes it, or a module step is first made), the image is pinned to each step module's
  version of that moment: `first` and `now`, the same at first (`module_pins.json` in the image's
  folder). A module that is changed afterwards, for another image or for the workspace, does not
  reach it: its steps, their order and their functions stay (the older version is restored from
  the module's history into `iris-data/module-versions/`). Images not started yet get the
  workspace's current version.
- **A step's mask records what made it** (`steps/<name>.json`: module, version, hash, when, and
  whether it was corrected by hand afterwards).
- **An image moves on only when asked, for that image.** Assistants: `use_current_module(image,
  module)` after changing a module because this image needs it. In the app: the step's page says
  which version the image uses and, when a newer one exists, offers *Use MODULE VERSION for this
  image*. `first` stays; `now` follows.
- Nothing is flagged or run again because a module changed: what a person accepted stands.
- **A run's log names each image's version** of the counting module (`run.pins.images`, and
  `counting_module` with each image), and an image's settings fingerprint is made from its own
  version: before, both said the workspace's newest version for every image of the run.
- **Everything a module provides is the image's version:** its steps, its counting method (a run
  of the image) and its analyses. Running or analysing an image pins it, if it was not. IRIS's
  built-in modules are not pinned: they come with IRIS's version.
- **A module an assistant changes is a variant until a person promotes it.** The new version is the
  newest, but images not started yet go on starting with the workspace's default. The image it was
  made for moves to it (`use_current_module`). `iris modules promote NAME`, or *Make MODULE VERSION
  the default for new images* on the step's page, makes it the default; a module change a person
  enables is the default at once. Images already started keep their own version either way.

## 6.0.0 — 2026-12-18
**Breaking.** IRIS is in development: a workspace made with 5.x opens, but see the first point.

- **Settings belong to images. There is no batch level.** A `batches:` entry of an older
  `iris.yaml` keeps its note but its values are no longer read: set them for the images.
  `iris settings set --batch`, `Workspace.update_level("batch", ...)`, `set_channels(..., "batch")`
  and `save_effective("batch", ...)` are refused with that message. The Channels and Metadata
  dialogs offer *These images* or *The starting values of new images (iris.yaml)*. Metadata set
  "for a batch" (the Metadata table, a metadata file) is written to each of its images. A staining
  batch is now only a label for grouping. `iris.yaml` gives an image its starting values.
- **Home groups images by their stains.** A stain box lists the stain combinations of the loaded
  images. An image's stains are known when a person confirmed its channels (or it was run), or
  when the file names its channels (OME-TIFF, ImageJ TIFF, ND2); otherwise it is in **Unknown**
  until its channels are named. With a combination chosen the list is in two halves, **To do** and
  **Analyzed**, and the methods and analyses that fit those stains are named above it. A new
  **date** column (when the image was taken, else the file's date); newest first by default.
- **A module step can be drawn on by hand** in the app: Add, Erase (with any shape) and Delete (a
  click), with Undo. A mask changed after it was accepted is to accept again.
- **A module step has settings.** The module's own options (`Module(options=...)`) are shown as a
  form on the step's page with this image's values; **Make** uses them. Assistants see them with
  the step (`modules.<module>.<option>`) and change them with `change_settings`.
- **Fixed: the mobile device link never looked for the phone.** It stopped at once with "Bluetooth
  cannot be used on this computer: callback must be callable with 2 parameters": bleak 3 takes a scan
  callback of exactly two parameters (device, advertisement), and IRIS's had four. Any computer was
  affected; the phone (LabelForge) went on waiting. The tests' stand-in for bleak now checks this too.

## 5.22.0 — 2026-12-18
- **Steps are components.** Every step of an image's masks has the same interface (`iris.steps`):
  a name, a title, its place in the order, the steps it needs, a function that makes its mask, and
  the mask it leaves. A module adds a step anywhere in the order with `@MODULE.step(title=...,
  after="nuclei")` (or `before=`; `needs=`); `ctx.masks` gives it the other masks.
- **In the app** a module's step has its own button among the Masks steps (the letters follow the
  order), a **Make** button, its mask shown with white outlines, and **Accept**. An image's masks
  are approved only when every step is accepted.
- **For assistants** the mask loop walks the same list: a module step is made with `{"op": "make"}`
  and corrected with `draw_mask`, `erase_mask`, `delete_piece`. An assistant can write the module
  that adds the step (enabled when its tests pass) and then work on it.
- Not yet: drawing on a module step's mask by hand in the app.

## 5.21.0 — 2026-12-18
- **Ask the assistant** (Masks tab of an image): asks the chosen assistant to make this image's
  masks step by step. IRIS cannot type into another app's chat, so the request is copied and
  the assistant opens: paste it, or type *go* (the request is also kept for the agent, which sees
  it in `workspace_overview`). Claude Code takes the request as it starts.
- **Modules an assistant writes are enabled when their tests pass**, by default. AI setup has *Ask
  me before a module the assistant wrote is enabled* (`iris ai drafts ask-first yes|no`) for
  people who want to review first.
- **One notebook per analysis, for every image.** A module can ship the notebook of an analysis
  (`notebooks/<analysis>.py` in the module); else IRIS's template is used. As first made it is
  kept in `notebooks/.original/` for reference. A notebook a person or an assistant changed is
  the workspace's own and is no longer replaced when IRIS updates; an untouched one still follows.
- **The agent's `change_settings` works on one image only** (`image`, `values`): the workspace and
  batch levels are gone from the AI tools. (Removing them from the app and the commands is the next,
  breaking, release.)

## 5.20.0 — 2026-12-18
- **An agent makes an image's masks; a person accepts each step.** New tools for AI apps:
  `start_mask_work` (the image is locked in the app), `list_nuclei`, `show_image`, `segment_nuclei`
  (settings, then a run), `edit_masks` (draw, erase, delete, split, merge, move, wand; ICP8 calls;
  VRC and marker tools), `set_icp8_threshold`, `submit_step`, `wait_for_review`, `mask_work_status`.
  The agent works through A Nuclei, B ICP8+, C VRC, D marker. Its masks are a draft (saved as
  "NAME (AI)"; its own draft is written over, not one file per edit). Accepting exists only in the
  app: no tool and no command does it.
- **In the app:** a bar above the steps shows what the agent is doing on the open image. While it
  works the image is locked (no drawing, no Run, no Accept) and its masks appear as it changes
  them. A submitted step unlocks the image for review: **Accept** (the step's own button; the
  agent goes on), **Send back...** with a note, or **Take over**. **Stop the agent** at any time;
  **What it did** lists its steps. New skill for assistants: `make-masks`.
- **Pictures for the agent.** `show_image` returns the stains, the masks or both, whole or a region,
  with each nucleus's id written on it (replaces `image_preview`, which the MCP server did not
  offer). IRIS's data policy (numbers / previews / anything), its dialog and `iris ai policy` are
  removed: an AI app is given what the tools return.
- **Command line.** New: `iris agent status`, `iris agent stop IMAGE`. Removed: `iris ai policy`.
  `iris_command` no longer lists commands that were removed in 5.17 (`ai model`, `ai gpu`, `count`).

## 5.19.0 — 2026-12-18
- **Merge works where you draw it.** Merge now joins every nucleus its shape touches: a small loop
  or a brush stroke across the seam between two pieces is enough, as is a lasso around them. Before,
  a lasso had to enclose at least half of each piece, so the natural gesture did nothing. Two
  clicks (one piece, then the other) work with any shape chosen; with the polygon or the brush
  chosen they did not.
- **Each tool offers only its own shapes.** Draw and Erase: lasso, polygon, oval, brush. Delete: a
  click, or a lasso or oval around several (every nucleus mostly inside goes, one step to undo).
  Split: a **line** across the nucleus (new; Shift makes it straight), or a lasso or polygon around
  the part to cut off. Merge: lasso, oval, brush, or two clicks. The table is in guide page 3.
- **Moving a mask.** With Select, Alt + an arrow key moves the held nucleus one pixel (with Shift:
  five), besides dragging it. New **Move** tools for the VRC and marker sub-steps drag one VRC (it
  stays inside its nucleus) or one piece of the marker mask.
- **AI setup writes the settings file for you.** *Add IRIS to Claude* now finds Claude Desktop's
  `claude_desktop_config.json` (every install on the computer; the one in use is named), keeps a
  dated copy beside it before each change (newest 5, plus the first as `.before-iris`), takes out
  old IRIS entries (by name, or by what they start), writes the current entry, reads it back, and
  lists the next steps (quit Claude completely, start it again, what to ask, where the log is). The
  page shows the file it found before you press. A file that is not plain JSON is left alone.
  `iris mcp --connect claude-desktop` does the same (the extension is now `--how extension`); the
  plugin file is under *the other ways*.
- **GitHub Copilot in VS Code** is a new assistant (free for verified students): `iris mcp
  --connect copilot` or AI setup writes `~/.copilot/mcp-config.json` the same way, cleans an IRIS
  entry out of VS Code's older `mcp.json`, and the Assistant button opens VS Code in the workspace's
  folder. OpenCode and Claude Code stay; OpenCode gets the same copies and clean-up.
- **Lock and zoom.** The lock is a button, first in the row under the image, no longer in the View
  menu. Ctrl + Up zooms in and Ctrl + Down zooms out, whether or not the view is locked.

## 5.18.0 — 2026-12-18
- **ICP8+ is one threshold.** A nucleus is ICP8+ when its mean ICP8 (normalised, 0 to 1; new column
  `icp8_mean_norm`) is at least `measurement.icp8_min_mean` (default 0.12). The old rule (a pixel
  threshold and an area fraction, or five puncta) and its two settings are gone from the app. It is
  its own sub-step of Masks, **B ICP8+**, after the nuclei: the outlines' colours (magenta ICP8+,
  cyan ICP8-) and the counts follow the threshold as you change it, and IRIS shows the lowest,
  middle and highest mean of the image's nuclei. **Flip ICP8+ / ICP8-** flips a nucleus with a
  click (a dot marks the ones you set; right-click, or *Threshold decides all*, undoes it). The
  old hand-marking button is gone. A nucleus with a VRC is ICP8+ whatever else. Sub-steps are now
  A Nuclei, B ICP8+, C VRC, D Vimentin. Images approved before keep their numbers. Note: a
  nucleus with only a few small puncta has a low mean, so whether it is ICP8+ (early) depends on
  the threshold; puncta are still counted. The default is not validated against a person's calls.
- **Every analysis is a marimo notebook.** IRIS's analysis window and the Modules window's *Run an
  analysis* box are removed. **Analyses** (step 4, the Menu) and **Modules > Open its notebook**
  open the analysis's own notebook (`notebooks/<module>-<analysis>.py`, made the first time): the
  open image chosen already, its parameters as controls with what each means, the result and an
  overlay, Save, Run on every image, and the saved results of every image.
  `iris notebook --analysis MODULE ANALYSIS`; `iris modules run` is unchanged.
- **Drawing tools closer to Fiji.** The tools that enclose something (Draw, Erase, Split, Merge, and
  the VRC and marker tools) work with any **shape**: Lasso (as before), **Polygon** (click the
  corners; double-click, the first corner, or Enter finishes; Esc starts over), **Oval** (Shift: a
  circle) and **Brush** (with a size; with Draw, started inside a nucleus it grows that nucleus).
  New tools: **Erase**, **Wand** (click a bright object; with a tolerance; on ICP8 for VRCs and on
  the marker for the marker mask), and **Select** (click a nucleus: drag to move it, drag a corner
  point to reshape it, Delete removes it; a list of the nuclei by number, like Fiji's ROI Manager).
  VRC and marker masks also get Erase and Wand.
- **Fixed: Draw was highlighted but nothing was drawn.** napari switches panning with the mouse back
  on whenever its active layer changes (the line being drawn is a layer), so after the first shape,
  or after layers changed, a drag moved the image instead of drawing. The tool in use now decides
  again at once. Found and checked by driving the real window with mouse events.
- **Filled / Outline is a button.** Each mask's switch under the image is now a bordered button
  that says what the mask is shown as (blue when filled), with a pointer cursor and a tooltip. The
  row under the image is two rows (what is shown; what the colours mean) and no longer scrolls
  sideways.
- **Mobile device link (lablink).** Renamed from *phone link*: the device may be a tablet. IRIS
  checks this computer's Bluetooth before it shows a code: without a usable adapter (none, switched
  off, not allowed, no Bluetooth Low Energy) it shows a page that says so, and no QR code, with
  **Check again**. With Bluetooth ready, the line above the code says how far the connection is
  (waiting, found: connecting, Bluetooth connection made, **Connected** in green), a list keeps
  every step with its time, and every step is in IRIS's log. While waiting it says how many
  other Bluetooth devices are in range (so this computer's Bluetooth works) and what to check on
  the mobile device. A connection that fails is tried again while the code is valid.
- Fixed: the counts under the tools showed the automatic VRCs instead of the edited VRC mask.
- **Toasts.** They now appear in the upper left corner of their window (the newest on top), each
  with the symbol of its kind (i for a note, a tick for done, a warning sign, a cross for an error)
  and an **X** that closes it; a click anywhere on one still closes it too.

## 5.17.0 — 2026-12-18
- **Claude gets IRIS as a plugin file you upload.** AI setup > **Save IRIS's plugin for Claude**
  (or `iris mcp --plugin`) saves `iris.plugin` in your Downloads folder and shows it there. In
  Claude's desktop app: Customize > Plugins > Add plugin > Upload plugin, and choose that file.
  IRIS no longer opens or edits anything of Claude's on this path. The plugin carries IRIS's
  tools (how Claude starts this computer's IRIS) and IRIS's skills. The older ways (the `.mcpb`
  extension file, Claude Desktop's settings file) are under *the other ways*.
- **AI apps keep working after an update.** They now start IRIS through a small script in IRIS's
  settings folder (`iris.cmd` on Windows, `iris` elsewhere) instead of the launcher inside the
  version's own folder. Each version's installer points that script at itself, so the plugin and
  the OpenCode / Claude Code / Claude Desktop entries do not have to be made again. (Entries made
  by IRIS before 5.17 name the old folder: add IRIS once more.)
- **IRIS's own chat is removed, for now.** Gone: the chat window and the *IRIS's own chat* and
  *Tools for IRIS's own chat* tabs of AI setup; `iris ai chat`, `model`, `gpu`, `login`,
  `logout`, `setup`, `status`, `providers` and `iris ai mcp`; the built-in AI model (Qwen3.5-4B)
  and llama.cpp. IRIS is used from AI apps (Claude, OpenCode, Claude Code, VS Code) through
  `iris mcp`, whose tools are unchanged. Kept: `iris ai policy` (what an AI may see),
  `iris ai assistant`, `iris ai drafts`. Pydantic AI, the Anthropic and OpenAI SDKs, MSAL and
  llama.cpp are no longer installed, so the bundle is smaller. The code is in git at v5.16.0.
  A 3 GB model that an older IRIS installed is not deleted: the installer says where it is, and
  `iris uninstall --remove-model` removes it.
- **Installer: the folder is named for the version installed.** IRIS Setup named the folder when
  it started, from the version its kit held then, so 5.16.0 was installed into `iris\5.11.0`. It
  now names the folder when it installs, for the version it installs. A folder you typed or
  browsed to is kept as it is.
- **Installer: nothing is installed for an AI.** IRIS Setup has one component, IRIS. The install
  scripts no longer look for AI model parts next to the bundle and no longer run the AI check at
  the end. The release no longer carries the model parts or llama.cpp's GPU builds.
- **Installer: it says how it ended.** IRIS Setup shows a message box: *IRIS <version> is
  installed in <folder>*, or *Installing IRIS did not finish* with the reason (also for Download
  and Copy to a flash drive). Run by themselves, the Windows installer shows a message box and the
  Mac and Linux installer a notification; both print `NOT INSTALLED` and return an error when they
  stop. Setup also refuses to say "installed" when the installer ended without making IRIS's
  launcher. IRIS Setup is now 1.2.0.

## 5.16.0 — 2026-12-18
- **Settings and Masks are one step with sub-steps.** The image window now has four steps: Image,
  Channels, Masks, Results. Masks makes the masks one from the other: **A Nuclei**, then **B VRC**
  and, with a marker channel, **C Vimentin**. Each sub-step has its settings, its automatic mask,
  the tools to correct it, the counts and its own **Accept**. B and C are locked until the nuclei
  are accepted, then open in either order; accepting the last one approves the image's masks.
- **VRC and marker settings act on the accepted nuclei.** *Find VRCs with these settings* and *Find
  the mask with these settings* remake that mask at once from the nuclei as they are, without a
  preview or a run of the image. Only settings that change the nuclei show a preview and need Run.
- **Going back keeps what fits.** Nuclei changed after B or C were accepted: on accepting them
  again, VRCs that still lie in a nucleus are kept, B and C are to check and accept again, and the
  approval is withdrawn until they are.
- The ICP8+ / ICP8- marks moved to the VRC sub-step. Images approved before 5.16 count as accepted
  in every sub-step.

## 5.15.2 — 2026-12-18
- **Saved masks keep their numbers.** The table of a corrected mask is measured when the mask is
  saved and kept beside it (`<mask>_nuclei.csv`). Results, Home and analyses read that file, so a
  newer IRIS or settings changed afterwards no longer alter the numbers of masks already saved or
  approved; only saving the masks again does. Masks saved by an earlier IRIS have no such file:
  they are measured once on first use and kept from then on, and if that differs from the counts
  recorded at their approval, step 5 says so (before and after).
- **Step 3 shows the counts.** Unchanged settings: the counts as run. After a change: the counts
  with these settings, beside the counts as last run (nuclei, ICP8+, early / mid / late, VRCs).
- **Step 4 shows the counts.** "Now": the masks as they are, measured again after every change;
  "From the settings (as run)": what the automatic masks gave, to compare.

## 5.15.1 — 2026-12-18
- **Claude Desktop and OpenCode reach marimo.** An AI app connected to IRIS can now see what a
  notebook that is open for editing shows: the open notebooks, their cells, outputs, errors and
  tables (marimo's own MCP tools, passed on by IRIS as `notebook_live_tools` and
  `notebook_live_call`). Nothing is added in the AI app. IRIS starts marimo's MCP server with the
  notebook's edit server; it listens on this computer only, behind the token IRIS already used.
  The tools only look, so they are there in read-only mode too.

## 5.15.0 — 2026-12-17
- **Phone link (lablink) is per image.** It opens from step 1 of the open image (or the Menu) and
  applies to that image only. The Home button and the right-click entry for a selection are gone.
- **The guide is six short pages** (install; workspace and images; one image, five steps; results
  and notebooks; assistants; models and modules) and a glossary, all describing IRIS as it is
  now. The thirteen older pages, organised by user story and partly out of date, were removed.
- **Installing removes older versions.** After installing, the installers run the new
  `iris remove-older`: other versions next to the new one are deleted, and the Cellpose add-on an
  older IRIS left. An IRIS already in the target folder is replaced instead of mixed with.
  Workspaces, settings and models are never touched; `IRIS_KEEP_OLDER=1` keeps older versions.
- **Notebooks explain their columns.** Every table in IRIS's marimo notebooks says what a column
  means when the pointer rests on its header (`notebook_data.table`), and the results notebook has
  the whole data dictionary of IRIS's tables, with a CSV download. IRIS's own notebooks are
  replaced by the new version on first use (the old ones are kept in `notebooks/.kept/`).
- **Claude and the notebooks.** Assistants with IRIS added (Claude Desktop, Claude Code, OpenCode,
  IRIS's chat) have a new `data_dictionary` tool beside the notebook tools they already had, and
  an open notebook now reloads when an assistant saves a new version (`--watch`). marimo's own AI
  panel gets the same knowledge through rules in a `.marimo.toml` IRIS writes into the workspace
  once (an existing file is left alone).

## 5.14.0 — 2026-12-17
One image at a time, each with its own settings.

- **Settings belong to the image.** What an image is run with is saved beside its results
  (`settings.yaml`) and used for it from then on. An image not run yet starts from the settings last
  run in its staining batch, else in the workspace, else iris.yaml. Step 3's **Run** saves for this
  image only; nothing is saved for a batch or the workspace any more, and no reason is asked for.
- **Nothing goes out of date.** A result belongs to the settings (and the counting module) it was
  made with. The "out of date" state and `iris run --out-of-date` are gone.
- **Approved masks keep their exact settings** (`<mask>_settings.yaml`, or `approved_settings.yaml`
  for approved automatic masks). Step 3 offers **Approved masks' settings** when the image's
  settings have been changed since.
- **One image per run**, in the app and the terminal: `iris run FOLDER -i IMAGE`. `iris settings
  set --image IMAGE KEY=VALUE` changes an image's own settings. Staining batches stay as the record
  of which images were stained together (Home, folders, channels); iris.yaml's own sections are
  only what an image starts from when nothing has been run yet.
- **Cellpose removed**: the model, its add-ons and installers, `iris cellpose`, Cellpose training,
  the pixi environments. It was slow and cannot keep overlapping nuclei. Settings that name it load
  with StarDist. An installed Cellpose add-on folder can be deleted.
- **Phone link (lablink) is where you look for it**: a **Phone link** button on Home, **Phone link
  (lablink)...** in step 1 and in the Menu (it was a right-click entry called "Metadata from a
  phone").
- Still there underneath, for workspaces made before 5.14: batch and image entries in iris.yaml
  are read as starting values, and a hidden `iris run --all` remains for IRIS's own tests.

## 5.13.0 — 2026-12-17
Masks built from masks: nuclei first, then what is asked of each nucleus.

- **Nuclei may overlap.** In step 4, Draw keeps what lies over or inside another nucleus: the two
  overlap and each stays one whole mask (the smaller one on top, so a nucleus inside another can be
  seen and clicked). A line drawn one or two pixels too far is not an overlap. The **may overlap**
  box next to the nucleus tools turns this off (Draw then fills empty space only, as before).
- **Signal in an overlap is shared.** Where k nuclei are projected onto a pixel, each gets 1/k of
  its DAPI and ICP8; the ICP8+ call and the puncta use the shared values. The undivided values are
  kept: `dapi_integrated_raw`, `dapi_mean_raw`, `icp8_integrated_raw`, `icp8_mean_raw`, and
  `overlap_area` says how much of a nucleus is shared. `area` is the whole nucleus.
- **StarDist can keep overlapping shapes**: step 3, *StarDist: nuclei may overlap*
  (`segmentation.allow_overlap`, off by default). Cellpose and the classical method cannot overlap.
- **Marker mask and cell types.** With a marker channel (e.g. Vimentin), IRIS makes a marker mask
  by threshold (Otsu, or `measurement.marker_level`) and calls a nucleus marker-positive when at
  least `measurement.marker_min_fraction` of it and the ring around it lies in the mask. New
  columns `marker_fraction`, `marker_pos`, `cell_type` (default names NPC / neuron:
  `measurement.marker_positive` / `marker_negative`). The mask is corrected in step 4 (Add, Erase,
  Delete) and saved with the corrected masks. Step 5 and the summary count the **stages per cell
  type**.
- The hidden parts of overlapping nuclei are saved beside a mask as `<name>_under.tif`, the marker
  mask as `<name>_marker.tif`. A mask file alone is still a valid mask (the view from above), so
  modules, training and older IRIS read it as before.
- Limits: a VRC in an overlap belongs to the nucleus on top; the automatic VRC mask looks at the
  visible part of a nucleus only. Split and Merge work on the visible parts.

## 5.12.0 — 2026-12-17
Stages of infection, and the masks and tools of step 4 put right.

- **Stages.** Each nucleus now has a `stage`: **ICP8 free** (ICP8−), **early** (ICP8+ without a
  VRC: infected, not yet replicating; many small puncta), **mid** (one to a few VRCs) and **late**
  (a VRC that fills the nucleus). Mid and late together are **active replication**. Only nuclei and
  VRCs have masks; puncta are counted. New columns per nucleus: `stage`, `icp8_puncta`,
  `vrc_objects`, `vrc_fraction`, `icp8_mean` (ICP8 intensity), `dapi_rim_ratio`; per image: nuclei
  in each stage, active replication (count and %), puncta per early nucleus, VRCs per mid nucleus,
  ICP8 intensity per nucleus. Step 5 shows them. How they are found, the settings and the
  literature: [docs/pipeline.md](docs/pipeline.md#stages-of-infection).
- **Changed: a nucleus can hold several VRCs** (up to `measurement.vrc_max_objects`, default 4);
  before, only its largest. A nucleus with a VRC, or with at least `measurement.early_min_puncta`
  puncta, is ICP8+. Counts of ICP8+ and VRC+ nuclei can therefore differ slightly from 5.11 once
  an image is run again; results already made are not marked out of date.
  `measurement.vrc_dominance` is no longer used (old files still load).
- **Fixed: masks hid what was under them.** With both masks shown, only the lower one appeared, and
  the line being drawn was hidden too. Masks, marks and the drawing line are now drawn over the
  stains and each other in order.
- **Fixed: the lasso was invisible after the first one.** The line being drawn shows again every
  time, closed as a lasso, at the same width on screen at any zoom.
- **Merge and Split by lasso.** Merge: drag around the pieces of one nucleus; the space between
  them inside the line is filled (no more thin bridges). Two clicks still work and now fill the
  seam. Split: drag around the part to cut off; nothing is lost at the cut. VRCs go with their
  piece.
- **View bar.** Each stain has its own brightness (View menu) besides its on/off box; each mask has
  an **outline / filled** button besides its on/off box.
- **Arrow keys move the image**, also when pan and zoom are locked. View > Arrow keys sets the
  step (small, medium, large); Shift + arrow moves three times as far.

## 5.11.1 — 2026-12-17
Two faults found on the first day of 5.11.0, both on an installed IRIS on Windows.

- **Fixed: Cellpose never ran in an installed IRIS with the Cellpose add-on** ("cannot import name
  'models' from 'cellpose' (unknown location)"; before 5.11 it simply seemed not to load). The add-on
  lives in the install folder's `cellpose` folder, and Python offers a folder of that name as an
  empty package. IRIS took that for Cellpose itself and ran Cellpose in its own Python, which has
  neither Cellpose nor PyTorch, instead of the add-on's. IRIS now asks for the real package
  (`stardist_worker.has_cellpose`). In a checkout with pixi it always worked.
- **Fixed: Claude Desktop could not start IRIS when the extension's Workspace setting was empty.**
  Claude Desktop passes an empty setting as the text `${user_config.workspace}`, which IRIS took
  for a folder name and stopped. IRIS now reads it as "no workspace named" and works on the
  workspace open in IRIS's app, as intended. The extension already installed keeps working: only
  IRIS needed the fix.

## 5.11.0 — 2026-12-17
The app, rebuilt around one image at a time: far less on screen, one button per step, steps that
lock until the one before is submitted.

- **Home lists the images; the image window works on one.** Home is where you move between images
  (image, staining, batch, nuclei, ICP8+, step; filter, group, right-click). Opening one brings up
  the image window on it. The Images tab, the top bar's ten controls, the out-of-date banner and
  the two lines of text under the image are gone; the image window's top bar is **Home**, the
  image's name and one **Menu**.
- **Five steps, strictly in order** (`iris.workflow`): **1 Image** (the raw view; metadata),
  **2 Channels** (*Confirm channels*), **3 Settings** (*Run*), **4 Masks** (*Approve*),
  **5 Results**. A step's tab is greyed until the step before it has been submitted, however it is
  reached (click, shortcut, code); the tooltip says what it waits for. Each page ends with its one
  submitting button, bottom right. Run moves on to the masks, Approve to the results.
- **Settings are a starting point.** No more *Save to: workspace / batch / this image*: **Run** keeps
  the settings shown as the default for the images stained like this one (its batch, else the
  workspace) and segments this image. The next image starts from them; images already run keep
  their masks and their place in the steps. The page shows Segmentation, ICP8 call and VRC mask;
  the rest is under *More settings*.
- **Counting by hand is removed, everywhere.** No Count step, no Count in Fiji, no Import counts, no
  iris-vs-manual report, no spot check, no manual columns. A click count has no areas; a corrected
  mask gives counts and measurements. Gone with it: the commands `iris count`, `import-counts`,
  `report`, `tune` and `fiji`; `iris run --no-spot-check`; the modules `iris.counts`, `counting`,
  `importers`, `report`, `spotcheck`, `tune`, `fiji`, `fijicount` and Fiji's counting script; the
  `manual_counts` columns of `image_summary`, `iris status` and the notebooks; `Workspace.counts`,
  `add_count`, `import_count`, `report`, `fiji`, `tuning`; the Tuning panel. `iris gui --napari`
  (IRIS's panels docked in napari, with its manual page) is gone too.
  - **Old workspaces still open.** Manual counts and tuning results made before stay in the
    database and in `iris-data/` (IRIS no longer reads them; a deleted image's record still
    carries its old counts). A `validation:` section in iris.yaml is accepted and ignored, and
    `iris validate` says so. A Fiji location in your settings file is ignored.
  - `Module(tuning=...)` is accepted and unused, so modules written for 5.10 load.
  - `iris status` shows each image's **step** (channels, settings, masks, approved);
    `notebook_data.images` has `step`, `approved_nuclei` and `approved_icp8_pos`, and the Results
    notebook plots the automatic masks against the approved corrected ones.
  - Your name and recent workspaces moved from `iris.fiji` / `iris.counts` to
    `iris.usersettings` (the same file).
- **Add IRIS to Claude Desktop or OpenCode with one button.** **Menu > Connect AI apps...** (or
  **Assistant > Connect...**), Claude Desktop first: **Add IRIS to Claude Desktop** writes a small
  extension file (`.mcpb`: IRIS's name, icon and how to start this computer's IRIS) and opens it;
  Claude Desktop shows **Install**, and keeps IRIS's settings (the workspace, only look) under
  Settings > Extensions. No settings file to edit, nothing to merge or paste. **Add IRIS to
  OpenCode** writes IRIS into OpenCode's settings and keeps the rest (the file as it was:
  `<name>.before-iris`). Claude Code and VS Code: one button copies the command or the entry. The
  entry itself is shown only under *Show the other ways (by hand)*, where Claude Desktop's settings
  file can be written instead. In a terminal: `iris mcp --connect default` (Claude Desktop),
  `--connect opencode`, `--connect claude-desktop --how settings`, `--disconnect APP`, `--config`.
  IRIS knows where Claude Desktop from the Microsoft Store keeps its settings on Windows, writes
  OpenCode's old or new settings shape, and starts an installed IRIS through `cmd.exe` where an AI
  app cannot run a batch file. The AI app can use any model. **stdio only**: IRIS has no HTTP
  server and never listens on the network.
- **The Assistant button opens your assistant.** **AI setup** (Home, Menu) has one choice, *The
  Assistant button opens:* **Claude Desktop** (the default), **OpenCode**, **Claude Code** or
  **IRIS's own chat**, and one button that adds IRIS to the chosen app (Claude Code: IRIS runs
  its `claude mcp add` for you). Until that is done the Assistant button leads to AI setup;
  afterwards it brings up Claude Desktop, or opens a terminal in the workspace's folder running
  `opencode` / `claude`, or shows IRIS's chat window. `iris ai assistant [NAME]` shows or sets it.
- **The assistant is on the workspace you are looking at.** IRIS is added to an app without a
  workspace of its own: started in a workspace's folder (the terminal assistants) it serves that
  one; otherwise (Claude Desktop) it serves the workspace open in IRIS's app and follows you when
  you open another. `open_workspace` still goes to any other folder, and stays there.
- **AI setup moved out of the chat window.** The chat window is the conversation, a status line and
  an **AI setup...** button. Which AI answers there, its settings and sign-in, the tools of other
  programs it may use, and what any assistant may see are tabs of AI setup.
- **The wait for a segmentation says what is happening.** While StarDist or Cellpose works, step 3
  shows what its helper is doing, once a second, with the time so far: starting (PyTorch loading),
  *downloading its model (once), 34% of 1.15G, 00:12 left*, loading its model, *on the processor:
  minutes per image*, segmenting. Before, Cellpose's first use downloaded 1.15 GB and then worked
  for minutes with one unchanging line on screen.
- **Cellpose runs on a graphics card, with the processor as the fallback.** IRIS used to keep
  Cellpose on the processor (minutes per image). Now it uses a card when PyTorch can use one: an
  NVIDIA card (CUDA) or a Mac's own GPU (MPS). If the card fails on an image (out of memory, a
  driver problem), that image is done again on the processor and the card is left alone until IRIS
  restarts; without a card it runs on the processor as before. The wait and `iris cellpose` say
  which it is and why. `IRIS_CELLPOSE_DEVICE=cpu` keeps it on the processor. Training with Cellpose
  uses the card too.
  - **NVIDIA cards need PyTorch with CUDA**: a new environment `cellpose-gpu` (`pixi install -e
    cellpose-gpu`; IRIS's helper prefers it to `cellpose`) and a second add-on for the installers,
    `iris-<version>-<system>-cellpose-gpu.zip` (Windows, Linux; 3 to 4 GB, attached to a release
    in parts), which IRIS Setup offers as *Cellpose on an NVIDIA graphics card* (not ticked; it
    replaces the standard add-on and runs on the processor where there is no card). The standard
    add-on and the `cellpose` environment are unchanged; on a Mac they use the Apple GPU.
  - A card and the processor can differ in the last digits: a count may differ by a nucleus.
  - **Not run on a real card yet**: tested with stand-ins for PyTorch and Cellpose. The add-on for
    cards has never been built (its job in the release workflow may fail without holding back the
    release).
- **The helpers' logs are where IRIS's log is.** `iris_stardist_worker.log` and
  `iris_cellpose_worker.log` moved from the temp folder to IRIS's logs folder, **Menu > Logs
  folder** opens it, and when a helper stops, the message carries its last lines.
- **IRIS's assistant can use other programs' tools (MCP servers).** `iris ai mcp add NAME --
  COMMAND...`, `list`, `check`, `enable`, `disable`, `remove`, `import FILE` (another app's
  `mcpServers`); in the app, the same dialog's second tab. The servers are programs on this
  computer started over stdio (Pydantic AI's `MCPToolset`; new dependency `fastmcp-slim[client]`);
  a URL is refused. Their tools are named `<server>_<tool>`, **every call asks you first**, and a
  server that does not start is left out and named, without stopping the assistant. Works with
  whichever model the assistant uses. Kept in your user settings, not in the workspace.
- **The installers leave out the built-in AI model unless you ask.** IRIS Setup ticks IRIS,
  Cellpose and its weights; the 3 GB model and its graphics-card build are optional (`--with
  ...,ai-model,ai-gpu`). The assistant works with the model you choose and can install the built-in
  one later. **Fiji is no longer downloaded or set up** by Setup or mentioned by the bundle's
  installers.
- **Results: counts and measurements** (was Statistics): how many (nuclei, ICP8+, VRC+, their
  percentages) apart from how large (areas), the automatic masks beside the approved correction.
  Home shows an approved image's approved numbers (`masks.counts`, database revision 0008).
- **The VRC mask is a compartment, not a threshold blob.** ICP8 is smoothed
  (`measurement.vrc_sigma`, 2 px) and cut at `measurement.vrc_level` (0.6), opened and filled: a
  solid bright domain is a VRC, scattered puncta are not. On the day-79 example: 67 VRC+ nuclei,
  where the rule of 5.10 outlined speckle in 177. The three VRC settings are in step 3 with a live
  preview of the mask, and are no part of a result's fingerprint. **The lab has not yet judged the
  new rule.**
- **Fixed: windows of their own for the brightness slider and its label.** They were shown before
  they had a parent. Every control under the image is now made inside its bar; brightness, outline
  width and the pan/zoom lock are in one **View** menu.
- **Fixed: the image area could collapse when the window opened from Home.** The side panel keeps
  its width and the image takes the rest, at every size, until you drag the divider.
- **Fixed: faint outlines.** Nucleus outlines are drawn at full strength, 2 px wide.
- **Faster Settings.** An image that has been run shows its saved masks until a setting is changed
  (no segmentation on opening the step); the segmentation helper starts loading when an image is
  opened; the wait says what it is waiting for (the model loading; Cellpose's first download).
- **Toasts moved to the bottom left**, clear of a page's submitting button.
- The Channels step shows the channels only (on / off, colour, brightness).

## 5.10.0 — 2026-12-16
Usability, step 2 of 2: a main menu, images opened by what they are stained with, every method and
analysis in a window of its own, open images side by side, and metadata per image.

- **Main menu (Home).** IRIS starts with a small window: the workspace (recent, Open..., New...),
  its images grouped by what they are stained with, and Assistant, Modules and Results. A row is
  a **context**: one stain combination ("dapi, icp8, vimentin") with how many images it has, how
  many are up to date, which counting methods and how many analyses fit it, and its metadata.
  **Open images** shows the image window with that context's images only (its title names the
  context); the row *(every image)* lists them all. The image window's **Home** button brings
  the menu back; closing the image window returns to it, closing Home closes IRIS.
  `Workspace.contexts()` gives the same grouping.
- **A method is a window of its own.** **Methods** (top bar, beside the image chooser) lists the
  counting methods; those the open image's stains do not fit are greyed, with the reason. Choosing
  one opens its window: **About** (what it is, its module and version, the stains it needs, how
  many images it has counted), **Settings** (its values for the open image and where each comes
  from; *Edit with a live preview* opens the Settings tab for it), **Tuning** and **Training** of
  that method only. Each method keeps its own window, so two methods' training can be looked at
  side by side. Tools > Tuning and training is gone (one way in: Methods).
- **Showing changes the view only.** **Showing:** (the former Counting method box) chooses whose
  counts and outlines the image window shows, for this session: nothing is written
  (`ModuleManager.show` / `shown`; `Workspace.active_method` follows it in the app's process).
  The workspace's default method (`pipeline:` in iris-modules.yaml: what `iris run` counts
  with and what the window shows when the workspace opens) changes only with **Use by default**,
  in a method's window or in Modules (was: Use for counting), or `iris modules use-pipeline`.
  Before, looking at another method silently changed what `iris run` used.
- **An analysis is a window of its own.** **Analyses** lists every analysis by module (in italics
  where the open image lacks a stain it needs, with the reason); choosing one opens it in its own
  window, where it measures the image in the active view, follows it when another image is
  shown, and keeps its overlay (and its legend) on the image whichever tab is open, until its
  window is closed. Several can be open at once. The **Measure tab is gone**: Analyses is the one
  way to an analysis in the app (the Measure notebook stays).
- **Open images, and comparing them.** Above the image: the images opened in this session as
  thumbnails (their stains as colours). The one in the active view is marked; double-click another
  to put it there. **Add** adds images without leaving the active one (also: right-click in the
  Images table > Add to the open images), **Close** takes them out. **Compare** shows the selected
  (or all) open images side by side in a window of their own: stains on or off, the counted
  nuclei's outlines in the active view's colours (VRC+ magenta, VRC- cyan), each image's stains,
  metadata and counts, a scale bar in each picture (micrometres where the file gives its pixel
  size), **Same brightness** (on: one brightness range per stain for all the images, so their
  brightness can be compared; off: each stretched on its own), zoom and pan linked across the
  pictures so that one micrometre is as long in each (Link views), and *Show in the active
  view* under each.
  The active view stays the one place where an image is counted, corrected and previewed
  (napari draws one image at a time); the side-by-side pictures are IRIS's own, for looking.
- **Metadata per image.** Any fields (`viral_strain`, `moi`, `organoid_age_days`,
  `hours_post_infection`, `treatment` are suggested; any other name works), set for the
  workspace, a staining batch or an image; each level adds to or replaces the one above
  (`metadata:` in iris.yaml). In the app: Images > right-click > **Set metadata...** (shows each
  value and where it comes from; only changed rows are saved, an emptied value removes the
  field). Commands: `iris metadata set field=value [--batch B | --image I]`, `iris metadata
  show`, and `iris settings set metadata.field=value`. Metadata is beside the image chooser, in
  the Images table, on Home, in the open images' and Compare's captions, in the notebooks
  (`nd.images` has a column per field; `nd.metadata(ws)`; `nd.load_analysis` adds the fields to
  the per-image numbers), in each saved analysis (`metadata` in its JSON) and for the assistant
  (`list_images`). It is never part of a result's fingerprint: changing it leaves every result
  up to date, and an image with only metadata of its own needs no reason and is not marked as
  having its own settings.
- **ICP8+ / ICP8- is the per-nucleus call.** What IRIS called VRC+ / VRC- (a nucleus whose ICP8
  covers enough of it) is now named for what it is: **ICP8+ / ICP8-**, everywhere: the app, the
  commands, the docs, and the outputs. Columns: `infected` -> `icp8_pos`; `n_infected`,
  `n_uninfected`, `pct_infected` -> `n_icp8_pos`, `n_icp8_neg`, `pct_icp8_pos` (and `_low` /
  `_high`); `vrc_area_fraction`, `vrc_integrated` -> `icp8_area_fraction`, `icp8_integrated`;
  `vrc_call`, `vrc_marked` -> `icp8_call`, `icp8_marked`; analyses' `vrc_pos` / `vrc_neg` (also
  inside names: `npc_vrc_pos` -> `npc_icp8_pos`) -> `icp8_pos` / `icp8_neg`; the report's
  `manual_infected` ... -> `manual_icp8_pos` ...; tuning's `vrc_error` -> `icp8_error`; the
  hsv1-nuclei analysis `vrc_fractions` -> `icp8_fractions`. `iris import-counts --icp8-pos`
  (`--vrc-pos` still works). **VRC** now only means a replication compartment (as *vrc per
  nucleus* finds it). Settings keep their names (`input.vrc_channel`, `normalization.vrc_range`,
  `measurement.vrc_threshold`, `measurement.infected_fraction`, `validation.count_infected`).
  **Nothing needs recounting:** run logs, tables, summaries, manual-count files and saved
  analysis numbers from before 5.10 are read under the new names (`iris.compat`), and the
  database renames its columns (revision 0007). Module API 2: a table's call is `icp8_pos`; a
  module written for API 1 still runs (its analyses get `infected` beside it, its pipeline may
  return `infected`). hsv1-nuclei 1.3.0, quantify 1.5.0, npc-neurons 1.3.0. Notebooks of your
  own that read the old column names need those names changed.
- **VRC+ / VRC- and the VRC mask.** A nucleus is **VRC+** when it holds a VRC (a replication
  compartment): its largest connected piece of ICP8+ pixels covers at least
  `measurement.vrc_min_fraction` (0.15) of it and is at least `measurement.vrc_dominance` (0.5)
  of all its pieces of `measurement.vrc_min_area` (6 px) or more; at most one VRC per nucleus,
  and scattered puncta are ICP8+ without a VRC. Every run now writes the **VRC mask**
  (`<image>_vrc.tif`: each VRC under its nucleus's label) beside the nucleus mask, the columns
  `has_vrc` and `vrc_area` per nucleus, and `n_vrc` / `pct_vrc` per image. The two masks are
  layers of their own: **Show** has *nuclei* and *VRC* boxes, so each can be seen alone or both
  together. **6 Adjust masks** has **Draw VRC** (drag inside a nucleus: that becomes its VRC,
  replacing the one it had) and **Delete VRC**; the VRC mask is saved with the corrected mask
  (`<image>_corrected_<n>_vrc.tif`, `Workspace.save_mask(vrc_labels=)`), and from then on **the
  drawing decides**: a nucleus is VRC+ exactly when the approved VRC mask has one for it.
  Statistics adds VRC+ nuclei, % VRC+, % VRC+ of ICP8+ and the median VRC area per source.
  Images counted before 5.10 (and those counted by a module's method) get their VRCs found when
  first needed, and stay up to date: the three new settings are left out of a result's
  fingerprint while at their defaults (`levels.NEW_DEFAULTS`). `iris.measure.find_vrcs`,
  `vrc_piece`, `vrc_columns`; `iris.corrected.vrc_mask`. The *vrc per nucleus* analysis is
  unchanged and still reports its own pattern (vrc / puncta / none), with slightly different
  rules: on the example image it finds 169 nuclei with a VRC, the new call 177.
- **The pages follow the work on one image.** The tabs are now numbered steps in the order of the
  work: **1 Images, 2 Channels** (the raw channels, with Set channels... and Set metadata... for
  the open image), **3 Count** (optional), **4 Settings, 5 Run** (new page: count this image,
  what came out), **6 Adjust masks** (was Fix outlines), *View masks*, **7 Statistics** (new).
  Each tab shows where the open image stands (✓ done, ● to do, ○ optional, · waits for an
  earlier step; the tooltip says why), and **Next: ...** above the tabs goes to the first step
  still to do (`iris.workflow.steps`). **A step that needs an earlier one is locked** (its tab
  is greyed and says why): Count, Settings and Run until the image's channels are confirmed
  (**Channels are right** in step 2, or OK in Set channels...; it holds until the channels are
  set differently; images counted before 5.10 count as confirmed), Adjust masks, View masks and
  Statistics until the image has been counted. Opening an image that is not as far as the page
  shown goes to its next step.
- **One image at a time in the app.** Counting is step 5 of an image, checked by a person: the
  Images tab's Run button (out-of-date / selected / all images), Run in its right-click menu and
  the method window's Count out-of-date images are gone from IRIS's window. Nothing was removed
  underneath: `iris run` (a workspace, `--out-of-date`, `-i IMG`) and IRIS's panels docked in
  napari still run many images. `Workspace.confirm_channels`, `channels_confirmed`; status rows have `channels_ok`.
- **Masks are approved.** A corrected mask can be saved as a **draft** (kept, shown in the
  editor, not used) or **saved and approved**; **Approve as they are** approves a draft, or the
  automatic masks when nothing needed correcting; **Withdraw approval** takes it back.
  Statistics, analyses and training use the latest *approved* corrected mask first, else the
  counting method's automatic masks, marked *not reviewed* until a person approves them (a new
  run needs approving again). `Workspace.review`, `approve`, `withdraw_approval`,
  `save_mask(approve=)`, `corrected_mask(drafts=)`; status rows have `review` and
  `review_draft`. Database revision 0007 (`masks.approved_by/at`, table `reviews`); masks saved
  before 5.10 count as approved, as they were used before.
- **Statistics per image (step 7).** One table, a column per source: the automatic masks, the
  approved corrected mask, a draft if one waits, and each manual count; rows: nuclei, VRC+,
  VRC-, % VRC+, nucleus area (median, IQR), ICP8+ fraction. The source in use is marked, the
  differences are written out (*-2 nuclei (-0.4%), % VRC+ 52.5 -> 53.0*), and it exports as CSV
  (`iris.stats.image_statistics`, `stats.table`).
- **Metadata for many images.** Images > More > **Metadata table...**: images as rows, fields
  as columns; type, paste a block from a spreadsheet (Ctrl+V), add columns; values from the
  workspace or a batch are in grey italics, and a cell set back to them gives up the image's
  own. **Import YAML... / Export YAML...** there, and `iris metadata export FILE [--template]`
  / `iris metadata import FILE [--dry-run]`: one document with `workspace`, `batches` (by
  name) and `images` (by file name or `*` pattern); an import says what it will set and which
  names match nothing before it does (`iris.metadata_io`: `export`, `template`, `load`,
  `plan`, `apply`). This document is also what a phone will send (planned: a short-lived
  Bluetooth link opened from a QR code).
- **Metadata from a phone.** Images > right-click > **Metadata from a phone...** shows a QR code;
  a phone app (LabelForge) that scans it connects over Bluetooth and sends what it read off a
  slide's label. IRIS shows the fields, their values, what the image has now and what each field
  means, and saves them as the selected images' own metadata only on **Apply** (the phone is told
  either way). No network and no pairing: the link is the new shared package
  [lablink](https://github.com/tshanebuckley/lablink) (encrypted with a one-time key in the code,
  valid five minutes), 0.1.1 or later, installed from its GitHub release, with `bleak` (Bluetooth) and `segno` (the
  QR picture). `iris.phone_link` (`Link`, `read`, `apply`), `iris.gui.phone`. Checked against a
  phone in memory; **not yet tried over real Bluetooth with a real phone.**
- **A table's corner button has a tooltip** (*Select every cell of the table*): on a Mac it was the one
  control of five windows without one.
- **Metadata in the Images table.** A sortable column per field (instead of one combined
  column), a filter by value (*moi = 1*) beside the state filter, and **grouping** by batch,
  state or any field: each group has a heading with its images, nuclei and % VRC+ of the method
  shown; click a heading to fold it.
- **Quicker, quieter windows.** Thumbnails and Compare's pictures are made in the background
  (large files no longer stall the window). A closed method, analysis or Compare window stops
  listening for changes (it used to go on refreshing unseen). The open images show from two
  images on (the top bar's **Open images** shows them earlier). With one staining in the
  workspace, IRIS skips Home and opens the image you last had open there (remembered per
  workspace, per user); Home stays one click away.
- **One way to each thing.** The workspace is chosen on Home only (the Images tab no longer has
  Workspace / Open... / New...; IRIS's panels docked in napari keep them). The image dropdown
  and its arrows are gone: the top bar names the open image (state, place in the list), images
  are chosen in the open images or the Images table, and Page Up / Page Down (Alt+Left /
  Alt+Right) step through the list. Six tabs (Ctrl+1 to Ctrl+6).
- Tuning and Training panels take the method they are for (`TuningPanel(viewer, method)`), no
  longer the method shown at the moment.
- Fix: opening another image while the Settings tab was shown left the last image's settings and
  preview in the tab (and could fail in the background); the tab now loads the new image.

## 5.9.0 — 2026-12-16
Usability, step 1 of 2: what every column means, stains per image, toasts, tooltips everywhere. (Step
2: the main window rebuilt around image panes and per-stain context windows.)

- **Data dictionary for every table.** An analysis describes its table's columns and its per-image
  numbers (`@MODULE.analysis(columns=, numbers=)` or `MODULE.describe(...)`, with `Col(label,
  meaning, unit)`; `*` patterns; IRIS describes the columns every table shares). Each saved
  result has it in its JSON (`dictionary`) and as `<analysis>.dictionary.csv` next to the table.
  Every counting run writes `data_dictionary_<stamp>.csv` for its per-nucleus and per-image
  tables (`iris.dictionary`). The app shows the meanings as tooltips on table headers and
  number rows (Measure tab); the Results notebook lists them under each table ("What these
  columns mean") with a CSV download. All of IRIS's own analyses are described (hsv1-nuclei
  1.2.0, quantify 1.4.0, npc-neurons 1.2.0); a test fails if one returns an undescribed column.
- **Stains per image.** `input.stains: {name: channel}` (workspace, batch or image level) names
  the stains of the other channels (e.g. `{vimentin: 0}`); Set channels has a name field under
  each channel. Each image's stains are in the Images data (`stains`) and beside the image
  selector. `ctx.channel("vimentin")` and `needs=["channel:vimentin"]` work with any stain name.
  A module's manifest says which stains its counting methods need (`stains: [dapi, icp8]`).
  `ModuleManager.fits(ws, image)`: which counting methods and analyses fit an image's stains,
  and why not. The **Counting method** selector (renamed from Method) greys out methods the open
  image does not fit; the Measure tab greys analyses whose stains the image lacks, with the
  reason. npc-neurons now asks for the stain **vimentin** (was: the unnamed marker channel);
  naming a stain changes no count.
- **Notifications.** Toasts in the corner of the window for what needs no answer (info, success,
  warning; errors stay until clicked), stacked, kept in the History with time and kind
  (`iris.gui.notify`); dialogs only for decisions and for errors that stop what was asked.
- **Tooltips on every control.** Buttons, fields, comboboxes, tabs and menu entries (menus now
  show them); `iris.gui.tips` fills in any that has none, and a test fails when a control of the
  app's windows has no tooltip.
- **Notebooks close with IRIS.** The notebook window is now a browser process of IRIS's own
  (its own profile), closed when IRIS closes, and the notebook server is stopped with the
  processes it started (on Windows the kernel could survive). Where no Edge or Chrome is found,
  the notebook opens in the default browser as a tab, which IRIS cannot close.
- Fix: the Measure tab kept the chosen analysis when the list was refilled (it could jump to the
  first one).

## 5.8.0 — 2026-12-15
Nikon ND2 images, the ICP8 compartments of each nucleus, and fixes to the file dialogs and the
release builds.

- **ND2 files are images like TIFFs** (`iris.io`): Add images, folder rescans, `iris add`,
  running, correcting, the Measure tab and every analysis take `.nd2`. A Z stack is projected;
  a file with several time points or stage positions is refused with a message saying to export
  them separately. The Channels dialog shows the stain names the file carries (*channel 0: DAPI*),
  and the image's pixel size comes from the file. The `nd2` package is installed with IRIS (as a
  wheel: conda-forge's build would add about 100 MB of dask to every bundle). Guide: US-57.
- **`quantify / vrc_per_nucleus` (quantify 1.3.0):** one row per nucleus with `cell_id`, its area,
  its ICP8 (mean and integrated), and the compartments that ICP8 forms inside it: how many, their
  area, the largest one, and `pattern` — `vrc` (one replication compartment), `puncta` (scattered)
  or `none` — beside IRIS's own `vrc_pos`. Its default threshold, `iris`, is the workspace's own
  ICP8-positive level, so the patterns agree with the VRC+ counts; areas come in square
  micrometres where the pixel size is known. The Measure tab draws a layer per group and one for
  the compartments. `iris.quantify.vrc_compartments`, `compartments_image`,
  `compartment_summary`; `signal_threshold` also takes `triangle`. Guide: US-58.
- **Every file and folder dialog goes through `iris.gui.messages`** (`open_file`, `open_files`,
  `open_folder`, `save_file`): it belongs to its window and comes to the front, and when the
  system's dialog never opens (reported on Windows: Add images did nothing) IRIS asks again with
  Qt's own, which always opens. `$IRIS_QT_FILE_DIALOGS=1` uses Qt's own from the start. Add
  images also reports what went wrong instead of doing nothing.
- **A release can no longer carry IRIS Setup without the bundles it installs** (v5.7.0 did): the
  workflow attaches Setup only when the bundle and model jobs attached theirs. IRIS Setup, faced
  with a release that has no files for a system, says so and installs the newest release that has
  them (`release_to_install`, `newest_usable`).
- `ImageContext.pixel_size`: an image's micrometres per pixel, for analyses.

## 5.7.5 — 2026-12-15
Fixes for the CI and the release builds (the 5.7.0 tag's builds failed; found in GitHub's logs).

- **GPU build download on Windows:** a downloaded zip (saved as `<file>.partial`) was opened as a
  tar file, so `iris ai gpu install` without a file failed on Windows. What the file is now comes
  from the build's name. (Windows CI.)
- **Cellpose check in the installed bundles (Linux, Windows):** the helper process sent PyTorch's
  version as PyTorch's own string class, which IRIS's main environment (no PyTorch) cannot read,
  so `iris cellpose` and the add-on's installer said Cellpose does not run. The helper now sends
  plain text.
- **Windows Cellpose add-on installer:** `install-cellpose.ps1` had `$target:` in a message, a
  PowerShell syntax error (`${target}:`), so the add-on never installed.
- **IRIS Setup for Mac:** the app is zipped with `ditto`, which keeps the bundle's symbolic links;
  zipping file by file broke them and the unzipped app could not start (`No module named
  '_struct'`).
- **The built-in AI in the Linux and Mac bundles:** llama.cpp is pinned below 12767 on every system,
  not only Windows: conda-forge's 12767 builds link OpenSSL 4, which the environment does not have
  (Linux: `libssl.so.4` not found; the 5.7.0 bundles and the ai-model job failed on it). The lock
  now has 12418 everywhere (OpenSSL 3), the only change in `pixi.lock`.
- **Tests on Mac and Windows:** the Modules window keeps the workspace's order (the active method
  first) instead of sorting by name, which put *quantify* first on Mac and Windows; the IRIS
  Setup command-line test no longer assumes it runs on Linux.

## 5.7.4 — 2026-12-14
Everything that makes a result is pinned, from the counting module to the analysis module.

- **The lock pins what each module needs:** `iris-modules.lock` records, for every module, the
  exact version and content hash of each module it `requires`, all the way down (`pins`). If the
  lock no longer has what a module was locked with, IRIS stops and says to lock again; when a
  lock changes a module others need, iris logs that their saved results are out of date.
- **Every counting run is pinned:** the run log's `run.pins` and the database (`runs.pins`,
  migration 0006): IRIS's version, the counting module, and every module's version, hash and
  commit. A workspace with only IRIS's modules is locked before its first run, so every run
  folder has the lock.
- **Every saved analysis is pinned:** its JSON records `pins` (IRIS, its module and the modules
  that module needs, the counting run or corrected mask it used, the records of analyses it used)
  and the image's SHA-256. `iris.modules.pins`.
- **Out-of-date results:** a saved analysis is out of date when anything that made it changed:
  the module or one it needs, the image counted again or corrected, an analysis it uses saved
  again. `iris modules results` lists every saved result with its state and why; `iris modules
  run ... --out-of-date` redoes only the missing and out-of-date ones; the Results notebook shows
  the state (`state`, `why` in `load_analysis`) and its buttons redo out-of-date results; the
  Measure tab says when the open image's saved result is out of date; an analysis that uses
  another warns when that one is out of date. Results saved before 5.7.4 show as out of date until
  run again.
- **Only a new MAJOR version makes results out of date:** by the module versioning rules (MAJOR
  when results change, MINOR for new analyses or options, PATCH for fixes that change no number),
  a module's new MINOR or PATCH version leaves results current; a MAJOR version, or other files
  under the same version (code changed without a new version), makes them out of date.
- **Counts go out of date when the counting module changes** (a new MAJOR version, or other files): an image's state
  is *out of date* when its settings or its counting module changed since it was counted (`why`
  in `Workspace.status`, shown in the image's banner), so Run out-of-date / `iris run
  --out-of-date` count it again. Runs from before 5.7.4 recorded no pins and are not flagged.
  Manual counts are not affected.
- Fixes found in review: a workspace whose modules all come with IRIS now locks itself (a fresh
  clone's example workspace, which lists npc-neurons and has no lock in git, said to run `iris
  modules lock`); a saved result made with another counting method is compared with that method's
  counts, not the active one's; every saved analysis pins the counting it used, also one that
  declares no needs; out-of-date counts give the actual reason; an image left out by .irisignore
  says so instead of "not counted yet".
- Docs: modules (pinned results), architecture, README, guide page 10.

## 5.7.3 — 2026-12-14
What an analysis needs first, and modules that need other modules.

- **Analyses declare what each image needs first** (`@MODULE.analysis(needs=[...])`: `nuclei`,
  `vrc`, `channel:ROLE`, `channel:{OPTION}`, `analysis:MODULE/NAME`). IRIS checks every image
  before running (`ModuleManager.readiness`): images that are not ready are skipped with the reason
  and what to do (e.g. *not counted yet: run the VRC counting first*; *no marker channel in its
  settings*), the others run; if none is ready, it stops with the reason. Out-of-date counts are a
  warning. IRIS's own analyses declare theirs: quantify 1.2.0, hsv1-nuclei 1.1.0 (their
  analyses), npc-neurons 1.1.0 (`vrc` and the marker channel). Older IRIS versions cannot run
  these module versions (`iris: ">=5.7.3"`); workspaces follow them on their own (minor versions).
- **Measure tab:** a yellow bar says what the open image needs first, with a button that does it
  (*Run the counting on this image*, *Open Settings*, or the analysis to run first); Measure and
  Save stay off until the image is ready, and come back on when the run finishes. A channel the
  settings lack stays shown (it was replaced by the first channel without a word).
- **Results notebook:** the ICP8 and NPC sections list the images that are not ready and why.
  `iris.notebook_data.not_ready`.
- **`iris modules run`, the Modules window, the assistant and AI apps:** skipped images with their
  reasons; `describe_analyses` lists each analysis's `needs`.
- **Modules that need modules (`requires`):** adding one brings along the modules that come with
  IRIS it requires; any other must be added first (a clear message); a module another one needs
  cannot be removed first. The Modules window has a *needs* column (and *needed by*).
- Docs: modules (needs, requires), guide pages 9 and 10, README.

## 5.7.2 — 2026-12-14
NPCs and neurons: a second built-in analysis module, across the Vimentin and VRC results.

- **New optional built-in module `npc-neurons` 1.0.0.** An NPC is a nucleus that the marker
  channel (Vimentin) surrounds; every other nucleus is a neuron. `npc_neurons` counts VRC+ and
  VRC- NPCs and neurons per image (`npc_vrc_pos`, `npc_vrc_neg`, `neuron_vrc_pos`,
  `neuron_vrc_neg`, their percentages, `pct_npc_of_vrc_pos`), with a row per nucleus (`surround`,
  `cell_type`, `vrc_pos`, `group`); `icp8_by_cell_type` gives ICP8 per nucleus by group. VRC
  calls come from the counting method, with a person's marks first. Calibrated on the day-79
  example image: 30 NPCs (20 VRC+, 10 VRC-), 442 neurons (228 VRC+, 214 VRC-). With a skill
  file for the assistant and its own tests.
- `iris.quantify`: `surround` (how much of a ring around each nucleus a marker covers, in 16
  directions), `cell_types`, `cell_type_counts`; `signal_threshold` also takes `triangle` and a
  number given as text.
- **Adding IRIS's own optional modules:** `iris modules add builtin:NAME`; the Modules window's
  Add > Comes with IRIS. The example workspace (`examples/iris-modules.yaml`) uses npc-neurons.
- **Results notebook:** a section *NPCs and neurons, VRC+ and VRC-*: add the module, count the
  images that have no counts yet, counts by batch and image (CSV), a stacked bar of the four
  groups and % VRC+ of NPCs vs neurons by batch, and one image coloured by group (clickable).
  `iris.widgets.image_view` takes `colours=` (label -> colour) and `caption=`.
- **Measure tab:** any module's analysis whose table has `label` and `group` gets an overlay, a
  layer per group (`notebook_data.group_overlay`).
- Fixes: `--param channel=2` (a number for a channel or threshold) was refused by quantify's
  options (now taken as text; quantify 1.1.1); a channel number the image does not have now says
  so instead of an IndexError.
- Docs: guide US-56; README, modules, glossary.

## 5.7.1 — 2026-12-14
The built-in AI on the graphics card.

- **llama.cpp's GPU build, with the CPU build as the fallback (`iris.ai.gpu`).** IRIS installs
  llama.cpp's own GPU build of `llama-server` (release b13265: Vulkan on Windows and Linux, for
  NVIDIA, AMD and Intel graphics with their ordinary drivers; Metal on Apple-silicon Macs; about
  30 MB, SHA-256 checked) into the user's data folder (`llama-gpu/` beside `ai-models/`), from a
  download or its release file. The model then runs with all its layers on the graphics card
  (`-ngl 99`). The setting `ai_device` (`auto`, the default: the graphics card when the GPU build
  is installed and finds one; `gpu`; `cpu`; or `$IRIS_AI_DEVICE`) chooses. If the GPU build does
  not start, IRIS starts the CPU build that comes with it instead, and remembers the failure so
  later messages do not wait for it (choosing a setting again tries again).
- **Commands:** `iris ai gpu status / install [FILE] / use auto|gpu|cpu / remove`. `iris ai
  model check` (and Check it works) says what the model ran on and how many tokens a second it
  read and wrote; `iris ai model status` shows the GPU build. The assistant may run `iris ai
  gpu status` without asking.
- **The app:** Assistant > Set up the model... has a *Runs on* choice and *GPU build from a
  file...*, *Download it*, *Remove it*; Close moved to the bottom.
- **Releases and IRIS Setup:** each release carries llama.cpp's GPU build for each system
  (`pixi run bundle llama-gpu <platform>`; the bundle test installs it and checks it runs).
  IRIS Setup 1.1.0 has the component *AI on the graphics card* (`ai-gpu`): in the kit, so it
  also installs offline.
- `iris uninstall` removes the GPU build together with the AI model, when the models are to go.
- Docs: guide US-55; README, gui, architecture, glossary.

## 5.7.0 — 2026-12-13
IRIS becomes easier to use with AI apps and adds measurements beyond counting: spots,
colocalization and localization, looked at in marimo notebooks next to the napari app.

- **Measurements (the standard module `quantify`).** Every workspace now has a second built-in
  module, old workspaces included; it cannot be removed (`STANDARD` in `iris.modules.spec`).
  Analyses, in each nucleus, cell (nucleus + `ring_px`) or cytoplasm: `spots` (LoG puncta per
  object), `spot_positions` (distance to the nuclear edge), `colocalization` (pixel-based:
  Pearson, Spearman, Manders M1/M2 with Costes, Otsu or no thresholds, overlap, Li's ICQ,
  optional Costes randomization p-value), `object_colocalization` (objects as spots or by Otsu;
  overlap or centroid distance; fraction colocalized, Jaccard, Dice, expected fraction and
  p-value from random placements), `localization` (N/C ratio, fraction nuclear) and
  `radial_profile`. The functions are plain Python in `iris.quantify`. Guide: US-49.
- **marimo notebooks.** `iris notebook [analysis|measure|NAME]` (and More > Analysis /
  Measure notebook in the app) opens a notebook in the browser: *analysis* (counts by batch,
  IRIS vs manual, every saved analysis, CSV downloads) and *measure* (one image, an analysis's
  options as controls, its result and an overlay, save or run on every image). Notebooks are
  copied into the workspace's `notebooks/`; `--edit` to change them, `--reset` for IRIS's
  version, `--edit --mcp` for marimo's MCP server. `iris.notebook_data` reads a workspace for
  your own notebooks. Guide: US-50.
- **ICP8 across the image** (the lab's standard question: nuclei, infected nuclei, ICP8): quantify
  1.1.0 adds `icp8_signal` (per nucleus: mean and integrated ICP8, VRC+ vs VRC-; the whole image:
  total, mean, ICP8+ area, share inside nuclei and inside VRC+ nuclei), `icp8_map` (a map in
  tiles) and `icp8_around_infected` (fall-off with the distance from the nearest VRC+ nucleus).
  The Results notebook shows them by batch, with one row per image. Guide: US-49, US-50.
- **Results are notebooks; the app does the image work.** The top bar's **Results** opens the
  workspace's marimo notebooks (one local server per workspace, in a window of its own). The new
  **Measure** tab runs an analysis on the open image with its options as controls and draws what
  it measured on the image (cells, objects, spots); **Save for this image** / **Run on every
  image**. `iris.widgets.image_view`: the image with clickable nuclei for notebooks, linked to
  any table. Guide: US-49, US-50.
- **Ask an AI for a new pipeline or analysis.** The assistant (and AI apps through `iris mcp`)
  can write notebooks (`write_notebook`: checked with `marimo check` and a run on the workspace
  before it is saved; the old version kept) and module drafts for new segmentation, counting or
  measurements (as before; through MCP too); a person enables a module. Skill: write-a-notebook.
  Guide: US-53.
- **IRIS Setup**, an installer app for Windows, Mac and Linux (each release:
  `iris-setup-windows.exe`, `iris-setup-macos.zip`, `iris-setup-linux`). It downloads what it
  needs (IRIS, the Cellpose add-on and its weights, the AI model, Fiji) into a kit next to itself,
  checked and resumable, installs it all (and tells IRIS where Fiji is), and copies itself with the
  kit to a flash drive, for systems you choose, so other computers install with no internet.
- **Cellpose next to StarDist.** The Settings tab's 2. Segmentation has **Model** (stardist,
  cellpose, classical), for the workspace, a batch or an image. Cellpose runs in a helper process
  of its own (as StarDist does), with the `cellpose` pixi environment's Python when this one has no
  Cellpose (`pixi install -e cellpose` once, or `IRIS_CELLPOSE_PYTHON`), so the app and
  `iris run` use either model from the default environment; training a Cellpose version from the
  app runs there too. Offline installs: the release's second zip per system,
  `iris-<version>-<system>-cellpose.zip`, installed by IRIS's installer when it is unpacked next to
  the bundle, or later by its own **Install Cellpose.bat** / `install-cellpose.sh`; `iris cellpose`
  checks that it runs.
- **IRIS's logo** in the window, the taskbar (Windows: IRIS's own AppUserModelID) and the dock,
  instead of napari's.
- **No terminal window (Windows).** `iris gui`, the desktop icon and `pixi run iris gui` start the
  app as a process of its own with no console window and return at once; `--foreground` keeps it
  in the terminal. Messages: logs\iris.log in IRIS's settings folder.
- **Built-in modules follow IRIS.** A newer MINOR / PATCH version of a built-in module (e.g.
  quantify 1.1.0's ICP8 analyses) is locked without `iris modules lock --update`; a new MAJOR
  version (results can change) still waits for it.
- **The AI can run IRIS's commands** (`iris_command`, in the assistant and through `iris mcp`):
  commands that only look (status, modules list, settings show, --help, ...) run at once, others
  ask the person first; gui, notebook, mcp, count, uninstall and the person's own AI settings are
  not available to it.
- **Fixed:** the built-in AI answered the first question but failed on the next (*System message
  must be at the beginning*): Qwen's chat template takes one system message, first; IRIS now
  merges them.
- **The app, tidied.** Top bar: **Add images**, **Tools** (Tuning and training, Modules, the
  notebooks), **Results**, **Assistant**, **Method**, ◀ images ▶. Images tab: one
  **Run out-of-date (N)** button whose arrow runs the selected images or all; Set batch,
  Summary; **More** grouped (images, counts, settings); a hint when the workspace has no images.
  Above the tabs, **History** lists every message of the session.
- **Dialogs grey out only their own window** (`iris.gui.messages`): a question or dialog that
  ended up behind another window (or on another screen) used to leave every IRIS window greyed
  out and unclickable; the Assistant, which opens its model setup and approval questions this
  way, looked frozen (its text box took no clicks). Opening the Assistant or Modules now brings a
  waiting question to the front, and the log names it.
- **Notebooks from the app** open in a window of their own (Edge or Chrome as an app window, else
  the browser); one server per workspace (marimo on its notebooks/ folder), reused, with a private
  token, stopped when IRIS closes.
- **`iris mcp`: IRIS for AI apps.** An MCP server so Claude Desktop, Claude Code, VS Code and
  other MCP apps use IRIS's functions (the assistant's tools, each marked read-only, writes
  results or changes; `--read-only`), with IRIS's skill files as resources. `--config` prints
  the setup for each app. What the AI may see follows the AI policy (numbers only by default).
  Guide: US-51.
- **`describe_analyses`** (assistant and MCP): every analysis's options with their types,
  choices, defaults and descriptions. `run_analysis` now also returns the table's file, rows
  and columns (its description promised them).
- **New dependencies:** `mcp` (2.3), `marimo` (0.26) and `anywidget` (0.9). Run `pixi install` after updating.
- **Fixed:** a live preview in the Settings tab could still run after another workspace was
  opened, and failed there.
- **Fixed (Windows):** the first StarDist run failed with *[WinError 1314] A required privilege
  is not held by the client*: csbdeep links the downloaded model's folder, which Windows allows
  only with Developer Mode or admin rights. IRIS now copies the folder instead.
- **Fixed (Windows):** the built-in AI did not start: conda-forge's newest llama.cpp build (12767)
  needs OpenSSL 4 DLLs it does not install. pixi.toml keeps Windows on the build before it
  (12418); `iris ai model check` now says when a DLL is missing instead of only an exit code.
- The AI assistant's model and training are unchanged in this release.

## 5.6.2 — 2026-12
- **Fixed:** uninstalling on Windows waited for IRIS's own process to end; it no longer waits
  for the process that runs the uninstall.

## 5.6.1 — 2026-12
- Uninstalling writes a log of what it removed, to find out why an uninstall fails.

## 5.6.0 — 2026-11-30
IRIS becomes modular, with version-pinned modules that can be shared on GitHub or offline, and
gets an AI assistant, offline by default, that can write new modules.

- **Modules.** IRIS's DAPI + ICP8 counting is now the built-in module `hsv1-nuclei`, which every
  workspace uses by default, so counts do not change. A module adds **analyses** (numbers or a
  table from an image's results) or **counting methods** (pipelines). Built-in analyses:
  `infection_summary`, `nucleus_sizes` (option `min_area`), `vrc_fractions`. Writing one:
  `docs/modules.md`. Guide: US-39, US-42.
- **Macs need macOS 13.3 or later.** pixi.toml now says so (`[system-requirements]`): current
  conda-forge builds IRIS needs (via Qt and llama.cpp) require it, and without it the Mac
  environment did not solve ("__osx >=13.3, for which no candidates were found").
- **Module API version.** What module code may use has a version of its own (module API 1;
  `API_VERSION` in `iris.modules.api`). A module says which it is written for (`api:` in
  iris-module.yaml; new modules and the assistant's write it; missing means 1). IRIS refuses a
  module written for a newer API (update IRIS) or for one it no longer runs (update the
  module), with a plain message, instead of failing inside the module's code. `iris modules
  list` and the Modules window show it.
- **Several counting methods per image.** Every pipeline of every module is a method (`module`,
  or `module:pipeline` when a module has several); each keeps its own counts, states, outlines
  (the image's `methods/<method>/` folder; IRIS's own stay where they were) and run folders
  (`method_module` in the run log; a run counts with one method). The app shows one at a time:
  top bar > **Method** switches the Images table, states, outlines, Masks tab, Summary, Settings,
  tuning and training, and switching back finds the earlier results. `iris run --method NAME`
  (repeatable, or `all`), `iris status --method`, and `iris report` gives each method its own
  column against the manual counts. Guide: US-47.
- **Methods have settings, a preview, tuning and training.** `Module(options=...)`: settings in
  `iris.yaml` (`modules: {module: {...}}`, for the workspace, a batch or an image; `iris
  settings set modules.M.OPTION=V`), checked when saved, shown in the Settings tab as a form
  with a live preview (`@MODULE.preview`); changing them makes only that module's methods out
  of date. `Module(tuning=...)`: `iris tune --method` and Tuning in the app. `@MODULE.train`:
  `iris train --method`, versions in `iris-data/models/module-<module>/`, `iris models
  compare/use --method`, Training in the app.
- **Parallel runs.** `iris run --jobs N` counts N images at once in worker processes (each with
  its own copy of the model); outputs are written in order. If the workers stop, the remaining
  images are counted in the main process.
- **Corrected masks carry VRC marks.** Fix outlines > **VRC+ / VRC-**: click (VRC+), Shift+click
  (VRC-), right-click (back to IRIS's call); saved with the mask (database 0005). Guide: US-48.
- **A mask and its table always match.** Analyses, the Masks tab and training use the image's
  corrected mask with a table measured from it (IRIS's measurements; `vrc_call`, `vrc_marked`,
  `infected`), else the method's latest run, whose mask and table were written together; never
  one from each. Analysis results are kept per source (`modules/<module>/<corrected|method>/`)
  and record it. The Masks tab now shows a module method's own VRC call instead of recalculating
  IRIS's.
- **Number of manual counts**: a *counts* column in the Images table and `iris status`, and
  `manual_counts` (with `counting_method`) in each run's `image_summary` and in analysis results.
- **Dependency management**: each workspace has `iris-modules.yaml` (modules, sources, version
  ranges, which one counts) and `iris-modules.lock` (exact version, commit and a sha256 over
  every file), checked on every run and copied into each run folder. Sources: built in, a
  folder, GitHub (`github:owner/repo`, versions are tags `vX.Y.Z`), any git URL, or a
  `.irismod` file. `iris modules add / remove / lock [--update] / sync`; downloads are cached
  per computer by hash, so locked workspaces open offline. Guide: US-40.
- **Version control and sharing**: each module you write is its own git repository (dulwich: no
  git install needed). `iris modules new / test / release / history / publish /
  github-login`; `export` / `import` for computers without internet (hash-checked). Guide: US-41,
  US-42.
- **The assistant** (`iris ai`, and **Assistant** in the app), built on Pydantic AI and Pydantic
  AI Harness with skill files (IRIS's own and each module's). It works only through IRIS's
  functions; changing settings and running images need your approval each time. AIs: Claude
  (Anthropic API key, or through Azure/Microsoft Foundry), Microsoft 365 Copilot (work account
  with a Copilot licence and a one-time app registration by IT; the Copilot Chat API is a
  Microsoft preview, text only, so IRIS runs the functions it asks for), Azure OpenAI / Foundry
  (Microsoft sign-in or key), OpenAI, Gemini (`iris[gemini]`), any Pydantic AI model, Ollama,
  and the built-in model (below). Keys and sign-ins are kept in the system's password store. Guide: US-43,
  US-44.
- **Data policy**: asked the first time the assistant is used; the default is **numbers only**
  (counts, settings, measurements, image names). With *previews*, each small picture is asked
  for; *anything* sends previews without asking. `iris ai policy`.
- **Modules written by the assistant** are drafts in `modules/drafts/` (git, with history). When
  the assistant starts one, IRIS asks once: **enable it automatically when its tests pass** (no
  code review needed) or **let me review it first** (then each test run of its code is asked for,
  and a person enables it). The choice can be changed in Modules > Drafts or with `iris ai drafts
  auto`. The assistant can also **change** a module it wrote (`edit_module`): the same question,
  and the change becomes the next minor version; if its tests fail, the module stays as it was.
  Enabled modules start at 0.1.0; `iris-data/ai/enabled.jsonl` records how each was enabled.
  Guide: US-45.
- **A built-in AI model, the default**: Qwen3.5-4B (Apache 2.0) runs on the computer with
  llama.cpp's `llama-server` (conda-forge, installed with IRIS), started on the first message on
  127.0.0.1 with its own key and stopped when IRIS closes. The assistant works without internet
  or any account, and nothing leaves the computer. Its 3 GB file is over GitHub's 2 GiB limit per
  release file, so each release carries it as two parts (`<file>.part1of2`, `.part2of2`; `pixi
  run bundle ai-model`) that the installers install when they are next to the bundle. It also
  comes with a bundle built with `--with-ai-model` (for flash drives), from a file or its first
  part (`iris ai model install FILE`, Assistant > Set up the model...), or one download; the
  whole file's SHA-256 is checked. `iris ai model check` (and **Check it works**) says whether
  it works on this computer: llama-server runs, and the model starts and calls one of IRIS's
  tools. The installers run it at the end, and the release workflow runs it on every system and
  once with the real model.
  Guide: US-46.
- **App**: **Modules** and **Assistant** windows in the top bar (`docs/gui.md` lists their
  commands). The *Tuning and training* tooltip now says tuning uses manual counts and training
  corrected masks.
- New dependencies: `llama.cpp` (CPU build, conda-forge; pip users install it themselves),
  `pydantic-ai-slim`, `anthropic`, `openai`, `pydantic-ai-harness` (Pydantic AI's extras written
  out as packages: conda-forge's packages have none, so pixi warned about them), `msal`,
  `keyring`, `dulwich`, `httpx`, `packaging`. Pydantic AI's start-up banner is off and its calls
  are traced by Logfire like the rest of IRIS (local unless `OTEL_EXPORTER_OTLP_ENDPOINT` is
  set).
- `iris uninstall --remove-settings` (and the app's checkbox) also forgets saved sign-ins (AI
  keys, the Microsoft sign-in, the GitHub token) and removes downloaded modules.
  `--remove-model` also removes the built-in AI model.
- Docs: new `docs/modules.md` and guide page 9 (US-39 to US-47), US-48 on page 3; README, architecture, gui,
  pipeline, CONTRIBUTING and the glossary updated; new screenshots of both windows.

## 5.5.0 — 2026-11-30
For the development workflow: uninstalling, logging, unsaved work that really goes when you
discard it, clearer settings, a publisher name on Windows, and tuning against manual counts.

- **Tuning is scored against the manual counts**, not the corrected masks. It adjusts the
  settings of the unsupervised steps that make IRIS's first masks (ICP8 weight; StarDist's
  thresholds or the classical method's smoothing, threshold and watershed; fragment merging; the
  focus, roundness and border filters; and, when the counts recorded VRC+, the infection call)
  and keeps those whose counts come closest: nuclei as a % of the manual count plus % VRC+ in
  percentage points (an image counted by several people: their average). Corrected masks are now
  only for training and comparing model versions. `iris tune` and the Tuning tab report "nuclei
  off by", whether IRIS counts more or fewer, and "% VRC+ off by". Tuning trials from before
  5.5 (F1) are listed after the new ones. Guide: US-17.
- **Uninstall** from the app (Images > More > Uninstall IRIS...), from Windows' Settings > Apps,
  or with `iris uninstall` (`--all-versions`, `--remove-settings`, `--remove-model`): the
  installed program (deleted a moment after IRIS closes), its desktop and Start-menu icons and
  its Apps entry. Workspaces are never touched; from a source checkout only the icons go.
  Guide: US-37.
- **Logging with structlog and Pydantic Logfire.** Every command and the app print their
  start-up details in the terminal (version, where IRIS is installed, Python, system, log file,
  where telemetry goes); `gui`, `run`, `tune` and `train` also what they do. New `--log-level`
  (and `IRIS_LOG_LEVEL`). Everything is kept in `logs/iris.log` in the user settings folder.
  Nothing leaves the computer unless `OTEL_EXPORTER_OTLP_ENDPOINT` names an OpenTelemetry server:
  then messages and the timing of runs, images and tuning trials go there (Logfire's SDK, with
  Logfire's own service off). New dependencies: `structlog`, `logfire`. Guide: US-38.
- **Unsaved work**: leaving the Count, Fix outlines or Settings tab, another image or workspace,
  reloading the same image (after its channels change) or closing the window asks **Save /
  Discard / Cancel**. Discard now really goes back to what was saved: discarded settings no
  longer reappear when you return to the Settings tab, discarded points and outline edits are
  removed. Before, Discard only let you leave, and reloading an image could drop unsaved points
  without asking.
- **Settings tab**: changed but unsaved settings are marked (orange name, tag *changed*), a line
  lists them and says that runs, counts and image states use only saved settings; **Save N
  change(s)** and **Undo changes** are enabled only when there is something to save or undo.
  Saving says how many images it made out of date; nothing changes state before that.
- **Windows installer**: `Install iris.exe` (built from `packaging/installer.cs`) replaces
  `Install iris.bat`. It carries the publisher, Shane Buckley, and IRIS's icon; IRIS is listed
  in Settings > Apps with that publisher. It is not code-signed yet, so Windows still reports an
  unverified publisher (CONTRIBUTING: how to sign it later). CI checks the publisher and that
  uninstalling removes the installed folder on all three systems.
- Fixes: the Tuning tab's *Use the best settings for* list was empty until a workspace was opened
  again; the outline-width box could be cut off in a crowded Show bar; the screenshot script runs
  StarDist in its helper process, as the app does (it crashed in OpenGL otherwise).

## 5.4.0 — 2026-11-30
Usability: channels per image, two new tabs for looking at an image, a right-click menu with
Delete, a lock for the view, and outlines you can size and read.

- **Channels per image or batch.** Which channel holds DAPI, ICP8 and the marker is now a setting
  a batch or a single image can change, like any other (`input.dapi_channel`, `vrc_channel`,
  `neuron_channel` under `batches:` / `images:` in iris.yaml). In the app: right-click >
  **Set channels...** shows every channel of the image side by side and saves for these images,
  their batch(es) or every image, naming any image that still uses other channels; or the
  Settings tab's new step *0. Channels*, with the live preview. Terminal: `iris settings set
  input.dapi_channel=N --image IMG --reason ...`. Changing channels makes the images out of date.
  Two stains on one channel are refused, and an image with fewer channels than the settings name
  stops with a message naming the fix. Guide: US-33.
- **Raw image tab.** Every channel of the file, each with its own colour, on/off and brightness
  range. Find objects in a channel, or in a merge of chosen channels with one of them weighted
  (it starts as the recovery step), by Otsu's method (or Li, triangle) and watershed, with the
  object count. Nothing is saved. Terminal: the new `iris threshold IMG -c N [-c M
  --weight-channel M --weight W] [-o FILE]`. Guide: US-35.
- **Masks tab.** The saved mask (corrected if any) over the channels, VRC+ (magenta) and VRC−
  (cyan) on or off separately, as outlines over the whole image or with only the nuclei visible.
  Guide: US-36. Both new tabs load the image when first shown, and **Open in new window** gives
  either one a window of its own that follows the open image.
- **Right-click menu on the images table**: open, run, set batch, set channels, ignore / stop
  ignoring, summary, count in Fiji, show the image file or the output folder, copy paths, and
  **Delete...**. Deleting moves the images' raw files and output folders to
  `iris-data/deleted/<date_time>/` with `deleted.json` (batch, own settings, manual counts with
  their points, masks, results), then removes them from the database and iris.yaml: recoverable
  by hand. Terminal: the new `iris delete IMG... [--yes]`. Guide: US-34.
- **Lock** (padlock at the left of the Show bar): no panning or zooming in any tab, for example
  while drawing outlines; clicks still count and draw.
- **Outline width** (1 to 8 px) for every outline in the window, and a **legend** under the Show
  bar saying what each colour means in the current tab. IRIS's outlines in the Images and Fix
  outlines tabs are now coloured by its call, VRC+ magenta and VRC− cyan (corrected masks too),
  with nuclei drawn or split since in yellow; excluded nuclei are grey.
- The window has six tabs (Images, Raw image, Masks, Count, Fix outlines, Settings); Ctrl+1 to
  Ctrl+6 switch between them.
- Library: `explore` (merge, threshold, classify), `Workspace.set_channels`,
  `Workspace.delete_images`, `pipeline.check_channels`.
- Docs: guide stories US-33 to US-36, US-08 and US-11 updated, new pictures (the table's menu,
  Set channels, the Raw image and Masks tabs) and the window picture with the lock, outline width
  and legend; `docs/gui.md`, the pipeline page, the glossary, the architecture page and the README.
- Tests: channels per image and batch, refused channel settings, deleting (files, records,
  rescans) from the library, the terminal and the app, the right-click menu, the new tabs, the
  separate window, the lock and the outline width.

## 5.3.5 — 2026-11-27
Fix: the window was still too wide for small laptop screens on Windows (the CI test
`test_window_stays_on_the_screen` failed there: 1020 px minimum, against 863 on Linux).

- Rows of buttons no longer set the window's width. Text and buttons are wider on Windows, so the
  rows that fit on Linux (the top bar; the tab pages' button rows) made the window wider than a
  1366 x 768 laptop at 150% display scaling (912 px across). The top bar now scrolls sideways
  like the Show bar, and each tab page scrolls when the side panel is smaller than it. The
  window's minimum width is now about 460 px whatever the text size; at its normal size nothing
  scrolls (the side panel opens as wide as its widest page).
- Test: the window's minimum width with text 1.5 times larger than normal, so this is caught on
  Linux too.

## 5.3.4 — 2026-11-27
Documentation brought up to date with the code, with pictures of the app.

- **Pictures of every tab** in the user guide, with the buttons numbered and explained under each
  picture: the window (guide index, README), the Images tab (US-05), Count (US-10), Fix outlines
  (US-11), Settings (US-13), and the Tuning and Training tabs (US-17, US-18). They show the lab's
  day-79 example image; the image itself is not in the repository.
- **The recovery figure** in `docs/pipeline.md`: DAPI, ICP8 and the combined image on a region of
  the example, with the nuclei that are dim in DAPI circled.
- `docs/images/make_screenshots.py` makes all of them again from the example image (a demo
  workspace in a temporary folder, deleted afterwards); see CONTRIBUTING.
- Fixed in the docs: image paths from before the 5.1 layout (`data/...`) in commands and in the
  `iris.yaml` example (an image's entry is its path under `raw/`); `input.images` (removed in
  5.0) in the settings overview; `cd iris-4.1.0`; "the IRIS tab" (now the Images tab); the
  story range on the testing page (US-01 to US-32); the glossary's description of `iris-data/`
  (corrected masks and reports are in `processed/` since 5.1) and of VRC− (no detectable
  compartments, not necessarily uninfected); the `gui` module's description; the test count in
  CONTRIBUTING. New: a Linux / NixOS note in the README's install section.

## 5.3.3 — 2026-11-27
Fix: the app on NixOS (`EGL not available`, then a traceback from napari on the first image).

- **NixOS's graphics driver is found.** IRIS's environment loads OpenGL through libglvnd, which
  looks for drivers where most Linux systems keep them; NixOS keeps them in `/run/opengl-driver`.
  When that folder exists (and `__EGL_VENDOR_LIBRARY_DIRS` is not already set), `iris gui`
  restarts itself once with `__EGL_VENDOR_LIBRARY_DIRS` and `LD_LIBRARY_PATH` pointing there, which
  gives the real GPU driver (tested on NixOS: AMD Radeon 680M, radeonsi). Nothing changes on other
  systems; `IRIS_SYSTEM_GL=0` turns it off.
- **No OpenGL: a message instead of a traceback.** IRIS checks that OpenGL works before opening
  the window, and otherwise says what to do (message box and terminal) and exits.
- Documented in `docs/gui.md` (OpenGL). Tests: the NixOS variables and the single restart, and
  the message when OpenGL is missing.

## 5.3.2 — 2026-11-27
Fix: pixi could not read `pixi.toml` (`expected a string, found table` at `conda-pypi-map`).

- Removed the `conda-pypi-map` line added in 4.4.0. It pointed pixi at a `map.json` that was
  never part of IRIS (a leftover from the build machine) and uses a form older pixi versions do
  not accept. pixi again uses its normal conda-to-PyPI name mapping, as in 4.3.0.

## 5.3.1 — 2026-11-25
Documentation: how IRIS counts.

- **New `docs/pipeline.md`**: each step from the image file to the counts (load, recovery,
  segmentation, clean-up and fragments, measurement, filters, infection call, quality checks,
  output files), which settings belong to each step, which steps are slow (rerun the model) and
  which are fast, and where the code is.
- **The recovery step in detail**: why weak-DAPI infected nuclei are missed by DAPI alone, the
  combined image `max(DAPI, w x ICP8)` with a worked example, how to choose the ICP8 range and
  weight and what goes wrong when either is off, why a fixed range matters for the infection
  call too, and how to check it with the *recovered (DAPI + ICP8)* layer.
- Linked from the user guide's index, the Guided settings page, the glossary, the README and
  `docs/architecture.md`.

## 5.3.0 — 2026-11-25
The app no longer loads TensorFlow: fast drawing on Linux without a GPU, no freeze, prompt exit;
and a window that fits laptop screens.

- **StarDist runs in a helper process for the app** (new `iris.stardist_worker`): the app sends
  the combined image to `python -m iris.stardist_worker` (started on first use, restarted if it
  stops, ended when the app closes; log: `iris_stardist_worker.log` in the temp folder) and gets
  the outlines back, identical to running StarDist in the app (472 / 248 on the example). Training
  from the Training tab runs there too, with its progress shown. The command line is unchanged.
- **Fixed DEF-006 (Linux without a GPU: seconds per redraw).** With TensorFlow out of the window's
  process, Mesa's llvmpipe no longer crashes, so `iris gui` no longer forces softpipe: a redraw
  took 49 ms instead of 2,813 ms in a test on the example image.
- **Windows "Not Responding" after typing the ICP8 range.** The freeze came with the session's
  first segmentation, run in a background thread of the app's process (TensorFlow's libraries
  loading next to the window's thread; 0% CPU). TensorFlow no longer loads in that process. Not
  yet confirmed on Windows: see DEF-007 in the test plan.
- **The app exits promptly.** After the window closes, IRIS stops the helper process, flushes its
  logs and ends at once, instead of Python's own shutdown, which could stall after TensorFlow or
  an error.
- **The window fits the screen.** It opens at 1500 x 950 or smaller on a smaller screen (centred,
  maximized when below 1100 x 650), and brings itself back inside the screen when a tab or image
  makes it grow (Windows' `setGeometry` warnings came from a window larger than a laptop screen at
  125-150% scaling). It needs about 870 px across: the Show bar and the Settings rows scroll
  sideways when narrower, the side panel widens to the Settings rows when there is room, the
  image list cuts long names (the full path is its tooltip), and the help line wraps.
- Tests: `tests/test_worker.py` (the helper's requests, errors and restart; StarDist routed to it;
  training from the app through it; the window on a small screen; with IRIS_SLOW_TESTS, a real
  StarDist prediction through the helper equal to the one in-process).

## 5.2.0 — 2026-11-25
Earlier runs kept, and settings files and StarDist models shared between workspaces.

- **Earlier runs are kept.** Before a run writes an image's new outputs, its current outputs move
  to `previous/` in the image's folder, and what was in `previous/` is zipped into
  `previous_runs/<date_time>.zip` (named after the run that made it; checked before the files are
  removed). Corrected masks are never moved. The database and run logs point at the new places
  (an archived output points at its zip; `iris report` and `iris compare` treat it as not
  available). A batch change moves `previous/` and `previous_runs/` with the image.
- **Settings files**: `iris settings export FILE [--with-images]` writes the whole iris.yaml
  (comments kept, a line saying where it came from; batch settings included; single-image settings
  only on request). `iris settings import FILE [--with-batches] [--with-images]` makes a file the
  workspace's settings, after saving the old iris.yaml in `iris-data/settings_backups/`; the
  workspace keeps its own batch and image settings unless asked. Both say when the settings name
  a trained model the other workspace does not have. App: Images > More > Export / Import
  settings file...
- **Settings with their model**: `iris settings export FILE.zip --with-model` (the app offers it)
  puts the settings and the trained StarDist version they use in one file; importing it adds the
  model as the next version of the other workspace (whatever number that is) and points the
  settings at it. A plain settings file naming a trained model the workspace does not have leaves
  the workspace's model as it is (with a note), and any change of the model in use is reported.
- **Fixed: trained models are found from any folder.** iris.yaml names a trained version relative
  to the workspace (`iris-data/models/stardist/v2`), but it was looked up relative to the folder
  IRIS was started in, so a run or the app started elsewhere stopped with "unknown StarDist
  model". Model paths now resolve against the workspace (new `iris.modelpath`), and models are
  cached by their full path, so two workspaces' `v1` are not mixed up.
- **StarDist models**: `iris models export VERSION FILE.zip` writes a version's weights,
  thresholds and config with `iris_model.yaml` (origin, scores, parent; TensorBoard logs left
  out). `iris models import FILE [--use] [--note]` adds an IRIS export, or any StarDist model
  folder or zip, as the next version (unsafe zip paths are refused). App: Training tab > Export
  selected version..., Import a model...
- Commands that take an image (`run -i`, `count`, `batch assign|remove`, `settings set|unset|clear
  --image`, `settings show`, `import-counts`) accept a path IRIS has since moved the image from,
  and say clearly when a path is neither.
- Moving never overwrites a file (a clash gets `_2`), and an image's folder is moved file by file,
  subfolders included, so everything that names those files is updated. A run records the moves of
  its images' earlier outputs once, at its end (also after a cancel), and leaves its own run log
  as written. Batch folder names avoid names Windows refuses (CON, NUL, COM1, ...).
- New module `iris.transfer`; tests: `tests/test_transfer.py`, previous runs and zips, the app's
  export and import. Guide: US-32.

## 5.1.0 — 2026-11-25
Raw images and everything IRIS makes from them in two mirrored folders, by staining batch.

- **Workspace layout.** `raw/batches/<batch>/` holds the images as acquired (`raw/unbatched/`:
  no batch); `processed/batches/<batch>/<image>/` holds everything IRIS makes from each image:
  its label images, tables and QC overlay from its latest run, and its corrected masks (now
  `<image>_corrected_<N>.tif`, previously in `iris-data/masks/`). Each run's summaries, run log,
  final config and spot check go to `processed/runs/<date_time>/`; comparison runs (`iris run
  --settings`) to `processed/comparisons/<name>/`; reports to `processed/reports/<date_time>/`.
  `output.directory` in a workspace's iris.yaml is no longer used for its own runs.
- **Files follow batches.** Assigning, changing or removing an image's batch, and renaming or
  deleting a batch, move its raw file and its `processed/` folder (new module `iris.layout`,
  `Workspace.organize`). Added images are copied straight into `raw/` (`iris add --to` is gone);
  images dropped anywhere else in the folder move into `raw/unbatched/` at the next scan; ignored
  images stay where they are. Folders left empty are removed. Each move updates the database,
  the image's entry under `images:` in iris.yaml and the run logs that name the file, and is
  listed in `iris-data/moves.csv`; commands and runs accept an image's old path
  (`Workspace.current_path`, `sha_of`). A file that cannot be moved (open elsewhere on Windows)
  stays and is moved next time.
- **Older workspaces are reorganized automatically** the first time 5.1 opens them: images from
  anywhere in the folder, run outputs from the flat output folder, run-level files into one
  folder per run, corrected masks from `iris-data/masks/`. IRIS never moves a file from
  outside the workspace: a copied workspace whose run logs still name the original folder's files
  uses (and points its run logs at) its own copies.
- **Reports**: a workspace report compares "IRIS" (each image's latest result across the
  workspace's runs) and each comparison run with the manual counts. `iris report` and `iris
  compare` find each image's files through the run log (older flat run folders still work).
  Each image's folder keeps only its latest outputs: to compare two settings image by image, make
  one of them a comparison run.
- `.gitignore` excludes `raw/`, `processed/` and `.irisignore`.
- Tests: batch folders following assign / rename / delete and hand moves; adding images into
  `raw/`; a 5.0-style workspace reorganized on opening; a copied 5.0 workspace takes nothing from
  the original. Guide: US-31 (where files live).

## 5.0.0 — 2026-11-25
Every setting in iris.yaml, images left out with .irisignore, and every run in a workspace.
Major version: `iris run` / `run_pipeline` no longer run a settings file on its own, and the
database layout changes (an older IRIS cannot open a workspace once 5.0 has used it).

- **All settings in iris.yaml.** Batch and single-image settings move from the database into
  the workspace's iris.yaml, under `batches:` (each batch's note and values) and `images:` (each
  image's reason, who saved it and when, and its values), after the workspace's own sections.
  The app's Settings tab (Save to workspace / batch / this image), `iris settings set|unset|clear`,
  renaming and deleting batches, and tuning all write there, keeping the file's comments. An
  image's entry follows the file when it is moved or renamed inside the workspace. The database
  keeps which image is in which batch.
- **Upgrading a 4.3 / 4.4 workspace:** opening it copies its batch and image settings (and batch
  notes) from the database into iris.yaml, then backs up and upgrades the database (migration
  0004 removes the `level_settings` table and `batches.note`). 4.2's workspace-wide settings in
  the database still move into iris.yaml as before.
- **`input.images` is gone.** A workspace is every image in its folder and subfolders, except
  those listed in **`.irisignore`** (gitignore-like: paths, `folder/`, `*_bad.tif`, `!path`).
  New: `iris ignore PATH...` (no path: list what is ignored), `iris unignore PATH...`, and in
  the app More > **Ignore selected images** / **Stop ignoring selected images** with the table
  filter **ignored images (N)**. Ignored images keep their counts and masks but are not run,
  counted in the spot check, tuned, trained on or reported; `iris run -i` refuses them. An old
  iris.yaml's `input.images` is removed when the workspace is opened, and if it listed only
  some images, the others are written to `.irisignore`. `iris init --from FILE` does not copy
  `input.images` or another workspace's `images:` section.
- **`input.use_workspace_settings` is gone** (ignored with a note): remove a batch's or image's
  entry from iris.yaml instead.
- **Every run happens in a workspace.** `iris run FILE.yaml` and `run_pipeline(FILE)` refuse a
  settings file that is not a workspace's iris.yaml and say how to make one (`iris init FOLDER
  --from FILE`). `iris validate FILE` still checks a settings file on its own. `iris template`
  writes a file to start workspaces from. Comparing methods: `iris run FOLDER --settings
  other.yaml` (a comparison run: that file's settings in place of iris.yaml's own sections,
  outputs in its output folder, no spot check, not recorded as the images' results).
  `examples/other_settings/cellpose.yaml` is used this way.
- Run logs list the run's images (`image_files`); `final_config_*.yaml` no longer does (it is the
  settings applied). `iris report` and `iris compare` read the image list from the run log,
  and still read older run folders.
- `config_template.yaml` is regenerated from `iris template` (it had drifted), and a test keeps
  them the same.
- Tests: the old 4.4 database upgraded into iris.yaml; batches renamed, deleted and moved images
  in iris.yaml; `.irisignore` from the library, the command line and the app; comparison runs.

## 4.4.0 — 2026-11-25
IRIS's own window instead of the full napari window, and adding images into batches.

- **One window** (`iris gui`): the image on the left, drawn by napari's canvas only (no layer
  list, layer controls or napari menus), and four tabs on the right: **Images** (the workspace,
  the image table, runs and More, as before), **Count**, **Fix outlines** and **Settings**
  (Guided mode). A **Show** bar under the image turns each stain on or off and sets brightness;
  each tab shows only its own layers (no IRIS outlines while counting; only the preview in
  Settings). Ctrl+1 to Ctrl+4 switch tabs, Ctrl+Z undoes the last point or outline edit, ◀ ▶ move
  between images. **Tuning and training** open in their own window. Leaving a tab, an image or
  the window with an unsaved count, outline corrections or settings asks first. `iris gui
  --napari` keeps the 4.3 layout (napari with docked panels).
- **Count tab**: click = VRC−, Shift+click = VRC+, right-click removes the nearest point; a drag
  pans instead of adding a point. Undo, Clear, Save count, Continue my last count, and Count
  this image in Fiji instead.
- **Fix outlines tab**: Draw new (drag around a missed nucleus; only background is filled),
  Delete (click), Split (drag a line across joined nuclei), Merge (click two pieces; a small gap
  between them is closed); Undo (30 steps), Save corrected mask. Dragging pans except while
  drawing or splitting. The editing logic is in `gui/editing.py`, without Qt.
- **Adding images**: **Add images** in the app (image files or a folder, searched with its
  subfolders) and `iris add FILES_OR_FOLDERS [--batch NAME | --no-batch] [--to SUBFOLDER]
  [--note TEXT]`. Both ask which batch the images go into, or make a new one (the command
  asks when neither option is given, and refuses when it cannot ask). Images from outside the
  workspace are copied into a subfolder named after the batch; images already in the workspace
  folder are indexed where they are; an image whose content is already in the workspace is not
  copied again but still goes into the chosen batch. IRIS's own outputs (label images,
  `iris-data/`) are skipped. Library: `Workspace.add_images`, `workspace.image_files_in`.
- **Channel names** in the app include their channel number (`DAPI (ch 2)`, `ICP8 (ch 1)`,
  `marker (ch 0)`), so a wrong channel in the settings shows at a glance.
- Tests: `tests/test_window.py` (the editing logic; the window with Qt off-screen: tabs, layer
  visibility, clicking, drawing, saving, asking before leaving, adding images to a batch).

## 4.3.0 — 2026-11-24
One settings file and one database per workspace; the command line and the app do the same
things through the same code.

- **Workspaces** have exactly one settings file, `iris.yaml` (`input.images: []` = every image
  in the folder), and one database, `iris-data/iris.db`. `iris init FOLDER [--from FILE]` or
  the app's **New...** makes one; a 4.2 workspace's workspace-wide settings move from the
  database into iris.yaml (comments are kept when IRIS writes to it: ruamel.yaml). The
  example folder is now a workspace (`examples/iris.yaml`); the Cellpose settings moved to
  `examples/other_settings/cellpose.yaml`.
- **Changed commands** (they take a workspace, default the current folder's, instead of a
  settings file): `run`, `validate`, `status`, `tune`, `train`, `models compare|list`,
  `settings show` (no `-c`), `report` (a workspace: all its runs vs all its counts),
  `fiji show|check` (`-w` instead of `-c`), `count` (IRIS's adjusted view by default,
  `--original`; `--remember` keeps your name). A settings file that is not a workspace's
  iris.yaml still runs on its own with `iris run FILE` (no batch or image settings).
- **New commands**: `init`, `run -i IMG / --out-of-date / --no-spot-check`, `settings unset|clear`,
  `batch rename|delete`, `tune --apply-to workspace|batch:NAME`, `train --use`, `models use`.
  `settings set` now adds to a level instead of replacing it.
- **Up to date or not**: each result records a fingerprint of the settings it used (migration
  0003); `iris status` and the app say whether each image is up to date, out of date (its
  iris.yaml, batch, own settings or model changed since) or not run.
- **App**: one IRIS panel with the workspace (Open... / New..., recent workspaces), the image
  table (with state and a filter), **Run selected / out-of-date / all** (with progress, cancel
  and the spot check), a banner with **Run this image**, and a **Manual | Guided** switch that
  shows one set of outlines at a time and asks before dropping unsaved Guided changes. Manual
  mode: Count in Fiji, Count here with VRC− / VRC+ buttons, outline tools (New nucleus, Paint,
  Pick, Erase, Fill, brush size) with instructions, Save corrected mask. Guided mode: plain-word
  tooltips, an explanation of each Save-to level, a warning when a more specific level still
  wins, Clear this image's own settings. More: batches (rename, delete), import counts, report,
  Fiji location, your name (asked once, can be remembered), edit iris.yaml, rescan.
  Tuning: Apply the best settings to the workspace or a batch. Training: Use selected version /
  standard model, with the version in use marked.
- **Shared code** for both: `counting` (Fiji and click counts), `Workspace.save_effective`,
  `update_level`, `use_model`, `report`, `import_count`, `fiji`, `fiji.set_default`,
  `runner.run_workspace`. `docs/gui.md` lists the command and function behind every button.
- Fixes: two runs in the same second no longer overwrite each other's run log; a workspace's
  relative Fiji path works in the app too; the spot check shows each image with its own
  settings; tests no longer write to the real user settings file; report plots no longer switch
  matplotlib's global backend (safe from the app); commands work from any folder inside a
  workspace; `iris run` looks for Fiji only when the spot check needs it, and runs the spot
  check only on a whole workspace (as the app's Run all); spot-check counts are recorded even
  when the outputs are outside the folder.
- Offline bundles: the installers keep a StarDist model already in the user's cache instead of
  failing to copy over it; the Windows bundle ships the environment as `iris-env.tar` with
  `pixi-unpack.exe` (a self-extracting PowerShell script of 1.4 GiB ran out of memory);
  pixi-pack and pixi-unpack are pinned to 0.7.12.
- Windows: a second launch of the app now reliably brings the open window forward (the
  running app reads the request asynchronously; the second launch waits until it is read).
- Results from before 4.3 have no settings fingerprint, so they show as out of date until run
  again; with an invalid iris.yaml the state is "unknown".
- New: `docs/guide/`, a user guide organised by the test plan's user stories; GitHub issue
  template for defects and a pull-request checklist; `CITATION.cff`; a development-status
  notice; `.gitignore` keeps lab images, counts, results and `iris-data/` out of git everywhere.

## 4.2.0 — 2026-11-24
- **Settings levels** (`levels.py`): settings file → workspace → staining batch → image, most
  specific wins. Levels may change recovery, segmentation thresholds, fragments, measurement,
  filters and `exclude_regions`, never the model; an image's own settings need a reason.
  `iris batch assign|remove|list`, `iris settings set|show`. Run, spot check, tuning and
  training use each image's effective settings (`input.use_workspace_settings`, default on).
  New summary columns `settings`, `overridden`, `settings_reason`.
- **Database migration 0002**: `batches`, `image_batches`, `level_settings`. Workspaces from
  4.1.0 are backed up and upgraded when opened.
- **Guided mode panel**: the open image's settings in five steps (recovery, segmentation,
  fragments, filters, infection call) with live outlines and counts. Segmentation reruns only
  when a setting it depends on changes; filter and infection changes show in well under a
  second. Each value shows its level; Save stores only what differs from the level above.
- **Workspace panel**: batch and own-settings columns, multi-select, "Set batch".
- `iris gui` sets `GALLIUM_DRIVER=softpipe` on Linux (Mesa llvmpipe crashes next to TensorFlow
  on machines without a GPU).
- Verified on the day-79 image: 472 / 248 unchanged with no levels; a batch `min_area` and an
  image `vrc_weight` apply and are recorded.

## 4.1.0 — 2026-11-24
- **Database on SQLModel + Alembic** (`db.py`, `migrations/`): the workspace tables are SQLModel
  classes, upgraded by Alembic migrations shipped in the package. Opening a workspace compares
  the IRIS version that last wrote it with this one; if older, the database is first copied to
  `iris-data/backups/iris_v<version>_<date>_<time>.db`, then upgraded; if newer, IRIS refuses.
  Databases from 4.0.0 are recognised and upgraded. The CLI and the app say when this happened.
  `pixi run db-revision "..."` writes a migration; a test checks tables and migrations agree.
- **Offline bundles** (`packaging/`, `pixi run bundle <platform>`): one zip per system with the
  whole environment (pixi-pack, IRIS injected as a wheel), the StarDist model and installers
  (`Install iris.bat`, `Install iris.command`, `install.sh`) that unpack into the user folder,
  make an `iris` launcher and the desktop icon. Everything except Fiji. The Linux bundle was
  built, installed without pixi or a cached model, and reproduced 472 / 248.
- **CI** (`.github/workflows/bundle.yml`): on a `v*` tag, each system builds and test-installs its
  bundle and attaches it to the GitHub Release.
- Desktop icons from a bundle install run its `iris` launcher (`IRIS_LAUNCHER`).
- New dependencies: sqlmodel 0.0.50 (pinned: pre-1.0), alembic.

## 4.0.0 — 2026-11-23
Breaking: the in-process Fiji bridge is gone. Old settings files still load.

- **Removed**: tuning in Fiji windows (`interactive` section), pyimagej and Java. Fiji is now
  started as its own program and brings its own Java, so this works on macOS too. An old
  `interactive` section is ignored with a note; `interactive.fiji` is used as the new
  `validation.fiji`. `iris fiji check --start` and the automatic Fiji download are gone.
- **Counting in Fiji** (`fijicount.py`, `assets/fiji_count.groovy`): `iris count IMAGE...`, the
  spot check and the app open images in Fiji with the Multi-point tool; "Done counting" shows the
  totals and asks whether to import them. Points are saved every second; if Fiji is closed first,
  IRIS asks whether to keep them. One Fiji serves a whole spot check.
- **Workspaces** (`workspace.py`): `iris-data/iris.db` (SQLite) indexes images (by content),
  runs, manual counts, edited masks, model versions and tuning; paths relative to the folder.
  `iris status FOLDER`; `iris import-counts -w`; `iris report -m iris-data/iris.db`; the
  spot check's `previous_counts` also accepts iris.db.
- **Tuning** (`tune.py`, `iris tune`): random search over the VRC weight, StarDist threshold,
  fragment merging and focus / circularity / border filters, scored against edited masks
  (`evaluate.py`). Segmentation is rerun only when its settings change. Best settings written as
  a complete settings file; all trials stored.
- **Training** (`train.py`, `iris train`, `iris models list|compare`): fine-tune StarDist on
  edited masks into new versions (`iris-data/models/stardist/vN`, never overwritten), each with
  its training images and validation scores against the starting model. Cellpose training is
  implemented but untested. New setting `segmentation.cellpose_model`.
- **napari plugin** (`napari.yaml`, `gui/panels.py`): Workspace (status table, filters,
  per-image summary with plots, open with edited or program mask and last count, count in Fiji or
  by clicking, save counts and edited masks), Tuning and Training panels. `iris gui` accepts a
  workspace folder or a settings file and docks them.
- Manual counts gain a `tool` column (fiji, napari, cell-counter, multipoint-csv, typed).
- `pipeline.segment_stage` / `finish_stage` split the slow and fast parts of `process_image`.
- Docs: `docs/gui.md` shortened.

## 3.2.0 — 2026-11-23
Desktop app (early version).

- **`iris gui [CONFIG]`**: opens an image in napari with its channels (additive colours,
  percentile contrast), the counted-nuclei mask from the last run as editable outlines, and the
  excluded nuclei (hidden). Default: the day-79 example. One app per user: a second launch brings
  the open window forward; a crashed app does not block the next start.
- **`iris desktop-icon [--remove]`**: desktop icon that runs `iris gui` (Linux `.desktop` in the
  applications menu and on the desktop; Windows `.lnk` on the desktop and in the Start menu;
  macOS `iris.app` on the desktop). Old IRIS icons are removed first; files IRIS did not make
  are never touched. From a pixi environment the icon runs `pixi run --frozen ... iris gui`.
- **pixi**: new `gui` feature (napari 0.10, PyQt6) in both environments; solves on Linux,
  Windows and Apple-silicon macOS. pip: `pip install -e ".[gui]"`.
- **Docs**: `docs/gui.md` (layout, next steps, useful napari plugins) for whoever builds the app.
- 9 new tests (66 in total); the napari window itself is not opened in CI (no OpenGL there).

## 3.1.0 — 2026-11-23
Windows and Mac support.

- **Platforms**: `pixi.toml` now targets `linux-64`, `win-64` and `osx-arm64` (Apple silicon).
  On Windows, TensorFlow 2.21 and StarDist 0.9.2 come from PyPI (conda-forge's Windows builds are
  years old); everything else comes from conda-forge on every system. Both environments solve on
  all three platforms. Intel Macs and Windows on ARM remain unsupported (no TensorFlow 2.21).
- **pip**: `requirements.txt` installs `tensorflow` on Mac and `tensorflow-cpu` elsewhere.
- **Fiji search**: Windows and Mac launcher names (`fiji-windows-x64`, `ImageJ-win64`,
  `fiji-macos-arm64`, `ImageJ-macosx`, ...) and per-OS install folders (`C:\Fiji.app`,
  `%LOCALAPPDATA%`, Desktop, Downloads, `/Applications/Fiji.app`, and `Fiji` as well as
  `Fiji.app`). Launchers inside `Fiji.app/Contents/MacOS/` and `.bat` wrappers are followed.
  Settings live in `%APPDATA%\iris\settings.yaml` on Windows. Java is found as
  `java.exe` under `JAVA_HOME`.
- **Fix**: a missing Windows path in `interactive.fiji` (e.g. `C:\Fiji.app`) was taken as a
  Maven download coordinate; it is now reported as not found.
- **macOS**: `iris run` stops at once with an explanation when tuning is on, or when the spot
  check would need new counts (pyimagej cannot open Fiji windows from a command-line program on
  macOS). A spot check whose sample is covered by `previous_counts` (e.g. from
  `iris import-counts`) runs normally.
- **Fix (Windows)**: all text files are read and written as UTF-8; `report.md` with "VRC−" and
  configs with non-ASCII comments no longer fail. Console output never fails on symbols.
- **Settings files**: invalid YAML gives a readable error, with a hint when Windows backslashes
  inside double quotes are the cause.
- **CI**: tests on Ubuntu, Windows and macOS; lint on Ubuntu. Tests use a stand-in for Fiji
  everywhere, so the spot-check tests also run on the macOS runner.
- **Fix**: the run log file is closed when a run ends (Windows cannot move or delete an open
  file; matters for a GUI that runs several times in one session).
- `.gitattributes`: LF line endings in the repo on every OS; TIFF/PNG/ZIP marked binary.
- 8 new tests (57 in total).
- License holder: Shane Buckley (MIT); author in package metadata; README acknowledgements.

## 3.0.2 — 2026-11-23
- `.envrc` for direnv: activates the default pixi environment on `cd` and reloads when
  `pixi.lock` changes (`direnv allow` once). `.direnv/` ignored by git.

## 3.0.1 — 2026-11-23
- Documentation: the name IRIS stands for **Image Reasoning and Interpretation System**; stated in the README,
  docs, contributor guide, `iris --help`, the settings template, report headers and package metadata.

## 3.0.0 — 2026-11-23
Breaking: code layout and library interface (settings files and existing outputs still work).

- **Library + thin CLI.** `cli.py` split into modules (`config`, `io`, `segment`, `geometry`,
  `measure`, `filters`, `qc`, `pipeline`, `counts`, `importers`, `report`, `compare`, `fiji`,
  `tuning`, `spotcheck`, `runner`, `runlog`, `errors`). Public interface in `iris`:
  `load_config`, `process_image`, `process_file`, `run_batch`, `run_pipeline` (with `progress`,
  `cancel`, `decide` callbacks), `Result`, `RunResult`, `IrisError`, `ConfigError`, `Cancelled`.
  Library code never prints or exits. See `docs/architecture.md`.
- **`iris import-counts`**: counts made in plain Fiji (Cell Counter XML, Multi-point CSV with
  optional `--pixel-size`, typed totals) into a manual_counts CSV; `--by` records the counter;
  re-importing replaces. Manual counts gain `counted_by` and `origin` columns (old files still load).
- **`iris report`**: several runs and manual counts across all images: program vs manual (bias,
  limits of agreement, % VRC+, missed / merged / extra, per-nucleus VRC+ agreement), methods vs
  each other, counters vs each other, plots and `report.md`.
- **QC**: new `qc` settings; `image_summary` gains `qc_flags`, count ranges
  (`n_nuclei_low/high`, `n_infected_low/high`), saturation, VRC background and sharpness.
- **Help text** rewritten: short overview, one-line command summaries, details and examples per
  command.
- **Repo**: ruff lint/format settings, GitHub Actions CI (pixi), `pixi run test|lint|format`,
  `CONTRIBUTING.md`, `LICENSE` (MIT, holder to fill in), `docs/output_columns.md` kept in sync by a
  test, tests split by area (49).
- Run log: logging from every module goes to `run_*.log`; `iris compare` no longer exits on a
  missing file (raises `IrisError`).

## 2.9.0 — 2026-11-23
- `iris fiji` is now a command group:
  - `iris fiji set PATH [--force]` — checks a Fiji installation (folder or launcher) and saves it
    as the user default in `~/.config/iris/settings.yaml`; refuses invalid or failing installs.
  - `iris fiji check [-c config] [--start]` — validates the Fiji that would be used (layout,
    ImageJ version, launcher, plugins, Java version, pyimagej); `--start` launches it headless.
    Exit status 1 on failure.
  - `iris fiji show [-c config]` (also plain `iris fiji`) and `iris fiji unset`.
- The saved default is part of the search order (after config and environment variables, before
  PATH and common folders); a saved folder that no longer exists is skipped with a note.
- Tests: set / unset / check / precedence / Java parsing — 30 tests.

## 2.8.0 — 2026-11-23
- IRIS finds an installed Fiji automatically: `interactive.fiji` (now optional), then
  `$IRIS_FIJI` / `$FIJI_HOME`, launchers on PATH (symlinks and wrapper scripts followed),
  common install folders, else download. A bad `interactive.fiji` path fails before processing.
- New `iris fiji [config]`: shows which Fiji would be used, how it was found, and the Java version.
- Run log records the Fiji used (`fiji:` with endpoint and how it was found).
- `pixi.toml`: commented `[activation.env] IRIS_FIJI` for a lab-wide Fiji location.
- Tests: Fiji resolution (config, env var, PATH symlink, wrapper script, fallback, command) — 24 tests.

## 2.7.0 — 2026-11-23
- Renamed to **IRIS** and packaged: `pyproject.toml` installs an `iris` command
  (`iris template | validate | run | compare`, `iris --version`; also `python -m iris`).
- Code moved to `src/iris/` (`cli.py`, `compare.py`). The comparison tool is now `iris compare`.
- pixi installs IRIS in editable mode in every environment; tasks `segment` / `compare` replaced
  by the `iris` command (`pixi run iris ...` or `pixi shell`).
- Run log records `tool: iris` and `version` (was `script_version`); logger name `iris`.
- Tests: `iris --version`, installed command, `iris compare` (18 tests).

## Packaging update to 2.6.0 — 2026-11-23 (program unchanged)
- `pixi.toml` with `default` (StarDist, TensorFlow CPU) and `cellpose` (Cellpose 4, PyTorch CPU)
  environments, both with Fiji support (Java 21); tasks `segment`, `compare`, `test`.
- `examples/hippoc_d79_cellpose.yaml` and a run-comparison script for StarDist vs Cellpose.
- `environment.yml` now uses Java 21.

## 2.6.0 — 2026-11-20
- Optional fragment merging (`segmentation.fragment_merge: "off" | shape | shape_vrc`, `fragments`
  section): rejoins small or irregular pieces to a neighbour when the merged object is convex,
  ellipse-shaped and normal-sized; `shape_vrc` also requires ICP8 across the junction.
  Merges logged to `<image>_merges.csv`. Default off.
- Fiji tuning step 3 offers the fragment-merge mode.
- A bare `off` in YAML is accepted (YAML reads it as false).

## 2.5.0 — 2026-11-19
- Border nuclei with minimal clipping can be kept (`filters.border_max_missing`). Missing fraction
  is estimated from an ellipse fit to the uncut outline and the cut-edge length; shape
  (`border_max_fit_error`) and size (`border_area_percentiles`) checks guard against slivers.
- Clipping estimates added to the per-nucleus tables; Fiji tuning step 4 has the cutoff.

## 2.4.0 — 2026-11-19
- Final filters: focus (relative to the image's median nucleus, computed on the combined
  channel), circularity, min / max area, image border. Excluded nuclei written with reasons.
- Fiji tuning gains a filters step (now five steps).

## 2.3.0 — 2026-11-19
- StarDist segmentation method; `merge` switch; small DAPI bodies reported separately;
  `input.exclude_regions` to blank burned-in annotations.

## 2.2.0
- Infected / uninfected split in spot-check overview, comparison and per-image summary.

## 2.1.0
- Manual spot check in Fiji: random subset, overview, Cancel / Save counts / Run all,
  reuse of earlier counts by file hash.

## 2.0.0
- Typer CLI, YAML configuration validated with pydantic, Fiji tuning via pyimagej, run logs.
