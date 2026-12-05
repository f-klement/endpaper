/** Tests for src/components/MeterBar.tsx. */

import { renderLocalised } from "../utils";
import { describe, expect, it } from "vitest";

import MeterBar from "../../src/components/MeterBar";

function filled(container: HTMLElement): string | null {
  return container.querySelector("rect[fill]")!.getAttribute("width");
}

describe("MeterBar", () => {
  it("fills its share of the maximum", () => {
    const { container } = renderLocalised(<MeterBar value={1} max={4} />);
    expect(filled(container)).toBe("25");
  });

  it("draws an empty bar against a maximum of nothing rather than NaN", () => {
    const { container } = renderLocalised(<MeterBar value={0} max={0} />);
    expect(filled(container)).toBe("0");
  });

  it("never fills past its track", () => {
    const { container } = renderLocalised(<MeterBar value={9} max={3} />);
    expect(filled(container)).toBe("100");
  });

  it("takes its colour from the class it is given", () => {
    const { container } = renderLocalised(
      <MeterBar value={1} max={1} colorClass="text-bloom-300" />,
    );
    expect(container.querySelector("svg")).toHaveClass("text-bloom-300");
  });

  it("is hidden from a screen reader, which reads the figure beside it", () => {
    const { container } = renderLocalised(<MeterBar value={1} max={1} />);
    expect(container.querySelector("svg")).toHaveAttribute(
      "aria-hidden",
      "true",
    );
  });
});
