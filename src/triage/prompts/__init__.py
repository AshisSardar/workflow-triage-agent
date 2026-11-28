"""Versioned prompt files: src/triage/prompts/<version>/<node>.md.

Each file has a `---system---` section and a `---user---` section. Placeholders use
string.Template syntax ($name); every placeholder must be supplied when rendering.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from string import Template

PROMPTS_DIR = Path(__file__).resolve().parent
_SYSTEM, _USER = "---system---", "---user---"


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    system: Template
    user: Template

    def render(self, **values: str) -> tuple[str, str]:
        """Return (system, user) text. Raises KeyError if a placeholder is missing."""
        return self.system.substitute(values), self.user.substitute(values)


@cache
def load_prompt(name: str, version: str) -> Prompt:
    path = PROMPTS_DIR / version / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    if _SYSTEM not in text or _USER not in text:
        raise ValueError(f"{path}: needs '{_SYSTEM}' and '{_USER}' sections")
    system = text.split(_SYSTEM, 1)[1].split(_USER, 1)[0].strip()
    user = text.split(_USER, 1)[1].strip()
    return Prompt(name, version, Template(system), Template(user))
