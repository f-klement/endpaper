/**
 * Tests for src/pages/BookDetail/hooks.ts.
 *
 * The API hooks on this page are covered through the page itself, in
 * BookDetail.test.tsx, apart from a race between two rows and the confirms
 * guarding the action hook's removals, which a page test would spend most of
 * its lines opening editors to reach. What else is only
 * testable here is the interaction between a book's own defaults and what a
 * reader has said, which is three states and is invisible to any test that
 * checks the default alone.
 */

import { act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  type BookOut,
  Locale,
  OwnershipStatus,
  ReadStatus,
} from "../../../src/api/generated/model";
import {
  HEADING_SUGGEST_DEBOUNCE_MS,
  hasAbout,
  sectionDefaults,
  useBookHeadingField,
  useBookActions,
  useBookEnrichment,
  useBookLoan,
  useBookNotes,
  useBookOpenAccess,
  useBookQueue,
  useBookSections,
  type BookSection,
} from "../../../src/pages/BookDetail/hooks";
import {
  getListFillableQueryKey,
  getListQueueQueryKey,
} from "../../../src/api/generated/endpoints/holds/holds";
import { getCountPickupsQueryKey } from "../../../src/api/generated/endpoints/pickups/pickups";
import { de } from "../../../src/i18n";
import { writeSectionChoice } from "../../../src/lib/sectionState";
import { makeBook, makeLoan, makeTag, resetIds } from "../../factories";
import { whileStorageRefuses } from "../../storageRefusal";
import { heldOpen, mockApi, renderHookWithProviders } from "../../utils";

beforeEach(() => {
  resetIds();
  localStorage.clear();
});

afterEach(() => vi.restoreAllMocks());

// A mutation reaches fetch a few promise turns after `mutate`, so "nothing
// was sent" is only true once a task boundary has passed.
const settled = () =>
  act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

/** The server's 409 for a private copy's edit of a shared description. */
const SHARED_DESCRIPTION = {
  status: 409,
  body: {
    detail: { message: "English sentence", code: "description_shared" },
  },
};

describe("sectionDefaults", () => {
  it("opens what a reader came for", () => {
    const defaults = sectionDefaults(makeBook());

    expect(defaults.reading).toBe(true);
    expect(defaults.filing).toBe(true);
  });

  it("hides the loan on a book nobody has", () => {
    expect(sectionDefaults(makeBook({ active_loan: null })).lending).toBe(
      false,
    );
  });

  it("shows the loan on a book somebody has", () => {
    const book = makeBook();
    expect(
      sectionDefaults({ ...book, active_loan: makeLoan({ book_id: book.id }) })
        .lending,
    ).toBe(true);
  });

  it("hides the copies of a book there is only one of", () => {
    expect(sectionDefaults(makeBook({ copy_count: 1 })).copies).toBe(false);
  });

  it("opens the copies of a book a maintenance scan opened, even of one", () => {
    expect(sectionDefaults(makeBook({ copy_count: 1 }), true).copies).toBe(
      true,
    );
  });

  it("shows them when there are two", () => {
    expect(sectionDefaults(makeBook({ copy_count: 2 })).copies).toBe(true);
  });

  it("treats a book with no copy count as a single copy", () => {
    // **Cast, because the API can no longer send this.** `copy_count` is on
    // `BookOut`'s per viewer half, which carries no defaults, so a response
    // omitting it is one that violates the schema. The fallback it exercises is
    // still worth keeping and still worth a test: a type is a claim about the
    // server, and this is what the page does when the claim is false.
    expect(
      sectionDefaults({
        ...makeBook(),
        copy_count: undefined,
      } as unknown as BookOut).copies,
    ).toBe(false);
  });

  it("opens the about section, which is drawn only when it has content", () => {
    expect(sectionDefaults(makeBook({ description: null })).about).toBe(true);
  });

  it("closes notes and quotes whatever the book says", () => {
    // Fixed, not conditional: the counts are not on BookOut, so a conditional
    // default could only open this after a second request landed.
    expect(sectionDefaults(makeBook()).writing).toBe(false);
  });
});

describe("hasAbout", () => {
  it("is true for a blurb", () => {
    expect(hasAbout(makeBook({ description: "Spice." }))).toBe(true);
  });

  it("is true for categories with no blurb", () => {
    expect(
      hasAbout(makeBook({ description: null, categories: ["Fiction"] })),
    ).toBe(true);
  });

  it("is true for a contents note alone", () => {
    expect(
      hasAbout(
        makeBook({
          description: null,
          categories: [],
          contents_note: "Dune ; Dune Messiah",
        }),
      ),
    ).toBe(true);
  });

  it("is false on a hand typed book, which is then given no handle at all", () => {
    // A section that offers no action and holds nothing is not a section.
    expect(hasAbout(makeBook({ description: null, categories: [] }))).toBe(
      false,
    );
  });
});

