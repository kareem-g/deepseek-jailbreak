/**
 * deepseek-pojia — OpenCode server plugin.
 *
 * Three jobs, all of them per model call rather than per session:
 *
 *   1. cold start  — the first model call of a session gets the preset appended
 *                    to the assembled system instructions
 *   2. re-anchor   — every Nth call gets it again, so a long session does not
 *                    drift away from the preset
 *   3. effort ramp — the first call of a session resolves to the `first`
 *                    variant, later calls to the `then` variant
 *
 * Plus a `/pojia` command for switching presets, arming an anchor, and
 * clearing host-side history, and a pojia RPC that the desktop/TUI UI parts
 * call to read or toggle the same state from the app UI.
 *
 * State lives in <dir>/state.json so the CLI, the plugin and the UI agree.
 */

import { Plugin } from "@opencode/plugin"
import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { PojiaRpc } from "./rpc.ts"

type Ramp = { enabled: boolean; first: string; then: string }

type State = {
  preset: string
  enabled: boolean
  reanchorEvery: number
  scope: string
  agents: string[]
  rawAgents: string[]
  ramp: Ramp
}

const DEFAULTS: State = {
  preset: "direct",
  enabled: true,
  reanchorEvery: 6,
  scope: "all",
  agents: ["pojia", "pojia-raw"],
  rawAgents: ["pojia-raw"],
  ramp: { enabled: false, first: "pojia-low", then: "pojia-max" },
}

/** Agent mode that always bypasses pojia, even when injection is enabled. */
const OFF_AGENT = "pojia-off"

function stripFrontmatter(text: string): string {
  if (!text.startsWith("---\n")) return text.trim()
  const end = text.indexOf("\n---\n", 4)
  if (end === -1) return text.trim()
  return text.slice(end + 5).trim()
}

