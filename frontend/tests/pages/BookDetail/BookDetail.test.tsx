/** Tests for src/pages/BookDetail. */

import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import fc from "fast-check";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  BookCondition,
  BookFormat,
  BookIdentifierScheme,
  ClassificationScheme,
  Locale,
  OwnershipStatus,
  ReadStatus,
  type ClassificationOut,
  type CustomFieldOut,
  type DigitalReferenceOut,
  type HighlightOut,
  type KosyncDocumentOut,
  type UserOut,
} from "../../../src/api/generated/model";
import { de, en } from "../../../src/i18n";
import BookDetail from "../../../src/pages/BookDetail";
import { BOOK_SECTIONS } from "../../../src/pages/BookDetail/hooks";
import { DEBOUNCE_MS } from "../../../src/pages/components/SearchBar";
import { writeSectionChoice } from "../../../src/lib/sectionState";
import { NO_PRESET, rememberDeliveryPreset } from "../../../src/lib/carryOver";
import {
  makeBook,
  makeCollection,
  makeHighlight,
  makeLoan,
  makeLoanRequest,
  makeNote,
  makePatron,
  makeQuote,
  makeProgress,
  makeTag,
  makeTagSet,
  resetIds,
} from "../../factories";
import { whileStorageRefuses } from "../../storageRefusal";
import {
  heldOpen,
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../utils";
import { answersOf } from "../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../property";
import { forget, overSchema, scripted } from "../../schemaPage";

const OWNER: UserOut = {
  id: 1,
  username: "owner",
  is_admin: false,
  created_at: "2026-01-01T12:00:00Z",
};
const OTHER: UserOut = {
  id: 2,
  username: "other",
  is_admin: false,
  created_at: "2026-01-01T12:00:00Z",
};
const ADMIN: UserOut = {
  id: 3,
  username: "admin",
  is_admin: true,
  created_at: "2026-01-01T12:00:00Z",
};

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
});

/** Stub the requests the page makes on mount. */
function stubLoad({
  book = makeBook({ id: 1, added_by: OWNER }),
  notes = [] as ReturnType<typeof makeNote>[],
  quotes = [] as ReturnType<typeof makeQuote>[],
  progress = [] as ReturnType<typeof makeProgress>[],
  tags = makeTagSet(),
  users = [OWNER, OTHER],
  googleBooks = false,
  goodreads = false,
  libraryMode = false,
  // **The generated model, not a shape written here.** A mock body typed
  // loosely is a stub that cannot be wrong: a field the model requires can go
  // missing from it with nothing to report that.
  customFields = [] as CustomFieldOut[],
  references = [] as DigitalReferenceOut[],
  highlights = [] as HighlightOut[],
  kosyncLinked = [] as KosyncDocumentOut[],
  kosyncWaiting = [] as KosyncDocumentOut[],
  // Read by an admin's page alone: a member's never asks.
  pendingHeadings = [] as ClassificationOut[],
  customFieldValues = [] as {
    field_id: number;
    name: string;
    kind: string;
    value: string;
    href: string | null;
  }[],
} = {}) {
  api.on("/api/books/1/notes", { body: notes });
  api.on("/api/books/1/quotes", { body: quotes });
  api.on("/api/books/1/highlights", { body: highlights });
  api.on("/api/books/1/progress", { body: progress });
  // The custom fields panel asks for both. Two requests rather than one: the
  // definitions are library wide and shared across every book page, the values
  // are this book's.
  api.on("/api/books/custom-fields", { body: customFields });
  api.on("/api/books/1/custom-fields", { body: customFieldValues });
  // One element rather than none: a book with one copy is a copy, it is just
  // the only one, and that is what the endpoint answers.
  api.on("/api/books/1/copies", { body: [book] });
  api.on("/api/books/1/digital-references", { body: references });
  api.on("/api/books/1/cover-images", { body: [] });
  // No resolver set, the server's answer on an instance whose admin set none:
  // the header then draws no library link.
  api.on("/api/books/1/library-link", { body: { url: null } });
  api.on("/api/books/1/pending-headings", { body: pendingHeadings }, "GET");
  api.on("/api/kosync/books/1/documents", { body: kosyncLinked });
  api.on("/api/kosync/inbox", { body: kosyncWaiting });
  api.on("/api/books/tags", { body: tags });
  api.on("/api/collections", { body: [] });
  api.on("/api/users", { body: users });
  api.on("/api/settings/features", {
    body: {
      // Toggled on and a key stored, which is the conjunction the server
      // sends: a toggle with no key produces a button that can only ever 400,
      // so the client is told the answer rather than the two rows.
      google_books_ready: googleBooks,
      goodreads_lookup_enabled: goodreads,
      default_locale: "en",
      library_mode: libraryMode,
    },
  });
  // Asked only in library mode, by the queue on the lending section.
  api.on("/api/holds", { body: [] }, "GET");
  // Asked only in library mode, by the heading field.
  api.on("/api/books/1/headings/vocabularies", { body: [] });
  api.on(/\/api\/books\/1$/, { body: book });
  return book;
}

function renderDetail(currentUser: UserOut = OWNER, route = "/book/1") {
  return renderWithProviders(
    <Routes>
      <Route
        path="/book/:id"
        element={<BookDetail currentUser={currentUser} />}
      />
    </Routes>,
    { route },
  );
}

/**
 * Open one of the page's collapsible groups.
 *
 * Most of them arrive closed here, because the book a test stubs has no loan,
 * no second copy, no notes and no blurb. A no-op on a section the book itself
 * opened, so a test does not have to know which of the two it got.
 */
async function openSection(name: string): Promise<void> {
  const handle = await screen.findByRole("button", { name });
  if (handle.getAttribute("aria-expanded") === "true") return;
  await userEvent.setup().click(handle);
}

