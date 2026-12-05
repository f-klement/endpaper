/**
 * Tests for src/pages/components/ScannerShell.tsx. The lazy scanner it exports
 * is driven by every page that opens a camera; what the first load leaves out
 * is `tests/firstLoad.test.ts`.
 */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { lazy, Suspense } from "react";
import { describe, expect, it } from "vitest";

import {
  orReaderUnloaded,
  readIsbnBarcode,
} from "../../../src/pages/components/ScannerShell";
import { ErrorBoundary } from "../../../src/pages/errors";
import { renderLocalised } from "../../utils";

/** The reader as it is when its chunk will not load. */
function unloadedReader() {
  return lazy(
    orReaderUnloaded<object>(() =>
      Promise.reject(
        new TypeError("Failed to fetch dynamically imported module"),
      ),
    ),
  );
}

describe("the reader whose code will not load", () => {
  it("says so in its own frame", async () => {
    const Reader = unloadedReader();
    renderLocalised(
      <Suspense>
        <Reader />
      </Suspense>,
    );

    expect(
      await screen.findByText(
        "The scanner did not load. Reloading the page brings it back; a typed ISBN still works.",
      ),
    ).toBeInTheDocument();
  });

  it("leaves the page and its typed field as they were", async () => {
    // Thrown instead, the failure reaches the page's boundary, which replaces
    // the whole screen and the half entered number with it.
    const Reader = unloadedReader();
    renderLocalised(
      <ErrorBoundary>
        <input aria-label="ISBN" />
        <Suspense>
          <Reader />
        </Suspense>
      </ErrorBoundary>,
    );
    await userEvent.setup().type(screen.getByLabelText("ISBN"), "978044");

    await screen.findByText("Camera unavailable");
    expect(screen.getByLabelText("ISBN")).toHaveValue("978044");
  });
});

describe("readIsbnBarcode", () => {
  it.each(["9780441013593", "9791234567896", "0441013597"])(
    "accepts %s",
    (code) => {
      expect(readIsbnBarcode(code)).not.toBeNull();
    },
  );

  it("accepts an ISBN-10 ending in X", () => {
    // Roughly one ISBN-10 in eleven ends this way, and the previous regex
    // rejected every one of them.
    expect(readIsbnBarcode("043942089X")).not.toBeNull();
  });

  it("returns the canonical ISBN-13 for an ISBN-10 barcode", () => {
    // So a paperback's ISBN-10 barcode and its ISBN-13 reprint resolve to one
    // book rather than two catalogue entries.
    expect(readIsbnBarcode("0441013597")).toBe("9780441013593");
  });

  it.each([
    ["1234567890123", "an EAN-13 that is not Bookland"],
    ["5012345678900", "a real product barcode"],
    ["9780441013594", "a book ISBN with one digit misread"],
    ["12345", "too short"],
    ["97804410135931", "too long"],
    ["", "empty"],
  ])("rejects %s (%s)", (code) => {
    expect(readIsbnBarcode(code)).toBeNull();
  });
});
