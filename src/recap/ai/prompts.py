"""The requests a person can make of the assistant with one button (the app's Ask the assistant
menu), and the same as prompts of recap's MCP server (in Claude: + > recap).

Each is a sentence that says what is wanted, names the tools that do it and the skill to read
first, so the assistant starts on the right path instead of exploring. Those ending in "..." ask
the person for the rest of the sentence ("an analysis that ...").
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Prompt:
    key: str
    button: str  # the menu entry in the app
    tip: str
    template: str  # {image}, {workspace}, {what}
    ask: str = ""  # the question for the rest of the sentence ("": nothing to ask)
    example: str = ""  # shown in the empty box
    skill: str = ""  # recap's skill for it (read_skill)
    image: bool = False  # it is about the open image


PROMPTS: tuple[Prompt, ...] = (
    Prompt(
        "masks", "Make this image's masks",
        "The assistant makes the masks step by step; you accept each step here",
        "",  # (recap.agentwork.prompt_for: it names the steps still to do)
        skill="make-masks", image=True,
    ),
    Prompt(
        "check", "Check this image's masks",
        "The assistant looks at the masks and says which nuclei look wrong; it changes nothing",
        "Use recap to check the masks of the image {image} in the workspace {workspace}, changing nothing: read the "
        "skill make-masks (read_skill), call list_nuclei and snapshot (the whole image, then regions that look "
        "doubtful), and tell me which nuclei look wrong (merged, split, missed, wrongly ICP8+ or ICP8-) by their ids, "
        "with a snapshot of each place.",
        skill="make-masks", image=True,
    ),
    Prompt(
        "explain", "Explain this image's results",
        "What the numbers of this image mean, and what to look at",
        "Use recap to explain the results of the image {image} in the workspace {workspace}: call image_summary, "
        "image_statistics and nucleus_statistics, say in plain words what the numbers mean and what looks unusual "
        "(QC flags, automatic against corrected masks), and take a snapshot that shows it.",
        skill="recap-basics", image=True,
    ),
    Prompt(
        "snapshot", "A picture of...",
        "The assistant takes a snapshot of this image (a PNG in the workspace's snapshots folder)",
        "Use recap to take a snapshot of the image {image} in the workspace {workspace} that shows {what}: call "
        "snapshot_options for what can be switched on, then snapshot, and tell me the file's name.",
        ask="What should the picture show?", example="only the ICP8 channel with the nuclei outlined, top left quarter",
        image=True,
    ),
    Prompt(
        "analysis", "An analysis that...",
        "The assistant writes a new analysis (a measurement of each image) as part of a module",
        "Use recap to give me an analysis that {what}, in the workspace {workspace}. Read the skill write-a-module "
        "first (read_skill), look at what exists (list_modules, describe_analyses), then add it as an analysis of a "
        "module (create_module_draft or edit_module, write_draft_file, test_draft). When its tests pass, run it"
        "{on_image} (run_analysis) and show me its numbers.",
        ask="What should the analysis measure?",
        example="counts the ICP8+ nuclei within 50 px of a vimentin-positive area",
        skill="write-a-module",
    ),
    Prompt(
        "module", "A module that...",
        "The assistant writes a new module: another way to segment or count, with its own settings",
        "Use recap to add a module that {what}, in the workspace {workspace}. Read the skill write-a-module first "
        "(read_skill) and one existing module as a pattern (read_module_file), then create_module_draft, "
        "write_draft_file and test_draft until its tests pass, and tell me what it adds and how I use it.",
        ask="What should the module do?", example="segments nuclei with a watershed on DAPI for dense cultures",
        skill="write-a-module",
    ),
    Prompt(
        "step", "A mask step that...",
        "The assistant adds a step to the masks (like VRC or the marker mask) through a module",
        "Use recap to add a step to the masks that {what}, in the workspace {workspace}. Read the skill "
        "write-a-module first (read_skill): a step is a function of a module (@MODULE.step, with after= or before= "
        "for its place and needs= for the masks it is made from). Write it with create_module_draft or edit_module, "
        "write_draft_file and test_draft, then tell me where it appears in recap's Masks step.",
        ask="What should the new mask be?", example="marks the nucleoli inside each nucleus from the DAPI channel",
        skill="write-a-module",
    ),
    Prompt(
        "notebook", "A plot or table that...",
        "The assistant writes or changes a results notebook (marimo)",
        "Use recap to make a notebook that {what}, in the workspace {workspace}. Read the skill write-a-notebook "
        "first (read_skill), look at the data (data_dictionary, list_notebooks, read_notebook), then write_notebook "
        "(recap runs it before saving), open it for me with open_notebook (as a report, the code hidden) and "
        "tell me its name.",
        ask="What should the plot or table show?", example="shows % ICP8+ by viral strain as a box plot",
        skill="write-a-notebook",
    ),
)  # fmt: skip
BY_KEY = {p.key: p for p in PROMPTS}


def text(key: str, ws, sha: str | None = None, what: str = "") -> str:
    """The request as one paragraph, for the open image (sha) where it is about one."""
    from recap import agentwork
    from recap.errors import RecapError

    p = BY_KEY.get(key)
    if p is None:
        raise RecapError(f"No request named {key}: one of {', '.join(BY_KEY)}.")
    if p.image and sha is None:
        raise RecapError("Open an image first: this request is about one image.")
    what = " ".join(str(what).replace('"', "'").split()).rstrip(".")  # (one line, no double quotes: see prompt_for)
    if p.ask and not what:
        raise RecapError(f"{p.ask} (the rest of: {p.button})")
    if key == "masks":
        return agentwork.prompt_for(ws, sha)
    image = agentwork._name(ws, sha) if sha else ""
    on_image = f" on the image {image}" if image else " on one image"
    return p.template.format(image=image, workspace=Path(ws.root).name, what=what, on_image=on_image)