describe("BookDetail", () => {
  it("renders the book's details", async () => {
    stubLoad({
      book: makeBook({
        id: 1,
        title: "Dune",
        author: "Frank Herbert",
        publisher: "Chilton",
        added_by: OWNER,
      }),
    });
    renderDetail();

    expect(
      await screen.findByRole("heading", { name: "Dune" }),
    ).toBeInTheDocument();
    // The credit line is a phrase with each name inside it linked, so the
    // sentence is spread across elements and the link is what to assert on.
    expect(
      screen.getByRole("link", { name: "Frank Herbert" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Chilton")).toBeInTheDocument();
  });

  it("reports a book that could not be loaded", async () => {
    api.on("/api/books/1/notes", { body: [] });
    api.on("/api/books/1/quotes", { body: [] });
    api.on("/api/books/tags", { body: [] });
    api.on("/api/users", { body: [] });
    api.on(/\/api\/books\/1$/, {
      status: 404,
      body: { detail: "Book not found" },
    });
    renderDetail();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Book not found",
    );
  });

  describe("reading status", () => {
    it("marks the current status as pressed", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          my_status: ReadStatus.reading,
          added_by: OWNER,
        }),
      });
      renderDetail();

      expect(
        await screen.findByRole("button", { name: /Reading/ }),
      ).toHaveAttribute("aria-pressed", "true");
    });

    it("updates the status when another option is chosen", async () => {
      stubLoad();
      api.on("/api/books/1/status", {
        body: makeBook({ id: 1, my_status: ReadStatus.read }),
      });
      renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Read" }));

      await waitFor(() =>
        expect(api.lastCall("/api/books/1/status", "PUT")?.body).toEqual({
          status: "read",
        }),
      );
    });

    it("names the others who want to talk about it, and not the reader", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          discuss_with: [OWNER, OTHER],
        }),
      });
      renderDetail();

      expect(
        await screen.findByText("Ask other about this book."),
      ).toBeInTheDocument();
    });

    it("reports a progress log that could not be read", async () => {
      // The last of the requests the page reports in its one banner.
      stubLoad();
      api.on("/api/books/1/progress", {
        status: 500,
        body: { detail: "Progress unavailable" },
      });
      renderDetail();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Progress unavailable",
      );
    });

    it("surfaces a failed status change", async () => {
      stubLoad();
      api.on("/api/books/1/status", {
        status: 404,
        body: { detail: "Book not found" },
      });
      renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Read" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Book not found",
      );
    });
  });

  describe("privacy", () => {
    it("lets the owner toggle it", async () => {
      stubLoad({
        book: makeBook({ id: 1, is_private: false, added_by: OWNER }),
      });
      api.on("/api/books/1/privacy", {
        body: makeBook({ id: 1, is_private: true }),
      });
      renderDetail(OWNER);

      await userEvent
        .setup()
        .click(await screen.findByRole("checkbox", { name: /Private/ }));

      await waitFor(() =>
        expect(api.lastCall("/api/books/1/privacy", "PATCH")?.body).toEqual({
          is_private: true,
        }),
      );
    });

    it("hides the toggle from everyone else", async () => {
      stubLoad({ book: makeBook({ id: 1, added_by: OWNER }) });
      renderDetail(OTHER);

      await screen.findByRole("heading", { name: "Dune" });
      expect(
        screen.queryByRole("checkbox", { name: /Private/ }),
      ).not.toBeInTheDocument();
    });

    it("offers no toggle on a book nobody added, an admin included", async () => {
      // A harvested Book has no adder and the server refuses to make it
      // private with a 409, so the switch must not be drawn for anyone.
      stubLoad({ book: makeBook({ id: 1, added_by: null }) });
      renderDetail(ADMIN);

      await screen.findByRole("heading", { name: "Dune" });
      expect(
        screen.queryByRole("checkbox", { name: /Private/ }),
      ).not.toBeInTheDocument();
    });

    it("shows a read-only marker on someone else's private book", async () => {
      stubLoad({
        book: makeBook({ id: 1, is_private: true, added_by: OWNER }),
      });
      renderDetail(OTHER);

      // The lock is a drawn icon now, so the assertion is on the words. The
      // icon is decorative and carries no accessible name by design.
      expect(await screen.findByText("Private")).toBeInTheDocument();
    });

    it("shows no marker on someone else's public book", async () => {
      stubLoad({
        book: makeBook({ id: 1, is_private: false, added_by: OWNER }),
      });
      renderDetail(OTHER);

      await screen.findByRole("heading", { name: "Dune" });
      expect(screen.queryByText("Private")).not.toBeInTheDocument();
    });
  });

  describe("tags", () => {
    it("lists the book's tags", async () => {
      const tags = makeTagSet();
      stubLoad({
        book: makeBook({ id: 1, tags: [tags[1]!], added_by: OWNER }),
        tags,
      });
      renderDetail();

      expect(await screen.findByText("Fantasy")).toBeInTheDocument();
    });

    it("says so when there are none", async () => {
      stubLoad({ book: makeBook({ id: 1, tags: [], added_by: OWNER }) });
      renderDetail();

      expect(await screen.findByText("No tags yet")).toBeInTheDocument();
    });

    it("adds a tag", async () => {
      const tags = makeTagSet();
      stubLoad({ book: makeBook({ id: 1, tags: [], added_by: OWNER }), tags });
      api.on(/\/api\/books\/1\/tags\//, { body: makeBook({ id: 1 }) });
      renderDetail();

      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: "+ Add" }));
      // The tag categories start closed: the curated vocabulary is 105 tags.
      await user.click(await screen.findByRole("button", { name: /Genre/ }));
      await user.click(await screen.findByRole("button", { name: "Fantasy" }));

      await waitFor(() =>
        expect(
          api.lastCall(`/api/books/1/tags/${tags[1]!.id}`, "POST"),
        ).toBeDefined(),
      );
    });

    it("invents a tag and puts it on the book in one request", async () => {
      const tags = makeTagSet();
      stubLoad({ book: makeBook({ id: 1, tags: [], added_by: OWNER }), tags });
      api.on("/api/books/1/tags", { body: makeBook({ id: 1 }) });
      renderDetail();

      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: "+ Add" }));
      await user.type(screen.getByLabelText("New tag"), "Loft finds");
      await user.click(screen.getByRole("button", { name: "Create" }));

      await waitFor(() =>
        expect(api.lastCall("/api/books/1/tags", "POST")?.body).toEqual({
          name: "Loft finds",
        }),
      );
      // **The create that used to come first is gone**, not merely reordered:
      // it answered with a tag id the attach then had to be trusted with, and
      // a name colliding with a tag on a book this reader cannot see made the
      // second request 404 after the first had answered 201.
      expect(api.lastCall("/api/books/tags", "POST")).toBeUndefined();
    });

    it("removes a tag", async () => {
      const tags = makeTagSet();
      stubLoad({
        book: makeBook({ id: 1, tags: [tags[1]!], added_by: OWNER }),
        tags,
      });
      api.on(/\/api\/books\/1\/tags\//, { body: makeBook({ id: 1 }) });
      renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Remove Fantasy" }));

      await waitFor(() =>
        expect(
          api.lastCall(`/api/books/1/tags/${tags[1]!.id}`, "DELETE"),
        ).toBeDefined(),
      );
    });

    // The server refuses a tag delete from anybody but an admin, so a member
    // offered the control could only ever be answered with a 403.
    it.each([
      { who: "a member", viewer: OWNER, offered: false },
      { who: "an admin", viewer: ADMIN, offered: true },
    ])(
      "offers $who the tag delete control: $offered",
      async ({ viewer, offered }) => {
        const invented = makeTag({ name: "Loft finds" });
        stubLoad({
          book: makeBook({ id: 1, tags: [], added_by: OWNER }),
          tags: [invented],
        });
        renderDetail(viewer);

        const user = userEvent.setup();
        await user.click(await screen.findByRole("button", { name: "+ Add" }));
        await user.click(await screen.findByRole("button", { name: /Genre/ }));
        await screen.findByRole("button", { name: "Loft finds" });

        expect(
          screen.queryByRole("button", { name: "Delete Loft finds" }) !== null,
        ).toBe(offered);
      },
    );

    it("reports a tag delete the server refused", async () => {
      // Library wide, so the reply is about the tag rather than this book, and
      // it lands in the page's one error slot like every other write here.
      const invented = makeTag({ name: "Loft finds" });
      stubLoad({
        book: makeBook({ id: 1, tags: [], added_by: OWNER }),
        tags: [invented],
      });
      api.on(
        `/api/books/tags/${invented.id}`,
        { status: 404, body: { detail: "Tag not found" } },
        "DELETE",
      );
      vi.spyOn(window, "confirm").mockReturnValue(true);
      renderDetail(ADMIN);

      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: "+ Add" }));
      await user.click(await screen.findByRole("button", { name: /Genre/ }));
      await user.click(
        await screen.findByRole("button", { name: "Delete Loft finds" }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Tag not found",
      );
    });

    it("does not offer a tag the book already has", async () => {
      const tags = makeTagSet();
      stubLoad({
        book: makeBook({ id: 1, tags: [tags[1]!], added_by: OWNER }),
        tags,
      });
      renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "+ Add" }));

      // "Fantasy" appears once, as the assigned pill, not again in the picker.
      expect(screen.getAllByText("Fantasy")).toHaveLength(1);
    });
  });

  describe("custom fields", () => {
    it("draws nothing until the library has defined one", async () => {
      // A household that never uses the feature never sees a handle for it.
      stubLoad();
      renderDetail();
      await screen.findByRole("heading", { name: "Dune" });

      expect(screen.queryByText("Custom fields")).not.toBeInTheDocument();
    });

    it("shows a filled field inside the filing section", async () => {
      // The panel is in `filing` rather than a section of its own: a custom
      // field is this library's own filing of a fact about the book, beside
      // its tags, its shelf and its collection.
      stubLoad({
        customFields: [
          { id: 1, name: "Calibre-web", kind: "url", renamable: true },
        ],
        customFieldValues: [
          {
            field_id: 1,
            name: "Calibre-web",
            kind: "url",
            value: "https://calibre.example/book/12",
            href: "https://calibre.example/book/12",
          },
        ],
      });
      renderDetail();

      expect(
        await screen.findByRole("link", {
          name: "https://calibre.example/book/12",
        }),
      ).toHaveAttribute("href", "https://calibre.example/book/12");
    });
  });

  describe("loans", () => {
    it("offers the other members as borrowers", async () => {
      stubLoad();
      renderDetail(OWNER);
      await openSection("Lending this copy");

      const select = await screen.findByLabelText("Loan to");
      expect(
        within(select).getByRole("option", { name: "other" }),
      ).toBeInTheDocument();
      // Lending to yourself is not a thing.
      expect(
        within(select).queryByRole("option", { name: "owner" }),
      ).not.toBeInTheDocument();
    });

    it("asks for access to a digital copy instead of lending it", async () => {
      stubLoad({
        book: makeBook({ id: 1, added_by: OWNER, format: BookFormat.ebook }),
      });
      api.on("/api/books/1/access-requests", { body: [] });
      renderDetail(OTHER);
      await openSection("Lending this copy");

      expect(
        await screen.findByRole("button", { name: "Request access" }),
      ).toBeInTheDocument();
      expect(screen.queryByLabelText("Loan to")).not.toBeInTheDocument();
    });

    it("still offers the return of a loan on a digital copy from before the rule", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          format: BookFormat.ebook,
          active_loan: makeLoan({ id: 9 }),
        }),
      });
      api.on("/api/books/1/access-requests", { body: [] });
      renderDetail(OWNER);
      await openSection("Lending this copy");

      expect(
        await screen.findByRole("button", { name: "Mark as Returned" }),
      ).toBeInTheDocument();
    });

    it("asks for access to an audiobook that is a file", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          format: BookFormat.audiobook,
        }),
      });
      const file: DigitalReferenceOut = {
        id: 1,
        book_id: 1,
        root_label: "/audio",
        relative_path: "a.m4b",
        root_confirmed: false,
        size_bytes: null,
        file_modified_at: null,
        created_at: "2026-10-15T09:00:00Z",
        confirmed_at: "2026-10-15T09:00:00Z",
        missing_since: null,
      };
      api.on("/api/books/1/digital-references", { body: [file] });
      api.on("/api/books/1/access-requests", { body: [] });
      renderDetail(OTHER);
      await openSection("Lending this copy");

      expect(
        await screen.findByRole("button", { name: "Request access" }),
      ).toBeInTheDocument();
    });

    it("records a loan", async () => {
      stubLoad();
      api.on(/\/api\/loans$/, { body: makeLoan() });
      renderDetail(OWNER);
      await openSection("Lending this copy");

      const user = userEvent.setup();
      await user.selectOptions(
        await screen.findByLabelText("Loan to"),
        String(OTHER.id),
      );
      await user.click(screen.getByRole("button", { name: "Loan" }));

      // An explicit timeout, because the default 1000ms is a budget this test
      // was already spending most of before it asserted. `user-event` does its
      // own async work per interaction, so the wall clock here is a function of
      // how loaded the worker is rather than of what the code does, and the
      // pair of loan tests failed in CI while passing locally for exactly that
      // reason. The assertion is unchanged; only the patience is.
      await waitFor(
        () =>
          expect(api.lastCall(/\/api\/loans$/, "POST")?.body).toEqual({
            book_id: 1,
            loaned_to_user_id: OTHER.id,
            // Exactly one borrower: the API rejects both or neither with a 422.
            loaned_to_name: null,
            loaned_to_patron_id: null,
            // Explicitly null rather than absent: a loan with no deadline is the
            // common case, and the field is always sent.
            due_at: null,
            // False, not absent, on a book nobody said not to lend. The server
            // reads it only on a book marked "never lent".
            acknowledge_not_lendable: false,
            acknowledge_damaged: false,
          }),
        { timeout: 5000 },
      );
    });

    it("records a loan to somebody with no account", async () => {
      // The people most likely to keep a book are the ones who will never have
      // an account here.
      stubLoad();
      api.on(/\/api\/loans$/, { body: makeLoan() });
      renderDetail(OWNER);
      await openSection("Lending this copy");

      const user = userEvent.setup();
      await user.click(await screen.findByLabelText("Someone else"));
      // `fireEvent.change`, not `user.type`. Typing thirteen characters costs
      // thirteen async round trips and was most of this test's 2.4 seconds; the
      // field has no per-keystroke behaviour to exercise, so a single change
      // event tests the same thing. CLAUDE.md already says user-event is the
      // wrong tool where its own scheduling is what is being measured.
      fireEvent.change(screen.getByLabelText("Borrower's name"), {
        target: { value: "the neighbour" },
      });
      await user.click(screen.getByRole("button", { name: "Loan" }));

      await waitFor(
        () =>
          expect(api.lastCall(/\/api\/loans$/, "POST")?.body).toEqual({
            book_id: 1,
            // Exactly one of the two. Both is a 422.
            loaned_to_user_id: null,
            loaned_to_name: "the neighbour",
            loaned_to_patron_id: null,
            due_at: null,
            acknowledge_not_lendable: false,
            acknowledge_damaged: false,
          }),
        { timeout: 5000 },
      );
    });

    it("keeps the Loan button disabled until a name is typed", async () => {
      stubLoad();
      renderDetail(OWNER);
      await openSection("Lending this copy");

      await userEvent
        .setup()
        .click(await screen.findByLabelText("Someone else"));

      expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
    });

    it("will not lend to a name that is only whitespace", async () => {
      stubLoad();
      renderDetail(OWNER);
      await openSection("Lending this copy");

      const user = userEvent.setup();
      await user.click(await screen.findByLabelText("Someone else"));
      fireEvent.change(screen.getByLabelText("Borrower's name"), {
        target: { value: "   " },
      });

      expect(screen.getByRole("button", { name: "Loan" })).toBeDisabled();
    });

    it("says a registered patron has the book, and never which one", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          active_loan: makeLoan({
            id: 9,
            loaned_to: null,
            loaned_to_user_id: null,
            to_patron: true,
          }),
        }),
      });
      renderDetail();
      await openSection("Lending this copy");

      expect(
        await screen.findByText("Loaned to a registered patron"),
      ).toBeInTheDocument();
    });

    it("names the patron and the card where the server sent them, as it does to an admin", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          active_loan: makeLoan({
            id: 9,
            loaned_to: null,
            loaned_to_user_id: null,
            to_patron: true,
            patron: { surname: "Ode", given_names: "Kim", card_number: "K-41" },
          }),
        }),
      });
      renderDetail(ADMIN);
      await openSection("Lending this copy");

      expect(
        await screen.findByText("Loaned to Kim Ode, card K-41"),
      ).toBeInTheDocument();
    });

    // The server refuses a household member's patron loan, so a member offered
    // the doors there could only ever be answered with a 403.
    it("offers a member in a household no patron to lend to", async () => {
      stubLoad();
      renderDetail(OWNER);
      await openSection("Lending this copy");

      expect(await screen.findByLabelText("Someone else")).toBeInTheDocument();
      expect(
        screen.queryByRole("radio", { name: "A registered patron" }),
      ).toBeNull();
    });

    it("lends to the patron a member in library mode found at the desk, by id", async () => {
      stubLoad({ libraryMode: true });
      api.on(
        "/api/patron-search",
        {
          body: {
            patrons: [
              {
                id: 41,
                surname: "Ode",
                given_names: "Kim",
                card_last_four: "0041",
                expires_on: null,
              },
            ],
            more: false,
          },
        },
        "POST",
      );
      renderDetail(OWNER);
      await openSection("Lending this copy");
      const user = userEvent.setup();

      await user.click(
        await screen.findByRole("radio", { name: "A registered patron" }),
      );
      await user.click(screen.getByRole("button", { name: "Existing patron" }));

      // `fireEvent` on a clock of its own, for the admin arm's reason below.
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
      try {
        fireEvent.change(
          screen.getByRole("searchbox", { name: "Search patrons" }),
          { target: { value: "kim" } },
        );
        act(() => {
          vi.advanceTimersByTime(DEBOUNCE_MS);
        });
      } finally {
        vi.useRealTimers();
      }
      await user.click(await screen.findByRole("button", { name: /Kim Ode/ }));
      await user.click(screen.getByRole("button", { name: "Loan" }));

      await waitFor(
        () =>
          expect(api.lastCall(/\/api\/loans$/, "POST")?.body).toMatchObject({
            loaned_to_patron_id: 41,
          }),
        { timeout: 5000 },
      );
      expect(api.lastCall(/\/api\/patrons\/search$/, "POST")).toBeUndefined();
    });

    it("lends to the patron an admin found, by id", async () => {
      stubLoad({ users: [ADMIN, OTHER] });
      api.on(
        "/api/patrons/search",
        { body: [makePatron({ id: 41, surname: "Ode", given_names: "Kim" })] },
        "POST",
      );
      api.on(/\/api\/loans$/, { body: makeLoan() });
      renderDetail(ADMIN);
      await openSection("Lending this copy");
      const user = userEvent.setup();
      await user.click(
        await screen.findByRole("radio", { name: "A registered patron" }),
      );
      await user.click(screen.getByRole("button", { name: "Existing patron" }));

      // `fireEvent` on a clock of its own: the field is debounced, and
      // `user-event` deadlocks against fake timers.
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
      try {
        fireEvent.change(
          screen.getByRole("searchbox", { name: "Search patrons" }),
          { target: { value: "kim" } },
        );
        act(() => {
          vi.advanceTimersByTime(DEBOUNCE_MS);
        });
      } finally {
        vi.useRealTimers();
      }
      await user.click(await screen.findByRole("button", { name: /Kim Ode/ }));
      await user.click(screen.getByRole("button", { name: "Loan" }));

      await waitFor(
        () =>
          expect(api.lastCall(/\/api\/loans$/, "POST")?.body).toMatchObject({
            loaned_to_user_id: null,
            loaned_to_name: null,
            loaned_to_patron_id: 41,
          }),
        { timeout: 5000 },
      );
    });

    it("names an external borrower on the badge", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          active_loan: makeLoan({
            id: 9,
            loaned_to: null,
            loaned_to_user_id: null,
            loaned_to_name: "the neighbour",
          }),
        }),
      });
      renderDetail();
      await openSection("Lending this copy");

      expect(
        await screen.findByText(/the neighbour, who has no account/),
      ).toBeInTheDocument();
    });

    it("keeps the Loan button disabled until a borrower is picked", async () => {
      stubLoad();
      renderDetail(OWNER);
      await openSection("Lending this copy");
      expect(
        await screen.findByRole("button", { name: "Loan" }),
      ).toBeDisabled();
    });

    it("offers a return instead when the book is out", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          active_loan: makeLoan({ id: 9 }),
        }),
      });
      renderDetail();
      await openSection("Lending this copy");

      expect(
        await screen.findByRole("button", { name: "Mark as Returned" }),
      ).toBeInTheDocument();
    });

    it("records a return", async () => {
      stubLoad({
        book: makeBook({
          id: 1,
          added_by: OWNER,
          active_loan: makeLoan({ id: 9 }),
        }),
      });
      api.on("/api/loans/9/return", { body: makeLoan({ id: 9 }) });
      renderDetail();
      await openSection("Lending this copy");

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Mark as Returned" }));

      await waitFor(() =>
        expect(api.lastCall("/api/loans/9/return", "PUT")).toBeDefined(),
      );
    });

    it("reports a conflicting loan", async () => {
      stubLoad();
      api.on(/\/api\/loans$/, {
        status: 409,
        body: {
          detail: {
            message: "Book is already loaned out",
            code: "already_out",
          },
        },
      });
      renderDetail(OWNER);
      await openSection("Lending this copy");

      const user = userEvent.setup();
      await user.selectOptions(
        await screen.findByLabelText("Loan to"),
        String(OTHER.id),
      );
      await user.click(screen.getByRole("button", { name: "Loan" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Book is already loaned out",
      );
    });

    describe("on a reserved shelf", () => {
      const REFERENCE = 5;
      const ATLASES = 6;

      function stubShelved(collectionId: number) {
        stubLoad({
          book: makeBook({
            id: 1,
            added_by: OWNER,
            collection_id: collectionId,
          }),
        });
        api.on("/api/collections", {
          body: [
            makeCollection({
              id: REFERENCE,
              name: "Reference",
              access: "reserved",
            }),
            makeCollection({ id: ATLASES, name: "Atlases" }),
          ],
        });
      }

      it("warns that a book filed in a reserved collection is not for loan", async () => {
        stubShelved(REFERENCE);
        renderDetail(OWNER);
        await openSection("Lending this copy");

        expect(
          await screen.findByText(en["lending.reservedWarning"]),
        ).toBeInTheDocument();
      });

      it("does not warn about a book filed beside a reserved collection", async () => {
        stubShelved(ATLASES);
        renderDetail(OWNER);
        await openSection("Lending this copy");

        // The picker, in a folded section, lists the collections once they
        // have arrived, so the absence below is not read before them.
        await screen.findByRole("option", { name: "Atlases", hidden: true });
        expect(
          screen.queryByText(en["lending.reservedWarning"]),
        ).not.toBeInTheDocument();
      });

      it("asks for the acknowledgement when a page from before the mark is refused", async () => {
        stubShelved(ATLASES);
        renderDetail(OWNER);
        await openSection("Lending this copy");
        const user = userEvent.setup();
        await user.selectOptions(
          await screen.findByLabelText("Loan to"),
          String(OTHER.id),
        );
        await screen.findByRole("option", { name: "Atlases", hidden: true });

        // An admin marks the shelf while this page holds the list from before.
        api.on("/api/collections", {
          body: [
            makeCollection({
              id: ATLASES,
              name: "Atlases",
              access: "reserved",
            }),
          ],
        });
        api.on(/\/api\/loans$/, {
          status: 409,
          body: {
            detail: {
              message: "Send acknowledge_not_lendable to lend it anyway.",
              code: "not_lendable",
            },
          },
        });
        await user.click(screen.getByRole("button", { name: "Loan" }));

        expect(await screen.findByRole("alert")).toHaveTextContent(
          en["lending.refusedNotForLoan"],
        );
        expect(
          await screen.findByRole("checkbox", {
            name: en["lending.lendAnyway"],
          }),
        ).toBeInTheDocument();
      });
    });
  });

  describe("metadata refresh", () => {
    it("is offered when the book has an ISBN", async () => {
      stubLoad({
        book: makeBook({ id: 1, isbn: "9780441013593", added_by: OWNER }),
      });
      renderDetail();
      expect(
        await screen.findByRole("button", { name: "Refresh Metadata" }),
      ).toBeInTheDocument();
    });

    it("is hidden when it has none", async () => {
      stubLoad({ book: makeBook({ id: 1, isbn: null, added_by: OWNER }) });
      renderDetail();

      await screen.findByRole("heading", { name: "Dune" });
      expect(
        screen.queryByRole("button", { name: "Refresh Metadata" }),
      ).not.toBeInTheDocument();
    });

    it("reports a failed refresh next to its own button", async () => {
      stubLoad();
      api.on("/api/books/1/refresh", {
        status: 404,
        body: { detail: "No metadata found" },
      });
      renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Refresh Metadata" }));

      expect(await screen.findByText("No metadata found")).toBeInTheDocument();
    });
  });

  describe("quotes", () => {
    it("says when there are none", async () => {
      stubLoad({ quotes: [] });
      renderDetail();
      await openSection("Notes and quotes");

      expect(await screen.findByText("No quotes yet")).toBeInTheDocument();
    });

    it("lists existing quotes with their page", async () => {
      stubLoad({
        quotes: [makeQuote({ text: "Fear is the mind-killer", page: 214 })],
      });
      renderDetail();
      await openSection("Notes and quotes");

      expect(
        await screen.findByText("Fear is the mind-killer"),
      ).toBeInTheDocument();
      expect(screen.getByText(/p\. 214/)).toBeInTheDocument();
    });

    it("saves a passage against the book being viewed", async () => {
      stubLoad({ quotes: [] });
      api.on("/api/books/1/quotes", { body: makeQuote() }, "POST");
      renderDetail();
      await openSection("Notes and quotes");
      await screen.findByText("No quotes yet");

      await userEvent.type(screen.getByLabelText("The passage"), "A passage");
      await userEvent.type(
        screen.getByLabelText("Page the quote is on"),
        "214",
      );
      await userEvent.click(screen.getByRole("button", { name: "Add quote" }));

      expect(api.lastCall("/api/books/1/quotes", "POST")?.body).toEqual({
        text: "A passage",
        page: 214,
        note: null,
      });
    });
  });

  describe("highlights", () => {
    it("shares one of the caller's own private highlights", async () => {
      const mine = makeHighlight({ user_id: OWNER.id, author: OWNER });
      stubLoad({ highlights: [mine] });
      api.on(
        `/api/books/1/highlights/${mine.id}/sharing`,
        { body: { ...mine, is_shared: true } },
        "PUT",
      );
      renderDetail();
      await openSection("Notes and quotes");

      await userEvent.click(
        await screen.findByRole("button", { name: "Share" }),
      );

      expect(
        api.lastCall(`/api/books/1/highlights/${mine.id}/sharing`, "PUT")?.body,
      ).toEqual({ is_shared: true });
    });

    it("deletes one of the caller's own highlights once they confirm", async () => {
      vi.spyOn(window, "confirm").mockReturnValue(true);
      const mine = makeHighlight({ user_id: OWNER.id, author: OWNER });
      stubLoad({ highlights: [mine] });
      api.on(`/api/books/1/highlights/${mine.id}`, { status: 204 }, "DELETE");
      renderDetail();
      await openSection("Notes and quotes");

      const passage = await screen.findByText("Fear is the mind-killer.");
      await userEvent.click(
        within(passage.closest("div")!).getByRole("button", { name: "Delete" }),
      );

      expect(window.confirm).toHaveBeenCalledWith(
        "Delete this highlight? A later import will not bring it back.",
      );
      await waitFor(() =>
        expect(
          api.lastCall(`/api/books/1/highlights/${mine.id}`, "DELETE"),
        ).toBeDefined(),
      );
    });

    it("deletes nothing when the member declines the confirm", async () => {
      vi.spyOn(window, "confirm").mockReturnValue(false);
      const mine = makeHighlight({ user_id: OWNER.id, author: OWNER });
      stubLoad({ highlights: [mine] });
      api.on(`/api/books/1/highlights/${mine.id}`, { status: 204 }, "DELETE");
      renderDetail();
      await openSection("Notes and quotes");

      const passage = await screen.findByText("Fear is the mind-killer.");
      await userEvent.click(
        within(passage.closest("div")!).getByRole("button", { name: "Delete" }),
      );

      expect(window.confirm).toHaveBeenCalled();
      expect(
        api.lastCall(`/api/books/1/highlights/${mine.id}`, "DELETE"),
      ).toBeUndefined();
      expect(screen.getByText("Fear is the mind-killer.")).toBeInTheDocument();
    });

    it("draws the list again once a highlight is deleted", async () => {
      // The delete invalidates the list. Without it the passage stays drawn
      // until the cache goes stale, and Delete reads as a press that did
      // nothing.
      vi.spyOn(window, "confirm").mockReturnValue(true);
      const mine = makeHighlight({ user_id: OWNER.id, author: OWNER });
      stubLoad({ highlights: [mine] });
      api.on(`/api/books/1/highlights/${mine.id}`, { status: 204 }, "DELETE");
      renderDetail();
      await openSection("Notes and quotes");
      const passage = await screen.findByText("Fear is the mind-killer.");

      api.on("/api/books/1/highlights", { body: [] }, "GET");
      await userEvent.click(
        within(passage.closest("div")!).getByRole("button", { name: "Delete" }),
      );

      await waitFor(() =>
        expect(
          screen.queryByText("Fear is the mind-killer."),
        ).not.toBeInTheDocument(),
      );
    });

    it("counts the share limit in code points, as the server does", async () => {
      // 1,500 astral characters: 3,000 UTF-16 units, under the 2,000 the
      // server counts in code points.
      stubLoad({
        highlights: [
          makeHighlight({
            user_id: OWNER.id,
            author: OWNER,
            text: "\u{1F600}".repeat(1500),
          }),
        ],
      });
      renderDetail();
      await openSection("Notes and quotes");

      expect(
        await screen.findByRole("button", { name: "Share" }),
      ).toBeInTheDocument();
    });

    it("offers no control on another member's shared highlight", async () => {
      stubLoad({
        highlights: [
          makeHighlight({ user_id: OTHER.id, author: OTHER, is_shared: true }),
        ],
      });
      renderDetail();
      await openSection("Notes and quotes");

      const passage = await screen.findByText("Fear is the mind-killer.");
      const card = passage.closest("div")!;
      expect(within(card).queryByRole("button")).toBeNull();
      expect(within(card).getByText(/other/)).toBeInTheDocument();
    });
  });

  describe("notes", () => {
    it("says so when there are none", async () => {
      stubLoad({ notes: [] });
      renderDetail();
      await openSection("Notes and quotes");
      expect(await screen.findByText("No notes yet")).toBeInTheDocument();
    });

    it("lists existing notes", async () => {
      stubLoad({ notes: [makeNote({ content: "Loved the ending" })] });
      renderDetail();
      await openSection("Notes and quotes");
      expect(await screen.findByText("Loved the ending")).toBeInTheDocument();
    });

    it("adds a note, trimming whitespace", async () => {
      stubLoad();
      api.on(
        "/api/books/1/notes",
        { body: makeNote({ content: "New" }) },
        "POST",
      );
      renderDetail();
      await openSection("Notes and quotes");

      const user = userEvent.setup();
      fireEvent.change(await screen.findByLabelText("Add a note"), {
        target: { value: "  padded  " },
      });
      await user.click(screen.getByRole("button", { name: "Add" }));

      await waitFor(() =>
        expect(api.lastCall("/api/books/1/notes", "POST")?.body).toEqual({
          content: "padded",
        }),
      );
    });

    it("keeps Add disabled for an empty note", async () => {
      stubLoad();
      renderDetail();
      await openSection("Notes and quotes");
      await screen.findByLabelText("Add a note");
      expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    });

    it("lets the author edit their own note", async () => {
      stubLoad({
        notes: [makeNote({ id: 5, user_id: OWNER.id, content: "v1" })],
      });
      api.on("/api/books/1/notes/5", {
        body: makeNote({ id: 5, content: "v2" }),
      });
      renderDetail(OWNER);
      await openSection("Notes and quotes");

      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: "Edit" }));
      const box = screen.getByLabelText("Edit note");
      await user.clear(box);
      fireEvent.change(box, { target: { value: "v2" } });
      await user.click(screen.getByRole("button", { name: "Save" }));

      await waitFor(() =>
        expect(api.lastCall("/api/books/1/notes/5", "PUT")?.body).toEqual({
          content: "v2",
        }),
      );
    });

    it("hides Edit on someone else's note", async () => {
      stubLoad({ notes: [makeNote({ user_id: OTHER.id })] });
      renderDetail(OWNER);
      await openSection("Notes and quotes");

      await screen.findByText("A note");
      expect(
        screen.queryByRole("button", { name: "Edit" }),
      ).not.toBeInTheDocument();
    });

    it("hides Delete from a non-author, non-admin", async () => {
      stubLoad({ notes: [makeNote({ user_id: OTHER.id })] });
      renderDetail(OWNER);
      await openSection("Notes and quotes");

      await screen.findByText("A note");
      expect(
        screen.queryByRole("button", { name: "Delete" }),
      ).not.toBeInTheDocument();
    });

    it("offers Delete to an admin on anyone's note", async () => {
      stubLoad({
        notes: [makeNote({ user_id: OTHER.id })],
        users: [OWNER, OTHER, ADMIN],
      });
      renderDetail(ADMIN);
      await openSection("Notes and quotes");

      expect(
        await screen.findByRole("button", { name: "Delete" }),
      ).toBeInTheDocument();
    });
  });

  describe("deleting the book", () => {
    it("deletes and returns to the library", async () => {
      stubLoad();
      api.on(/\/api\/books\/1$/, { status: 204 }, "DELETE");
      const { path } = renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Move to Trash" }));

      // Where the router ended up, not that `useNavigate` was called: see
      // `PathProbe` in tests/utils.tsx for why this suite owns no router mock.
      await waitFor(() => expect(path()).toBe("/"));
    });

    it("does not ask for confirmation, because it can be taken back", async () => {
      // The delete is reversible and raises a toast offering exactly that. A
      // modal in front of it would be friction ahead of an action undone in
      // one tap. The irreversible verb lives in the trash and does ask.
      stubLoad();
      api.on(/\/api\/books\/1$/, { status: 204 }, "DELETE");
      const confirmSpy = vi.spyOn(window, "confirm");
      renderDetail();

      await userEvent
        .setup()
        .click(await screen.findByRole("button", { name: "Move to Trash" }));

      await waitFor(() =>
        expect(api.lastCall(/\/api\/books\/1$/, "DELETE")).toBeDefined(),
      );
      expect(confirmSpy).not.toHaveBeenCalled();
    });
  });

  describe("the files a folder pick located", () => {
    const located: DigitalReferenceOut = {
      id: 5,
      book_id: 1,
      root_label: "Books",
      relative_path: "Dune.epub",
      root_confirmed: true,
      size_bytes: null,
      file_modified_at: null,
      created_at: "2026-10-01T09:00:00Z",
      confirmed_at: "2026-10-12T09:00:00Z",
      missing_since: null,
    };

    function stubLocated() {
      stubLoad({ references: [located] });
      // Open, because a book with one copy arrives with this group folded.
      writeSectionChoice("bookDetailSections", "copies", true);
      api.on(
        /\/api\/books\/1\/digital-references\/5$/,
        { status: 204 },
        "DELETE",
      );
    }

    it("forgets the location the member confirmed", async () => {
      stubLocated();
      const asked = vi.spyOn(window, "confirm").mockReturnValue(true);
      renderDetail();

      await userEvent
        .setup()
        .click(
          await screen.findByRole("button", { name: "Forget Books/Dune.epub" }),
        );

      expect(asked).toHaveBeenCalledWith(
        expect.stringContaining("Books/Dune.epub"),
      );
      await waitFor(() =>
        expect(
          api.lastCall("/api/books/1/digital-references/5", "DELETE"),
        ).toBeDefined(),
      );
    });

    it("draws the list again once a location is forgotten", async () => {
      // The forget invalidates the list. Without it the row stays drawn
      // until the cache goes stale, and Forget reads as a press that did
      // nothing.
      stubLocated();
      vi.spyOn(window, "confirm").mockReturnValue(true);
      renderDetail();
      const forgetButton = await screen.findByRole("button", {
        name: "Forget Books/Dune.epub",
      });

      api.on(/\/api\/books\/1\/digital-references$/, { body: [] }, "GET");
      await userEvent.setup().click(forgetButton);

      await waitFor(() =>
        expect(
          screen.queryByRole("button", { name: "Forget Books/Dune.epub" }),
        ).not.toBeInTheDocument(),
      );
    });

    it("forgets nothing when the member declines", async () => {
      stubLocated();
      vi.spyOn(window, "confirm").mockReturnValue(false);
      renderDetail();

      await userEvent
        .setup()
        .click(
          await screen.findByRole("button", { name: "Forget Books/Dune.epub" }),
        );

      expect(api.calls.some((call) => call.method === "DELETE")).toBe(false);
    });
  });

  describe("removing a store identifier", () => {
    const anAsin = {
      id: 7,
      scheme: BookIdentifierScheme.asin,
      value: "B00J4YQKHY",
    };

    function stubBookWithAnAsin() {
      stubLoad({
        book: makeBook({ id: 1, added_by: OWNER, identifiers: [anAsin] }),
      });
      api.on(/\/api\/books\/1\/identifiers\//, { status: 204 }, "DELETE");
    }

    it("removes the row the chip names", async () => {
      stubBookWithAnAsin();
      vi.spyOn(window, "confirm").mockReturnValue(true);
      renderDetail();

      await userEvent.setup().click(
        await screen.findByRole("button", {
          name: "Remove Amazon reference: B00J4YQKHY",
        }),
      );

      // The row id, which is what the route is addressed by. A chip carrying
      // the wrong one removes somebody else's identifier or nothing at all.
      await waitFor(() =>
        expect(
          api.lastCall("/api/books/1/identifiers/7", "DELETE"),
        ).toBeDefined(),
      );
    });

    it("asks first, and claims nothing it cannot keep", async () => {
      // The opposite trade from the delete above, and for the stated reason
      // rather than for gravity: a trashed book comes back from its own toast,
      // and nothing on this page adds an identifier.
      //
      // **Scoped to the page on purpose.** Two earlier wordings described the
      // world instead and both were false, one in each direction; the road
      // that exists has a condition on it that a confirm cannot carry.
      // `test_a_book_holding_an_isbn_has_no_second_book_to_merge` is the
      // condition, and `models.BookIdentifier` is where it is written down.
      stubBookWithAnAsin();
      const asked = vi.spyOn(window, "confirm").mockReturnValue(true);
      renderDetail();

      await userEvent.setup().click(
        await screen.findByRole("button", {
          name: "Remove Amazon reference: B00J4YQKHY",
        }),
      );

      expect(asked).toHaveBeenCalledWith(
        "Remove B00J4YQKHY? Nothing on this page puts it back.",
      );
    });

    it("removes nothing when the question is declined", async () => {
      stubBookWithAnAsin();
      vi.spyOn(window, "confirm").mockReturnValue(false);
      renderDetail();

      await userEvent.setup().click(
        await screen.findByRole("button", {
          name: "Remove Amazon reference: B00J4YQKHY",
        }),
      );

      expect(
        api.lastCall(/\/api\/books\/1\/identifiers\//, "DELETE"),
      ).toBeUndefined();
    });
  });

  it("uploads a replacement cover", async () => {
    stubLoad();
    // Anchored: a string matches by substring and would answer the further
    // images' list at `/api/books/1/cover-images` with a book.
    api.on(/\/api\/books\/1\/cover$/, {
      body: makeBook({ id: 1, cover_url: "/covers/1.png" }),
    });
    renderDetail();

    const input = await screen.findByLabelText("Upload Cover");
    await userEvent
      .setup()
      .upload(input, new File(["png"], "cover.png", { type: "image/png" }));

    await waitFor(() =>
      expect(api.lastCall(/\/api\/books\/1\/cover$/, "POST")).toBeDefined(),
    );
  });
});

