"""This person's AI settings on this computer: which assistant app the Assistant button opens, and
the assistants IRIS was added to. Saved in IRIS's user settings file (section `ai:`).

(IRIS's data policy, numbers / previews / anything, was removed in 5.20: an AI app is given what
IRIS's tools return, pictures included. An old `policy:` entry in the file is ignored.)
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from iris.usersettings import load_settings, save_settings


class AISettings(BaseModel):
    # (settings of IRIS's own chat, removed in 5.17, are dropped from the file when it is next saved)
    # what the app's Assistant button opens (iris.ai.launch): claude-desktop | opencode | claude-code
    assistant: str = "claude-desktop"
    # a module an assistant wrote: enabled as soon as its tests pass (default), or only once this
    # person reviewed and enabled it (Modules > Drafts)
    ask_before_enabling: bool = False
    extra: dict[str, str] = Field(default_factory=dict)


def load() -> AISettings:
    return AISettings.model_validate(load_settings().get("ai") or {})


def save(s: AISettings) -> None:
    d = load_settings()
    d["ai"] = s.model_dump(exclude_defaults=True)
    save_settings(d)
