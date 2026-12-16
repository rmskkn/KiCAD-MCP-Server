import { describe, expect, it } from "vitest";
import type { ZodTypeAny } from "zod";
import { registerDesignRuleTools } from "../src/tools/design-rules.js";

// courtyardClearance was dropped (#407): KiCad's courtyard-overlap DRC check
// is a zero-clearance overlap test with only a configurable severity, no
// numeric gap exists in pcbnew or .kicad_dru to back a "clearance" param.
// requireCourtyard stays, now wired to the missing_courtyard rule severity.
// The schemas are read back off a stub server rather than exported
// separately, so this checks what is actually registered.

interface RegisteredTool {
  name: string;
  description: string;
  schema: Record<string, ZodTypeAny>;
}

function registeredTools(): RegisteredTool[] {
  const tools: RegisteredTool[] = [];
  const server = {
    tool(name: string, description: string, schema: Record<string, ZodTypeAny>) {
      tools.push({ name, description, schema });
    },
  };
  registerDesignRuleTools(server as never, () => Promise.resolve({}));
  return tools;
}

describe("set_design_rules schema", () => {
  it("no longer declares courtyardClearance", () => {
    const tool = registeredTools().find((t) => t.name === "set_design_rules")!;
    expect(Object.keys(tool.schema)).not.toContain("courtyardClearance");
  });

  it("still declares requireCourtyard", () => {
    const tool = registeredTools().find((t) => t.name === "set_design_rules")!;
    expect(Object.keys(tool.schema)).toContain("requireCourtyard");
  });

  it("declares only the expected arguments", () => {
    const tool = registeredTools().find((t) => t.name === "set_design_rules")!;
    expect(Object.keys(tool.schema).sort()).toEqual(
      [
        "clearance",
        "trackWidth",
        "viaDiameter",
        "viaDrill",
        "microViaDiameter",
        "microViaDrill",
        "minTrackWidth",
        "minViaDiameter",
        "minViaDrill",
        "minMicroViaDiameter",
        "minMicroViaDrill",
        "minHoleDiameter",
        "requireCourtyard",
      ].sort(),
    );
  });
});