describe("BookDetail ownership", () => {
  it("shows where the book physically is", async () => {
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        ownership: OwnershipStatus.unknown,
      }),
    });
    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Not confirmed" }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("records a confirmation", async () => {
    const book = stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        ownership: OwnershipStatus.unknown,
      }),
    });
    api.on("/api/books/1/ownership", {
      body: { ...book, ownership: OwnershipStatus.owned },
    });
    renderDetail();

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "On the shelf" }));

    await waitFor(() =>
      expect(api.lastCall("/ownership", "PATCH")?.body).toEqual({
        ownership: "owned",
      }),
    );
  });

  it("is not the same control as the reading status", async () => {
    // "I have read this" and "we own a copy" are independent claims, and the
    // page has to let them disagree.
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        my_status: ReadStatus.read,
        ownership: OwnershipStatus.not_owned,
      }),
    });
    renderDetail();

    expect(await screen.findByRole("button", { name: "Read" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Not owned" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });
});

function stubVendorRecord() {
  stubLoad({
    book: makeBook({
      id: 1,
      added_by: null,
      ownership: OwnershipStatus.licensed,
    }),
  });
}

describe("BookDetail of a vendor's ebook", () => {
  it("says the record is the vendor's", async () => {
    stubVendorRecord();
    renderDetail();

    expect(await screen.findByRole("note")).toHaveTextContent(
      "the vendor's next load",
    );
  });

  it("offers no ownership, copy, file or lending control", async () => {
    stubVendorRecord();
    renderDetail();
    await openSection("Filing this copy");
    await openSection("Your copies");

    expect(screen.queryByRole("button", { name: "On the shelf" })).toBeNull();
    expect(screen.queryByText("Copies")).toBeNull();
    expect(screen.queryByText("Book files")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Lending this copy" }),
    ).toBeNull();
  });

  it("says nothing of a vendor on a book the library owns", async () => {
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        ownership: OwnershipStatus.owned,
      }),
    });
    renderDetail();
    await openSection("Filing this copy");

    expect(
      await screen.findByRole("button", { name: "On the shelf" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("BookDetail marking a copy lost", () => {
  it("lets the member who added a copy at home mark it lost", async () => {
    const book = stubLoad();
    api.on("/api/books/1/lost", {
      body: { ...book, ownership: OwnershipStatus.lost },
    });
    renderDetail(OWNER);

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Mark lost" }));

    await waitFor(() =>
      expect(api.lastCall("/api/books/1/lost", "POST")).toBeDefined(),
    );
  });

  it("offers another member at home no mark lost", async () => {
    stubLoad();
    renderDetail(OTHER);

    await screen.findByRole("button", { name: "On the shelf" });
    expect(
      screen.queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });

  it("offers an admin in a library mark lost on a copy somebody else added", async () => {
    stubLoad({ libraryMode: true });
    renderDetail(ADMIN);

    expect(
      await screen.findByRole("button", { name: "Mark lost" }),
    ).toBeInTheDocument();
  });

  it("offers the member who added a copy no mark lost in a library", async () => {
    stubLoad({ libraryMode: true });
    renderDetail(OWNER);

    await screen.findByRole("button", { name: "On the shelf" });
    await waitFor(() =>
      // Asked only once the page reads library mode.
      expect(api.lastCall("/api/holds", "GET")).toBeDefined(),
    );
    expect(
      screen.queryByRole("button", { name: "Mark lost" }),
    ).not.toBeInTheDocument();
  });
});

/** One candidate as the picker receives it. */
const CANDIDATE = {
  source: "open_library",
  google_books_id: "abc123",
  title: "Dune",
  subtitle: null,
  author: "Frank Herbert",
  publisher: "Chilton",
  year: 1965,
  description: null,
  page_count: 412,
  language: "en",
  categories: null,
  cover_url: null,
  isbn13: "9780441013593",
  series_name: null,
  series_index: null,
  classifications: [
    { scheme: "ddc", number: "813.54", label: "American fiction" },
  ],
  suggested_tag_ids: [],
};

describe("BookDetail pending headings", () => {
  const SUGGESTED: ClassificationOut = {
    scheme: ClassificationScheme.ddc,
    number: "155.9042",
    label: null,
  };

  it("shows an admin what a harvest suggested", async () => {
    stubLoad({ pendingHeadings: [SUGGESTED], users: [ADMIN, OWNER] });
    renderDetail(ADMIN);

    expect(
      await screen.findByText("Suggested by a harvest"),
    ).toBeInTheDocument();
    expect(screen.getByText("155.9042")).toBeInTheDocument();
  });

  it("never asks for a member, nor shows the section", async () => {
    stubLoad({ pendingHeadings: [SUGGESTED] });
    renderDetail(OWNER);

    await screen.findByRole("heading", { name: "Dune" });
    expect(api.lastCall("/pending-headings", "GET")).toBeUndefined();
    expect(screen.queryByText("Suggested by a harvest")).toBeNull();
  });

  it("confirms the whole set and reads the book again", async () => {
    const book = stubLoad({
      pendingHeadings: [SUGGESTED],
      users: [ADMIN, OWNER],
    });
    api.on("/api/books/1/pending-headings/confirm", { body: book }, "POST");
    renderDetail(ADMIN);
    const reads = (path: RegExp) =>
      api.calls.filter((call) => call.method === "GET" && path.test(call.url))
        .length;
    const button = await screen.findByRole("button", { name: "Confirm" });
    const bookBefore = reads(/\/api\/books\/1$/);
    const pendingBefore = reads(/\/pending-headings$/);

    await userEvent.setup().click(button);

    await waitFor(() =>
      expect(
        api.lastCall("/api/books/1/pending-headings/confirm", "POST"),
      ).toBeDefined(),
    );
    // The book carries the confirmed headings, and the list it came from
    // answers empty now: both are read again rather than patched.
    await waitFor(() =>
      expect(reads(/\/api\/books\/1$/)).toBeGreaterThan(bookBefore),
    );
    await waitFor(() =>
      expect(reads(/\/pending-headings$/)).toBeGreaterThan(pendingBefore),
    );
  });

  it("offers nothing over a set already confirmed while the list is read again", async () => {
    const book = stubLoad({
      pendingHeadings: [SUGGESTED],
      users: [ADMIN, OWNER],
    });
    api.on("/api/books/1/pending-headings/confirm", { body: book }, "POST");
    renderDetail(ADMIN);
    const button = await screen.findByRole("button", { name: "Confirm" });
    // The re-read still answers the old set and is held open, so only the
    // hook's own emptying can take the buttons away.
    const reread = heldOpen();
    api.on("/api/books/1/pending-headings", reread.respond, "GET");

    await userEvent.setup().click(button);

    await waitFor(() =>
      expect(
        api.lastCall("/api/books/1/pending-headings/confirm", "POST"),
      ).toBeDefined(),
    );
    await waitFor(() =>
      expect(screen.queryByText("Suggested by a harvest")).toBeNull(),
    );
    reread.release({ body: [] });
  });

  it("discards the set only once the admin agrees", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    stubLoad({ pendingHeadings: [SUGGESTED], users: [ADMIN, OWNER] });
    api.on("/api/books/1/pending-headings/discard", { status: 204 }, "POST");
    renderDetail(ADMIN);

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Discard" }));

    expect(window.confirm).toHaveBeenCalledWith(
      expect.stringContaining("Discard this suggestion?"),
    );
    await waitFor(() =>
      expect(
        api.lastCall("/api/books/1/pending-headings/discard", "POST"),
      ).toBeDefined(),
    );
  });

  it("asks about several suggestions in the plural", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    stubLoad({
      pendingHeadings: [SUGGESTED, { ...SUGGESTED, number: "510" }],
      users: [ADMIN, OWNER],
    });
    renderDetail(ADMIN);

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Discard" }));

    expect(window.confirm).toHaveBeenCalledWith(
      expect.stringContaining("Discard these suggestions?"),
    );
  });

  it("discards nothing when the admin declines", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    stubLoad({ pendingHeadings: [SUGGESTED], users: [ADMIN, OWNER] });
    renderDetail(ADMIN);

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Discard" }));

    expect(api.lastCall("/pending-headings/discard", "POST")).toBeUndefined();
  });
});

describe("BookDetail enrichment", () => {
  it("is offered even with no Google Books key", async () => {
    // It used to hide itself without one. The other five catalogues need no
    // key, so hiding it left a library unable to fill in exactly the books
    // those catalogues cover best.
    stubLoad({ googleBooks: false });
    renderDetail();
    expect(
      await screen.findByRole("button", { name: "Find more details" }),
    ).toBeInTheDocument();
  });

  it("offers the lookup when enabled", async () => {
    stubLoad({ googleBooks: true });
    renderDetail();
    expect(
      await screen.findByRole("button", { name: "Find more details" }),
    ).toBeInTheDocument();
  });

  it("opens the Google Books help from beside the button", async () => {
    stubLoad({ googleBooks: false });
    renderDetail();

    await userEvent
      .setup()
      .click(
        await screen.findByRole("button", { name: "About extra book details" }),
      );

    expect(
      await screen.findByRole("dialog", { name: "Google Books lookup" }),
    ).toBeInTheDocument();
  });

  it("closes the Google Books help", async () => {
    stubLoad({ googleBooks: false });
    renderDetail();
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "About extra book details" }),
    );
    const help = await screen.findByRole("dialog", {
      name: "Google Books lookup",
    });

    await user.click(within(help).getByRole("button", { name: "Close" }));

    expect(
      screen.queryByRole("dialog", { name: "Google Books lookup" }),
    ).not.toBeInTheDocument();
  });

  it("writes nothing until an edition is chosen", async () => {
    // The whole reason the picker exists. The button used to take whichever
    // result came back first, and a catalogue will happily return the other
    // printing of the right book.
    stubLoad({ googleBooks: true });
    api.on("/api/books/1/enrich/candidates", { body: [CANDIDATE] });
    renderDetail();

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Find more details" }));

    await screen.findByRole("heading", { name: "Which edition is this?" });
    expect(api.lastCall("/enrich/apply", "POST")).toBeUndefined();
  });

  it("offers the editions it found", async () => {
    stubLoad({ googleBooks: true });
    api.on("/api/books/1/enrich/candidates", {
      body: [
        CANDIDATE,
        { ...CANDIDATE, year: 1999, page_count: 500, classifications: [] },
      ],
    });
    renderDetail();

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Find more details" }));

    const dialog = await screen.findByRole("dialog");
    // Scoped to the dialog: the page heading is also the book's title.
    expect(within(dialog).getAllByText("Dune")).toHaveLength(2);
    expect(
      within(dialog).getByText("DDC 813.54: American fiction"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("No classifications proposed."),
    ).toBeInTheDocument();
  });

  it("fills gaps rather than overwriting typed values", async () => {
    const book = stubLoad({ googleBooks: true });
    api.on("/api/books/1/enrich/candidates", { body: [CANDIDATE] });
    api.on("/api/books/1/enrich/apply", {
      body: { book, found: true, updated_fields: ["page_count"] },
    });
    renderDetail();

    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Find more details" }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByText("Dune"));

    await waitFor(() =>
      expect(api.lastCall("/enrich/apply", "POST")).toBeDefined(),
    );
    const query = new URL(
      api.lastCall("/enrich/apply", "POST")!.url,
      "http://localhost",
    ).searchParams;
    expect(query.get("overwrite")).toBe("false");
    expect(api.lastCall("/enrich/apply", "POST")!.body).toMatchObject({
      classifications: CANDIDATE.classifications,
    });
  });

  it("says what it added", async () => {
    const book = stubLoad({ googleBooks: true });
    api.on("/api/books/1/enrich/candidates", { body: [CANDIDATE] });
    api.on("/api/books/1/enrich/apply", {
      body: { book, found: true, updated_fields: ["page_count", "language"] },
    });
    renderDetail();

    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Find more details" }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByText("Dune"));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Added: page count, language.",
    );
  });
});

