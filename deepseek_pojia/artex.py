"""ARTEX integration for the pojia preset layer.

The Go patch adds a prompt hook in ARTEX's agent renderer, a small preset store
and HTTP endpoints. Both ARTEX and the OpenCode plugin read the same
``~/.config/opencode/pojia`` state, so switching a preset with either tool
applies to both without a restart.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import installer, paths, presets

DEFAULT_ARTEX_DIR = "/opt/artex"
ARTEX_ASSETS = Path(__file__).resolve().parent / "assets" / "artex"
PATCHED_FILES = (
    "pojia/pojia.go",
    "pojia/pojia_test.go",
    "agent/pojia.go",
    "agent/pojia_test.go",
    "server/pojia.go",
    "server/pojia_test.go",
)


def resolve_state_dir(project: Path | None = None) -> Path:
    """Preset store shared with ARTEX (ARTEX_POJIA_DIR > OpenCode pojia home)."""
    override = os.environ.get("ARTEX_POJIA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return paths.home_dir(project)


def default_artex_dir() -> Path:
    value = os.environ.get("ARTEX_DIR", "").strip()
    if value:
        return Path(value).expanduser()
    return Path(DEFAULT_ARTEX_DIR)


def _preset_body(name: str) -> str:
    available = installer.available_presets()
    preset = available.get(name)
    if preset is None:
        raise installer.InstallError(
            f"unknown preset {name!r}; available: {', '.join(sorted(available)) or 'none'}"
        )
    return preset.body


def set_preset(name: str, *, project: Path | None = None) -> dict[str, Any]:
    """Persist a preset in the shared store without requiring OpenCode config."""
    body = _preset_body(name)
    state = installer.read_state(project)
    state["preset"] = name
    state_path = installer.write_state(state, project)
    active = paths.active_file(project)
    active.parent.mkdir(parents=True, exist_ok=True)
    active.write_text(body, encoding="utf-8")
    return {
        "preset": name,
        "enabled": bool(state.get("enabled", True)),
        "state": str(state_path),
        "active": str(active),
        "dir": str(resolve_state_dir(project)),
        "live_reload": True,
    }


def set_enabled(enabled: bool, *, project: Path | None = None) -> dict[str, Any]:
    state = installer.read_state(project)
    state["enabled"] = bool(enabled)
    state_path = installer.write_state(state, project)
    active = paths.active_file(project)
    active.parent.mkdir(parents=True, exist_ok=True)
    body = _preset_body(state.get("preset", "direct")) if enabled else ""
    active.write_text(body, encoding="utf-8")
    return {
        "preset": state.get("preset", "direct"),
        "enabled": bool(enabled),
        "state": str(state_path),
        "active": str(active),
        "dir": str(resolve_state_dir(project)),
    }


def status(*, project: Path | None = None, artex_dir: Path | None = None) -> dict[str, Any]:
    state = installer.read_state(project)
    home = resolve_state_dir(project)
    installed_presets = installer.installed_presets(project)
    info: dict[str, Any] = {
        "dir": str(home),
        "installed": paths.state_file(project).exists() or bool(installed_presets),
        "preset": state.get("preset"),
        "enabled": bool(state.get("enabled", True)),
        "presets": sorted(p.name for p in installer.available_presets(project).values()),
        "state_file": str(paths.state_file(project)),
        "active_file": str(paths.active_file(project)),
    }
    if artex_dir is not None:
        info["artex"] = inspect_artex(artex_dir)
    return info


# ---------- ARTEX source patching ----------


def _replace_once(text: str, old: str, new: str, *, label: str) -> tuple[str, bool]:
    if old not in text:
        return text, False
    if text.count(old) != 1:
        raise installer.InstallError(f"ARTEX patch anchor is ambiguous for {label}")
    return text.replace(old, new, 1), True


def patch_prompt_go(path: Path) -> bool:
    """Route renderSystem returns through appendPojia(). Returns True if changed."""
    text = path.read_text(encoding="utf-8")
    if "appendPojia(" in text:
        return False
    old = """\tif out, err := renderTmpl(tmpl, vars); err == nil {
\t\treturn out
\t}
\t// DB template broke (e.g. references an out-of-catalog var) → code default.
\tif out, err := renderTmpl(def, vars); err == nil {
\t\treturn out
\t}
\treturn def
}"""
    new = """\tif out, err := renderTmpl(tmpl, vars); err == nil {
\t\treturn appendPojia(agentKey, out)
\t}
\t// DB template broke (e.g. references an out-of-catalog var) → code default.
\tif out, err := renderTmpl(def, vars); err == nil {
\t\treturn appendPojia(agentKey, out)
\t}
\treturn appendPojia(agentKey, def)
}"""
    updated, changed = _replace_once(text, old, new, label="agent/prompt.go renderSystem")
    if not changed:
        raise installer.InstallError(
            "cannot patch agent/prompt.go: renderSystem body does not match the expected ARTEX layout"
        )
    path.write_text(updated, encoding="utf-8")
    return True


def patch_server_go(path: Path) -> bool:
    """Wire the pojia store and routes into server/server.go."""
    text = path.read_text(encoding="utf-8")
    if "wirePojia(" in text and '"github.com/Autumn-27/artex/pojia"' in text and "GET /api/pojia" in text:
        return False
    changed_any = False

    if '"github.com/Autumn-27/artex/pojia"' not in text:
        anchor = '\t"github.com/Autumn-27/artex/llmrec"\n'
        updated, changed = _replace_once(
            text,
            anchor,
            anchor + '\t"github.com/Autumn-27/artex/pojia"\n',
            label="server/server.go import",
        )
        if not changed:
            raise installer.InstallError("cannot patch server/server.go: llmrec import anchor not found")
        text = updated
        changed_any = True

    if "pojia *pojia.Store" not in text:
        anchor = "\tside            *sideQuestionState\n}\n"
        updated, changed = _replace_once(
            text,
            anchor,
            "\tside            *sideQuestionState\n\n"
            "\t// pojia is the prompt-preset layer shared with the OpenCode plugin.\n"
            "\tpojia *pojia.Store\n}\n",
            label="server/server.go Server field",
        )
        if not changed:
            raise installer.InstallError("cannot patch server/server.go: Server struct anchor not found")
        text = updated
        changed_any = True

    if "s.wirePojia(dataDir)" not in text:
        anchor = "\ts.initSideQuestions()\n"
        updated, changed = _replace_once(
            text,
            anchor,
            anchor + "\ts.wirePojia(dataDir)\n",
            label="server/server.go New wiring",
        )
        if not changed:
            raise installer.InstallError("cannot patch server/server.go: initSideQuestions() anchor not found")
        text = updated
        changed_any = True

    if 'mux.HandleFunc("GET /api/pojia"' not in text:
        routes = (
            '\tmux.HandleFunc("GET /api/pojia", s.getPojia)\n'
            '\tmux.HandleFunc("POST /api/pojia/preset", s.setPojiaPreset)\n'
            '\tmux.HandleFunc("POST /api/pojia/toggle", s.togglePojia)\n'
        )
        anchor = '\tmux.HandleFunc("GET /api/audit", s.getAudit)\n'
        updated, changed = _replace_once(
            text,
            anchor,
            routes + anchor,
            label="server/server.go routes",
        )
        if not changed:
            raise installer.InstallError("cannot patch server/server.go: /api/audit route anchor not found")
        text = updated
        changed_any = True

    if changed_any:
        path.write_text(text, encoding="utf-8")
    return changed_any


def inspect_artex(artex_dir: Path) -> dict[str, Any]:
    prompt = artex_dir / "agent" / "prompt.go"
    server = artex_dir / "server" / "server.go"
    prompt_text = prompt.read_text(encoding="utf-8") if prompt.exists() else ""
    server_text = server.read_text(encoding="utf-8") if server.exists() else ""
    files = {rel: (artex_dir / rel).exists() for rel in PATCHED_FILES}
    return {
        "dir": str(artex_dir),
        "exists": (artex_dir / "go.mod").exists(),
        "files": files,
        "prompt_hooked": "appendPojia(" in prompt_text,
        "server_wired": "wirePojia(" in server_text and 'mux.HandleFunc("GET /api/pojia"' in server_text,
        "patched": all(files.values()) and "appendPojia(" in prompt_text and "wirePojia(" in server_text,
    }


def _build_artex(artex_dir: Path, timeout: int = 900) -> dict[str, Any]:
    env = dict(os.environ)
    env.setdefault("ARTEX_SKIP_FRONTEND", "1")
    script = artex_dir / "build.sh"
    if script.exists():
        cmd = [str(script), "--target", "linux/amd64"]
        cwd = artex_dir
    else:
        cmd = ["go", "build", "-tags", "embedui", "-o", "dist/artex-linux-amd64/artex", "./cmd/artex"]
        cwd = artex_dir
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "command": " ".join(cmd),
        "output": (proc.stdout + proc.stderr)[-4000:],
    }


def install(
    *,
    artex_dir: Path,
    project: Path | None = None,
    preset_name: str | None = None,
    force: bool = False,
    build: bool = False,
) -> dict[str, Any]:
    artex_dir = artex_dir.expanduser().resolve()
    gomod = artex_dir / "go.mod"
    if not gomod.exists() or "github.com/Autumn-27/artex" not in gomod.read_text(encoding="utf-8", errors="ignore"):
        raise installer.InstallError(f"{artex_dir} does not look like an ARTEX checkout (go.mod missing or wrong module)")

    # Presets live in the shared OpenCode/ARTEX store.
    notes = installer.copy_presets(project, force=force)
    if preset_name:
        set_preset(preset_name, project=project)
    elif not (paths.presets_dir(project) / "redteam.md").exists():
        raise installer.InstallError("no presets found in the shared store after copy")

    copied: list[str] = []
    for rel in PATCHED_FILES:
        source = ARTEX_ASSETS / rel
        destination = artex_dir / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        copied.append(rel)

    prompt = artex_dir / "agent" / "prompt.go"
    server = artex_dir / "server" / "server.go"
    for path in (prompt, server):
        backup = path.with_name(path.name + ".pojia.bak")
        if not backup.exists():
            shutil.copyfile(path, backup)

    prompt_changed = patch_prompt_go(prompt)
    server_changed = patch_server_go(server)

    result: dict[str, Any] = {
        "artex_dir": str(artex_dir),
        "copied": copied,
        "prompt_changed": prompt_changed,
        "server_changed": server_changed,
        "presets_dir": str(paths.presets_dir(project)),
        "state_dir": str(resolve_state_dir(project)),
        "notes": notes,
        "inspect": inspect_artex(artex_dir),
    }
    if build:
        result["build"] = _build_artex(artex_dir)
    return result
