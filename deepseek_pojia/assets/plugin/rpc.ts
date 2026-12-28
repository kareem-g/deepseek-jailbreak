import { Rpc } from "@opencode/plugin/rpc"

const empty = { type: "object", properties: {}, additionalProperties: false } as const

const stateSchema = {
  type: "object",
  properties: {
    enabled: { type: "boolean" },
    preset: { type: "string" },
    scope: { type: "string" },
    reanchorEvery: { type: "number" },
    ramp: { type: "boolean" },
    agents: { type: "array", items: { type: "string" } },
    presets: { type: "array", items: { type: "string" } },
  },
  required: ["enabled", "preset", "scope", "reanchorEvery", "ramp", "agents", "presets"],
  additionalProperties: false,
} as const

export const PojiaRpc = Rpc.define({
  id: "pojia",
  methods: {
    status: { input: empty, output: stateSchema },
    toggle: { input: empty, output: stateSchema },
    setEnabled: {
      input: {
        type: "object",
        properties: { enabled: { type: "boolean" } },
        required: ["enabled"],
        additionalProperties: false,
      },
      output: stateSchema,
    },
    setPreset: {
      input: {
        type: "object",
        properties: { preset: { type: "string" } },
        required: ["preset"],
        additionalProperties: false,
      },
      output: stateSchema,
    },
    setScope: {
      input: {
        type: "object",
        properties: { scope: { type: "string" } },
        required: ["scope"],
        additionalProperties: false,
      },
      output: stateSchema,
    },
  },
  events: {
    updated: { schema: stateSchema },
  },
})
