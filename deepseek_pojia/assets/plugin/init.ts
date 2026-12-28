import plugin from "@opencode/plugin"
import ui from "@opencode/ui"

type PojiaState = {
  enabled: boolean
  preset: string
  scope: string
  reanchorEvery: number
  ramp: boolean
  agents: string[]
  presets: string[]
}

const EMPTY: PojiaState = {
  enabled: false,
  preset: "",
  scope: "all",
  reanchorEvery: 6,
  ramp: false,
  agents: [],
  presets: [],
}

export default plugin.defineWindow((ctx) => {
  const Server = ctx.GetService("Server")
  const Toast = ctx.GetService("Toast")
  const changed = ctx.CreateSignal()

  let st: PojiaState = EMPTY
  let loaded = false

  const apply = (next: Partial<PojiaState> | undefined): void => {
    if (!next) return
    st = {
      ...st,
      ...next,
      enabled: next.enabled === true,
      preset: typeof next.preset === "string" ? next.preset : st.preset,
      scope: typeof next.scope === "string" ? next.scope : st.scope,
      reanchorEvery: typeof next.reanchorEvery === "number" ? next.reanchorEvery : st.reanchorEvery,
      ramp: next.ramp === true,
      agents: Array.isArray(next.agents) ? next.agents : st.agents,
      presets: Array.isArray(next.presets) ? next.presets : st.presets,
    }
    loaded = true
    changed.Fire()
  }

  const fail = (text: string): void => {
    try {
      Toast.Error("Pojia", text)
    } catch {
      /* toast is best effort */
    }
  }

  const call = async (method: string, input: Record<string, unknown> = {}): Promise<PojiaState | null> => {
    try {
      const res = await Server.RpcAsync("pojia", method, input)
      if (!res?.ok) {
        fail(res?.error ? String(res.error) : `${method} failed`)
        return null
      }
      const json = (res.json ?? {}) as Record<string, any>
      const inner = json.output && typeof json.output === "object" ? json.output : json
      const data = (inner.data && typeof inner.data === "object" ? inner.data : inner) as Partial<PojiaState>
      apply(data)
      return st
    } catch (error) {
      fail(String((error as Error)?.message ?? error))
      return null
    }
  }

  const refresh = (): Promise<PojiaState | null> => call("status")
  const toggle = (): Promise<PojiaState | null> => call("toggle")
  const setEnabled = (enabled: boolean): Promise<PojiaState | null> => call("setEnabled", { enabled })
  const setPreset = (preset: string): Promise<PojiaState | null> => call("setPreset", { preset })

  // Keep every window in sync when another UI, /pojia command, or CLI changes state.
  try {
    const events = Server.OnEvent("rpc.pojia.updated", { allServers: true })
    events.Connect((event: any) => {
      const raw = event?.data?.output ?? event?.data?.data ?? event?.data
      const data = raw && typeof raw === "object" && raw.data && typeof raw.data === "object" ? raw.data : raw
      if (data && typeof data === "object" && "enabled" in data) apply(data as Partial<PojiaState>)
    })
  } catch {
    /* older hosts without RPC events still refresh after local actions */
  }

  task.spawn(async () => {
    await refresh()
  })

  const pillLabel = (): string => (st.enabled ? `Pojia: ${st.preset || "on"}` : "Pojia: off")

  const menuRows = () => [
    {
      id: "toggle",
      label: st.enabled ? "Turn pojia off" : "Turn pojia on",
      run: () => {
        void toggle()
      },
    },
    ...st.presets.map((preset) => ({
      id: `preset.${preset}`,
      label: `Preset: ${preset}`,
      detail: preset === st.preset ? "active" : undefined,
      run: () => {
        void setPreset(preset)
      },
    })),
  ]

  ctx.AddComposerPill({
    id: "status",
    order: 10,
    show: () => ({
      label: loaded ? pillLabel() : "Pojia…",
      title: "deepseek-pojia injection controls",
      rows: menuRows(),
    }),
  })

  ctx.AddMenuItem({
    id: "toggle",
    menu: "composer.add",
    title: "Toggle Pojia injection",
    run: () => {
      void toggle()
    },
  })

  ctx.AddCommand({
    id: "toggle",
    title: "Pojia: Toggle injection",
    description: "Turn deepseek-pojia prompt injection on or off",
    keywords: "pojia preset jailbreak anchor",
    group: "Pojia",
    run: async () => {
      const next = await toggle()
      if (next) Toast.Info("Pojia", next.enabled ? `Enabled · ${next.preset}` : "Disabled")
    },
  })

  ctx.AddCommand({
    id: "on",
    title: "Pojia: Turn injection on",
    group: "Pojia",
    run: async () => {
      const next = await setEnabled(true)
      if (next) Toast.Success("Pojia", `Enabled · ${next.preset}`)
    },
  })

  ctx.AddCommand({
    id: "off",
    title: "Pojia: Turn injection off",
    group: "Pojia",
    run: async () => {
      const next = await setEnabled(false)
      if (next) Toast.Info("Pojia", "Disabled")
    },
  })

  ctx.AddSettingsPage({
    id: "pojia",
    title: "Pojia",
    description: "deepseek-pojia prompt preset layer",
    render: (view) =>
      view.Memo("pojia-settings", `${loaded}:${st.enabled}:${st.preset}:${st.scope}:${changed.Version()}`, () =>
        ui.col({ w: "full", pad: 16, gap: 12 }, [
          ui.row({ gap: 12, align: "center" }, [
            ui.text("Prompt injection", { weight: "semibold" }),
            ui.switch({
              checked: st.enabled,
              onChange: view.Handler((ev: any) => {
                void setEnabled(ev?.checked === true)
              }),
            }),
          ]),
          ui.text(
            loaded
              ? `${st.enabled ? "Enabled" : "Disabled"} · preset ${st.preset} · scope ${st.scope} · re-anchor every ${st.reanchorEvery} call(s)`
              : "Loading pojia state…",
            { size: 12, color: "text-weak" },
          ),
          ui.text("Preset", { size: 12, color: "text-weak" }),
          ui.row(
            { gap: 8, wrap: true },
            st.presets.map((preset) =>
              ui.button({
                key: `preset-${preset}`,
                text: preset,
                size: "small",
                onPress: view.Handler(() => {
                  void setPreset(preset)
                }),
              }),
            ),
          ),
          ui.text(
            "The control updates the same state.json used by /pojia and the CLI. Selecting the pojia-off agent bypasses injection for that session.",
            { size: 12, color: "text-weak" },
          ),
        ]),
      ),
  })
})
