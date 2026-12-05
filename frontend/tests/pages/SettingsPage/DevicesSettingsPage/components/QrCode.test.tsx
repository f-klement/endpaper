/** Tests for src/pages/SettingsPage/DevicesSettingsPage/components/QrCode.tsx. */

import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import QrCode from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/components/QrCode";
import { renderLocalised } from "../../../../utils";

function modules(value: string): string[] {
  const { unmount } = renderLocalised(<QrCode value={value} label="code" />);
  const drawn = [...screen.getByRole("img").querySelectorAll("rect")]
    .slice(1)
    .map((rect) => `${rect.getAttribute("x")}:${rect.getAttribute("y")}`);
  unmount();
  return drawn;
}

describe("QrCode", () => {
  it("is one picture named by its label", () => {
    renderLocalised(<QrCode value="https://lib.example" label="Join code" />);
    expect(screen.getByRole("img", { name: "Join code" })).toBeInTheDocument();
  });

  it("leaves a quiet zone of four modules round the code", () => {
    const drawn = modules("https://lib.example").map((at) =>
      at.split(":").map(Number),
    );
    expect(Math.min(...drawn.flat())).toBe(4);
  });

  it("draws a different code for a different value", () => {
    expect(modules("https://lib.example/enrol#a")).not.toEqual(
      modules("https://lib.example/enrol#b"),
    );
  });
});
