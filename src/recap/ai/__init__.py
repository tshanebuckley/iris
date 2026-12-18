"""recap for AI apps: tools.py (what they can look at and do, given to them by recap.mcp_server),
config.py (the data policy, which app the Assistant button opens), launch.py (adding recap to an
app and opening it), drafts.py (modules an AI wrote, reviewed by a person), skills/ (how-tos the AI
reads). recap's own chat window and its built-in model were removed in 5.17 (in git: v5.16.0)."""

from pathlib import Path

SKILLS_DIR = Path(__file__).parent / "skills"