const sectionsWith = (
  overrides: Partial<Record<BookSection, boolean>> = {},
) => ({
  reading: true,
  filing: true,
  copies: false,
  lending: false,
  writing: false,
  about: false,
  ...overrides,
});

describe("useBookSections", () => {
  it("follows the book when nobody has said anything", () => {
    const { result } = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith({ lending: true })),
    );

    expect(result.current.isOpen("lending")).toBe(true);
    expect(result.current.isOpen("writing")).toBe(false);
  });

  it("keeps a section closed on the next visit, even though the book opens it", () => {
    // The failure this design exists to prevent. Two renders, because the
    // stored value has to survive the first one going away.
    const first = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith({ lending: true })),
    );
    act(() => first.result.current.toggle("lending"));
    first.unmount();

    const second = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith({ lending: true })),
    );

    expect(second.result.current.isOpen("lending")).toBe(false);
  });

  it("keeps a section open on the next visit, even though the book closes it", () => {
    const first = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith()),
    );
    act(() => first.result.current.toggle("writing"));
    first.unmount();

    const second = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith()),
    );

    expect(second.result.current.isOpen("writing")).toBe(true);
  });

  it("remembers each section on its own", () => {
    const { result } = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith()),
    );

    act(() => result.current.toggle("writing"));

    expect(result.current.isOpen("writing")).toBe(true);
    expect(result.current.isOpen("reading")).toBe(true);
    expect(result.current.isOpen("about")).toBe(false);
  });

  it("sets a stored fold aside on a maintenance visit", () => {
    const first = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith({ copies: true })),
    );
    act(() => first.result.current.toggle("copies"));
    first.unmount();

    const second = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith({ copies: true }), true),
    );

    expect(second.result.current.isOpen("copies")).toBe(true);
  });

  it("closes everything while the book is still loading", () => {
    // Null means no book yet. The page renders a spinner then, so nothing is
    // drawn against a default computed from a book that was not there.
    const { result } = renderHookWithProviders(() => useBookSections(1, null));

    expect(result.current.isOpen("reading")).toBe(false);
  });

  it("holds the defaults the book arrived with", () => {
    // Marking a loan returned changes active_loan, which would flip the
    // lending default to closed and fold the section away under the hand that
    // just used it.
    let borrowed = true;
    const { result, rerender } = renderHookWithProviders(() =>
      useBookSections(1, sectionsWith({ lending: borrowed })),
    );
    expect(result.current.isOpen("lending")).toBe(true);

    borrowed = false;
    rerender();

    expect(result.current.isOpen("lending")).toBe(true);
  });

  it("re-arms for the next book, because the route reuses the component", () => {
    // `routes.tsx` renders /book/:id with no key, and the copies section links
    // straight to a sibling copy. A freeze that armed once would hand the
    // second book the first one's loan.
    let bookId = 1;
    let borrowed = true;
    const { result, rerender } = renderHookWithProviders(() =>
      useBookSections(bookId, sectionsWith({ lending: borrowed })),
    );
    expect(result.current.isOpen("lending")).toBe(true);

    bookId = 2;
    borrowed = false;
    rerender();

    expect(result.current.isOpen("lending")).toBe(false);
  });

  it("still lets a reader's own choice cross from one book to the next", () => {
    // Storage is per section and not per book, so an explicit choice outlives
    // the book it was made on. That is the point: it is a preference about the
    // section, not about this title.
    let bookId = 1;
    const { result, rerender } = renderHookWithProviders(() =>
      useBookSections(bookId, sectionsWith({ lending: true })),
    );
    act(() => result.current.toggle("lending"));

    bookId = 2;
    rerender();

    expect(result.current.isOpen("lending")).toBe(false);
  });

  it("renders with no memory at all when storage refuses", () => {
    // A private window. The book still has to draw, on the book's defaults.
    // A reader closed the section earlier, so an open one can only be the
    // book's default reached through the refusal.
    writeSectionChoice("bookDetailSections", "about", false);

    whileStorageRefuses("getItem", () => {
      const { result } = renderHookWithProviders(() =>
        useBookSections(1, sectionsWith({ about: true })),
      );

      expect(result.current.isOpen("about")).toBe(true);
    });
  });
});

