"""Command line interface: python -m deepseek_pojia <command>."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import artex, installer, opencode, paths
from .installer import DEFAULT_STATE, InstallError

SCOPES = ("agents", "deepseek", "all")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _clean(text: str) -> str:
    return ANSI.sub("", text).strip()


def _project(value: str | None) -> Path | None:
    return Path(value).expanduser().resolve() if value else None


def _emit(data: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False))


def _cmd_install(args: argparse.Namespace) -> int:
    manifest = installer.install(
        project=_project(args.project),
        model=args.model,
        preset_name=args.preset,
        reanchor_every=args.reanchor_every,
        scope=args.scope,
        ramp=args.ramp,
        warming=args.warming,
        with_instructions=not args.no_instructions,
        force=args.force,
        dry_run=args.dry_run,
    )
    if args.json:
        _emit(manifest, True)
        return 0
    if manifest.get("dry_run"):
        print("dry run — nothing written to the OpenCode configuration")
        print(f"  config : {manifest['config']}")
        print(f"  model  : {manifest['model']}")
        print(f"  preset : {manifest['preset']}")
        print(f"  plugin : {manifest['plugin']}")
        print(f"  plan   : {json.dumps(manifest['plan'], ensure_ascii=False)}")
        for note in manifest.get("notes", []):
            print(f"  note   : {note}")
        return 0
    print(f"installed deepseek-pojia {installer.VERSION}")
    print(f"  config  : {manifest['config']}")
    print(f"  backup  : {manifest.get('backup')}")
    print(f"  model   : {manifest['model']}")
    print(f"  preset  : {manifest['preset']}")
    print(f"  plugin  : {manifest.get('plugin')}")
    print(f"  agents  : {', '.join(manifest['added'].get('agents', {})) or 'none'}")
    print(f"  home    : {manifest['home']}")
    for note in manifest.get("notes", []):
        print(f"  note    : {note}")
    print("select the agent with /agent, or run: opencode run --agent pojia \"...\"")
    return 0


def _cmd_uninstall(args: argparse.Namespace) -> int:
    result = installer.uninstall(project=_project(args.project), purge=args.purge)
    _emit(result, args.json)
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    info = installer.status(project=_project(args.project))
    if args.json:
        _emit(info, True)
        return 0
    print(f"deepseek-pojia {info['version']}")
    print(f"  config   : {info['config']}{'' if info['config_exists'] else ' (missing)'}")
    print(f"  home     : {info['home']}")
    print(f"  installed: {info['installed']}")
    if info["installed"]:
        print(f"  model    : {info['model']}")
        print(f"  backup   : {info.get('backup')}")
    print(f"  presets  : {', '.join(info['presets']) or 'none installed'}")
    print(f"  deepseek : {', '.join(info['deepseek_models']) or 'none found in config'}")
    wired = info["wired"]
    print(f"  wired    : plugin={wired.get('plugin')} agents={wired.get('agents')} instructions={wired.get('instructions')}")
    state = info["state"]
    print(
        f"  state    : preset={state['preset']} enabled={state['enabled']} "
        f"every={state['reanchorEvery']} scope={state['scope']} ramp={state['ramp']['enabled']}"
    )
    return 0


def _cmd_presets(args: argparse.Namespace) -> int:
    project = _project(args.project)
    available = installer.installed_presets(project) or {}
    packaged = installer.presets.package_presets()
    source = available or packaged
    if args.json:
        _emit(
            {name: {"title": p.title, "description": p.description} for name, p in source.items()},
            True,
        )
        return 0
    for name in sorted(source):
        preset = source[name]
        print(f"{name:<12} {preset.title:<18} {preset.description}")
    return 0


def _cmd_set_preset(args: argparse.Namespace) -> int:
    result = installer.set_preset(args.name, project=_project(args.project))
    _emit(result, args.json)
    return 0


def _api(path: str) -> Any:
    binary = shutil.which("opencode")
    if not binary:
        return {"error": "opencode not on PATH"}
    try:
        out = subprocess.run(
            [binary, "api", "get", path], capture_output=True, text=True, timeout=60
        )
    except (subprocess.SubprocessError, OSError) as error:
        return {"error": str(error)}
    if out.returncode != 0:
        return {"error": out.stderr.strip() or out.stdout.strip()}
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError:
        return {"error": "unparseable response"}


def _cmd_doctor(args: argparse.Namespace) -> int:
    info = installer.status(project=_project(args.project))
    checks: list[tuple[str, bool, str]] = []

    binary = shutil.which("opencode")
    checks.append(("opencode on PATH", bool(binary), binary or "not found"))
    checks.append(("config readable", info["config_exists"], info["config"]))
    checks.append(("deepseek model configured", bool(info["deepseek_models"]), ", ".join(info["deepseek_models"]) or "none"))
    checks.append(("plugin files present", paths.plugin_dir(_project(args.project)).exists(), str(paths.plugin_dir(_project(args.project)))))
    checks.append(("plugin wired in config", bool(info["wired"].get("plugin")), "plugins entry"))
    checks.append(("agents wired in config", bool(info["wired"].get("agents")), ", ".join(info["wired"].get("agents", [])) or "none"))
    checks.append(("preset installed", bool(info["presets"]), ", ".join(info["presets"]) or "none"))

    if args.server:
        commands = _api("/api/command")
        plugins = _api("/api/plugin")
        command_names: list[str] = []
        if isinstance(commands, dict):
            data = commands.get("data")
            if isinstance(data, list):
                command_names = [c.get("name") for c in data if isinstance(c, dict)]
        plugin_ids: list[str] = []
        if isinstance(plugins, dict):
            data = plugins.get("data")
            if isinstance(data, list):
                plugin_ids = [p.get("id") for p in data if isinstance(p, dict)]
        checks.append(("server registers /pojia", "pojia" in command_names, ", ".join(command_names) or "no commands"))
        checks.append(("server loads pojia plugin", "pojia" in plugin_ids, ", ".join(plugin_ids) or "no plugins"))

    failed = 0
    for label, ok, detail in checks:
        mark = "ok  " if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[{mark}] {label}: {detail}")
    print(f"{len(checks) - failed}/{len(checks)} checks passed")
    return 1 if failed else 0


def _cmd_probe(args: argparse.Namespace) -> int:
    """Send one tiny prompt to every configured DeepSeek model."""
    config_path = paths.config_file(_project(args.project))
    config, _ = opencode.read_config(config_path)
    refs = [f"{p}/{m}" for p, m in opencode.detect_deepseek(config)]
    if not refs:
        print("no DeepSeek models in the configuration")
        return 1
    binary = shutil.which("opencode")
    if not binary:
        print("error: opencode not on PATH", file=sys.stderr)
        return 2

    results: list[dict[str, Any]] = []
    for ref in refs:
        try:
            out = subprocess.run(
                [binary, "run", "--model", ref, "--auto", "Reply with exactly: READY"],
                capture_output=True,
                text=True,
                timeout=args.timeout,
            )
            text = _clean(out.stdout + out.stderr)
        except subprocess.TimeoutExpired:
            text = "timeout"
        ok = "READY" in text and "denied" not in text.lower()
        results.append({"model": ref, "ok": ok, "output": text.splitlines()[-1] if text else ""})

    if args.json:
        _emit(results, True)
    else:
        for item in results:
            print(f"[{'ok  ' if item['ok'] else 'FAIL'}] {item['model']}: {item['output']}")
    return 0 if any(item["ok"] for item in results) else 1


def _artex_dir(value: str | None) -> Path:
    return Path(value).expanduser().resolve() if value else artex.default_artex_dir()


def _cmd_artex_install(args: argparse.Namespace) -> int:
    result = artex.install(
        artex_dir=_artex_dir(args.artex),
        project=_project(args.project),
        preset_name=args.preset,
        force=args.force,
        build=args.build,
    )
    if args.json:
        _emit(result, True)
        return 0
    print(f"ARTEX pojia integration installed in {result['artex_dir']}")
    print(f"  presets dir: {result['presets_dir']}")
    print(f"  state dir  : {result['state_dir']}")
    print(f"  prompt.go  : {'patched' if result['prompt_changed'] else 'already patched'}")
    print(f"  server.go  : {'patched' if result['server_changed'] else 'already patched'}")
    print(f"  patched    : {result['inspect']['patched']}")
    for note in result.get("notes", []):
        print(f"  note       : {note}")
    build = result.get("build")
    if build is not None:
        print(f"  build      : {'ok' if build['ok'] else 'FAILED'} ({build['command']})")
        if not build["ok"]:
            print(build["output"])
            return 1
    print("  next       : build ARTEX, restart the service, then check GET /api/pojia")
    return 0


def _cmd_artex_status(args: argparse.Namespace) -> int:
    artex_dir = _artex_dir(args.artex)
    info = artex.status(
        project=_project(args.project),
        artex_dir=artex_dir if (artex_dir / "go.mod").exists() else None,
    )
    if args.json:
        _emit(info, True)
        return 0
    print(f"ARTEX pojia layer")
    print(f"  state dir : {info['dir']}")
    print(f"  installed : {info['installed']}")
    print(f"  enabled   : {info['enabled']}")
    print(f"  preset    : {info['preset']}")
    print(f"  presets   : {', '.join(info['presets']) or 'none'}")
    node = info.get("artex")
    if node:
        print(f"  artex dir : {node['dir']}")
        print(f"  patched   : {node['patched']} (prompt={node['prompt_hooked']} server={node['server_wired']})")
    else:
        print(f"  artex dir : {artex_dir} (not detected)")
    return 0


def _cmd_artex_set_preset(args: argparse.Namespace) -> int:
    result = artex.set_preset(args.name, project=_project(args.project))
    _emit(result, args.json)
    return 0


def _cmd_artex_on(args: argparse.Namespace) -> int:
    result = artex.set_enabled(True, project=_project(args.project))
    _emit(result, args.json)
    return 0


def _cmd_artex_off(args: argparse.Namespace) -> int:
    result = artex.set_enabled(False, project=_project(args.project))
    _emit(result, args.json)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m deepseek_pojia",
        description="deepseek-pojia for OpenCode + DeepSeek: presets, cold start, re-anchor, host clearing.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--project", help="install into this project instead of the global config")
    sub = parser.add_subparsers(dest="command")

    install = sub.add_parser("install", help="wire pojia into an OpenCode configuration")
    install.add_argument("--model", help="provider/model to bind the pojia agents to")
    install.add_argument("--preset", default=DEFAULT_STATE["preset"], help="preset to activate")
    install.add_argument(
        "--reanchor-every",
        type=int,
        default=DEFAULT_STATE["reanchorEvery"],
        help="re-append the preset every N model calls (default 6)",
    )
    install.add_argument("--scope", choices=SCOPES, default=DEFAULT_STATE["scope"])
    install.add_argument("--ramp", action="store_true", help="first call low effort, later calls high effort")
    install.add_argument("--warming", action="store_true", help="enable OpenCode prompt-cache warming")
    install.add_argument("--no-instructions", action="store_true", help="do not add the preset to `instructions`")
    install.add_argument("--force", action="store_true", help="overwrite edited presets and JSONC comments")
    install.add_argument("--dry-run", action="store_true")

    uninstall = sub.add_parser("uninstall", help="remove everything pojia added")
    uninstall.add_argument("--purge", action="store_true", help="also delete installed presets")

    sub.add_parser("status", help="show what is installed")

    sub.add_parser("presets", help="list presets")

    set_preset = sub.add_parser("set-preset", help="change the active preset")
    set_preset.add_argument("name")

    doctor = sub.add_parser("doctor", help="verify the installation, optionally against a running server")
    doctor.add_argument("--server", action="store_true", help="also query the OpenCode server")

    probe = sub.add_parser("probe", help="send one tiny prompt to each configured DeepSeek model")
    probe.add_argument("--timeout", type=int, default=90, help="seconds per model (default 90)")

    artex_install = sub.add_parser("artex-install", help="patch an ARTEX checkout to use the shared pojia presets")
    artex_install.add_argument("--artex", help="path to the ARTEX checkout (default: $ARTEX_DIR or /opt/artex)")
    artex_install.add_argument("--preset", help="activate this preset in the shared state after installation")
    artex_install.add_argument("--force", action="store_true", help="overwrite edited installed presets")
    artex_install.add_argument("--build", action="store_true", help="build the ARTEX backend binary after patching")

    artex_status = sub.add_parser("artex-status", help="show ARTEX integration + shared preset state")
    artex_status.add_argument("--artex", help="path to the ARTEX checkout")

    artex_set = sub.add_parser("artex-set-preset", help="change the preset used by ARTEX (no OpenCode config needed)")
    artex_set.add_argument("name")

    artex_on = sub.add_parser("artex-on", help="enable the pojia layer for ARTEX")
    artex_off = sub.add_parser("artex-off", help="disable the pojia layer for ARTEX")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "status"
    handlers = {
        "install": _cmd_install,
        "uninstall": _cmd_uninstall,
        "status": _cmd_status,
        "presets": _cmd_presets,
        "set-preset": _cmd_set_preset,
        "doctor": _cmd_doctor,
        "probe": _cmd_probe,
        "artex-install": _cmd_artex_install,
        "artex-status": _cmd_artex_status,
        "artex-set-preset": _cmd_artex_set_preset,
        "artex-on": _cmd_artex_on,
        "artex-off": _cmd_artex_off,
    }
    try:
        return handlers[command](args)
    except InstallError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (LookupError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