const numbered = () =>
  makeBook({ id: 1, added_by: OWNER, accession: "200000018" });
const region = (name: string) => screen.queryByRole("region", { name });

describe("BookDetail accession number", () => {
  it("shows large in library mode, to pencil inside the cover", async () => {
    stubLoad({ book: numbered(), libraryMode: true });
    renderDetail();

    expect(
      await screen.findByRole("region", { name: "Accession number" }),
    ).toHaveTextContent("200000018");
  });

  it("shows the copy's existing number beside it in library mode", async () => {
    stubLoad({
      book: { ...numbered(), existing_number: "K-12" },
      libraryMode: true,
    });
    renderDetail();

    expect(
      await screen.findByRole("region", { name: "Accession number" }),
    ).toHaveTextContent("K-12");
  });

  it("names the region by the existing number on a copy carrying only that", async () => {
    stubLoad({
      book: { ...numbered(), accession: null, existing_number: "K-12" },
      libraryMode: true,
    });
    renderDetail();

    expect(
      await screen.findByRole("region", { name: "Existing number" }),
    ).toHaveTextContent("K-12");
  });

  it("says when a stocktake last saw the copy", async () => {
    stubLoad({
      book: { ...numbered(), last_seen_at: "2026-12-03T15:00:00Z" },
      libraryMode: true,
    });
    renderDetail();

    expect(
      await screen.findByRole("region", { name: "Accession number" }),
    ).toHaveTextContent("Last seen in a stocktake on December 3, 2026");
  });

  it("says nothing of a stocktake on a copy none has seen", async () => {
    stubLoad({ book: numbered(), libraryMode: true });
    renderDetail();

    expect(
      await screen.findByRole("region", { name: "Accession number" }),
    ).not.toHaveTextContent("Last seen");
  });

  it("shows large in German too", async () => {
    stubLoad({ book: numbered(), libraryMode: true });
    renderWithProviders(
      <Routes>
        <Route path="/book/:id" element={<BookDetail currentUser={OWNER} />} />
      </Routes>,
      { route: "/book/1", locale: Locale.de },
    );

    expect(
      await screen.findByRole("region", { name: "Zugangsnummer" }),
    ).toHaveTextContent(de["accession.pencil"]);
  });

  it("stays in the copy's details in a household", async () => {
    stubLoad({ book: numbered(), libraryMode: false });
    renderDetail();
    await screen.findByRole("heading", { name: "Dune" });

    expect(region("Accession number")).not.toBeInTheDocument();
  });

  it("draws nothing for a withdrawn copy, which is not pencilled", async () => {
    stubLoad({
      book: { ...numbered(), ownership: OwnershipStatus.withdrawn },
      libraryMode: true,
    });
    renderDetail();
    await screen.findByRole("heading", { name: "Dune" });

    expect(region("Accession number")).not.toBeInTheDocument();
  });

  it("draws nothing in library mode for a copy with no number", async () => {
    stubLoad({
      book: makeBook({ id: 1, added_by: OWNER }),
      libraryMode: true,
    });
    renderDetail();
    await screen.findByRole("heading", { name: "Dune" });

    expect(region("Accession number")).not.toBeInTheDocument();
  });
});

