/**
 * Tests for src/pages/SettingsPage/LibrarySettingsPage/components/MarcImport.tsx.
 *
 * The two steps are the same shape as the CSV importer's and exist for a
 * different reason, so that is what most of these pin: a MARC preview is not
 * there to correct a column guess, it is there to answer "will importing this
 * double my catalogue" before anything is written.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type {
  ImportResultOut,
  MarcPreviewOut,
} from "../../../../../src/api/generated/model";
import MarcImport from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/MarcImport";
import { renderLocalised } from "../../../../utils";

function outcome(overrides: Partial<ImportResultOut> = {}): ImportResultOut {
  return {
    rows_read: 10,
    matched: 4,
    created: 6,
    statuses_updated: 0,
    skipped: 0,
    unmatched_titles: [],
    ...overrides,
  };
}

function preview(overrides: Partial<MarcPreviewOut> = {}): MarcPreviewOut {
  return {
    total_records: 10,
    readable: 10,
    skipped: 0,
    already_held: 0,
    rows: [
      {
        title: "Stoner",
        author: "John Williams",
        isbn: "9780099561545",
        classifications: ["ddc:813.54"],
      },
    ],
    ...overrides,
  };
}

type MarcProps = React.ComponentProps<typeof MarcImport>;

function renderMarc(overrides: Partial<MarcProps> = {}) {
  const props = {
    isPreviewing: false,
    isImporting: false,
    preview: null,
    result: null,
    error: null,
    onChoose: vi.fn<MarcProps["onChoose"]>(),
    onConfirm: vi.fn<MarcProps["onConfirm"]>(),
    onCancel: vi.fn<MarcProps["onCancel"]>(),
    onReviewUnconfirmed: vi.fn<MarcProps["onReviewUnconfirmed"]>(),
    ...overrides,
  };
  renderLocalised(<MarcImport {...props} />);
  return props;
}

const FILE = new File(["<collection/>"], "catalogue.xml", {
  type: "application/marcxml+xml",
});

describe("MarcImport", () => {
  it("says how records are matched, because that is what decides duplicates", () => {
    renderMarc();
    expect(screen.getByText(/author and title together/)).toBeInTheDocument();
  });

  it("previews rather than importing when a file is chosen", () => {
    const props = renderMarc();

    return userEvent
      .setup()
      .upload(screen.getByLabelText("Choose a MARC file"), FILE)
      .then(() => {
        expect(props.onChoose).toHaveBeenCalledWith(FILE);
        expect(props.onConfirm).not.toHaveBeenCalled();
      });
  });

  it("offers no second pick while the first file is being read", () => {
    renderMarc({ isPreviewing: true });

    expect(
      screen.getByRole("button", { name: "Reading the file..." }),
    ).toBeDisabled();
    // The hidden input too: a keyboard reaches it without the button.
    expect(screen.getByLabelText("Choose a MARC file")).toBeDisabled();
  });

  it("reports how many records the file holds and how many are usable", () => {
    renderMarc({ preview: preview({ total_records: 12, readable: 10 }) });
    expect(
      screen.getByText(/12 records in the file, 10 this app can store/),
    ).toBeInTheDocument();
  });

  it("says how many are already held, which is why the preview exists", () => {
    renderMarc({ preview: preview({ already_held: 4 }) });
    expect(screen.getByText(/4 are already on this shelf/)).toBeInTheDocument();
  });

  it("says before the write how many items the records name", () => {
    renderMarc({ preview: preview({ items: 3 }) });
    expect(
      screen.getByText(/3 items are named in the records/),
    ).toBeInTheDocument();
  });

  it("says how many items were past the cap and not added", () => {
    renderMarc({ result: outcome({ copies_over_the_cap: 2 }) });
    expect(
      screen.getByText(/2 items were not added, because they are past/),
    ).toBeInTheDocument();
  });

  it("does not mention what is already held when nothing is", () => {
    // A zero here reads as a warning about nothing, on the screen whose job is
    // to warn about something.
    renderMarc({ preview: preview({ already_held: 0 }) });
    expect(screen.queryByText(/already on this shelf/)).not.toBeInTheDocument();
  });

  it("counts the records the switch would actually add, not the whole file", () => {
    // 10 readable, 4 of them held, so 6 would be new. Showing 10 next to the
    // switch would promise the opposite of what pressing it does.
    renderMarc({ preview: preview({ readable: 10, already_held: 4 }) });
    expect(
      screen.getByLabelText(/Add the 6 records this catalogue does not hold/),
    ).toBeInTheDocument();
  });

  it("subtracts the records the import will refuse as well as the ones it holds", () => {
    // The count promised records the import then left alone, by exactly the
    // number only the trash holds under one of the file's ISBNs.
    renderMarc({
      preview: preview({ readable: 10, already_held: 4, in_trash: 2 }),
    });
    expect(
      screen.getByLabelText(/Add the 4 records this catalogue does not hold/),
    ).toBeInTheDocument();
  });

  it("says why a record will be left alone rather than only counting it", () => {
    renderMarc({ preview: preview({ in_trash: 2 }) });
    expect(
      screen.getByText(/2 carry an ISBN that only a book in the trash holds/),
    ).toBeInTheDocument();
  });

  it("subtracts the records the trash holds and the ones two books answer", () => {
    renderMarc({
      preview: preview({
        readable: 10,
        already_held: 4,
        in_trash: 1,
        ambiguous: 2,
      }),
    });
    expect(
      screen.getByLabelText(/Add the 3 records this catalogue does not hold/),
    ).toBeInTheDocument();
  });

  it("says why a record waits on the trash, and why one is left between two books", () => {
    renderMarc({ preview: preview({ in_trash: 1, ambiguous: 2 }) });
    expect(
      screen.getByText(/1 carry an ISBN that only a book in the trash holds/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/2 match two or more books on this shelf/),
    ).toBeInTheDocument();
  });

  it("names what the button will do when the add switch is off", async () => {
    // The button said "Import 10 records" for a request that creates none and
    // fills gaps in 4, and neither number moved with the switch.
    renderMarc({ preview: preview({ readable: 10, already_held: 4 }) });
    const user = userEvent.setup();

    await user.click(
      screen.getByLabelText(/Add the 6 records this catalogue does not hold/),
    );

    expect(
      screen.getByRole("button", { name: /Fill in 4 records already here/ }),
    ).toBeInTheDocument();
  });

  it("refuses to import with the switch off and nothing already held", () => {
    renderMarc({ preview: preview({ readable: 10, already_held: 4 }) });
    return userEvent
      .setup()
      .click(screen.getByLabelText(/Add the 6 records/))
      .then(() => {
        expect(
          screen.getByRole("button", { name: /Fill in 4 records/ }),
        ).toBeEnabled();
      });
  });

  it("shows what a record was read as, so a bad field is visible first", () => {
    renderMarc({ preview: preview() });
    expect(screen.getByText(/Stoner/)).toBeInTheDocument();
    expect(screen.getByText(/ddc:813.54/)).toBeInTheDocument();
  });

  it("shows a record with no author or classification as its title alone", () => {
    // A dangling separator reads as a field the file holds empty.
    renderMarc({
      preview: preview({ rows: [{ title: "Beowulf", classifications: [] }] }),
    });
    expect(screen.getByRole("listitem")).toHaveTextContent(/^Beowulf$/);
  });

  it("says how many records have no title and will be left out", () => {
    renderMarc({ preview: preview({ skipped: 3 }) });
    expect(
      screen.getByText(/3 records have no title and will be left out/),
    ).toBeInTheDocument();
  });

  it("imports only when the confirm button is pressed", async () => {
    const props = renderMarc({ preview: preview() });

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /Import 10 records/ }));

    expect(props.onConfirm).toHaveBeenCalledWith({ createMissing: true });
  });

  it("refuses to import a file with nothing readable in it", () => {
    renderMarc({ preview: preview({ readable: 0, skipped: 3 }) });
    expect(
      screen.getByRole("button", { name: /Import 0 records/ }),
    ).toBeDisabled();
  });

  it("refuses to import a file whose every record the import would refuse", () => {
    renderMarc({
      preview: preview({ readable: 3, already_held: 0, in_trash: 3 }),
    });
    expect(
      screen.getByRole("button", { name: /Import 0 records/ }),
    ).toBeDisabled();
  });

  it("warns that created records are not evidence this library holds them", async () => {
    renderMarc({ preview: preview() });
    expect(
      screen.getByText(
        /another library's record says that library holds the book/,
      ),
    ).toBeInTheDocument();
  });

  it("reports what the import did", () => {
    renderMarc({ result: outcome() });
    expect(
      screen.getByText(/10 records read, 4 matched, 6 added/),
    ).toBeInTheDocument();
  });

  it("reports how many records the import left out", () => {
    renderMarc({ result: outcome({ skipped: 2 }) });
    expect(screen.getByText(/2 records were left out/)).toBeInTheDocument();
  });

  it("does not say records were left out when the import left none out", () => {
    renderMarc({ result: outcome({ skipped: 0 }) });
    expect(screen.queryByText(/were left out/)).not.toBeInTheDocument();
  });

  it("says in the singular that it left one shared description as it was", () => {
    renderMarc({ result: outcome({ descriptions_withheld: 1 }) });
    expect(
      screen.getByText(
        "1 description was left as it was: it belongs to a private copy of yours whose description is shared with copies other members can see. Change it from a public copy, where there is one.",
      ),
    ).toBeInTheDocument();
  });

  it("says how many copies the file's items added", () => {
    renderMarc({ result: outcome({ copies_added: 3 }) });
    expect(
      screen.getByText(/3 copies were added from the file's items/),
    ).toBeInTheDocument();
  });

  it("lists each barcode another copy already carries", () => {
    renderMarc({
      result: outcome({
        copies_refused: 2,
        copies_refused_barcodes: ["K-12", "K-13"],
      }),
    });
    expect(
      screen.getByText(/2 items were not added, because another copy/),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("listitem").map((item) => item.textContent),
    ).toEqual(["K-12", "K-13"]);
  });

  it("lists each barcode it dropped, so those copies can be labelled again", () => {
    renderMarc({
      result: outcome({
        barcodes_dropped: 1,
        dropped_barcodes: ["9780552152976"],
      }),
    });
    expect(screen.getByText(/Label them again/)).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("9780552152976");
  });

  it("says in the singular that one item of a held book was not added", () => {
    renderMarc({ result: outcome({ copies_not_added: 1 }) });
    expect(
      screen.getByText(
        "1 item of a book already in the catalogue carries no barcode, so it was not added: importing the file again would have added it twice.",
      ),
    ).toBeInTheDocument();
  });

  it("names the records it left because their book is in the trash", () => {
    renderMarc({
      result: outcome({ in_trash: 1, in_trash_titles: ["Stoner"] }),
    });
    expect(
      screen.getByText(/1 records carry an ISBN that only a book in the trash/),
    ).toBeInTheDocument();
    expect(screen.getByText("Stoner")).toBeInTheDocument();
  });

  it("names the records it left because two books on the shelf match them", () => {
    renderMarc({
      result: outcome({ ambiguous: 1, ambiguous_titles: ["Dune"] }),
    });
    expect(
      screen.getByText(/1 records match two or more books/),
    ).toBeInTheDocument();
    expect(screen.getByText("Dune")).toBeInTheDocument();
  });

  it("offers to review the records it added", async () => {
    const props = renderMarc({ result: outcome({ created: 6 }) });

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /Review/ }));

    expect(props.onReviewUnconfirmed).toHaveBeenCalled();
  });

  it("does not offer a review when it added nothing", () => {
    renderMarc({ result: outcome({ created: 0 }) });
    expect(
      screen.queryByRole("button", { name: /Review/ }),
    ).not.toBeInTheDocument();
  });

  it("shows the reason a file was refused", () => {
    // Through the shared reader, so a 400 naming the fault reads the same here
    // as everywhere else rather than becoming "something went wrong".
    renderMarc({ error: new Error("That file is not XML: syntax error") });
    expect(screen.getByRole("alert")).toHaveTextContent(/not XML/);
  });
});