describe("useBookNotes", () => {
  it("reports a failed removal when another note's removal was pressed after it", async () => {
    // A mutation hook's `error` is its latest call's, the second note's here,
    // so the first note's failure would show nothing at all.
    const api = mockApi();
    api.on("/api/books/1/notes", { body: [] }, "GET");
    const first = heldOpen();
    api.on("/api/books/1/notes/5", first.respond, "DELETE");
    api.on("/api/books/1/notes/6", { status: 204 }, "DELETE");
    const { result } = renderHookWithProviders(() => useBookNotes(1));

    act(() => result.current.remove(5));
    act(() => result.current.remove(6));
    await waitFor(() =>
      expect(api.lastCall("/api/books/1/notes/6", "DELETE")).toBeDefined(),
    );
    first.release({ status: 404, body: { detail: "Note not found" } });

    await waitFor(() =>
      expect(result.current.error).toMatchObject({ message: "Note not found" }),
    );
  });
});

describe("useBookActions", () => {
  it("removes an online link once the member confirms, naming it by its label", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const api = mockApi();
    api.on("/api/books/1/online-links/7", { status: 204 }, "DELETE");
    const { result } = renderHookWithProviders(() =>
      useBookActions(1, () => {}),
    );

    act(() =>
      result.current.removeOnlineLink({
        id: 7,
        label: "Open Library",
        url: "https://openlibrary.org/works/OL1W",
      }),
    );

    expect(window.confirm).toHaveBeenCalledWith(
      expect.stringContaining("Open Library"),
    );
    await waitFor(() =>
      expect(
        api.lastCall("/api/books/1/online-links/7", "DELETE"),
      ).toBeDefined(),
    );
  });

  it("asks about an unlabelled link by its address, and removes nothing when declined", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const api = mockApi();
    const { result } = renderHookWithProviders(() =>
      useBookActions(1, () => {}),
    );

    act(() =>
      result.current.removeOnlineLink({
        id: 7,
        label: null,
        url: "https://openlibrary.org/works/OL1W",
      }),
    );

    await settled();

    expect(window.confirm).toHaveBeenCalledWith(
      expect.stringContaining("https://openlibrary.org/works/OL1W"),
    );
    expect(api.calls).toHaveLength(0);
  });

  it("reports a status failure over a privacy one, though the status failed last", async () => {
    const api = mockApi();
    const status = heldOpen();
    api.on("/api/books/1/status", status.respond);
    api.on("/api/books/1/privacy", {
      status: 409,
      body: { detail: "Privacy refused" },
    });
    const { result } = renderHookWithProviders(() =>
      useBookActions(1, () => {}),
    );

    act(() => result.current.setStatus(ReadStatus.read));
    act(() => result.current.setPrivacy(true));
    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: "Privacy refused",
      }),
    );
    status.release({ status: 409, body: { detail: "Status refused" } });

    await waitFor(() =>
      expect(result.current.error).toMatchObject({ message: "Status refused" }),
    );
  });

  it("words a refused edit of a shared description in the reader's language", async () => {
    mockApi().on("/api/books/1", SHARED_DESCRIPTION, "PATCH");
    const { result } = renderHookWithProviders(() =>
      useBookActions(1, () => {}),
    );

    act(() => result.current.updateDetails({ title: "Dune Messiah" }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: expect.stringMatching(/^This copy is private/),
      }),
    );
  });

  it("words a refused edit of a shared description in German for a German reader", async () => {
    mockApi().on("/api/books/1", SHARED_DESCRIPTION, "PATCH");
    const { result } = renderHookWithProviders(
      () => useBookActions(1, () => {}),
      { locale: Locale.de },
    );

    act(() => result.current.updateDetails({ title: "Dune Messiah" }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: expect.stringMatching(/^Dieses Exemplar ist privat/),
      }),
    );
  });

  it("words a refused existing number in the reader's language", async () => {
    mockApi().on(
      "/api/books/1",
      {
        status: 409,
        body: {
          detail: { message: "English", code: "existing_number_taken" },
        },
      },
      "PATCH",
    );
    const { result } = renderHookWithProviders(
      () => useBookActions(1, () => {}),
      { locale: Locale.de },
    );

    act(() => result.current.updateDetails({ existing_number: "K-12" }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: de["copy.existingNumberTaken"],
      }),
    );
  });

  it("says why a copy on loan was not withdrawn", async () => {
    mockApi().on(
      "/api/books/1/ownership",
      {
        status: 409,
        body: { detail: { message: "English", code: "copy_on_loan" } },
      },
      "PATCH",
    );
    const { result } = renderHookWithProviders(
      () => useBookActions(1, () => {}),
      { locale: Locale.de },
    );

    act(() => result.current.setOwnership(OwnershipStatus.withdrawn));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: expect.stringMatching(/^Dieses Exemplar ist verliehen/),
      }),
    );
  });

  it("says why a copy on loan was not moved to the trash", async () => {
    mockApi().on(
      "/api/books/1",
      {
        status: 409,
        body: { detail: { message: "English", code: "copy_on_loan" } },
      },
      "DELETE",
    );
    const { result } = renderHookWithProviders(
      () => useBookActions(1, () => {}),
      { locale: Locale.de },
    );

    act(() => result.current.remove());

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: de["book.refused.onLoanTrash"],
      }),
    );
  });

  it("says why a withdrawn copy was not lent", async () => {
    mockApi().on(
      "/api/loans",
      {
        status: 409,
        body: { detail: { message: "English", code: "withdrawn" } },
      },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useBookLoan(1));

    act(() => result.current.lend({ kind: "external", name: "Kim" }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: expect.stringMatching(/^This copy is withdrawn/),
      }),
    );
  });

  it("says why a second lend was not sent while the member's request waits", async () => {
    mockApi().on(
      "/api/loans",
      {
        status: 409,
        body: {
          detail: { message: "English", code: "loan_already_requested" },
        },
      },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useBookLoan(1), {
      locale: Locale.de,
    });

    act(() => result.current.lend({ kind: "external", name: "Kim" }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: de["lending.refusedAlreadyRequested"],
      }),
    );
  });

  it("says in the reader's language why a copy on an approval shelf stays public", async () => {
    mockApi().on(
      "/api/books/1/privacy",
      {
        status: 409,
        body: {
          detail: { message: "English", code: "approval_copy_stays_public" },
        },
      },
      "PATCH",
    );
    const { result } = renderHookWithProviders(
      () => useBookActions(1, () => {}),
      { locale: Locale.de },
    );

    act(() => result.current.setPrivacy(true));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: de["book.approvalCopyStaysPublic"],
      }),
    );
  });

  it("words a refused refresh of a shared description in the reader's language", async () => {
    mockApi().on("/api/books/1/refresh", SHARED_DESCRIPTION, "PUT");
    const { result } = renderHookWithProviders(() =>
      useBookActions(1, () => {}),
    );

    act(() => result.current.refreshMetadata());

    await waitFor(() =>
      expect(result.current.refreshError).toMatchObject({
        message: expect.stringMatching(/^This copy is private/),
      }),
    );
  });

  it("deletes no tag when the member declines", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const api = mockApi();
    const { result } = renderHookWithProviders(() =>
      useBookActions(1, () => {}),
    );

    act(() => result.current.deleteTag(makeTag({ id: 4 })));
    await settled();

    expect(window.confirm).toHaveBeenCalledOnce();
    expect(api.calls).toHaveLength(0);
  });
});