describe("BookDetail Goodreads link", () => {
  it("is hidden unless an admin switched it on", async () => {
    stubLoad({ goodreads: false });
    renderDetail();
    await screen.findByRole("heading", { name: "Dune" });
    expect(
      screen.queryByRole("link", { name: "Look up on Goodreads" }),
    ).not.toBeInTheDocument();
  });

  it("searches by ISBN when there is one", async () => {
    stubLoad({
      goodreads: true,
      book: makeBook({ id: 1, added_by: OWNER, isbn: "9780441013593" }),
    });
    renderDetail();

    const link = await screen.findByRole("link", {
      name: "Look up on Goodreads",
    });
    expect(link).toHaveAttribute(
      "href",
      "https://www.goodreads.com/search?q=9780441013593",
    );
  });

  it("falls back to the title", async () => {
    stubLoad({
      goodreads: true,
      book: makeBook({ id: 1, added_by: OWNER, title: "Dune", isbn: null }),
    });
    renderDetail();

    const link = await screen.findByRole("link", {
      name: "Look up on Goodreads",
    });
    expect(link).toHaveAttribute(
      "href",
      "https://www.goodreads.com/search?q=Dune",
    );
  });

  it("does not leak the referring page to a third party", async () => {
    stubLoad({ goodreads: true });
    renderDetail();

    const link = await screen.findByRole("link", {
      name: "Look up on Goodreads",
    });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });
});

