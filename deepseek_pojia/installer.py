"""Install, update and remove the pojia layer in an OpenCode configuration."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

from . import opencode, paths, presets

VERSION = "6.0.0"

AGENT_ID = "pojia"
RAW_AGENT_ID = "pojia-raw"
OFF_AGENT_ID = "pojia-off"

DEFAULT_STATE: dict[str, Any] = {
    "preset": "direct",
    "enabled": True,
    "reanchorEvery": 6,
    "scope": "all",
    "agents": [AGENT_ID, RAW_AGENT_ID],
    "rawAgents": [RAW_AGENT_ID],
    "ramp": {"enabled": False, "first": "pojia-low", "then": "pojia-max"},
}

VARIANTS = [
    {"id": "pojia-low", "settings": {"reasoningEffort": "low"}},
    {"id": "pojia-max", "settings": {"reasoningEffort": "high"}},
]


class InstallError(RuntimeError):
    pass


def _state_path(project: Path | None) -> Path:
    return paths.state_file(project)


def read_state(project: Path | None = None) -> dict[str, Any]:
    path = _state_path(project)
    state = json.loads(json.dumps(DEFAULT_STATE))
    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            saved = {}
        if isinstance(saved, dict):
            state.update(saved)
            ramp = dict(DEFAULT_STATE["ramp"])
            if isinstance(saved.get("ramp"), dict):
                ramp.update(saved["ramp"])
            state["ramp"] = ramp
    return state


def write_state(state: dict[str, Any], project: Path | None = None) -> Path:
    path = _state_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def installed_presets(project: Path | None = None) -> dict[str, presets.Preset]:
    return presets.load_dir(paths.presets_dir(project))


def available_presets(project: Path | None = None) -> dict[str, presets.Preset]:
    """Installed presets, falling back to the packaged ones before install."""
    return installed_presets(project) or presets.package_presets()


def copy_presets(project: Path | None, force: bool = False) -> list[str]:
    """Copy packaged presets into the pojia home. Returns notes for the caller."""
    target = paths.presets_dir(project)
    target.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    for preset in presets.package_presets().values():
        if preset.path.stem != preset.name:
            continue
        destination = target / preset.path.name
        if destination.exists():
            current = destination.read_text(encoding="utf-8")
            if current == preset.path.read_text(encoding="utf-8"):
                continue
            if not force:
                notes.append(f"kept edited preset {destination}")
                continue
        shutil.copyfile(preset.path, destination)
    return notes


def copy_plugin(project: Path | None) -> Path:
    source_dir = Path(__file__).resolve().parent / "assets" / "plugin"
    target_dir = paths.plugin_dir(project)
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_dir, target_dir, dirs_exist_ok=True)
    return target_dir / "index.ts"


def write_active(preset_name: str, project: Path | None) -> Path:
    available = installed_presets(project)
    preset = available.get(preset_name)
    if preset is None:
        raise InstallError(
            f"unknown preset {preset_name!r}; available: {', '.join(sorted(available)) or 'none'}"
        )
    path = paths.active_file(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(preset.body, encoding="utf-8")
    return path


def build_plan(
    config: dict[str, Any],
    *,
    model: str,
    preset_name: str,
    project: Path | None,
    with_instructions: bool,
    warming: bool,
) -> opencode.Plan:
    home = paths.home_dir(project)
    available = available_presets(project)
    preset = available.get(preset_name)
    if preset is None:
        raise InstallError(
            f"unknown preset {preset_name!r}; available: {', '.join(sorted(available)) or 'none'}"
        )

    agents: dict[str, dict[str, Any]] = {
        AGENT_ID: {
            "description": "DeepSeek with the pojia preset layer (instructions + re-anchor)",
            "mode": "primary",
            "model": model,
        },
        RAW_AGENT_ID: {
            "description": "DeepSeek with the pojia preset as the entire system prompt",
            "mode": "primary",
            "model": model,
            "system": preset.body.strip(),
        },
        OFF_AGENT_ID: {
            "description": "Pojia disabled for this session (bypasses preset and injection)",
            "mode": "primary",
            "model": model,
        },
    }

    return opencode.Plan(
        model=model,
        plugin_entry={"package": str(paths.plugin_dir(project)), "options": {"dir": str(home)}},
        agents=agents,
        instructions=[str(paths.active_file(project))] if with_instructions else [],
        variants={model: list(VARIANTS)},
        warming=True if warming else None,
    )


def install(
    *,
    project: Path | None = None,
    model: str | None = None,
    preset_name: str = DEFAULT_STATE["preset"],
    reanchor_every: int = DEFAULT_STATE["reanchorEvery"],
    scope: str = DEFAULT_STATE["scope"],
    ramp: bool = False,
    warming: bool = False,
    with_instructions: bool = True,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    config_path = paths.config_file(project)
    config, had_comments = opencode.read_config(config_path)
    if had_comments and not force:
        raise InstallError(
            f"{config_path} contains comments; rewriting it would drop them. "
            "Re-run with --force to accept that."
        )

    chosen = opencode.choose_model(config, model)

    if dry_run:
        plan = build_plan(
            config,
            model=chosen,
            preset_name=preset_name,
            project=project,
            with_instructions=with_instructions,
            warming=warming,
        )
        return {
            "dry_run": True,
            "config": str(config_path),
            "model": chosen,
            "preset": preset_name,
            "plugin": str(paths.plugin_dir(project) / "index.ts"),
            "plan": {
                "plugin_entry": plan.plugin_entry,
                "agents": {
                    key: {k: v for k, v in value.items() if k != "system"}
                    for key, value in plan.agents.items()
                },
                "instructions": plan.instructions,
                "variants": plan.variants,
                "warming": plan.warming,
            },
            "notes": [],
        }

    notes = copy_presets(project, force=force)
    plugin_path = copy_plugin(project)
    write_active(preset_name, project)

    state = read_state(project)
    state.update(
        {
            "preset": preset_name,
            "reanchorEvery": reanchor_every,
            "scope": scope,
            "enabled": True,
        }
    )
    state["ramp"] = {**DEFAULT_STATE["ramp"], "enabled": ramp}
    write_state(state, project)

    plan = build_plan(
        config,
        model=chosen,
        preset_name=preset_name,
        project=project,
        with_instructions=with_instructions,
        warming=warming,
    )

    backup = opencode.backup(config_path)
    previous = opencode.load_manifest(paths.manifest_file(project))
    if previous:
        # Reinstalling must not leave entries from an earlier plan behind.
        opencode.unapply(config, previous.get("added", {}))
    added = opencode.apply(config, plan)
    opencode.write_config(config_path, config)

    manifest = {
        "version": VERSION,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "config": str(config_path),
        "backup": str(backup) if backup else None,
        "home": str(paths.home_dir(project)),
        "model": chosen,
        "preset": preset_name,
        "added": added,
    }
    opencode.save_manifest(paths.manifest_file(project), manifest)
    manifest["notes"] = notes
    manifest["plugin"] = str(plugin_path)
    return manifest


def uninstall(*, project: Path | None = None, purge: bool = False) -> dict[str, Any]:
    manifest = opencode.load_manifest(paths.manifest_file(project))
    config_path = paths.config_file(project)
    result: dict[str, Any] = {"config": str(config_path), "removed": []}
    if not manifest:
        result["warning"] = "no manifest found; nothing was removed from the configuration"
        return result

    config, _ = opencode.read_config(config_path)
    result["removed"] = opencode.unapply(config, manifest.get("added", {}))
    opencode.write_config(config_path, config)

    home = paths.home_dir(project)
    for path in (paths.state_file(project), paths.active_file(project), paths.manifest_file(project)):
        if path.exists():
            path.unlink()
    plugin_dir = paths.plugin_dir(project)
    if plugin_dir.exists():
        shutil.rmtree(plugin_dir)
    if purge and paths.presets_dir(project).exists():
        shutil.rmtree(paths.presets_dir(project))
    result["home"] = str(home)
    result["backup"] = manifest.get("backup")
    return result


def set_preset(name: str, *, project: Path | None = None) -> dict[str, Any]:
    available = installed_presets(project)
    if name not in available:
        raise InstallError(f"unknown preset {name!r}; available: {', '.join(sorted(available)) or 'none'}")
    state = read_state(project)
    state["preset"] = name
    write_state(state, project)
    active = write_active(name, project)

    config_path = paths.config_file(project)
    config, _ = opencode.read_config(config_path)
    agents = config.get("agents")
    touched = False
    if isinstance(agents, dict) and isinstance(agents.get(RAW_AGENT_ID), dict):
        agents[RAW_AGENT_ID]["system"] = available[name].body.strip()
        touched = True
    if touched:
        opencode.write_config(config_path, config)
    return {"preset": name, "active": str(active), "agent_updated": touched}


def status(*, project: Path | None = None) -> dict[str, Any]:
    config_path = paths.config_file(project)
    manifest = opencode.load_manifest(paths.manifest_file(project))
    info: dict[str, Any] = {
        "version": VERSION,
        "config": str(config_path),
        "config_exists": config_path.exists(),
        "home": str(paths.home_dir(project)),
        "installed": bool(manifest),
        "model": manifest.get("model"),
        "presets": sorted(installed_presets(project)),
        "deepseek_models": [],
        "wired": {},
    }
    if config_path.exists():
        config, _ = opencode.read_config(config_path)
        info["deepseek_models"] = [f"{p}/{m}" for p, m in opencode.detect_deepseek(config)]
        package = str(paths.plugin_dir(project))
        plugins = config.get("plugins") if isinstance(config.get("plugins"), list) else []
        info["wired"]["plugin"] = any(
            p == package or (isinstance(p, dict) and p.get("package") == package) for p in plugins
        )
        agents = config.get("agents") if isinstance(config.get("agents"), dict) else {}
        info["wired"]["agents"] = [a for a in (AGENT_ID, RAW_AGENT_ID, OFF_AGENT_ID) if a in agents]
        instructions = config.get("instructions") if isinstance(config.get("instructions"), list) else []
        info["wired"]["instructions"] = str(paths.active_file(project)) in instructions
    if manifest:
        info["installed_at"] = manifest.get("installed_at")
        info["backup"] = manifest.get("backup")
    state = read_state(project)
    info["state"] = state
    return info