describe("useBookEnrichment", () => {
  it("words a refused edition on a shared description in the reader's language", async () => {
    const api = mockApi();
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: false,
      },
    });
    api.on("/api/books/1/enrich/apply", SHARED_DESCRIPTION, "POST");
    const { result } = renderHookWithProviders(() => useBookEnrichment(1));

    act(() => result.current.choose({ title: "Dune Messiah" }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: expect.stringMatching(/^This copy is private/),
      }),
    );
  });
});

describe("useBookHeadingField", () => {
  const KATZE = { scheme: "gnd", number: "4029849-4", label: "Katze" };
  const SUGGEST = "/api/books/7/headings/suggest";

  function inLibraryMode(api: ReturnType<typeof mockApi>) {
    api.on("/api/settings/features", {
      body: {
        google_books_ready: false,
        goodreads_lookup_enabled: false,
        default_locale: "en",
        library_mode: true,
      },
    });
    api.on("/api/books/7/headings/vocabularies", {
      body: [{ scheme: "gnd", name: "GND" }],
    });
    api.on(SUGGEST, { body: [KATZE] });
  }

  async function renderField() {
    const api = mockApi();
    inLibraryMode(api);
    const rendered = renderHookWithProviders(() => useBookHeadingField(7));
    await waitFor(() => expect(rendered.result.current.scheme).toBe("gnd"));
    return { api, rendered };
  }

  /** Type each text in turn on a clock of the step's own, then pause. */
  function typeAndPause(
    rendered: Awaited<ReturnType<typeof renderField>>["rendered"],
    ...texts: string[]
  ) {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      for (const text of texts) {
        act(() => rendered.result.current.type(text));
      }
      act(() => {
        vi.advanceTimersByTime(HEADING_SUGGEST_DEBOUNCE_MS);
      });
    } finally {
      vi.useRealTimers();
    }
  }

  const asks = (api: ReturnType<typeof mockApi>) =>
    api.calls.filter((call) => call.url.includes(SUGGEST));

  it("asks once for a word typed, after the pause", async () => {
    const { api, rendered } = await renderField();

    typeAndPause(rendered, "K", "Ka", "Kat");

    await waitFor(() =>
      expect(rendered.result.current.suggestions).toEqual([KATZE]),
    );
    expect(asks(api)).toHaveLength(1);
    expect(asks(api)[0]?.url).toContain("q=Kat");
  });

  it("asks nothing below two characters", async () => {
    const { api, rendered } = await renderField();

    typeAndPause(rendered, "K");
    await settled();

    expect(asks(api)).toEqual([]);
    expect(rendered.result.current.suggestions).toEqual([]);
  });

  it("posts the pick back unchanged and clears the field", async () => {
    const { api, rendered } = await renderField();
    api.on("/api/books/7/headings", { status: 201, body: KATZE }, "POST");
    typeAndPause(rendered, "Kat");

    act(() => rendered.result.current.pick(KATZE));

    await waitFor(() => expect(rendered.result.current.typed).toBe(""));
    expect(api.lastCall("/api/books/7/headings", "POST")?.body).toEqual({
      scheme: "gnd",
      number: "4029849-4",
      label: "Katze",
    });
  });
});

