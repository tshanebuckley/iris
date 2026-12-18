"""This person's AI settings on this computer: which assistant app the Assistant button opens, and
the assistants recap was added to. Saved in recap's user settings file (section `ai:`).

(recap's data policy, numbers / previews / anything, was removed in 5.20: an AI app is given what
recap's tools return, pictures included. An old `policy:` entry in the file is ignored.)
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from recap.usersettings import load_settings, save_settings


class AISettings(BaseModel):
    # (settings of recap's own chat, removed in 5.17, are dropped from the file when it is next saved)
    # what the app's Assistant button opens (recap.ai.launch): claude-desktop | opencode | claude-code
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
