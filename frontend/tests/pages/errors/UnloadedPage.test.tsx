/** Tests for src/pages/errors/UnloadedPage.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Locale } from "../../../src/api/generated/model";
import { de } from "../../../src/i18n";
import UnloadedPage from "../../../src/pages/errors/UnloadedPage";
import { renderLocalised } from "../../utils";

describe("UnloadedPage", () => {
  it("reloads the document rather than retrying the render", async () => {
    // A failed import() is remembered for the life of the page, so only a new
    // document can load the screen.
    const location = window.location;
    const reload = vi.fn<Location["reload"]>();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...location, reload },
    });
    try {
      renderLocalised(<UnloadedPage />);
      await userEvent
        .setup()
        .click(screen.getByRole("button", { name: "Reload the page" }));
    } finally {
      Object.defineProperty(window, "location", {
        configurable: true,
        value: location,
      });
    }

    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("is translated", () => {
    renderLocalised(<UnloadedPage />, { locale: Locale.de });
    expect(screen.getByText(de["error.unloaded.title"])).toBeInTheDocument();
  });
});
