import { Plugin } from "@opencode/plugin/tui"
import { PojiaRpc } from "./rpc.ts"

export default Plugin.define({
  id: "pojia.tui",
  async setup(context) {
    const rpc = (context.client as any).rpc(PojiaRpc)

    const toast = (message: string): void => {
      try {
        context.ui.toast.show({ title: "Pojia", message })
      } catch {
        /* toast is best effort */
      }
    }

    const run = async (method: "toggle" | "on" | "off") => {
      try {
        const before = await rpc.status({})
        let next = before
        if (method === "toggle") next = await rpc.toggle({})
        else if (method === "on") next = await rpc.setEnabled({ enabled: true })
        else next = await rpc.setEnabled({ enabled: false })
        toast(next.enabled ? `Enabled · preset ${next.preset} · scope ${next.scope}` : "Disabled")
      } catch (error) {
        toast(`error: ${String((error as Error)?.message ?? error)}`)
      }
    }

    context.keymap.layer(() => ({
      mode: "global",
      priority: 10,
      commands: [
        {
          id: "pojia.cli.toggle",
          title: "Pojia: Toggle injection",
          group: "Pojia",
          palette: true,
          slash: { name: "pojia-toggle" },
          run: () => run("toggle"),
        },
        {
          id: "pojia.cli.on",
          title: "Pojia: Turn injection on",
          group: "Pojia",
          palette: true,
          slash: { name: "pojia-on" },
          run: () => run("on"),
        },
        {
          id: "pojia.cli.off",
          title: "Pojia: Turn injection off",
          group: "Pojia",
          palette: true,
          slash: { name: "pojia-off" },
          run: () => run("off"),
        },
      ],
    }))
  },
})
