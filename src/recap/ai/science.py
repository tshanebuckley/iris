"""General science skills for the assistant: statistics, plots, experimental design, microscopy
image analysis, scientific writing.

They come from Scientific Agent Skills by K-Dense Inc. (MIT;
https://github.com/K-Dense-AI/scientific-agent-skills). recap carries the ones that bear on its
work (science_skills/, see its NOTICE.md) and fetches the whole collection on request into the
user's settings folder (fetch()). Either way they are read through recap's tool read_skill, as
science-<name>; recap never runs their scripts.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from recap.errors import RecapError

REPO = "K-Dense-AI/scientific-agent-skills"
COMMIT = "e4e38c16181e688f379e7fbe287a9fae882b447d"  # the commit recap's own copies were taken from
URL = f"https://github.com/{REPO}/archive/{COMMIT}.zip"
BUNDLED = Path(__file__).with_name("science_skills")
PREFIX = "science-"
MAX_FILE = 300_000  # characters of a skill's file given to an assistant at once


def fetched_dir() -> Path:
    """Where the whole collection goes when it is fetched: science-skills/ in recap's settings folder."""
    from recap.usersettings import settings_path

    return settings_path().parent / "science-skills"


def folders() -> dict[str, Path]:
    """{skill name: its folder}: recap's own copies, and those of the whole collection where it was
    fetched (a fetched skill takes the place of recap's copy of the same name)."""
    out: dict[str, Path] = {}
    for base in (BUNDLED, fetched_dir() / "skills"):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if (d / "SKILL.md").is_file():
                    out[d.name] = d
    return out


def bundled() -> list[str]:
    return sorted(d.name for d in BUNDLED.iterdir() if (d / "SKILL.md").is_file()) if BUNDLED.is_dir() else []


def is_fetched() -> bool:
    return (fetched_dir() / "skills").is_dir()


def description(folder: Path) -> str:
    for line in (folder / "SKILL.md").read_text(encoding="utf-8").splitlines()[:40]:
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return ""


def read(name: str, file: str = "") -> str:
    """A science skill's text (its SKILL.md), or one of its other text files (file: e.g.
    "references/test_selection.md", as the skill names it)."""
    found = folders()
    key = name.strip().lower().removeprefix(PREFIX)
    if key not in found:
        raise RecapError(f"No science skill named {name}. There are: {', '.join(PREFIX + n for n in found)}.")
    folder = found[key].resolve()
    target = (folder / (file.strip() or "SKILL.md")).resolve()
    if folder not in target.parents or not target.is_file():
        listed = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
        raise RecapError(f"{PREFIX}{key} has no file {file!r}. It has: {', '.join(listed[:60])}.")
    try:
        text = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise RecapError(f"{file} of {PREFIX}{key} is not a text file.") from None
    more = f"\n\n[cut after {MAX_FILE} characters of {len(text)}]" if len(text) > MAX_FILE else ""
    return text[:MAX_FILE] + more


def _download(url: str, dest: Path) -> None:
    import urllib.request

    with urllib.request.urlopen(url, timeout=120) as r, dest.open("wb") as f:  # noqa: S310 (a fixed https address)
        shutil.copyfileobj(r, f)


def fetch(download=None) -> dict:
    """Fetch the whole collection (177 skills, about 27 MB, at the commit recap's copies are from)
    into recap's settings folder. download(url, file): how the archive is got (default: over https
    from GitHub). Returns {"folder", "skills": how many}. RecapError, with what to do, when it
    cannot be fetched (no network: recap's own copies go on working)."""
    dest = fetched_dir()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".recap-tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    archive = tmp / "skills.zip"
    try:
        (download or _download)(URL, archive)
        n = 0
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                parts = Path(info.filename).parts[1:]  # (inside the archive's one top folder)
                if info.is_dir() or not parts or ".." in parts:
                    continue
                if parts[0] != "skills" and parts != ("LICENSE.md",):
                    continue
                target = (tmp / Path(*parts)).resolve()
                if tmp.resolve() not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(info))
                n += parts[-1] == "SKILL.md" and len(parts) == 3
        archive.unlink()
        if not n:
            raise RecapError("the archive holds no skills")
    except (OSError, zipfile.BadZipFile, RecapError, ValueError) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RecapError(
            f"The science skills could not be fetched from {URL} ({e}). recap's own {len(bundled())} go on working. "
            "On a computer without access to GitHub: download that address elsewhere and unpack its skills/ folder "
            f"into {dest / 'skills'}."
        ) from e
    shutil.rmtree(dest, ignore_errors=True)
    tmp.replace(dest)
    return {"folder": str(dest), "skills": int(n)}


def remove() -> bool:
    """Take the fetched collection away again (recap's own copies stay). False: it was not there."""
    if not fetched_dir().is_dir():
        return False
    shutil.rmtree(fetched_dir())
    return True


def listing(width: int = 150) -> str:
    """The science skills as lines for an assistant: recap's own with what each is for, the rest of
    a fetched collection by name."""
    found = folders()
    own = [n for n in bundled() if n in found]
    lines = [f"- {PREFIX}{n}: {description(found[n])[:width].rstrip()}" for n in own]
    rest = [PREFIX + n for n in found if n not in own]
    if rest:
        lines.append(f"- and {len(rest)} more (read one to see what it is for): {', '.join(rest)}")
    return "\n".join(lines)
