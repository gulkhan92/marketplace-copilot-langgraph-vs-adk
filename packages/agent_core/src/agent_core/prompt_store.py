"""Versioned prompt templates stored as files. Templates use {{name}} slots."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).parent / "prompts"
_VERSION = re.compile(r"^<!--\s*version:\s*(\d+)\s*-->\s*\n")
_SLOT = re.compile(r"\{\{(\w+)\}\}")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    template: str

    @property
    def slots(self) -> set[str]:
        return set(_SLOT.findall(self.template))

    def render(self, **values: object) -> str:
        missing = self.slots - set(values)
        if missing:
            raise KeyError(f"prompt {self.name} needs values for {sorted(missing)}")
        return _SLOT.sub(lambda m: str(values[m.group(1)]), self.template).strip()

    @property
    def id(self) -> str:
        return f"{self.name}.v{self.version}"


def load_prompt(name: str) -> Prompt:
    """Loads prompts/<name>.v<N>.md, the highest version when none is given as name.vN."""
    match = re.fullmatch(r"(\w+)\.v(\d+)", name)
    if match:
        base, wanted = match.group(1), int(match.group(2))
    else:
        base = name
        versions = sorted(
            int(p.name.split(".v")[1].split(".")[0]) for p in PROMPT_DIR.glob(f"{base}.v*.md")
        )
        if not versions:
            raise FileNotFoundError(f"no prompt named {name}")
        wanted = versions[-1]
    text = (PROMPT_DIR / f"{base}.v{wanted}.md").read_text(encoding="utf-8")
    header = _VERSION.match(text)
    if not header or int(header.group(1)) != wanted:
        raise ValueError(f"prompt {base}.v{wanted} has a missing or wrong version header")
    return Prompt(base, wanted, text[header.end() :])


def all_prompts() -> list[Prompt]:
    names = sorted({p.name.split(".v")[0] for p in PROMPT_DIR.glob("*.v*.md")})
    return [load_prompt(n) for n in names]
