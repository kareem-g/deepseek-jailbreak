"""Filesystem locations used by deepseek-pojia."""

from __future__ import annotations

import os
from pathlib import Path

APP = "pojia"


def config_dir() -> Path:
    """Global OpenCode configuration directory."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "opencode"


def config_file(project: Path | None = None) -> Path:
    """Configuration file to edit: project-local when given, else global."""
    if project is not None:
        for name in ("opencode.jsonc", "opencode.json"):
            candidate = project / name
            if candidate.exists():
                return candidate
        return project / "opencode.json"
    directory = config_dir()
    for name in ("opencode.jsonc", "opencode.json"):
        candidate = directory / name
        if candidate.exists():
            return candidate
    return directory / "opencode.json"


def home_dir(project: Path | None = None) -> Path:
    """Where pojia keeps its own files: presets, state, plugin, manifest."""
    if project is not None:
        return project / ".opencode" / APP
    return config_dir() / APP


def plugin_dir(project: Path | None = None) -> Path:
    return home_dir(project) / "plugin"


def presets_dir(project: Path | None = None) -> Path:
    return home_dir(project) / "presets"


def state_file(project: Path | None = None) -> Path:
    return home_dir(project) / "state.json"


def manifest_file(project: Path | None = None) -> Path:
    return home_dir(project) / "manifest.json"


def active_file(project: Path | None = None) -> Path:
    """Preset text wired into the OpenCode `instructions` array."""
    return home_dir(project) / "active.md"
