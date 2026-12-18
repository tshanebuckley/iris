"""This person's AI settings on this computer: which assistant app the Assistant button opens, and
what AI apps may see. Saved in recap's user settings file (section `ai:`).

Data policy (default: numbers only):
    numbers    counts, settings, per-image and per-nucleus statistics, file names. Never pixels.
    previews   also a small, downscaled picture of an image, each time the person allows it.
    anything   images may be sent to the AI provider.
The policy is enforced by recap's tools (recap.ai.tools), not by asking the AI to behave.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from recap.usersettings import load_settings, save_settings

Policy = Literal["numbers", "previews", "anything"]
POLICY_TEXT = {
    "numbers": "Numbers only: counts, settings and statistics; never the images",
    "previews": "Numbers, and a small preview picture of an image when you allow it each time",
    "anything": "Anything, including full images",
}


class AISettings(BaseModel):
    # (settings of recap's own chat, removed in 5.17, are dropped from the file when it is next saved)
    policy: Policy | None = None  # None: not chosen yet (numbers only until it is)
    # what the app's Assistant button opens (recap.ai.launch): claude-desktop | opencode | claude-code
    assistant: str = "claude-desktop"
    extra: dict[str, str] = Field(default_factory=dict)


def load() -> AISettings:
    return AISettings.model_validate(load_settings().get("ai") or {})


def save(s: AISettings) -> None:
    d = load_settings()
    d["ai"] = s.model_dump(exclude_defaults=True)
    save_settings(d)
