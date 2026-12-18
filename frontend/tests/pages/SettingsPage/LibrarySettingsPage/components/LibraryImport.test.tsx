/**
 * Tests for src/pages/SettingsPage/components/LibraryImport.tsx.
 *
 * The point of the two steps is that nothing is written until somebody has
 * looked at what the file turned out to be, so that is what most of these
 * pin: choosing a file previews, and only confirming imports.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type {
  ImportResultOut,
  ImportPreviewOut,
} from "../../../../../src/api/generated/model";
import LibraryImport from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/LibraryImport";
import { renderLocalised } from "../../../../utils";

function outcome(overrides: Partial<ImportResultOut> = {}): ImportResultOut {
  return {
    rows_read: 10,
    matched: 6,
    created: 2,
    statuses_updated: 4,
    skipped: 0,
    unmatched_titles: [],
    ...overrides,
  };
}

function preview(overrides: Partial<ImportPreviewOut> = {}): ImportPreviewOut {
  return {
    headers: ["Title", "Author", "Exclusive Shelf"],
    mapping: {
      title: "Title",
      author: "Author",
      status: "Exclusive Shelf",
      isbn13: null,
      rating: null,
      date_read: null,
      tags: null,
    },
    delimiter: ",",
    distinct_tags: 3,
    total_rows: 10,
    skipped: 0,
    rows: [
      { title: "Dune", author: "Frank Herbert", isbn: null, status: "read" },
    ],
    ...overrides,
  };
}

type Props = React.ComponentProps<typeof LibraryImport>;

function renderImport(overrides: Partial<Props> = {}) {
  const props = {
    isPreviewing: false,
    isImporting: false,
    preview: null,
    result: null,
    error: null,
    onChoose: vi.fn<Props["onChoose"]>(),
    onConfirm: vi.fn<Props["onConfirm"]>(),
    onCancel: vi.fn<Props["onCancel"]>(),
    onReviewUnconfirmed: vi.fn<Props["onReviewUnconfirmed"]>(),
    ...overrides,
  };
  renderLocalised(<LibraryImport {...props} />);
  return props;
}

const FILE = new File(["Title\nDune\n"], "export.csv", { type: "text/csv" });

describe("LibraryImport", () => {
  it("names the services somebody might be arriving from", () => {
    renderImport();
    expect(screen.getByText(/Goodreads, LibraryThing/)).toBeInTheDocument();
  });

  it("previews rather than importing when a file is chosen", async () => {
    const props = renderImport();

    await userEvent
      .setup()
      .upload(screen.getByLabelText("Choose a file"), FILE);

    expect(props.onChoose).toHaveBeenCalledWith(FILE);
    expect(props.onConfirm).not.toHaveBeenCalled();
  });

  it("accepts a tab separated file, which is what LibraryThing exports", () => {
    renderImport();
    expect(screen.getByLabelText("Choose a file")).toHaveAttribute(
      "accept",
      expect.stringContaining(".tsv"),
    );
  });

  describe("once the file has been read", () => {
    it("says which column filled which field", () => {
      renderImport({ preview: preview() });
      expect(screen.getByText("Exclusive Shelf")).toBeInTheDocument();
    });

    it("lists only the fields a column filled", () => {
      renderImport({ preview: preview() });
      expect(
        screen.getAllByRole("term").map((term) => term.textContent),
      ).toEqual(["Title", "Author", "Reading status"]);
    });

    it("names the columns that filled a copy's barcode and shelf location", () => {
      renderImport({
        preview: preview({
          mapping: {
            title: "Title",
            barcode: "Item Barcode",
            location: "Shelf",
          },
        }),
      });
      expect(
        screen.getAllByRole("term").map((term) => term.textContent),
      ).toEqual(["Title", "Barcode", "Shelf location"]);
    });

    it("names the fields it could not find", () => {
      // The silent failure this whole step exists to catch.
      renderImport({ preview: preview() });
      expect(screen.getByText(/Not found in this file/)).toHaveTextContent(
        "ISBN",
      );
    });

    it("shows the first rows as the parser read them", () => {
      renderImport({ preview: preview() });
      expect(screen.getByText(/Dune/)).toBeInTheDocument();
    });

    it("shows a row's ISBN beside its title", () => {
      renderImport({
        preview: preview({
          rows: [{ title: "Dune", isbn: "9780441013593" }],
        }),
      });
      expect(screen.getByRole("listitem")).toHaveTextContent(
        "Dune9780441013593",
      );
    });

    it("lists no rows when the preview carries none", () => {
      renderImport({ preview: preview({ rows: undefined }) });
      expect(screen.queryByRole("listitem")).toBeNull();
    });

    it("says how many rows had no title before anything is written", () => {
      renderImport({ preview: preview({ skipped: 2 }) });
      expect(
        screen.getByText("2 rows had no title and were skipped."),
      ).toBeInTheDocument();
    });

    it("imports without adding books once that box is cleared, and drops its warning", async () => {
      const props = renderImport({ preview: preview() });
      const user = userEvent.setup();

      await user.click(
        screen.getByRole("checkbox", { name: /Add books that are not/ }),
      );
      expect(
        screen.queryByText(/They arrive marked as not confirmed/),
      ).toBeNull();
      await user.click(screen.getByRole("button", { name: "Import 10 books" }));

      expect(props.onConfirm).toHaveBeenCalledWith({
        createMissing: false,
        applyTags: false,
      });
    });

    it("counts no tags for a file whose preview gave no tag count", async () => {
      renderImport({ preview: preview({ distinct_tags: undefined }) });

      await userEvent
        .setup()
        .click(screen.getByRole("checkbox", { name: /Bring the tags across/ }));

      expect(
        screen.getByText(/This file has 0 different tags/),
      ).toBeInTheDocument();
    });

    it("imports on confirmation", async () => {
      const props = renderImport({ preview: preview() });

      await userEvent
        .setup()
        .click(screen.getByRole("button", { name: "Import 10 books" }));

      expect(props.onConfirm).toHaveBeenCalledWith({
        createMissing: true,
        applyTags: false,
      });
    });

    it("leaves the tags behind unless asked", async () => {
      // A Goodreads export's tag column is its shelves, often hundreds of
      // them, and they would bury the curated list.
      const props = renderImport({ preview: preview() });
      const user = userEvent.setup();

      await user.click(
        screen.getByRole("checkbox", { name: /Bring the tags across/ }),
      );
      await user.click(screen.getByRole("button", { name: "Import 10 books" }));

      expect(props.onConfirm).toHaveBeenCalledWith({
        createMissing: true,
        applyTags: true,
      });
    });

    it("says nothing about tags until asked to bring them", () => {
      renderImport({ preview: preview() });
      expect(screen.queryByText(/different tags/)).toBeNull();
    });

    it("says how many tags this particular file would create", async () => {
      // A count of the file in hand beats "often hundreds", which is a fact
      // about Goodreads rather than about what is being imported.
      renderImport({ preview: preview({ distinct_tags: 142 }) });

      await userEvent
        .setup()
        .click(screen.getByRole("checkbox", { name: /Bring the tags across/ }));

      expect(
        screen.getByText(/This file has 142 different tags/),
      ).toBeInTheDocument();
    });

    it("can be abandoned without writing anything", async () => {
      const props = renderImport({ preview: preview() });

      await userEvent
        .setup()
        .click(screen.getByRole("button", { name: "Cancel" }));

      expect(props.onCancel).toHaveBeenCalledOnce();
      expect(props.onConfirm).not.toHaveBeenCalled();
    });

    it("names the reader for an ordinary book list too", () => {
      // Said only when it was not the ordinary reader, a wrong reading looked
      // exactly like the common case: the screen went quiet on the one
      // occasion somebody needed it to speak.
      renderImport({ preview: preview() });
      expect(
        screen.getByText("Read as a plain table, with the columns guessed."),
      ).toBeInTheDocument();
    });

    it("calls the generic reader a plain table rather than a service", () => {
      renderImport({ preview: preview({ reader: "generic" }) });
      expect(
        screen.getByText("Read as a plain table, with the columns guessed."),
      ).toBeInTheDocument();
    });

    it("says which service's export it was read as, where that is not obvious", () => {
      renderImport({ preview: preview({ reader: "librarything" }) });
      expect(
        screen.getByText("Read as a LibraryThing export."),
      ).toBeInTheDocument();
    });

    it("names a reader called for an object member, such as toString, by its own token", () => {
      // A plain object answers `toString` with the prototype's function, which
      // `??` keeps, so the sentence named nothing.
      renderImport({
        preview: preview({ reader: "toString" as ImportPreviewOut["reader"] }),
      });
      expect(
        screen.getByText("Read as a toString export."),
      ).toBeInTheDocument();
    });

    it("says how many rows the file itself marks as deleted, and by which column", () => {
      // The one number on this screen about books that will not arrive, and
      // it is said before the write rather than after it. The column is named
      // because it is honoured wherever it appears rather than for one
      // service, so a member has to be able to find it in their own file.
      renderImport({
        preview: preview({ excluded: 3, exclusion_column: "HasBeenDeleted" }),
      });
      expect(
        screen.getByText(
          /3 rows are marked as deleted in this file's HasBeenDeleted column/,
        ),
      ).toBeInTheDocument();
    });

    it("says a count of zero rather than nothing when the file has such a column", () => {
      // Zero and "no such column" are different answers, and a line shown only
      // above zero says the same nothing for both.
      renderImport({
        preview: preview({ excluded: 0, exclusion_column: "HasBeenDeleted" }),
      });
      expect(
        screen.getByText(/0 rows are marked as deleted/),
      ).toBeInTheDocument();
    });

    it("counts zero for a file with such a column whose preview gave no count", () => {
      renderImport({
        preview: preview({
          excluded: undefined,
          exclusion_column: "HasBeenDeleted",
        }),
      });
      expect(
        screen.getByText(/0 rows are marked as deleted/),
      ).toBeInTheDocument();
    });

    it("says the file marks nothing as deleted when it has no such column", () => {
      renderImport({ preview: preview({ excluded: 0 }) });
      expect(
        screen.getByText(/No column in this file marks a row as deleted/),
      ).toBeInTheDocument();
    });

    it("offers nothing to press while the import is running", () => {
      // One request, with no stop to offer: a second press would send the file
      // twice, and a cancel would clear the preview under a write still going.
      renderImport({ preview: preview(), isImporting: true });

      expect(
        screen.getByRole("button", { name: "Importing..." }),
      ).toBeDisabled();
      expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
      expect(screen.getByLabelText("Choose a file")).toBeDisabled();
    });

    it("will not import a file with no rows in it", () => {
      renderImport({ preview: preview({ total_rows: 0, rows: [] }) });
      expect(
        screen.getByRole("button", { name: "Import 0 books" }),
      ).toBeDisabled();
    });
  });

  describe("afterwards", () => {
    it("says how many rows the file itself marked as deleted", () => {
      // The preview is cleared the moment the import succeeds, so the number
      // has to be said again here, and in the past tense.
      renderImport({ result: outcome({ excluded: 3 }) });
      expect(
        screen.getByText(/3 rows were marked as deleted in this file/),
      ).toBeInTheDocument();
    });

    it("says nothing about deleted rows when the file marked none", () => {
      renderImport({ result: outcome() });
      expect(screen.queryByText(/marked as deleted/)).not.toBeInTheDocument();
    });

    it("says how many descriptions it left because they are shared with copies others see", () => {
      renderImport({ result: outcome({ descriptions_withheld: 3 }) });
      expect(
        screen.getByText(
          "3 descriptions were left as they were: each belongs to a private copy of yours whose description is shared with copies other members can see. Change them from a public copy, where there is one.",
        ),
      ).toBeInTheDocument();
    });

    it("says nothing about withheld descriptions when it withheld none", () => {
      renderImport({ result: outcome({ descriptions_withheld: 0 }) });
      expect(
        screen.queryByText(/left as (they|it) was/),
      ).not.toBeInTheDocument();
    });

    it("says how many rows had no title", () => {
      renderImport({ result: outcome({ skipped: 4 }) });
      expect(
        screen.getByText("4 rows had no title and were skipped."),
      ).toBeInTheDocument();
    });

    it("reports what the import did", () => {
      renderImport({ result: outcome() });
      expect(screen.getByText(/10 rows read/)).toBeInTheDocument();
    });

    it("offers to review the books it added, which arrive unconfirmed", async () => {
      const props = renderImport({ result: outcome({ created: 2 }) });

      await userEvent
        .setup()
        .click(screen.getByRole("button", { name: /Review/i }));

      expect(props.onReviewUnconfirmed).toHaveBeenCalledOnce();
    });

    it("lists what it could not find", () => {
      renderImport({ result: outcome({ unmatched_titles: ["Solaris"] }) });
      expect(screen.getByText("Solaris")).toBeInTheDocument();
    });

    it("names the rows whose book is in the trash, under how to import them", () => {
      renderImport({
        result: outcome({ in_trash: 1, in_trash_titles: ["Solaris"] }),
      });
      expect(
        screen.getByText(/1 rows name a book in the trash/),
      ).toBeInTheDocument();
      expect(screen.getByText("Solaris")).toBeInTheDocument();
    });

    it("names the rows two books answered apart from the ones it could not find", () => {
      renderImport({
        result: outcome({ ambiguous: 1, ambiguous_titles: ["Dune"] }),
      });
      expect(
        screen.getByText(/1 rows match two or more books/),
      ).toBeInTheDocument();
      expect(screen.getByText("Dune")).toBeInTheDocument();
      expect(
        screen.queryByText(/Not found in the catalogue/),
      ).not.toBeInTheDocument();
    });

    it("lists a title the file names twice once for each row", () => {
      const errors = vi.spyOn(console, "error").mockImplementation(() => {});
      try {
        renderImport({
          result: outcome({
            in_trash: 2,
            in_trash_titles: ["Solaris", "Solaris"],
          }),
        });
        expect(screen.getAllByText("Solaris")).toHaveLength(2);
        expect(errors).not.toHaveBeenCalled();
      } finally {
        errors.mockRestore();
      }
    });

    it("surfaces a refused file", () => {
      renderImport({ error: new Error("No title column was found.") });
      expect(screen.getByRole("alert")).toHaveTextContent("No title column");
    });
  });
});
