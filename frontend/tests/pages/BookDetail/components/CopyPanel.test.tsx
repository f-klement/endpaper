/**
 * Tests for src/pages/BookDetail/components/CopyPanel.tsx.
 *
 * Facts about the object rather than the work. The case worth pinning hardest
 * is the price: it is stored as an integer count of cents, so a typo that
 * became zero would be silent and permanent.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CopyPanel from "../../../../src/pages/BookDetail/components/CopyPanel";
import { en } from "../../../../src/i18n";
import { makeBook, resetIds } from "../../../factories";
import { renderLocalised } from "../../../utils";
import {
  OwnershipStatus,
  type BookDetailsUpdate,
  type BookOut,
} from "../../../../src/api/generated/model";

beforeEach(resetIds);

function renderPanel(book = {}) {
  const onSave = vi.fn<(fields: BookDetailsUpdate) => void>();
  renderLocalised(
    <CopyPanel book={makeBook(book)} isSaving={false} onSave={onSave} />,
  );
  return onSave;
}

/** The panel over one book, for a test that rerenders it with another. */
function panel(book: BookOut) {
  return (
    <CopyPanel
      book={book}
      isSaving={false}
      onSave={vi.fn<(fields: BookDetailsUpdate) => void>()}
    />
  );
}

async function save() {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Save copy details" }));
}

describe("CopyPanel", () => {
  it("offers a label for an owned copy", () => {
    renderPanel({ ownership: OwnershipStatus.owned });
    expect(
      screen.getByRole("button", { name: "Print a label" }),
    ).toBeInTheDocument();
  });

  it.each([OwnershipStatus.not_owned, OwnershipStatus.withdrawn])(
    "offers no label for a copy that is %s",
    (ownership) => {
      // The label doors refuse every copy not owned, so the dialog would open
      // on one refused row.
      renderPanel({ ownership });
      expect(
        screen.queryByRole("button", { name: "Print a label" }),
      ).not.toBeInTheDocument();
    },
  );

  it("sends the format and the condition", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    await user.selectOptions(screen.getByLabelText("Format"), "paperback");
    await user.selectOptions(screen.getByLabelText("Condition"), "good");
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ format: "paperback", condition: "good" }),
    );
  });

  it("sends how the copy was acquired", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    await user.selectOptions(screen.getByLabelText("Acquired by"), "deposit");
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ acquisition: "deposit" }),
    );
  });

  it("shows a stored acquisition", () => {
    renderPanel({ acquisition: "donated" });
    expect(screen.getByLabelText("Acquired by")).toHaveValue("donated");
  });

  it("sends a typed price as whole cents", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    fireEvent.change(screen.getByLabelText("Price paid"), {
      target: { value: "12.99" },
    });
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ purchase_price_minor: 1299 }),
    );
  });

  it("refuses a price it cannot read rather than storing zero", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    fireEvent.change(screen.getByLabelText("Price paid"), {
      target: { value: "twelve quid" },
    });
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("upper-cases the currency, so eur and EUR do not sort apart", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    fireEvent.change(screen.getByLabelText("Currency"), {
      target: { value: "eur" },
    });
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ purchase_currency: "EUR" }),
    );
  });

  it("clears a field rather than leaving the old value", async () => {
    const onSave = renderPanel({ purchase_source: "Oxfam" });
    const user = userEvent.setup();

    await user.clear(screen.getByLabelText("Bought from"));
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ purchase_source: null }),
    );
  });

  it("sends every field left empty as null, and a shop trimmed", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    fireEvent.change(screen.getByLabelText("Bought from"), {
      target: { value: "  Oxfam  " },
    });
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).toHaveBeenCalledWith({
      format: null,
      condition: null,
      purchase_price_minor: null,
      purchase_currency: null,
      purchased_at: null,
      purchase_source: "Oxfam",
      call_number: null,
      volume: null,
      alert: null,
      materials: null,
      acquisition: null,
    });
  });

  it("sends the day the copy was bought", async () => {
    const onSave = renderPanel();
    const user = userEvent.setup();

    fireEvent.change(screen.getByLabelText("Bought on"), {
      target: { value: "2026-03-01" },
    });
    await user.click(screen.getByRole("button", { name: "Save copy details" }));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ purchased_at: "2026-03-01" }),
    );
  });

  it.each([
    ["Format", "paperback"],
    ["Condition", "good"],
    ["Price paid", "12.99"],
    ["Currency", "EUR"],
    ["Bought on", "2026-03-01"],
    ["Bought from", "Oxfam"],
    ["Acquired by", "donated"],
  ])("can be saved once %s alone changes", (label, value) => {
    renderPanel();
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
    expect(
      screen.getByRole("button", { name: "Save copy details" }),
    ).toBeEnabled();
  });

  it("cannot be saved until something changes", () => {
    renderPanel();
    expect(
      screen.getByRole("button", { name: "Save copy details" }),
    ).toBeDisabled();
  });

  it("shows the stored values again when the book changes underneath", () => {
    const book = makeBook({ purchase_currency: "EUR" });
    const { rerender } = renderLocalised(panel(book));
    fireEvent.change(screen.getByLabelText("Currency"), {
      target: { value: "GBP" },
    });

    rerender(panel({ ...book, purchase_currency: "USD" }));

    expect(screen.getByLabelText("Currency")).toHaveValue("USD");
  });

  it("shows a stored price back as a decimal", () => {
    renderPanel({ purchase_price_minor: 1299 });
    expect(screen.getByLabelText("Price paid")).toHaveValue("12.99");
  });

  it("names itself with a heading, since it lost the summary that announced it", () => {
    // The <summary> it used to have was focusable and announced. A bold <p>
    // is announced as nothing, which would leave "Your copies" the one
    // section with no heading inside it at all.
    renderLocalised(
      <CopyPanel
        book={makeBook()}
        isSaving={false}
        onSave={vi.fn<(fields: BookDetailsUpdate) => void>()}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "This copy" }),
    ).toBeInTheDocument();
  });

  it("carries no disclosure of its own", () => {
    // It had a <details> that opened itself on a copy with something already
    // recorded. The "Your copies" section folds this panel away now, and two
    // disclosures nested inside each other put these fields two clicks deep.
    // Whether the panel is worth showing at all is now the section's default,
    // which is tested in pages/BookDetail/hooks.test.tsx.
    const { container } = renderLocalised(
      <CopyPanel
        book={makeBook({ format: "hardcover" })}
        isSaving={false}
        onSave={vi.fn<(fields: BookDetailsUpdate) => void>()}
      />,
    );

    expect(container.querySelector("details")).toBeNull();
    expect(screen.getByLabelText("Format")).toBeVisible();
  });

  it("shows the copy's accession number, which it cannot edit", () => {
    renderPanel({ accession: "200047116" });

    expect(screen.getByRole("term")).toHaveTextContent("Accession number");
    expect(screen.getByRole("definition")).toHaveTextContent("200047116");
    expect(screen.queryByDisplayValue("200047116")).not.toBeInTheDocument();
  });

  it("shows no accession line on a copy that has none", () => {
    renderPanel({ accession: null });

    expect(screen.queryByText("Accession number")).not.toBeInTheDocument();
  });
});

