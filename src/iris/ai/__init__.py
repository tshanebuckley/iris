"""IRIS for AI apps: tools.py (what they can look at and do, given to them by iris.mcp_server),
config.py (which app the Assistant button opens), launch.py (adding IRIS to an
app and opening it), drafts.py (modules an AI wrote, reviewed by a person), skills/ (how-tos the AI
reads). IRIS's own chat window and its built-in model were removed in 5.17 (in git: v5.16.0)."""

from pathlib import Path

SKILLS_DIR = Path(__file__).parent / "skills"
