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

1. **Profile a full run first** on a lab-sized image; nothing below is decided before that.
2. Candidates, to confirm by the profile: measuring the nuclei's table again (about 1.2 s on a
   2048 px image with 250 nuclei, measured 2026-12-22), the handling of overlapping nuclei, the
   mask editing operations (merge, split).
3. Each piece is a small function with tests, behind the same Python function as now: the Rust
   version must give the same numbers, and the Python one stays as the fallback.
4. Cost to plan for: compiled wheels for Windows, Linux and Mac in the installers, and a Rust
   toolchain in the build and in CI.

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