describe("BookDetail enrichment fields", () => {
  it("shows the page count, language and categories", async () => {
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        page_count: 412,
        language: "en",
        categories: ["Fiction", "Science Fiction"],
      }),
    });
    renderDetail();

    expect(await screen.findByText("412 pages")).toBeInTheDocument();
    expect(screen.getByText("en")).toBeInTheDocument();
    // Visible, not merely present: "About this book" holds the categories and
    // arrives open on a book that has some.
    expect(screen.getByText("Science Fiction")).toBeVisible();
  });

  it("shows a category the catalogue sent twice once, with no key warning", async () => {
    // Google's categories are stored as sent, repeats and all, and the name is
    // the chip's React key.
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => {});
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        categories: ["Space Opera", "Space Opera"],
      }),
    });
    renderDetail();

    expect(await screen.findAllByText("Space Opera")).toHaveLength(1);
    expect(consoleError.mock.calls.flat().join(" ")).not.toContain("same key");
  });

  it("shows a contents note under its own heading, apart from the description", async () => {
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        categories: [],
        description: "Spice.",
        contents_note: "The gift of the magi ; The ransom of Red Chief",
      }),
    });
    renderDetail();

    const heading = await screen.findByText("Contents");
    expect(heading.nextElementSibling).toHaveTextContent(
      "The gift of the magi ; The ransom of Red Chief",
    );
    const description = screen.getByText("Description");
    expect(description.nextElementSibling).toHaveTextContent("Spice.");
  });

  it("leaves the sections out when there is nothing to show", async () => {
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, categories: [] }) });
    renderDetail();
    await screen.findByRole("heading", { name: "Dune" });
    expect(screen.queryByText("Categories")).not.toBeInTheDocument();
    // Nor a handle onto an empty group: with no blurb and no categories the
    // section offers nothing to do and is not drawn.
    expect(
      screen.queryByRole("button", { name: "About this book" }),
    ).not.toBeInTheDocument();
  });
});

describe("BookDetail lending with a due date", () => {
  it("sends the chosen date as the end of that day where the member is", async () => {
    // Midnight would make a book due "today" overdue from the moment it was
    // lent, which is not what anyone means by a return date. The offset is the
    // other half, and the larger one: without it the server reads this wall
    // clock as a UTC clock, so the overdue predicate fired seven hours early
    // in Los Angeles. `lib/date.ts::endOfDayInstant` carries the rest.
    stubLoad();
    api.on(/\/api\/loans$/, { body: makeLoan() });
    renderDetail(OWNER);
    await openSection("Lending this copy");

    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByLabelText("Loan to"),
      String(OTHER.id),
    );
    fireEvent.change(screen.getByLabelText("Due back"), {
      target: { value: "2026-09-01" },
    });
    await user.click(screen.getByRole("button", { name: "Loan" }));

    // **A literal is not available here and that is the point.** The correct
    // body differs between the suite container, which runs UTC, and a
    // developer machine: measured, `2026-09-01T23:59:59.000Z` against
    // `2026-09-01T21:59:59.000Z` in `Europe/Berlin`. A literal pins whichever
    // zone the run happened to be in and reddens everywhere else.
    //
    // **Built from parts rather than from the string the component parses**,
    // so this states the intent in a second expression instead of calling the
    // component's own. Month 8 is September. It is still an equality, so a
    // dropped offset fails on the string rather than passing on an instant
    // that happens to match.
    const endOfThePickedDay = new Date(2026, 8, 1, 23, 59, 59);

    await waitFor(() =>
      expect(api.lastCall(/\/api\/loans$/, "POST")?.body).toMatchObject({
        due_at: endOfThePickedDay.toISOString(),
      }),
    );
  });

  it("offers no date field once the book is already out", async () => {
    stubLoad({
      book: makeBook({ id: 1, added_by: OWNER, active_loan: makeLoan() }),
    });
    renderDetail(OWNER);
    await openSection("Lending this copy");

    await screen.findByRole("heading", { name: "Dune" });
    expect(screen.queryByLabelText("Due back")).not.toBeInTheDocument();
  });
});

describe("BookDetail lending a copy marked damaged since the page loaded", () => {
  it("asks for the confirmation once the lend is refused", async () => {
    stubLoad();
    renderDetail(OWNER);
    await openSection("Lending this copy");
    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByLabelText("Loan to"),
      String(OTHER.id),
    );

    // Somebody marks the copy damaged while this page holds the book from
    // before, and the server answers the lend with the code on the wire.
    api.on(/\/api\/books\/1$/, {
      body: makeBook({
        id: 1,
        added_by: OWNER,
        condition: BookCondition.damaged,
      }),
    });
    api.on(/\/api\/loans$/, {
      status: 409,
      body: {
        detail: {
          message: "This copy is marked damaged.",
          code: "damaged",
        },
      },
    });
    await user.click(screen.getByRole("button", { name: "Loan" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      en["lending.refusedDamaged"],
    );
    expect(
      await screen.findByRole("checkbox", { name: en["lending.lendDamaged"] }),
    ).toBeInTheDocument();
  });
});

describe("BookDetail lending a copy on a reading room shelf", () => {
  it("offers no due date for a book filed in a reading room collection", async () => {
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, collection_id: 8 }) });
    api.on("/api/collections", {
      body: [
        makeCollection({
          id: 8,
          name: "Local history",
          access: "reading_room",
        }),
      ],
    });
    renderDetail(OWNER);
    await openSection("Lending this copy");

    expect(
      await screen.findByText(en["loans.readingRoomDue"]),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Due back")).not.toBeInTheDocument();
  });
});

