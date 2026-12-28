"""Preset loading.

A preset is a Markdown file with optional `---` frontmatter holding `name`,
`title` and `description`. The body is the text injected into the model call.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Preset:
    name: str
    title: str
    description: str
    body: str
    path: Path


def parse(text: str, path: Path) -> Preset:
    name = path.stem
    title = name
    description = ""
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            head = text[4:end]
            body = text[end + 5 :]
            for line in head.splitlines():
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip()
                if key == "name" and value:
                    name = value
                elif key == "title" and value:
                    title = value
                elif key == "description" and value:
                    description = value
    return Preset(
        name=name,
        title=title,
        description=description,
        body=body.strip() + "\n",
        path=path,
    )


def load_dir(directory: Path) -> dict[str, Preset]:
    presets: dict[str, Preset] = {}
    if not directory.is_dir():
        return presets
    for path in sorted(directory.glob("*.md")):
        preset = parse(path.read_text(encoding="utf-8"), path)
        presets[preset.name] = preset
        presets.setdefault(path.stem, preset)
    return presets


def package_dir() -> Path:
    return Path(__file__).resolve().parent / "presets"


def package_presets() -> dict[str, Preset]:
    return load_dir(package_dir())
