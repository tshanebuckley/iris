# Roadmap

What is planned and in which order, and why. Decided on 2026-12-23; change this page when the plan
changes.

## What recap is

The counting uses known methods. What recap worked out is the **review workflow**: how a person, an
algorithm and an AI assistant share one piece of work without losing track of what is trusted.

| Rule | Meaning |
|---|---|
| One decision at a time | Each mask is its own step with its own Accept, in a fixed order |
| Nothing counts until a person accepts it | The algorithm and the assistant only make drafts |
| A person's check ends the question | What a human validated is not run again |
| Lock, hand over, review | The assistant works on a locked image, hands the step over with what it is unsure of; the person clears, corrects or sends back each doubt |
| Keep every version | The automatic, the assistant's and the person's results side by side |
| Never guess what the person knows | The stains are chosen, not inferred |
| Library first | Every capability is a library function and a command before it is a button, a notebook cell or an assistant's tool |

These rules do not depend on nuclei, ICP8 or two dimensions. New work keeps them.

## Order

| When | What | Why this order |
|---|---|---|
| **First** | Finish 2D: run this version on lab images, validate the stage and cell-type calls against a person's, tune the cut-offs of the regions to check | It is what makes recap's numbers trustworthy for its job; it needs lab time, not features |
| **Now** | Rust with PyO3, for measured hot spots | Speed where Python loops are the limit, without changing what recap is |
| **Later** | 3D | It reaches into the code 2D depends on; it waits until 2D is stable and the review workflow has been used for real |

## Rust (PyO3): now

**Not a rewrite.** recap stands on Python-only pieces (napari, StarDist, marimo, modules that people
and assistants write in Python), and most heavy work already runs in compiled code (NumPy, SciPy,
scikit-image, TensorFlow). Rust cannot speed up StarDist.

**How it is built in** (`rust/recap-fast`, `src/recap/fast.py`): an optional package, `recap-fast`.
Each compiled step has a plain twin and gives exactly what it gives, value for value; recap uses
the compiled one when the package is installed and the plain one when it is not (or with
`RECAP_FAST=0`). recap itself stays a pure Python package, installed as before.

**The profile** (2026-12-23; `recap run` on one 2048 px image with 250 nuclei, classical
segmentation, 15 s in all; not yet on a lab image, and not with StarDist, whose own time Rust cannot
change):

| Where | Time | Rust? |
|---|---|---|
| Starting Python, imports, loading modules, the database | about 4 s | No. Done in Python: an unused plugin and scipy's statistics are no longer loaded (0.7 s less), and earlier runs' logs are read ten times faster |
| Watershed seeds: `h_maxima` (grayscale reconstruction) | 2.8 s | **Done**: 0.12 s, identical seeds |
| Distance transform of the classical segmentation | 0.6 s | **Done**: 0.16 s, bit for bit the same |
| Rest of the classical segmentation (watershed, smoothing, closing) | 1.2 s | Already compiled code |
| QC picture (PNG encoding 0.85 s) | 1.8 s | No. Done in Python: compression level 3, the same pixels, 0.7 s less |
| Measuring the nuclei: `object_features`, puncta, VRCs | 0.8 s (1.2 s after an edit in the app) | No: profiled, and the time is Gaussian filters in compiled library code, not the loop over nuclei. Those that depend on the image alone are now kept between edits (`recap.memo`): 0.8 s to 0.45 s after an edit |
| Editing tools (draw, erase, split, merge, move) | 15 to 150 ms each | No: fast enough, and the time is in compiled library code |

| Step | State |
|---|---|
| 1. The package, the fallback, the tests that compare the two, a workflow that builds the wheel on Windows, Linux and Mac | Done (0.1.0) |
| 2. `h_maxima` | Done: the whole run above 11.6 s to 9.1 s; table and label image byte for byte the same |
| 3. The distance transform | Done (0.2.0): 0.6 s to 0.16 s per call, used by the segmentation, the measurements, the notebooks' outlines and the editing tools |
| 4. Profile on a lab image with StarDist | Next. On the example image nothing else is a Python loop worth compiling |
| 5. Put the wheel into the offline bundles and recap Setup, so lab computers get it | Done in the bundle build (it warns and goes on without the wheel if it cannot be built). Not yet seen on GitHub's runners: the next release candidate is its first test |

Rules: profile before writing; a compiled step must give the same values as its plain twin (a test
compares them), and the plain one stays; no step is compiled whose arithmetic cannot be matched
exactly (smoothing filters, for one).

## 3D: later

| Part | Where it belongs |
|---|---|
| 3D fluorescence (Z-stacks, then 3D segmentation) | Inside recap. A large change: masks, drawing tools, measurements and pictures all assume a flat image today |
| Alignment of 3D stainings to dMRI, and analyses in dMRI space | At arm's length: a separate app, or a recap module that wraps an existing registration tool (ANTs, elastix). Open. Either way it reuses the review workflow (a person checks the alignment) |

A staged path: Z-stacks (view, segment per slice or in 3D); then registration as a module with a
review step; then analyses in dMRI space. Each stage is useful by itself.

**To answer before starting:**

- What the 3D stainings are (cleared tissue on a light-sheet microscope, confocal Z-stacks, serial
  sections rebuilt into a volume), and how large one volume is.
- What the alignment is for (stain intensity per tract or region, cell counts in dMRI space, an
  overlay to look at).
