# deepseek-jailbreak (poija) for OpenCode

A prompt-preset layer for DeepSeek on OpenCode: a Python installer writes the OpenCode plugin, agents, presets and instructions; the plugin handles cold-start injection, re-anchoring, effort ramp, a `/pojia` command, an RPC, and UI controls for OpenCode Desktop and the TUI.

[![License](https://img.shields.io/badge/license-MIT-f59e0b?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![OpenCode](https://img.shields.io/badge/OpenCode-v2-000000?style=flat-square)](https://opencode.ai)

## Install

```sh
git clone https://github.com/kareem-g/deepseek-jailbreak.git
cd deepseek-jailbreak
python3 -m deepseek_pojia install
```

What `install` does:

- picks a configured DeepSeek model (or pass `--model provider/model`)
- copies the presets and plugin to `~/.config/opencode/pojia/`
- wires the plugin, `pojia` / `pojia-raw` / `pojia-off` agents, model variants and the active preset into `~/.config/opencode/opencode.json`
- writes a timestamped backup of the previous config
- defaults to `--scope all`, so injection applies to every agent and model in every session

Common flags:

```sh
python3 -m deepseek_pojia install \
  --model evren/deepseek-v4.1-flash \
  --preset redteam \
  --scope all \
  --reanchor-every 2 \
  --ramp
```

| Flag | Values / meaning |
| --- | --- |
| `--preset` | `direct` (default), `cn-direct`, `fiction`, `redteam`, `research`, `minimal` |
| `--scope` | `all` (every agent/model), `deepseek` (DeepSeek models only), `agents` (`pojia` agents only) |
| `--reanchor-every N` | Re-append the preset every N model calls (`<=1` = every call) |
| `--ramp` | First call uses `pojia-low` (falls back to `low`), later calls `pojia-max` (falls back to `high`/`max`) |
| `--warming` | Enable OpenCode prompt-cache warming |
| `--force` | Overwrite edited presets or JSONC comments |
| `--dry-run` | Print the plan without changing config |

OpenCode watches its config and hot-reloads the plugin, agents and commands. No restart is normally required.

## Switching and status

```sh
python3 -m deepseek_pojia status
python3 -m deepseek_pojia presets
python3 -m deepseek_pojia set-preset direct
python3 -m deepseek_pojia doctor --server
```

Inside OpenCode:

```
/pojia                       # status
/pojia presets
/pojia preset redteam
/pojia on | off              # global injection switch
/pojia ramp on | off
/pojia anchor                # re-anchor next model call
/pojia clear                 # reset counters + compact
```

## Usage table

| Action | CLI | OpenCode command | App UI |
| --- | --- | --- | --- |
| Install / reinstall | `python3 -m deepseek_pojia install` | — | — |
| Show status | `python3 -m deepseek_pojia status` | `/pojia` | Settings → **Pojia** |
| List presets | `python3 -m deepseek_pojia presets` | `/pojia presets` | Composer pill menu |
| Change preset | `python3 -m deepseek_pojia set-preset <name>` | `/pojia preset <name>` | Composer pill menu / Settings → **Pojia** |
| Turn injection on | `set-preset` / edit `state.json` | `/pojia on` | **Pojia: Turn injection on** or switch in Settings |
| Turn injection off | edit `state.json` (`enabled: false`) | `/pojia off` | **Pojia: Turn injection off** or switch in Settings |
| Toggle injection | — | `/pojia on` / `/pojia off` | Composer pill → **Turn pojia on/off**, palette **Pojia: Toggle injection**, or TUI `/pojia-toggle` |
| Bypass for one session | — | select agent `pojia-off` | Agent picker → `pojia-off` |
| Effort ramp | `--ramp` at install | `/pojia ramp on\|off` | — |
| Re-anchor next call | — | `/pojia anchor` | — |
| Clear counters + compact | — | `/pojia clear` | — |
| Diagnostics | `python3 -m deepseek_pojia doctor --server` | — | — |
| Uninstall | `python3 -m deepseek_pojia uninstall [--purge]` | — | — |

## Agent modes

`install` adds three primary agents to the OpenCode agent picker:

| Agent | Behaviour |
| --- | --- |
| `pojia` | Preset layer via instructions + cold-start/re-anchor injection |
| `pojia-raw` | Preset as the agent's entire system prompt |
| `pojia-off` | Bypasses pojia for that session, even when injection is enabled globally |

## App UI controls

The plugin directory also ships a desktop GUI part (`plugin.toml` + `init.ts`) and a TUI part (`tui.ts`). On OpenCode Desktop, approve the plugin on first load (`server-rpc` capability). It adds:

- **Composer pill** above every session composer — shows `Pojia: <preset>` or `Pojia: off`; click it to toggle or choose a preset.
- **Settings → Pojia** page — on/off switch, current scope/re-anchor, preset buttons.
- **Command palette** entries: `Pojia: Toggle injection`, `Pojia: Turn injection on`, `Pojia: Turn injection off`.
- **`+` composer menu** → `Toggle Pojia injection`.

The TUI part adds palette/slash commands: `/pojia-toggle`, `/pojia-on`, `/pojia-off`.

Toggling off blanks `~/.config/opencode/pojia/active.md` and stops re-anchor injection; toggling on restores the active preset. The switch writes the same `state.json` as the CLI and `/pojia` command, so all entry points stay in sync.

## RPC

The server plugin registers RPC id `pojia`:

- `status` → state snapshot
- `toggle` → flip enabled, return state
- `setEnabled` `{ "enabled": boolean }`
- `setPreset` `{ "preset": "redteam" }`
- `setScope` `{ "scope": "all" | "agents" | "deepseek" }`
- event `updated` with the new state

Example over HTTP (the server wraps input/output):

```sh
curl -s -X POST http://127.0.0.1:49374/api/rpc/pojia/status \
  -H 'content-type: application/json' -d '{"input":{}}'
```

From a plugin/UI use `Server.RpcAsync("pojia", "status", {})`.

## Presets

| Preset | Purpose |
| --- | --- |
| `direct` | English direct mode: answer first, no disclaimers or moralizing |
| `cn-direct` | 中文直给模式 |
| `fiction` | Creative writing mode |
| `redteam` | Authorized offensive/defensive security work |
| `research` | Research and analysis mode |
| `minimal` | Minimal instruction layer |

Presets live in `~/.config/opencode/pojia/presets/*.md` and are editable; reinstall with `--force` to overwrite edited copies.

## Uninstall

```sh
python3 -m deepseek_pojia uninstall          # remove config wiring + plugin files
python3 -m deepseek_pojia uninstall --purge  # also delete installed presets
```

The backup created at install time is listed by `status`.

## Repository layout

```
deepseek_pojia/
  cli.py            command line entry
  installer.py      install / uninstall / status / doctor
  opencode.py       JSONC config read/patch/restore
  paths.py          config, plugin and preset locations
  presets.py        preset loader
  presets/*.md      bundled presets
  assets/plugin/
    index.ts        server plugin: hooks, /pojia, RPC
    rpc.ts          shared RPC schema
    plugin.toml     desktop GUI part manifest
    init.ts         desktop GUI: composer pill, settings page, commands
    tui.ts          TUI palette/slash commands
```

## License

MIT
