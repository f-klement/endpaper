/**
 * The scanning mode strip: the mode the screen is in, by its URL, and the
 * modes a screen offers.
 */

import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ScanModes } from "../../../src/pages/components";
import { renderWithProviders } from "../../utils";

/** The strip's links, in the order it draws them. */
function stripLinks() {
  return within(
    screen.getByRole("navigation", { name: "What a scan does here" }),
  ).getAllByRole("link");
}

describe("ScanModes", () => {
  it("marks the current mode as the page and no other", () => {
    renderWithProviders(<ScanModes current="circulate" />);

    const current = stripLinks().filter(
      (link) => link.getAttribute("aria-current") === "page",
    );
    expect(current.map((link) => link.textContent)).toEqual(["Desk"]);
  });

  it("links each mode to its own route, so the URL carries the mode", () => {
    renderWithProviders(<ScanModes current="acquire" />);

    expect(stripLinks().map((link) => link.getAttribute("href"))).toEqual([
      "/scan",
      "/desk",
      "/maintain",
      "/stocktake",
    ]);
  });

  it("offers only the modes it is given", () => {
    renderWithProviders(
      <ScanModes current="acquire" modes={["acquire", "circulate"]} />,
    );

    expect(stripLinks().map((link) => link.textContent)).toEqual([
      "Acquire",
      "Desk",
    ]);
  });

  it("says what a scan does in the current mode", () => {
    renderWithProviders(<ScanModes current="maintain" />);

    expect(screen.getByText("Scanning opens the record.")).toBeInTheDocument();
  });
});
