/** Tests for src/pages/SettingsPage/DevicesSettingsPage/types.ts. */

import { describe, expect, it } from "vitest";

import { printerLoad } from "../../../../src/pages/SettingsPage/DevicesSettingsPage/types";

const PRINTER = { id: 1, name: "Desk", created_at: "2026-11-20T10:00:00Z" };

describe("printerLoad", () => {
  it("names a paper size the same in every language", () => {
    expect(printerLoad({ ...PRINTER, paper: "a5", stock: null })).toBe("A5");
  });

  it("names a label stock by its own name", () => {
    expect(printerLoad({ ...PRINTER, paper: null, stock: "Avery L7651" })).toBe(
      "Avery L7651",
    );
  });
});