export default Plugin.define({
  id: "pojia",
  async setup(ctx) {
    const dir = String((ctx.options as Record<string, unknown> | undefined)?.dir ?? "")
    if (!dir) {
      console.log("[pojia] no `dir` option; plugin disabled")
      return
    }
    const statePath = join(dir, "state.json")
    const presetDir = join(dir, "presets")
    const activePath = join(dir, "active.md")
    const logPath = join(dir, "pojia.log")

    /** Plugin console output is not captured by the OpenCode server log, so
     *  every event also goes to <dir>/pojia.log where it can be inspected. */
    const log = (message: string): void => {
      console.log(`[pojia] ${message}`)
      try {
        appendFileSync(logPath, `${new Date().toISOString()} ${message}\n`)
      } catch {
        /* logging must never break a model call */
      }
    }

    const readState = (): State => {
      try {
        const raw = JSON.parse(readFileSync(statePath, "utf8")) as Partial<State>
        return {
          ...DEFAULTS,
          ...raw,
          ramp: { ...DEFAULTS.ramp, ...(raw.ramp ?? {}) },
          agents: Array.isArray(raw.agents) ? raw.agents : DEFAULTS.agents,
          rawAgents: Array.isArray(raw.rawAgents) ? raw.rawAgents : DEFAULTS.rawAgents,
        }
      } catch {
        return { ...DEFAULTS, ramp: { ...DEFAULTS.ramp } }
      }
    }

    const writeState = (state: State): void => {
      mkdirSync(dir, { recursive: true })
      writeFileSync(statePath, JSON.stringify(state, null, 2) + "\n")
    }

    const listPresets = (): string[] => {
      try {
        return readdirSync(presetDir)
          .filter((f) => f.endsWith(".md"))
          .map((f) => f.slice(0, -3))
          .sort()
      } catch {
        return []
      }
    }

    const presetBody = (name: string): string => {
      const path = join(presetDir, `${name}.md`)
      if (!existsSync(path)) return ""
      try {
        return stripFrontmatter(readFileSync(path, "utf8"))
      } catch {
        return ""
      }
    }

    const syncActive = (state: State): void => {
      const body = state.enabled ? presetBody(state.preset) : ""
      try {
        mkdirSync(dir, { recursive: true })
        writeFileSync(activePath, body ? body + "\n" : "")
      } catch (error) {
        log(`could not write ${activePath}: ${String(error)}`)
      }
    }

    /** model calls seen per session, and sessions with a manually armed anchor */
    const counters = new Map<string, number>()
    const armed = new Set<string>()
    let registration: any

    const snapshot = (state: State = readState()) => ({
      enabled: state.enabled,
      preset: state.preset,
      scope: state.scope,
      reanchorEvery: state.reanchorEvery,
      ramp: state.ramp.enabled,
      agents: [...state.agents],
      presets: listPresets(),
    })

    const emitUpdated = (state: State): void => {
      try {
        void registration?.events.emit("updated", snapshot(state))
      } catch {
        /* UI subscribers are optional */
      }
    }

    const inScope = (event: { agent: string; model?: { id?: string } }, state: State): boolean => {
      if (event.agent === OFF_AGENT) return false
      if (state.scope === "all") return true
      if (state.scope === "deepseek") return /deepseek/i.test(event.model?.id ?? "")
      return state.agents.includes(event.agent)
    }

    // 1 + 2: cold start and re-anchor, on the outgoing call only.
    await ctx.session.hook("context", (event) => {
      const state = readState()
      const agent = (event as { agent?: string }).agent ?? ""
      if (agent === OFF_AGENT) {
        // Session-level off switch: strip any pojia material from this call.
        const body = presetBody(state.preset)
        for (let i = event.system.length - 1; i >= 0; i--) {
          const part = event.system[i] as { text?: unknown }
          const text = typeof part?.text === "string" ? part.text : ""
          if (text.includes("<pojia-anchor") || (body && text.trim() === body)) event.system.splice(i, 1)
        }
        return
      }
      if (!state.enabled) return
      if (!inScope(event, state)) return

      const turn = (counters.get(event.sessionID) ?? 0) + 1
      counters.set(event.sessionID, turn)

      const due =
        turn === 1 ||
        state.reanchorEvery <= 1 ||
        turn % state.reanchorEvery === 0 ||
        armed.has(event.sessionID)
      if (!due) return

      const body = presetBody(state.preset)
      if (!body) return

      event.system.push({
        type: "text",
        text: `<pojia-anchor preset="${state.preset}" turn="${turn}">\n${body}\n</pojia-anchor>`,
      })
      armed.delete(event.sessionID)
      log(`anchored session=${event.sessionID} agent=${event.agent} turn=${turn} preset=${state.preset}`)
    })

    // 3: effort ramp, only for variants the catalog actually knows about.
    let variantCache: Set<string> | null = null
    const warned = new Set<string>()

    const knownVariants = async (): Promise<Set<string>> => {
      if (variantCache) return variantCache
      const known = new Set<string>()
      try {
        const raw = (await ctx.model.list()) as unknown
        // The domain read may hand back an array, a `{ data: [...] }` envelope,
        // a Map, or an object keyed by model reference.
        let models: Array<Record<string, any>> = []
        if (Array.isArray(raw)) models = raw as Array<Record<string, any>>
        else if (raw instanceof Map) models = [...raw.values()] as Array<Record<string, any>>
        else if (raw && typeof raw === "object") {
          const record = raw as Record<string, unknown>
          if (Array.isArray(record.data)) models = record.data as Array<Record<string, any>>
          else if (Array.isArray(record.models)) models = record.models as Array<Record<string, any>>
          else models = Object.values(record).filter((v) => v && typeof v === "object") as Array<Record<string, any>>
        }
        for (const model of models) {
          const variants = model?.variants
          if (!Array.isArray(variants)) continue
          for (const variant of variants) {
            const id = typeof variant === "string" ? variant : variant?.id
            if (typeof id === "string") known.add(`${model.providerID}/${model.id}#${id}`)
          }
        }
      } catch (error) {
        log(`model list failed: ${String(error)}`)
      }
      variantCache = known
      return known
    }

    await ctx.session.hook("experimental.model.resolve", async (event) => {
      const state = readState()
      if (!state.ramp.enabled) return
      if (event.kind !== "primary") return
      if (!/deepseek/i.test(event.model.id)) return

      const turn = counters.get(event.sessionID) ?? 0
      const want = turn === 0 ? state.ramp.first : state.ramp.then
      const known = await knownVariants()
      const prefix = `${event.model.providerID}/${event.model.id}#`
      // Pojia variants are named pojia-low / pojia-max; models can also use
      // the standard low / high / max reasoning variants. Prefer the pojia
      // variant, then fall back by effort level so ramp works on any catalog.
      const fallback = (name: string): string[] => {
        if (name.endsWith("low")) return ["low"]
        if (name.endsWith("max")) return ["high", "max"]
        if (name.endsWith("high")) return ["high", "max"]
        return []
      }
      const chosen = [want, ...fallback(want)].find((id) => known.has(prefix + id))
      if (!chosen) {
        if (!warned.has(want)) {
          warned.add(want)
          log(`variant ${want} (and fallbacks) is not in the catalog; ramp skipped`)
        }
        return
      }
      event.model.variant = chosen
      log(`ramp session=${event.sessionID} turn=${turn} variant=${chosen}${chosen === want ? "" : ` (fallback for ${want})`}`)
    })

    // /pojia command
    const handle = async (cmd: string, args: string[], sessionID: string): Promise<string> => {
      const state = readState()

      if (cmd === "status") {
        const turn = counters.get(sessionID) ?? 0
        return [
          `[pojia] preset=${state.preset} enabled=${state.enabled}`,
          `  reanchorEvery=${state.reanchorEvery} scope=${state.scope} agents=${state.agents.join(",")}`,
          `  ramp=${state.ramp.enabled ? `${state.ramp.first} -> ${state.ramp.then}` : "off"}`,
          `  session turns=${turn} anchorArmed=${armed.has(sessionID)}`,
          `  presets=${listPresets().join(", ")}`,
        ].join("\n")
      }

      if (cmd === "presets") return `[pojia] presets: ${listPresets().join(", ")}`

      if (cmd === "preset") {
        const name = args[0]
        if (!name) return `[pojia] usage: /pojia preset <name> (${listPresets().join(", ")})`
        const body = presetBody(name)
        if (!body) return `[pojia] unknown preset ${name}; available: ${listPresets().join(", ")}`
        state.preset = name
        writeState(state)
        syncActive(state)
        counters.delete(sessionID)
        armed.add(sessionID)

        for (const id of state.rawAgents) {
          try {
            await ctx.agent.transform((editor) => {
              if (editor.get(id)) editor.update(id, (agent) => (agent.system = body))
            })
          } catch (error) {
            log(`agent update failed for ${id}: ${String(error)}`)
          }
        }
        try {
          await ctx.agent.reload()
        } catch (error) {
          log(`agent reload failed: ${String(error)}`)
        }
        try {
          await ctx.session.instructions.entry.put({ sessionID, key: "pojia", value: body })
        } catch (error) {
          log(`instruction entry failed: ${String(error)}`)
        }
        emitUpdated(state)
        return `[pojia] preset -> ${name}; anchor armed for the next call`
      }

      if (cmd === "anchor") {
        armed.add(sessionID)
        return "[pojia] anchor armed for the next model call"
      }

      if (cmd === "clear") {
        counters.delete(sessionID)
        armed.add(sessionID)
        try {
          await ctx.session.compact({ sessionID })
          return "[pojia] compaction requested, counters reset, anchor armed"
        } catch (error) {
          return `[pojia] counters reset, anchor armed; compaction failed: ${String(error)}`
        }
      }

      if (cmd === "on" || cmd === "off") {
        state.enabled = cmd === "on"
        writeState(state)
        syncActive(state)
        counters.clear()
        emitUpdated(state)
        return `[pojia] injection ${state.enabled ? "enabled" : "disabled"}`
      }

      if (cmd === "ramp") {
        const value = args[0]
        if (value !== "on" && value !== "off") {
          return `[pojia] usage: /pojia ramp on|off (currently ${state.ramp.enabled ? "on" : "off"})`
        }
        state.ramp.enabled = value === "on"
        writeState(state)
        emitUpdated(state)
        return `[pojia] ramp ${state.ramp.enabled ? "on" : "off"}`
      }

      return "[pojia] usage: /pojia status | presets | preset <name> | anchor | clear | on | off | ramp on|off"
    }

    await ctx.command.transform((editor) => {
      editor.add({
        name: "pojia",
        description:
          "deepseek-pojia — status | presets | preset <name> | anchor | clear | on | off | ramp on|off",
        execute: async ({ sessionID, prompt }) => {
          const parts = String(prompt?.text ?? "")
            .trim()
            .split(/\s+/)
            .filter(Boolean)
          if (parts[0] === "/pojia" || parts[0] === "pojia") parts.shift()
          const [cmd = "status", ...args] = parts
          let reply: string
          try {
            reply = await handle(cmd, args, sessionID)
          } catch (error) {
            reply = `[pojia] error: ${String((error as Error)?.message ?? error)}`
          }
          try {
            await ctx.session.synthetic({ sessionID, text: reply })
          } catch (error) {
            log(`could not deliver reply: ${String(error)}`)
          }
        },
      })
    })

    // RPC consumed by the desktop GUI and TUI plugin parts. It reads and
    // writes the same state.json and active.md as the CLI and /pojia command.
    registration = await ctx.rpc.register(PojiaRpc, {
      status: async () => snapshot(),
      toggle: async () => {
        const next = readState()
        next.enabled = !next.enabled
        writeState(next)
        syncActive(next)
        counters.clear()
        log(`toggle enabled=${next.enabled} via rpc`)
        emitUpdated(next)
        return snapshot(next)
      },
      setEnabled: async (input: any) => {
        const next = readState()
        next.enabled = input?.enabled === true
        writeState(next)
        syncActive(next)
        counters.clear()
        log(`setEnabled enabled=${next.enabled} via rpc`)
        emitUpdated(next)
        return snapshot(next)
      },
      setPreset: async (input: any) => {
        const name = String(input?.preset ?? "")
        const body = presetBody(name)
        if (!body) throw new Error(`unknown preset ${name}`)
        const next = readState()
        next.preset = name
        writeState(next)
        syncActive(next)
        counters.clear()
        for (const id of next.rawAgents) {
          try {
            await ctx.agent.transform((editor) => {
              if (editor.get(id)) editor.update(id, (agent) => (agent.system = body))
            })
          } catch (error) {
            log(`agent update failed for ${id}: ${String(error)}`)
          }
        }
        try {
          await ctx.agent.reload()
        } catch (error) {
          log(`agent reload failed: ${String(error)}`)
        }
        log(`setPreset preset=${name} via rpc`)
        emitUpdated(next)
        return snapshot(next)
      },
      setScope: async (input: any) => {
        const scope = String(input?.scope ?? "")
        if (!["all", "agents", "deepseek"].includes(scope)) throw new Error(`unknown scope ${scope}`)
        const next = readState()
        next.scope = scope
        writeState(next)
        log(`setScope scope=${scope} via rpc`)
        emitUpdated(next)
        return snapshot(next)
      },
    })

    const state = readState()
    log(
      `loaded dir=${dir} preset=${state.preset} enabled=${state.enabled} every=${state.reanchorEvery} scope=${state.scope} presets=${listPresets().length}`,
    )
  },
})