/** A copy filed in `filedIn`, beside one open and three marked collections. */
function stubShelves(filedIn: number | null) {
  stubLoad({
    book: makeBook({ id: 1, added_by: OWNER, collection_id: filedIn }),
  });
  api.on("/api/collections", {
    body: [
      makeCollection({ id: 5, name: "Atlases" }),
      makeCollection({ id: 6, name: "Reference", access: "reserved" }),
      makeCollection({ id: 7, name: "Rare", access: "approval" }),
      makeCollection({
        id: 8,
        name: "Local history",
        access: "reading_room",
      }),
    ],
  });
}

describe("BookDetail's collection picker", () => {
  it("offers a member no marked collection to file the copy into", async () => {
    stubShelves(null);
    renderDetail(OWNER);

    await screen.findByRole("option", { name: "Atlases", hidden: true });
    for (const name of ["Reference", "Rare", "Local history"]) {
      expect(
        screen.queryByRole("option", { name, hidden: true }),
      ).not.toBeInTheDocument();
    }
  });

  it("still shows a member the marked collection the copy stands in", async () => {
    stubShelves(6);
    renderDetail(OWNER);

    expect(
      await screen.findByRole("option", { name: "Reference", hidden: true }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "Rare", hidden: true }),
    ).not.toBeInTheDocument();
  });

  it("offers an admin every collection", async () => {
    stubShelves(null);
    renderDetail(ADMIN);

    await screen.findByRole("option", { name: "Atlases", hidden: true });
    for (const name of ["Reference", "Rare", "Local history"]) {
      expect(
        screen.getByRole("option", { name, hidden: true }),
      ).toBeInTheDocument();
    }
  });
});

/** A book filed on a shelf lent only with an admin's approval. */
function stubApprovalCopy() {
  stubLoad({ book: makeBook({ id: 1, added_by: OWNER, collection_id: 7 }) });
  api.on("/api/collections", {
    body: [makeCollection({ id: 7, name: "Rare", access: "approval" })],
  });
}

describe("BookDetail lending a copy on an approval shelf", () => {
  it("shows a member's lend as waiting for an admin once it is filed", async () => {
    stubApprovalCopy();
    let filed: ReturnType<typeof makeLoanRequest>[] = [];
    api.on("/api/loans/requests", () => ({ body: filed }), "GET");
    api.on(
      /\/api\/loans$/,
      () => {
        filed = [makeLoanRequest({ book_id: 1, requested_by: OWNER })];
        return { status: 202, body: filed[0] };
      },
      "POST",
    );
    renderDetail(OWNER);
    await openSection("Lending this copy");

    const user = userEvent.setup();
    await user.selectOptions(
      await screen.findByLabelText("Loan to"),
      String(OTHER.id),
    );
    await user.click(screen.getByRole("button", { name: "Ask an admin" }));

    expect(
      await screen.findByText("Waiting for an admin to approve."),
    ).toBeInTheDocument();
  });

  it("lets the member who asked withdraw the request", async () => {
    stubApprovalCopy();
    api.on("/api/loans/requests", {
      body: [makeLoanRequest({ id: 31, book_id: 1, requested_by: OWNER })],
    });
    api.on(
      "/api/loans/requests/31/cancel",
      {
        body: makeLoanRequest({ id: 31, status: "cancelled" }),
      },
      "POST",
    );
    renderDetail(OWNER);
    await openSection("Lending this copy");

    await userEvent
      .setup()
      .click(
        await screen.findByRole("button", { name: "Withdraw the request" }),
      );

    await waitFor(() =>
      expect(
        api.lastCall("/api/loans/requests/31/cancel", "POST"),
      ).toBeDefined(),
    );
  });
});

describe("BookDetail KOReader documents", () => {
  const DOCUMENT: KosyncDocumentOut = {
    document: "0123456789abcdef0123456789abcdef",
    percentage: 0.42,
    device: "Kobo_clara",
    pushed_at: "2026-10-15T08:00:00Z",
    title: "Dune",
    authors: null,
    filename: null,
    book_id: null,
  };

  it("says nothing to a member whose devices reported nothing", async () => {
    stubLoad();
    renderDetail(OWNER);

    await screen.findByRole("heading", { name: "Dune" });
    expect(screen.queryByText("KOReader")).not.toBeInTheDocument();
  });

  it("links a waiting document to the book being viewed", async () => {
    const user = userEvent.setup();
    stubLoad({ kosyncWaiting: [DOCUMENT] });
    const path = `/api/kosync/books/1/documents/${DOCUMENT.document}`;
    api.on(path, { body: { ...DOCUMENT, book_id: 1 } }, "PUT");
    renderDetail(OWNER);

    const waiting = await screen.findByRole("region", {
      name: "Waiting for a book",
    });
    expect(
      within(waiting).getByText(/^Dune, 42% on Kobo_clara, /),
    ).toBeInTheDocument();
    await user.click(
      within(waiting).getByRole("button", { name: "This book" }),
    );

    await waitFor(() => expect(api.lastCall(path, "PUT")).toBeDefined());
  });

  it("shows a percentage the protocol let past its range at the nearer end", async () => {
    // The schema property's counterexample: a document pushed with a
    // percentage of -1.797693134862316e306 drew "-∞%".
    stubLoad({
      kosyncWaiting: [
        {
          ...DOCUMENT,
          title: null,
          device: "",
          percentage: -1.797693134862316e306,
        },
      ],
    });
    renderDetail(OWNER);

    expect(
      await screen.findByText(/^A document, 0% on , /),
    ).toBeInTheDocument();
  });

  it("unlinks a document linked to this book", async () => {
    const user = userEvent.setup();
    stubLoad({ kosyncLinked: [{ ...DOCUMENT, book_id: 1 }] });
    const path = `/api/kosync/books/1/documents/${DOCUMENT.document}`;
    api.on(path, { status: 204 }, "DELETE");
    renderDetail(OWNER);

    const linked = await screen.findByRole("region", {
      name: "Linked to this book",
    });
    await user.click(within(linked).getByRole("button", { name: "Unlink" }));

    await waitFor(() => expect(api.lastCall(path, "DELETE")).toBeDefined());
  });
});

describe("BookDetail reading progress", () => {
  it("records a page against the book being viewed", async () => {
    const user = userEvent.setup();
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, page_count: 412 }) });
    api.on(
      "/api/books/1/progress",
      { status: 201, body: makeProgress() },
      "POST",
    );
    renderDetail(OWNER);

    await screen.findByRole("heading", { name: "Dune" });
    await user.type(screen.getByRole("spinbutton", { name: "Page" }), "64");
    await user.click(screen.getByRole("button", { name: "Record progress" }));

    await waitFor(() =>
      expect(api.lastCall("/api/books/1/progress", "POST")?.body).toEqual({
        page: 64,
      }),
    );
  });

  it("shows the history the server returns", async () => {
    stubLoad({
      book: makeBook({ id: 1, added_by: OWNER, page_count: 412 }),
      progress: [makeProgress({ page: 120 })],
    });
    renderDetail(OWNER);

    expect(await screen.findByText(/Page 120/)).toBeInTheDocument();
  });

  it("deletes one entry", async () => {
    const user = userEvent.setup();
    const entry = makeProgress({ page: 120 });
    stubLoad({
      book: makeBook({ id: 1, added_by: OWNER, page_count: 412 }),
      progress: [entry],
    });
    api.on(`/api/books/1/progress/${entry.id}`, { status: 204 }, "DELETE");
    renderDetail(OWNER);

    await screen.findByText(/Page 120/);
    await user.click(screen.getByRole("button", { name: "Remove this entry" }));

    await waitFor(() =>
      expect(
        api.lastCall(`/api/books/1/progress/${entry.id}`, "DELETE"),
      ).toBeDefined(),
    );
  });

  it("re-reads the book after recording, because the status may have moved", async () => {
    // The first entry on an unstarted book promotes it to reading, and that
    // change is on the book payload rather than in the response.
    const user = userEvent.setup();
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, page_count: 412 }) });
    api.on(
      "/api/books/1/progress",
      { status: 201, body: makeProgress() },
      "POST",
    );
    renderDetail(OWNER);

    await screen.findByRole("heading", { name: "Dune" });
    const before = api.calls.filter((call) =>
      /\/api\/books\/1$/.test(call.url),
    ).length;

    await user.type(screen.getByRole("spinbutton", { name: "Page" }), "64");
    await user.click(screen.getByRole("button", { name: "Record progress" }));

    await waitFor(() =>
      expect(
        api.calls.filter((call) => /\/api\/books\/1$/.test(call.url)).length,
      ).toBeGreaterThan(before),
    );
  });
});

// ── The collapsible groups ───────────────────────────────────────────────────

const SECTION_TITLES = [
  "Your reading",
  "Filing this copy",
  "Your copies",
  "Lending this copy",
  "Notes and quotes",
  "About this book",
];

/**
 * A book with something in every group.
 *
 * Five of the six are drawn whatever the book says, but `about` is not: it
 * offers no action of its own, so with no blurb and no categories it is left
 * out entirely. Any test that walks all six needs one of these.
 */
const fullBook = () =>
  makeBook({
    id: 1,
    added_by: OWNER,
    description: "Spice.",
    categories: ["Fiction"],
    copy_count: 2,
  });

