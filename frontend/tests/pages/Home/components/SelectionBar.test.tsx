/** Tests for src/pages/Home/components/SelectionBar.tsx. */

import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  BulkAction,
  Locale,
  OwnershipStatus,
  TagCategory,
  TagKey,
} from "../../../../src/api/generated/model";
import { makeCollection, makeTag } from "../../../factories";
import SelectionBar from "../../../../src/pages/Home/components/SelectionBar";
import { renderLocalised } from "../../../utils";

type Props = Parameters<typeof SelectionBar>[0];

function renderBar(overrides: Partial<Props> = {}) {
  const props = {
    selectedCount: 2,
    isApplying: false,
    result: null,
    resultOf: null,
    error: null,
    tags: [],
    collections: [],
    onSelectAll: vi.fn<Props["onSelectAll"]>(),
    onRun: vi.fn<Props["onRun"]>(),
    onClear: vi.fn<Props["onClear"]>(),
    onApply: vi.fn<Props["onApply"]>(),
    onDone: vi.fn<Props["onDone"]>(),
    onPrintLabels: vi.fn<Props["onPrintLabels"]>(),
    listing: {
      listed: null,
      isListing: false,
      error: null,
      onSelect: vi.fn<Props["listing"]["onSelect"]>(),
    },
    ...overrides,
  };
  renderLocalised(<SelectionBar {...props} />);
  return props;
}

describe("SelectionBar", () => {
  it("reports how many are selected", () => {
    renderBar({ selectedCount: 7 });
    expect(screen.getByText("7 selected")).toBeInTheDocument();
  });

  it("confirms the selection as owned", async () => {
    const props = renderBar();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Mark as on the shelf" }));

    expect(props.onApply).toHaveBeenCalledWith(OwnershipStatus.owned);
  });

  it("can also mark them as not owned", async () => {
    const props = renderBar();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Mark as not owned" }));

    expect(props.onApply).toHaveBeenCalledWith(OwnershipStatus.not_owned);
  });

  describe("with nothing selected", () => {
    it("disables both actions", () => {
      renderBar({ selectedCount: 0 });
      expect(
        screen.getByRole("button", { name: "Mark as on the shelf" }),
      ).toBeDisabled();
      expect(
        screen.getByRole("button", { name: "Mark as not owned" }),
      ).toBeDisabled();
    });

    it("disables the six verbs behind the disclosure, delete included", async () => {
      renderBar({
        selectedCount: 0,
        collections: [makeCollection({ id: 3, name: "Ebooks" })],
      });

      await userEvent
        .setup()
        .click(screen.getByRole("button", { name: /More actions/ }));

      expect(screen.getByLabelText("Set reading status")).toBeDisabled();
      expect(screen.getByLabelText("Add tag")).toBeDisabled();
      expect(screen.getByLabelText("Put in a collection")).toBeDisabled();
      expect(
        screen.getByRole("button", { name: "Set location" }),
      ).toBeDisabled();
      expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
      expect(
        screen.getByRole("button", { name: "Give accession numbers" }),
      ).toBeDisabled();
    });

    it("still allows selecting everything", () => {
      renderBar({ selectedCount: 0 });
      expect(screen.getByRole("button", { name: "Select all" })).toBeEnabled();
    });
  });

  it("disables the actions while a request is in flight", () => {
    // Clicking twice would send the same ids again, and the second reply would
    // report every book as unchanged.
    renderBar({ isApplying: true });
    expect(screen.getByRole("button", { name: "Saving..." })).toBeDisabled();
  });

  it("reports what the update did", () => {
    renderBar({ result: { updated: 4, unchanged: 1, skipped: 2 } });
    expect(screen.getByRole("status")).toHaveTextContent(
      "4 updated, 1 already set, 2 skipped.",
    );
  });

  it("says a delete left a copy out on loan where it was", () => {
    renderBar({
      result: { updated: 4, unchanged: 1, skipped: 0 },
      resultOf: BulkAction.delete,
    });
    expect(screen.getByRole("status")).toHaveTextContent(
      "4 moved to the trash, 1 left because out on loan, 0 skipped.",
    );
  });

  it("shows a failure", () => {
    renderBar({ error: new Error("Too many books") });
    expect(screen.getByRole("alert")).toHaveTextContent("Too many books");
  });

  it("hands the remaining controls upwards", async () => {
    const props = renderBar();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Select all" }));
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    await user.click(screen.getByRole("button", { name: "Done" }));

    expect(props.onSelectAll).toHaveBeenCalledOnce();
    expect(props.onClear).toHaveBeenCalledOnce();
    expect(props.onDone).toHaveBeenCalledOnce();
  });
});