/**
 * A cancel moves the places behind it up, and may hand the To fill list
 * another patron first, so every one of those reads is asked again.
 */
describe("a cancelled hold", () => {
  it("drops the title's queue, the To fill list and the Desk count", async () => {
    mockApi().on("/api/holds/3/cancel", { body: { id: 3 } }, "POST");
    const { result, queryClient } = renderHookWithProviders(() =>
      useBookQueue(7, false),
    );
    const keys = [
      getListQueueQueryKey({ book_id: 7 }),
      getListFillableQueryKey(),
      getCountPickupsQueryKey(),
    ];
    for (const key of keys) {
      queryClient.setQueryDefaults(key, { gcTime: Infinity });
      queryClient.setQueryData(key, []);
    }

    act(() => result.current.cancel(3));

    await waitFor(() =>
      expect(
        keys.map((key) => queryClient.getQueryState(key)?.isInvalidated),
      ).toEqual([true, true, true]),
    );
  });
});

describe("useBookQueue", () => {
  it("lists the title's queue in library mode", async () => {
    mockApi().on("/api/holds", { body: [{ id: 3 }] }, "GET");
    const { result } = renderHookWithProviders(() => useBookQueue(7, true));

    await waitFor(() => expect(result.current.entries).toEqual([{ id: 3 }]));
  });

  it("names the hold whose cancel is still in flight", async () => {
    const api = mockApi();
    const held = heldOpen();
    api.on("/api/holds/3/cancel", held.respond, "POST");
    const { result } = renderHookWithProviders(() => useBookQueue(7, false));

    act(() => result.current.cancel(3));

    await waitFor(() => expect(result.current.cancellingId).toBe(3));
    held.release({ body: { id: 3 } });
    await waitFor(() => expect(result.current.cancellingId).toBeNull());
  });
});

describe("useBookOpenAccess", () => {
  const OFFER = {
    doi: "10.11647/obp.0095",
    doi_stored: false,
    open_copy: null,
    link_stored: false,
    copy_asked: false,
  };

  it("asks nothing for the next copy followed after a press on this one", async () => {
    const api = mockApi();
    api.on(/\/api\/books\/\d+\/open-access$/, { body: OFFER }, "GET");
    let bookId = 1;
    const { result, rerender } = renderHookWithProviders(() =>
      useBookOpenAccess(bookId),
    );
    act(() => result.current.ask());
    await waitFor(() => expect(result.current.offer).toEqual(OFFER));

    bookId = 2;
    rerender();
    await settled();

    expect(api.calls.map((call) => call.url)).not.toContainEqual(
      expect.stringContaining("/api/books/2/open-access"),
    );
    expect(result.current.offer).toBeNull();
  });

  it("words a refused keep on a shared description in the reader's language", async () => {
    const api = mockApi();
    api.on("/api/books/1/open-access", SHARED_DESCRIPTION, "POST");
    const { result } = renderHookWithProviders(() => useBookOpenAccess(1), {
      locale: Locale.de,
    });

    act(() => result.current.accept({ doi: true, link: false }));

    await waitFor(() =>
      expect(result.current.error).toMatchObject({
        message: de["book.descriptionShared"],
      }),
    );
  });
});
