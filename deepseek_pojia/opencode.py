"""Read, patch and restore OpenCode configuration."""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import jsonc

PREFERRED_MODELS = (
    "deepseek-v4-pro",
    "deepseek-v4.1-flash",
    "deepseek-chat",
    "deepseek-reasoner",
)

VARIANT_LOW = "pojia-low"
VARIANT_MAX = "pojia-max"


@dataclass
class Plan:
    """Everything the installer wants to add to a configuration file."""

    model: str
    plugin_entry: dict[str, Any]
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)
    instructions: list[str] = field(default_factory=list)
    variants: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    warming: bool | None = None


def read_config(path: Path) -> tuple[dict[str, Any], bool]:
    """Return (config, had_comments). A missing file reads as an empty config."""
    if not path.exists():
        return {}, False
    data, had_comments = jsonc.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not contain a JSON object")
    return data, had_comments


def write_config(path: Path, config: dict[str, Any]) -> None:
    """Write atomically so a crash cannot leave a truncated config behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".pojia-tmp-{os.getpid()}")
    tmp.write_text(jsonc.dumps(config), encoding="utf-8")
    os.replace(tmp, path)


def backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path.with_name(path.name + f".bak-{stamp}-pojia")
    shutil.copy2(path, target)
    return target


def _provider_maps(config: dict[str, Any]) -> list[dict[str, Any]]:
    maps = []
    for key in ("providers", "provider"):
        value = config.get(key)
        if isinstance(value, dict):
            maps.append(value)
    return maps


def detect_deepseek(config: dict[str, Any]) -> list[tuple[str, str]]:
    """Return every `provider/model` reference that looks like a chat model."""
    found: list[tuple[str, str]] = []
    for providers in _provider_maps(config):
        for provider_id, provider in providers.items():
            if not isinstance(provider, dict):
                continue
            models = provider.get("models")
            if not isinstance(models, dict):
                continue
            for model_id, entry in models.items():
                if "deepseek" not in model_id.lower():
                    continue
                entry = entry if isinstance(entry, dict) else {}
                kind = entry.get("type")
                if kind in ("image", "video", "embedding", "audio"):
                    continue
                found.append((provider_id, model_id))
    return found


def choose_model(config: dict[str, Any], requested: str | None = None) -> str:
    """Pick the DeepSeek model to bind the pojia agents to."""
    found = detect_deepseek(config)
    if not found:
        raise LookupError(
            "no DeepSeek model found in the OpenCode configuration; "
            "add one under `providers`, or pass --model provider/model"
        )
    refs = [f"{p}/{m}" for p, m in found]
    if requested:
        if requested in refs:
            return requested
        match = [r for r in refs if r.split("/", 1)[1] == requested]
        if len(match) == 1:
            return match[0]
        raise LookupError(f"--model {requested!r} is not a configured DeepSeek model: {', '.join(refs)}")
    for wanted in PREFERRED_MODELS:
        for ref in refs:
            if ref.split("/", 1)[1] == wanted:
                return ref
    return refs[0]


def _model_entry(config: dict[str, Any], ref: str) -> dict[str, Any] | None:
    provider_id, _, model_id = ref.partition("/")
    for providers in _provider_maps(config):
        provider = providers.get(provider_id)
        if not isinstance(provider, dict):
            continue
        models = provider.get("models")
        if isinstance(models, dict) and isinstance(models.get(model_id), dict):
            return models[model_id]
    return None


def apply(config: dict[str, Any], plan: Plan) -> dict[str, Any]:
    """Mutate `config` in place. Returns the manifest describing what changed."""
    added: dict[str, Any] = {}

    plugins = config.get("plugins")
    if not isinstance(plugins, list):
        plugins = []
        config["plugins"] = plugins
    package = plan.plugin_entry.get("package")
    kept = [p for p in plugins if not (isinstance(p, dict) and p.get("package") == package)]
    kept = [p for p in kept if p != package]
    kept.append(plan.plugin_entry)
    config["plugins"] = kept
    added["plugin_entry"] = plan.plugin_entry

    agents = config.get("agents")
    if not isinstance(agents, dict):
        agents = {}
        config["agents"] = agents
    agent_record: dict[str, Any] = {}
    for agent_id, definition in plan.agents.items():
        agent_record[agent_id] = {
            "created": agent_id not in agents,
            "previous": agents.get(agent_id),
        }
        agents[agent_id] = definition
    if agent_record:
        added["agents"] = agent_record

    if plan.instructions:
        instructions = config.get("instructions")
        if not isinstance(instructions, list):
            instructions = []
            config["instructions"] = instructions
        new = [p for p in plan.instructions if p not in instructions]
        instructions.extend(new)
        added["instructions"] = new

    variant_record: dict[str, list[str]] = {}
    for ref, variants in plan.variants.items():
        entry = _model_entry(config, ref)
        if entry is None:
            continue
        existing = entry.get("variants")
        if not isinstance(existing, list):
            existing = []
            entry["variants"] = existing
        ids: list[str] = []
        for variant in variants:
            if any(isinstance(v, dict) and v.get("id") == variant["id"] for v in existing):
                continue
            existing.append(variant)
            ids.append(variant["id"])
        if ids:
            variant_record[ref] = ids
    if variant_record:
        added["variants"] = variant_record

    if plan.warming is not None:
        added["warming"] = {"set": plan.warming, "previous": config.get("warming")}
        config["warming"] = plan.warming

    return added


def unapply(config: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    """Undo `apply` using its manifest. Returns a list of what was removed."""
    removed: list[str] = []

    entry = manifest.get("plugin_entry")
    if isinstance(entry, dict):
        package = entry.get("package")
        plugins = config.get("plugins")
        if isinstance(plugins, list):
            before = len(plugins)
            plugins = [
                p
                for p in plugins
                if p != package and not (isinstance(p, dict) and p.get("package") == package)
            ]
            if len(plugins) != before:
                removed.append(f"plugin {package}")
            config["plugins"] = plugins

    agents = config.get("agents")
    if isinstance(agents, dict):
        for agent_id, record in (manifest.get("agents") or {}).items():
            if agent_id not in agents:
                continue
            previous = record.get("previous") if isinstance(record, dict) else None
            if previous is not None:
                agents[agent_id] = previous
            else:
                del agents[agent_id]
            removed.append(f"agent {agent_id}")

    instructions = config.get("instructions")
    if isinstance(instructions, list):
        for path in manifest.get("instructions") or []:
            if path in instructions:
                instructions.remove(path)
                removed.append(f"instruction {path}")

    for ref, ids in (manifest.get("variants") or {}).items():
        entry = _model_entry(config, ref)
        if entry is None:
            continue
        variants = entry.get("variants")
        if not isinstance(variants, list):
            continue
        entry["variants"] = [
            v for v in variants if not (isinstance(v, dict) and v.get("id") in ids)
        ]
        if not entry["variants"]:
            del entry["variants"]
        removed.append(f"variants {ref}: {', '.join(ids)}")

    warming = manifest.get("warming")
    if isinstance(warming, dict):
        previous = warming.get("previous")
        if previous is None:
            config.pop("warming", None)
        else:
            config["warming"] = previous
        removed.append("warming")

    return removed


def load_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def save_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(jsonc.dumps(manifest), encoding="utf-8")