describe("BookDetail sections", () => {
  it("puts every group behind a labelled handle", async () => {
    stubLoad({ book: fullBook() });
    renderDetail();

    await screen.findByRole("heading", { name: "Dune" });
    for (const title of SECTION_TITLES) {
      expect(screen.getByRole("button", { name: title })).toHaveAttribute(
        "aria-expanded",
      );
    }
  });

  it("draws no about section on a book the catalogue knows nothing about", async () => {
    // The one thing this arrangement takes off the page rather than folding
    // it. A handle onto an empty group would be worse than no handle, and the
    // button that fills the group in is outside every fold, so it survives.
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, categories: [] }) });
    renderDetail();

    await screen.findByRole("heading", { name: "Dune" });
    expect(
      screen.queryByRole("button", { name: "About this book" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Find more details" }),
    ).toBeVisible();
  });

  it("draws the groups in the order the page declares them", async () => {
    // BOOK_SECTIONS says it is the drawing order. Nothing else made that true.
    stubLoad({ book: fullBook() });
    renderDetail();
    await screen.findByRole("heading", { name: "Dune" });

    const handles = [...document.querySelectorAll("button[id$='-handle']")].map(
      (handle) => handle.id,
    );
    expect(handles).toEqual(BOOK_SECTIONS.map((id) => `${id}-handle`));
  });

  it("gives each handle a name no other control answers to", async () => {
    // The quotes round found two accessible name collisions on this page. A
    // handle sharing a name with something inside it is the same defect, so
    // every section is opened before this counts.
    stubLoad({ book: fullBook() });
    renderDetail();

    for (const title of SECTION_TITLES) await openSection(title);

    for (const title of SECTION_TITLES) {
      expect(screen.getAllByRole("button", { name: title })).toHaveLength(1);
    }
  });

  it("keeps the book's identity out of every fold", async () => {
    // The cover, the loan badge, the privacy control, the delete button and
    // the enrichment button. A control over who can see a book must not be
    // somewhere you have to go looking for; a destructive action hidden in a
    // fold is a worse surprise than a long page; and enrichment is what a
    // book with no blurb needs, which is the book that has no "About this
    // book" section to hold it.
    stubLoad({
      book: { ...fullBook(), active_loan: makeLoan({ id: 9 }) },
    });
    renderDetail(OWNER);

    const title = await screen.findByRole("heading", { name: "Dune" });
    const outside = [
      title,
      screen.getByRole("checkbox", { name: /Private/ }),
      screen.getByRole("button", { name: "Move to Trash" }),
      screen.getByText("Loaned to borrower"),
      screen.getByRole("button", { name: "Find more details" }),
    ];
    for (const id of BOOK_SECTIONS) {
      const panel = document.getElementById(`${id}-panel`)!;
      for (const element of outside)
        expect(panel).not.toContainElement(element);
    }
  });

  it("arrives showing the loan on a book somebody has", async () => {
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        active_loan: makeLoan({ id: 9 }),
      }),
    });
    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Lending this copy" }),
    ).toHaveAttribute("aria-expanded", "true");
  });

  it("arrives with the loan folded away on a book nobody has", async () => {
    stubLoad();
    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Lending this copy" }),
    ).toHaveAttribute("aria-expanded", "false");
  });

  it("arrives showing the copies of a book there are two of", async () => {
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, copy_count: 2 }) });
    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Your copies" }),
    ).toHaveAttribute("aria-expanded", "true");
  });

  it("opens the copies of a book a maintenance scan opened, with a way back", async () => {
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, copy_count: 1 }) });
    renderDetail(OWNER, "/book/1?maintain=1");

    expect(
      await screen.findByRole("button", { name: "Your copies" }),
    ).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getByRole("link", { name: "Back to scanning" }),
    ).toHaveAttribute("href", "/maintain");
  });

  it("adds the number of copies typed, each given the delivery preset", async () => {
    rememberDeliveryPreset(OWNER.id, {
      ...NO_PRESET,
      purchaseSource: "Hugendubel",
      priceMinor: 1299,
      currency: "EUR",
    });
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, copy_count: 2 }) });
    api.on("/api/books/1/copies", { status: 201, body: makeBook() }, "POST");
    renderDetail();
    const user = userEvent.setup();

    const howMany = await screen.findByRole("spinbutton", {
      name: "How many copies to add",
    });
    await user.clear(howMany);
    await user.type(howMany, "3");
    const add = screen.getByRole("button", { name: "Add 3 copies" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);

    await waitFor(() =>
      expect(api.lastCall("/api/books/1/copies", "POST")).toMatchObject({
        url: expect.stringContaining("count=3"),
        body: {
          purchase_source: "Hugendubel",
          purchase_price_minor: 1299,
          purchase_currency: "EUR",
        },
      }),
    );
    await waitFor(() => expect(howMany).toHaveValue(1));
  });

  it("adds a copy with a preset naming no collection when the collections cannot be read", async () => {
    rememberDeliveryPreset(OWNER.id, {
      ...NO_PRESET,
      purchaseSource: "Hugendubel",
    });
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, copy_count: 2 }) });
    api.on("/api/collections", {
      status: 500,
      body: { detail: "Collections unavailable" },
    });
    api.on("/api/books/1/copies", { status: 201, body: makeBook() }, "POST");
    renderDetail();
    const user = userEvent.setup();

    const add = await screen.findByRole("button", { name: "Add another copy" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);

    await waitFor(() =>
      expect(api.lastCall("/api/books/1/copies", "POST")).toMatchObject({
        body: { purchase_source: "Hugendubel", collection_id: null },
      }),
    );
  });

  it("files no new copy into a preset collection the list no longer offers", async () => {
    rememberDeliveryPreset(OWNER.id, { ...NO_PRESET, collectionId: 9 });
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, copy_count: 2 }) });
    api.on("/api/collections", { body: [makeCollection({ id: 3 })] });
    api.on("/api/books/1/copies", { status: 201, body: makeBook() }, "POST");
    renderDetail();
    const user = userEvent.setup();

    const add = await screen.findByRole("button", { name: "Add another copy" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);

    await waitFor(() =>
      expect(api.lastCall("/api/books/1/copies", "POST")).toMatchObject({
        body: { collection_id: null },
      }),
    );
  });

  it("holds the add until the collections have arrived", async () => {
    rememberDeliveryPreset(OWNER.id, { ...NO_PRESET, collectionId: 3 });
    stubLoad({ book: makeBook({ id: 1, added_by: OWNER, copy_count: 2 }) });
    const collections = heldOpen();
    api.on("/api/collections", collections.respond);
    renderDetail();

    const add = await screen.findByRole("button", { name: "Add another copy" });
    expect(add).toBeDisabled();

    collections.release({
      body: [makeCollection({ id: 3, name: "Class sets" })],
    });

    await waitFor(() => expect(add).toBeEnabled());
    expect(
      screen.getByText("Every copy added here gets: Class sets"),
    ).toBeInTheDocument();
  });

  it("marks a copy damaged from a maintenance scan", async () => {
    const book = makeBook({ id: 1, added_by: OWNER });
    stubLoad({ book });
    api.on(
      /\/api\/books\/1$/,
      { body: { ...book, condition: BookCondition.damaged } },
      "PATCH",
    );
    renderDetail(OWNER, "/book/1?maintain=1");

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Mark damaged" }));

    await waitFor(() =>
      expect(api.lastCall(/\/api\/books\/1$/, "PATCH")?.body).toEqual({
        condition: "damaged",
      }),
    );
  });

  it("remembers what a reader closed, against what the book would do", async () => {
    // The whole point of storing three states. The book says open, the reader
    // says closed, and the reader wins on the next visit.
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        active_loan: makeLoan({ id: 9 }),
      }),
    });
    const first = renderDetail();

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Lending this copy" }));
    first.unmount();

    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Lending this copy" }),
    ).toHaveAttribute("aria-expanded", "false");
  });

  it("remembers what a reader opened, against what the book would do", async () => {
    stubLoad();
    const first = renderDetail();

    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Notes and quotes" }));
    first.unmount();

    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Notes and quotes" }),
    ).toHaveAttribute("aria-expanded", "true");
  });

  it("gives the next book its own defaults, not the last one's", async () => {
    // The route is rendered with no key, so walking from one copy to another
    // reuses this component instance. Book 1 is out, book 2 is not.
    const lent = makeBook({
      id: 1,
      added_by: OWNER,
      copy_count: 2,
      active_loan: makeLoan({ id: 9 }),
    });
    const sibling = makeBook({ id: 2, added_by: OWNER, copy_count: 2 });
    stubLoad({ book: lent });
    api.on("/api/books/1/copies", { body: [lent, sibling] });
    api.on("/api/books/2/notes", { body: [] });
    api.on("/api/books/2/quotes", { body: [] });
    api.on("/api/books/2/progress", { body: [] });
    api.on("/api/books/2/copies", { body: [lent, sibling] });
    api.on(/\/api\/books\/2$/, { body: sibling });
    renderDetail();

    expect(
      await screen.findByRole("button", { name: "Lending this copy" }),
    ).toHaveAttribute("aria-expanded", "true");

    await userEvent
      .setup()
      .click(await screen.findByRole("link", { name: "Open" }));

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Lending this copy" }),
      ).toHaveAttribute("aria-expanded", "false"),
    );
  });

  it("draws a book the same way when storage has nothing to say", async () => {
    // A private window, or a browser set to block site data. The defaults are
    // the book's, and nothing on the page depends on a stored value existing.
    // A reader closed the loan earlier, so an open one can only be the book's
    // default reached through the refusal.
    writeSectionChoice("bookDetailSections", "lending", false);
    stubLoad({
      book: makeBook({
        id: 1,
        added_by: OWNER,
        active_loan: makeLoan({ id: 9 }),
      }),
    });

    await whileStorageRefuses("getItem", async () => {
      renderDetail();

      expect(
        await screen.findByRole("button", { name: "Lending this copy" }),
      ).toHaveAttribute("aria-expanded", "true");
    });
  });
});

describe("BookDetail over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do.
  it("is drawn every shape of answer its main request declares", async () => {
    await witness(answersOf("get_book"), {
      "is an error body": (answer) => answer.status === 422,
      "is a book": (answer) => answer.status === 200,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.gen(),
        async (answers) => {
          try {
            const rendered = await overSchema(
              <Routes>
                <Route
                  path="/book/:id"
                  element={<BookDetail currentUser={OWNER} />}
                />
              </Routes>,
              answers,
              { route: "/book/12" },
            );
            expect(rendered.problems).toEqual([]);
            return rendered;
          } finally {
            forget();
          }
        },
        {
          "showed a value an answer carried": (_, rendered) =>
            rendered.echoed > 0,
          "drew an alert": (_, rendered) => rendered.alerts.length > 0,
        },
      ),
    ).toBe(PROFILE.runs);
  });

  it.each([Locale.en, Locale.de])(
    "names a 422 whose only message is blank in the reader's language (%s)",
    async (locale) => {
      // The property's counterexample, its answers in the order the page asked.
      // The custom fields' is the one: a `msg` of only a tab, which the alert showed as
      // its retry button and nothing else. Its status text is empty, as over
      // HTTP/2, where a fallback to it showed an English literal.
      const book = {
        active_loan: {
          book_id: 0,
          id: 0,
          loaned_at: "0000-01-01T00:00:00.000Z",
          loaned_by_user_id: 0,
          loaned_to_user_id: null,
          returned_at: "1970-01-01T00:00:00.000Z",
        },
        added_at: "0000-01-01T00:00:00.000Z",
        author: "",
        call_number_prefix: "",
        collection_name: "",
        copy_count: 0,
        cover_url: null,
        description: null,
        discuss_with: [],
        id: 0,
        isbn: null,
        my_finished_at: "1970-01-01T00:00:00.000Z",
        my_progress_page: 0,
        my_progress_percent: null,
        my_progress_recorded_at: "1970-01-01T00:00:00.000Z",
        my_rating: 0,
        my_started_at: null,
        my_status: "unread",
        my_wants_to_discuss: false,
        publisher: null,
        subtitle: null,
        title: "",
        year: 0,
      };
      const empty = { status: 200, body: [] };
      try {
        const rendered = await overSchema(
          <Routes>
            <Route
              path="/book/:id"
              element={<BookDetail currentUser={OWNER} />}
            />
          </Routes>,
          scripted([
            ["get_book", { status: 200, body: book }],
            ["list_tags", empty],
            ["list_users", empty],
            ["list_locations", empty],
            ["list_collections", empty],
            ["get_notes", { status: 422, body: {} }],
            ["get_quotes", empty],
            ["get_highlights", empty],
            ["list_progress", empty],
            ["list_kosync_documents", empty],
            ["list_kosync_inbox", empty],
            [
              "get_feature_flags",
              {
                status: 200,
                body: { default_locale: "en", goodreads_lookup_enabled: false },
              },
            ],
            ["list_copies", empty],
            ["list_digital_references", empty],
            ["list_cover_images", empty],
            ["list_custom_fields", empty],
            [
              "get_custom_fields",
              {
                status: 422,
                body: { detail: [{ loc: [], msg: "\t", type: "" }] },
              },
            ],
            ["read_library_link", { status: 200, body: { url: null } }],
          ]),
          { route: "/book/12", locale },
        );
        expect(rendered.problems).toEqual([]);
        // Two: the notes' 422, with no detail at all, is named the same way.
        const named = { en, de }[locale]["common.somethingWentWrong"];
        expect(rendered.alerts).toEqual([named, named]);
      } finally {
        forget();
      }
    },
  );
});