describe("SelectionBar extra actions", () => {
  it("keeps the destructive ones behind a disclosure", () => {
    // Deleting forty books should not sit one mis-tap from "mark as owned".
    renderBar();
    expect(
      screen.queryByRole("button", { name: "Delete" }),
    ).not.toBeInTheDocument();
  });

  it("reveals them on request", async () => {
    renderBar();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /More actions/ }));

    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("sets a reading status for the selection", async () => {
    const props = renderBar();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.selectOptions(
      screen.getByLabelText("Set reading status"),
      "read",
    );

    expect(props.onRun).toHaveBeenCalledWith("set_status", "read");
  });

  it("adds a tag to the selection", async () => {
    const props = renderBar({
      tags: [{ id: 7, name: "Fiction", category: "type" }],
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.selectOptions(screen.getByLabelText("Add tag"), "7");

    expect(props.onRun).toHaveBeenCalledWith("add_tag", 7);
  });

  it("names the tags in the reader's language, in the order they print", async () => {
    // Two seeded tags in one category. Sorted on the stored English names the
    // order is Comics, Fiction; on the German ones it is Belletristik, Comics,
    // and this list shows the German ones.
    renderLocalised(
      <SelectionBar
        selectedCount={2}
        isApplying={false}
        result={null}
        resultOf={null}
        error={null}
        tags={[
          makeTag({
            name: "Comics",
            category: TagCategory.type,
            key: TagKey.comics,
          }),
          makeTag({
            name: "Fiction",
            category: TagCategory.type,
            key: TagKey.fiction,
          }),
        ]}
        collections={[]}
        onSelectAll={vi.fn<() => void>()}
        onRun={vi.fn<(action: BulkAction, value?: string | number) => void>()}
        onClear={vi.fn<() => void>()}
        onApply={vi.fn<(ownership: OwnershipStatus) => void>()}
        onDone={vi.fn<() => void>()}
        onPrintLabels={vi.fn<() => void>()}
        listing={{
          listed: null,
          isListing: false,
          error: null,
          onSelect: vi.fn<(codes: string[]) => void>(),
        }}
      />,
      { locale: Locale.de },
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Weitere Aktionen/ }));

    // Scoped to the tag select. The bar holds a status select too, and an
    // unscoped option query reads both of them.
    const options = within(screen.getByLabelText("Schlagwort hinzufügen"))
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options.slice(1)).toEqual(["Belletristik", "Comics"]);
  });

  it("asks before deleting", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const props = renderBar();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.click(screen.getByRole("button", { name: "Delete" }));

    expect(window.confirm).toHaveBeenCalled();
    expect(props.onRun).toHaveBeenCalledWith("delete");
  });

  it("does not delete when the confirmation is declined", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const props = renderBar();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.click(screen.getByRole("button", { name: "Delete" }));

    expect(props.onRun).not.toHaveBeenCalled();
  });

  it("treats a cancelled location prompt as no change", async () => {
    // null is cancel; an empty string is a deliberate clear. Conflating them
    // would wipe the location of every selected book on a stray Escape.
    vi.spyOn(window, "prompt").mockReturnValue(null);
    const props = renderBar();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.click(screen.getByRole("button", { name: "Set location" }));

    expect(props.onRun).not.toHaveBeenCalled();
  });

  it("offers no collection picker until the library has one", async () => {
    renderBar();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: /More actions/ }));

    expect(
      screen.queryByLabelText("Put in a collection"),
    ).not.toBeInTheDocument();
  });

  it("files the selection into a collection", async () => {
    const props = renderBar({
      collections: [makeCollection({ id: 3, name: "Ebooks" })],
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.selectOptions(screen.getByLabelText("Put in a collection"), "3");

    expect(props.onRun).toHaveBeenCalledWith("set_collection", 3);
  });

  it("sends an empty value to take them out of every collection", async () => {
    // The placeholder is already the empty string, so clearing needs an option
    // of its own. It has to reach the API as the empty value all the same.
    const props = renderBar({
      collections: [makeCollection({ id: 3, name: "Ebooks" })],
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.selectOptions(
      screen.getByLabelText("Put in a collection"),
      "none",
    );

    expect(props.onRun).toHaveBeenCalledWith("set_collection", "");
  });

  it("sends an empty location as a deliberate clear", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("");
    const props = renderBar();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.click(screen.getByRole("button", { name: "Set location" }));

    expect(props.onRun).toHaveBeenCalledWith("set_location", "");
  });

  it("gives the selection accession numbers without asking for a value", async () => {
    const props = renderBar();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /More actions/ }));

    await user.click(
      screen.getByRole("button", { name: "Give accession numbers" }),
    );

    expect(props.onRun).toHaveBeenCalledWith("assign_accession");
  });
});