describe("CopyPanel own call number", () => {
  it("sends a call number typed for this copy, trimmed", async () => {
    const onSave = renderPanel();

    fireEvent.change(screen.getByLabelText("This copy's own call number"), {
      target: { value: "  REF 030 BRI  " },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ call_number: "REF 030 BRI" }),
    );
  });

  it("clears a stored call number left blank", async () => {
    const onSave = renderPanel({ call_number: "030 BRI" });

    fireEvent.change(screen.getByLabelText("This copy's own call number"), {
      target: { value: " " },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ call_number: null }),
    );
  });
});

describe("CopyPanel volume", () => {
  it("sends the volume typed for this copy, trimmed", async () => {
    const onSave = renderPanel();

    fireEvent.change(screen.getByLabelText("Volume or part"), {
      target: { value: "  Vol. 3  " },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ volume: "Vol. 3" }),
    );
  });

  it("clears a stored volume left blank", async () => {
    const onSave = renderPanel({ volume: "Disc 2" });

    fireEvent.change(screen.getByLabelText("Volume or part"), {
      target: { value: " " },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ volume: null }),
    );
  });

  it("keeps a stored volume when another field is saved", async () => {
    const onSave = renderPanel({ volume: "Bd. 3" });

    fireEvent.change(screen.getByLabelText("Bought from"), {
      target: { value: "A fair" },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ volume: "Bd. 3" }),
    );
  });
});

describe("CopyPanel alert and materials", () => {
  it("sends the alert and the materials typed for this copy, trimmed", async () => {
    const onSave = renderPanel();

    fireEvent.change(screen.getByLabelText("Alert at the scan"), {
      target: { value: "  Map at the back " },
    });
    fireEvent.change(screen.getByLabelText("Accompanying materials"), {
      target: { value: " 1 CD " },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ alert: "Map at the back", materials: "1 CD" }),
    );
  });

  it("clears a stored alert and materials left blank", async () => {
    const onSave = renderPanel({ alert: "Map", materials: "1 CD" });

    fireEvent.change(screen.getByLabelText("Alert at the scan"), {
      target: { value: " " },
    });
    fireEvent.change(screen.getByLabelText("Accompanying materials"), {
      target: { value: "" },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ alert: null, materials: null }),
    );
  });

  it("tells whoever types the alert that a borrower may read it", () => {
    renderPanel();

    expect(
      screen.getByLabelText("Alert at the scan"),
    ).toHaveAccessibleDescription(
      "Shown to whoever scans the copy, a borrower at a station too. Say nothing about a person.",
    );
  });
});

describe("CopyPanel existing number", () => {
  it("sends a typed number", async () => {
    const onSave = renderPanel();

    fireEvent.change(screen.getByLabelText("Existing number"), {
      target: { value: "K-12" },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ existing_number: "K-12" }),
    );
  });

  it("clears a stored number left blank", async () => {
    const onSave = renderPanel({ existing_number: "K-12" });

    fireEvent.change(screen.getByLabelText("Existing number"), {
      target: { value: " " },
    });
    await save();

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ existing_number: null }),
    );
  });

  it("leaves an untouched number out, since a merge may have stored a label there", async () => {
    const onSave = renderPanel({ existing_number: "200000018" });

    fireEvent.change(screen.getByLabelText("Bought from"), {
      target: { value: "A fair" },
    });
    await save();

    expect(onSave).toHaveBeenCalledOnce();
    expect(onSave.mock.lastCall?.[0]).not.toHaveProperty("existing_number");
  });

  it.each([
    ["an accession number", "200000018"],
    ["a label with a wrong check digit", "200000017"],
    ["an ISBN", "9780306406157"],
  ])(
    "refuses %s before sending, as a scan would misread it",
    async (_, value) => {
      const onSave = renderPanel();

      fireEvent.change(screen.getByLabelText("Existing number"), {
        target: { value },
      });
      await save();

      expect(onSave).not.toHaveBeenCalled();
      expect(screen.getByRole("alert")).toHaveTextContent(
        en["copy.existingNumberMisread"],
      );
    },
  );

  it("refuses a number with a space inside before sending", async () => {
    const onSave = renderPanel();

    fireEvent.change(screen.getByLabelText("Existing number"), {
      target: { value: "K 12" },
    });
    await save();

    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Existing number")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });
});
