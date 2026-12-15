/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/ImportBatchesSection.tsx. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  RecordOrigin,
  type ImportBatchOut,
} from "../../../../../src/api/generated/model";
import ImportBatchesSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/ImportBatchesSection";
import { renderLocalised } from "../../../../utils";

function batch(overrides: Partial<ImportBatchOut> = {}): ImportBatchOut {
  return {
    id: 7,
    origin: RecordOrigin.marc_import,
    run_by: "alice",
    started_at: "2026-12-01T10:00:00Z",
    books_added: 5,
    books_on_shelf: 3,
    ...overrides,
  };
}

function render(batches: ImportBatchOut[], locale: Locale = Locale.en) {
  const onTrash = vi.fn<(batchId: number) => void>();
  renderLocalised(
    <ImportBatchesSection
      batches={batches}
      isTrashing={false}
      error={null}
      onTrash={onTrash}
    />,
    { locale },
  );
  return onTrash;
}

describe("ImportBatchesSection", () => {
  it("trashes the batch by its id once the count on the shelf is confirmed", async () => {
    const user = userEvent.setup();
    const onTrash = render([batch(), batch({ id: 9, run_by: "bob" })]);

    const row = screen.getByText(/by alice:/).closest("li");
    await user.click(
      within(row as HTMLElement).getByRole("button", {
        name: "Trash its books",
      }),
    );
    const dialog = screen.getByRole("dialog", { name: "Trash this import?" });
    expect(dialog).toHaveTextContent("The 3 books of this import");
    expect(onTrash).not.toHaveBeenCalled();

    await user.click(
      within(dialog).getByRole("button", { name: "Trash its books" }),
    );
    expect(onTrash).toHaveBeenCalledExactlyOnceWith(7);
  });

  it("trashes nothing when the confirm is cancelled", async () => {
    const user = userEvent.setup();
    const onTrash = render([batch()]);

    await user.click(screen.getByRole("button", { name: "Trash its books" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(onTrash).not.toHaveBeenCalled();
  });

  it("offers no trash for a batch with nothing left on the shelf", () => {
    render([batch({ books_on_shelf: 0 })]);

    expect(screen.getByText(/0 of 5 books still on the shelf/)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Trash its books" }),
    ).not.toBeInTheDocument();
  });

  it("names who ran an import, and no one for a batch that names nobody, in German", () => {
    render(
      [batch(), batch({ id: 9, run_by: null, books_on_shelf: 1 })],
      Locale.de,
    );

    expect(screen.getByText(/von alice: 3 von 5 Büchern/)).toBeVisible();
    const nobody = screen.getByText(/1 von 5 Büchern noch im Regal/);
    expect(nobody).toHaveTextContent(
      /^MARC-Import am [^:]+: 1 von 5 Büchern noch im Regal$/,
    );
  });

  it("says when no import has added books", () => {
    render([]);

    expect(screen.getByText("No import has added books yet.")).toBeVisible();
  });
});