/** Opens the menu of further actions, and hands back the user that did. */
async function openMore() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /More actions/ }));
  return user;
}

describe("SelectionBar copy details", () => {
  it("sets a condition, a lending choice and a format for the selection", async () => {
    const props = renderBar();
    const user = await openMore();

    await user.selectOptions(screen.getByLabelText("Set condition"), "poor");
    await user.selectOptions(screen.getByLabelText("Set lending"), "never");
    await user.selectOptions(screen.getByLabelText("Set format"), "ebook");

    expect(vi.mocked(props.onRun).mock.calls).toEqual([
      [BulkAction.set_condition, "poor"],
      [BulkAction.set_lending, "never"],
      [BulkAction.set_format, "ebook"],
    ]);
  });

  it("sends not recorded as the empty value that clears it", async () => {
    const props = renderBar();
    const user = await openMore();

    await user.selectOptions(
      screen.getByLabelText("Set condition"),
      "Not recorded",
    );

    expect(props.onRun).toHaveBeenCalledWith(BulkAction.set_condition, "");
  });

  it("sets the purchase date typed into the field", async () => {
    const props = renderBar();
    const user = await openMore();

    fireEvent.change(screen.getByLabelText("Bought on"), {
      target: { value: "2024-05-01" },
    });
    await user.click(screen.getByRole("button", { name: "Set purchase date" }));

    expect(props.onRun).toHaveBeenCalledWith(
      BulkAction.set_purchased_at,
      "2024-05-01",
    );
  });

  it("sets where the selection was bought from the prompt", async () => {
    const props = renderBar();
    const user = await openMore();
    vi.spyOn(window, "prompt").mockReturnValue("Oxfam");

    await user.click(screen.getByRole("button", { name: "Set where bought" }));

    expect(props.onRun).toHaveBeenCalledWith(
      BulkAction.set_purchase_source,
      "Oxfam",
    );
  });
});

describe("SelectionBar list", () => {
  it("hands up each code of a scanned list, one per line", async () => {
    const props = renderBar({ selectedCount: 0 });
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", { name: "Select from a list" }),
    );

    await user.type(
      screen.getByLabelText("Scanned or pasted codes"),
      "000000012{Enter}  K12{Enter}{Enter}",
    );
    await user.click(
      screen.getByRole("button", { name: "Add to the selection" }),
    );

    expect(props.listing.onSelect).toHaveBeenCalledWith(["000000012", "K12"]);
  });

  it("names the codes the list could not find", async () => {
    renderBar({
      listing: {
        listed: { book_ids: [4], unknown: ["NOBODY1", "X2"] },
        isListing: false,
        error: null,
        onSelect: vi.fn<Props["listing"]["onSelect"]>(),
      },
    });

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Select from a list" }));

    expect(screen.getByRole("status")).toHaveTextContent(
      "Copies named by the list: 1. Not found: NOBODY1, X2",
    );
  });

  it("refuses a list longer than one selection holds", async () => {
    renderBar();
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", { name: "Select from a list" }),
    );

    // Pasted rather than typed: five hundred and one codes typed key by key
    // is slow for nothing.
    await user.click(screen.getByLabelText("Scanned or pasted codes"));
    await user.paste(Array.from({ length: 501 }, (_, i) => `C${i}`).join("\n"));

    expect(
      screen.getByRole("button", { name: "Add to the selection" }),
    ).toBeDisabled();
    expect(screen.getByText("At most 500 codes at once.")).toBeInTheDocument();
  });

  it("takes a list exactly as long as one selection holds", async () => {
    renderBar();
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", { name: "Select from a list" }),
    );

    await user.click(screen.getByLabelText("Scanned or pasted codes"));
    await user.paste(Array.from({ length: 500 }, (_, i) => `C${i}`).join("\n"));

    expect(
      screen.getByRole("button", { name: "Add to the selection" }),
    ).toBeEnabled();
  });
});
