/** Tests for src/pages/BookDetail/components/CopiesPanel.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { BookOut } from "../../../../src/api/generated/model";
import CopiesPanel from "../../../../src/pages/BookDetail/components/CopiesPanel";
import { COPIES_AT_ONCE_MAX } from "../../../../src/pages/BookDetail/types";
import { NO_PRESET, type DeliveryPreset } from "../../../../src/lib/carryOver";
import { makeBook, makeLoan } from "../../../factories";
import { renderLocalised } from "../../../utils";

type OnAdd = (count: number, onAdded: () => void) => void;

function panel(
  book: BookOut,
  copies: BookOut[],
  onAdd: OnAdd,
  { listError = null as unknown, canAdd = true } = {},
) {
  return (
    <CopiesPanel
      book={book}
      copies={copies}
      isAdding={false}
      error={null}
      listError={listError}
      onAdd={onAdd}
      canAdd={canAdd}
      preset={NO_PRESET}
      isPresetSet={false}
      collections={[]}
      onSetPreset={vi.fn<(preset: DeliveryPreset) => void>()}
    />
  );
}

function renderPanel(
  book: BookOut,
  copies: BookOut[],
  listError: unknown = null,
  canAdd = true,
) {
  const onAdd = vi.fn<OnAdd>();
  renderLocalised(panel(book, copies, onAdd, { listError, canAdd }));
  return onAdd;
}

/** Type `count` into the how many field. */
async function typeCount(
  user: ReturnType<typeof userEvent.setup>,
  count: string,
) {
  const howMany = screen.getByRole("spinbutton", {
    name: "How many copies to add",
  });
  await user.clear(howMany);
  await user.type(howMany, count);
  return howMany;
}

describe("CopiesPanel", () => {
  it("offers to add a copy to a book that has only one", () => {
    const book = makeBook();
    renderPanel(book, [book]);

    expect(
      screen.getByRole("button", { name: "Add another copy" }),
    ).toBeInTheDocument();
  });

  it("lists nothing when there is only one copy", () => {
    const book = makeBook({ location: "Loft" });
    renderPanel(book, [book]);

    expect(screen.queryByText("Loft")).not.toBeInTheDocument();
  });

  it("names each copy by its shelf", () => {
    const book = makeBook({ location: "Living room" });
    const second = makeBook({ location: "Loft" });
    renderPanel(book, [book, second]);

    expect(screen.getByText(/Living room/)).toBeInTheDocument();
    expect(screen.getByText(/Loft/)).toBeInTheDocument();
  });

  it("names each copy's volume beside its shelf", () => {
    const book = makeBook({ volume: "Vol. 1", location: "Loft" });
    const second = makeBook({ volume: "Vol. 2", location: "Loft" });
    renderPanel(book, [book, second]);

    expect(screen.getByText(/Vol\. 1/)).toBeInTheDocument();
    expect(screen.getByText(/Vol\. 2/)).toBeInTheDocument();
  });

  it("says so for a copy with no shelf", () => {
    const book = makeBook({ location: "Loft" });
    renderPanel(book, [book, makeBook({ location: null })]);

    expect(screen.getByText("No shelf recorded")).toBeInTheDocument();
  });

  it("marks the copy being looked at", () => {
    const book = makeBook();
    renderPanel(book, [book, makeBook()]);

    expect(screen.getByText("This one")).toBeInTheDocument();
  });

  it("links to the other copies and not to this one", () => {
    const book = makeBook();
    const second = makeBook();
    renderPanel(book, [book, second]);

    const links = screen.getAllByRole("link", { name: "Open" });
    expect(links).toHaveLength(1);
    expect(links[0]!).toHaveAttribute("href", `/book/${second.id}`);
  });

  it("says which copy is out on loan", () => {
    // The sentence the whole rows-versus-a-count decision was made for.
    const book = makeBook();
    const second = makeBook({ location: "Loft", active_loan: makeLoan() });
    renderPanel(book, [book, second]);

    expect(screen.getByText(/Out on loan/)).toBeInTheDocument();
  });

  it("counts the copies", () => {
    const book = makeBook();
    renderPanel(book, [book, makeBook(), makeBook()]);

    expect(screen.getByText("3 copies of this book")).toBeInTheDocument();
  });

  it("says so when the copies could not be read", () => {
    // Otherwise the panel is indistinguishable from a book that has one copy,
    // which is a wrong answer rather than a missing one.
    const book = makeBook();
    renderPanel(book, [], new Error("Network is down"));

    expect(screen.getByRole("alert")).toHaveTextContent("Network is down");
  });

  it("asks for another copy when pressed", async () => {
    const book = makeBook();
    const onAdd = renderPanel(book, [book]);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Add another copy" }));

    expect(onAdd).toHaveBeenCalledWith(1, expect.any(Function));
  });

  it("asks for the number of copies typed", async () => {
    const book = makeBook();
    const onAdd = renderPanel(book, [book]);
    const user = userEvent.setup();

    const howMany = screen.getByRole("spinbutton", {
      name: "How many copies to add",
    });
    await user.clear(howMany);
    await user.type(howMany, "12");
    await user.click(screen.getByRole("button", { name: "Add 12 copies" }));

    expect(onAdd).toHaveBeenCalledWith(12, expect.any(Function));
  });

  it("asks for no more copies than one press may add", async () => {
    const book = makeBook();
    const onAdd = renderPanel(book, [book]);
    const user = userEvent.setup();

    const howMany = screen.getByRole("spinbutton", {
      name: "How many copies to add",
    });
    await user.clear(howMany);
    await user.type(howMany, "5000");
    await user.click(screen.getByRole("button", { name: /^Add \d+ copies$/ }));

    expect(onAdd).toHaveBeenCalledWith(
      COPIES_AT_ONCE_MAX,
      expect.any(Function),
    );
  });

  it("holds the add while the preset cannot yet be sent as shown", () => {
    const book = makeBook();
    renderPanel(book, [book], null, false);

    expect(
      screen.getByRole("button", { name: "Add another copy" }),
    ).toBeDisabled();
  });

  it("goes back to one copy once the copies are added", async () => {
    const book = makeBook();
    const onAdd = renderPanel(book, [book]);
    onAdd.mockImplementation((_count, onAdded) => onAdded());
    const user = userEvent.setup();

    const howMany = await typeCount(user, "30");
    await user.click(screen.getByRole("button", { name: "Add 30 copies" }));

    expect(howMany).toHaveValue(1);
  });

  it("goes back to one copy on another book", async () => {
    const book = makeBook();
    const other = makeBook();
    const onAdd = vi.fn<OnAdd>();
    const { rerender } = renderLocalised(panel(book, [book], onAdd));
    const user = userEvent.setup();

    await typeCount(user, "30");
    rerender(panel(other, [other], onAdd));

    expect(
      screen.getByRole("spinbutton", { name: "How many copies to add" }),
    ).toHaveValue(1);
  });
});
