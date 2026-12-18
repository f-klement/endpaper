/**
 * @vitest-environment node
 *
 * Pure functions and a JSON file, so this needs no DOM. Building one costs more
 * than the file spends running.
 */
/**
 * Tests for src/pages/ScanPage/types.ts.
 *
 * Two jobs, the same two as `tests/lib/bookFilters.test.ts`. The first half is
 * what `toScanRequest` builds, which is ordinary unit testing. The second half
 * is the guard: the scan flow is the only place in the app that writes a whole
 * book, and until now nothing checked that what it sends and what
 * `POST /api/books/scan` accepts are the same set. A field the app sends and
 * the API ignores is a 201 with a column silently unset.
 */

import { describe, expect, it } from "vitest";

import {
  BookCondition,
  BookFormat,
  BookIdentifierScheme,
  ClassificationScheme,
  OwnershipStatus,
  RecordOrigin,
} from "../../../src/api/generated/model";
import type { AudiobookGroup } from "../../../src/lib/audiobookGroups";
import {
  blankDraft,
  blankPending,
  draftFromAudiobook,
  draftFromCalibre,
  draftFromFile,
  editedDraft,
  enrichedDraft,
  identifiersFromFile,
  titlesCouldAgree,
  toCopyRequest,
  toScanRequest,
  type BookDraft,
  type PendingBook,
} from "../../../src/pages/ScanPage/types";
import {
  identifiersWithScheme,
  type CalibreBook,
} from "../../../src/lib/calibre";
// The value rule both walks apply, asked directly, so the arm below can say
// this walk consults it rather than that two literals match.
import { producedValue } from "../../../src/lib/stores";
import { TEXT_CEILINGS } from "../../../src/lib/bookBounds";
import type { FileMetadata } from "../../../src/lib/fileReaders";
import { CARRIES_A_BOOK, namesSpelled } from "../../carriesABook";
import {
  operationById,
  propertiesOf,
  requiredOf,
  resolved,
  statedBound,
  type SchemaNode,
} from "../../committedSchema";
// One module's text per tree, each from the armed corpus that refuses a name
// its tree does not hold. The array glob this replaced read both with a
// lookup defaulting to the empty string.
import { sourceText } from "../../sourceModules";
import { testText } from "../../testModules";

/**
 * One value per draft field, all of them set.
 *
 * Typed as a total mapping of `BookDraft`, so a field added to the lookup
 * shape and not to this table is a compile error rather than a field nothing
 * checks.
 */
const DRAFT: { [K in keyof BookDraft]-?: BookDraft[K] } = {
  isbn: "9780441013593",
  title: "Dune",
  subtitle: "A Novel",
  author: "Frank Herbert",
  publisher: "Chilton",
  year: 1965,
  description: "Desert planet politics.",
  contents_note: "Dune ; Dune Messiah",
  cover_url: "https://covers.openlibrary.org/b/isbn/9780441013593-L.jpg",
  record_origin: "dnb",
  record_modified_here: false,
  record_typed_catalogue: null,
  language: "en",
  page_count: 412,
  series_name: "Dune",
  series_index: 1,
  classifications: [
    { scheme: ClassificationScheme.ddc, number: "813.54", label: "Fiction" },
  ],
  suggested_tag_ids: [7],
  identifiers: [{ scheme: BookIdentifierScheme.asin, value: "B000R34YKC" }],
  categories: ["Fiction"],
  authors: ["Frank Herbert"],
  notFound: false,
};

/** The same, for the whole pending book. Total for the same reason. */
const PENDING: { [K in keyof PendingBook]-?: PendingBook[K] } = {
  draft: DRAFT,
  coverFile: new File(["jpeg bytes"], "cover.jpg", { type: "image/jpeg" }),
  isPrivate: true,
  location: "Loft box 2",
  format: BookFormat.paperback,
  tagIds: [7, 9],
  tagNames: ["Holiday reads"],
  collectionId: 4,
  condition: BookCondition.fair,
  // Not the default, so the arm comparing against a blank book can see it.
  ownership: OwnershipStatus.not_owned,
  purchaseSource: "The Oxfam on the high street",
  purchasedAt: "2026-11-07",
};

/** `PENDING` with one field changed, still carrying a draft. */
function pending(patch: Partial<PendingBook> = {}) {
  return { ...PENDING, ...patch, draft: patch.draft ?? DRAFT };
}

describe("blankPending", () => {
  it("keeps the shelf it is given and blanks everything else", () => {
    // The rapid queue builds its rows from a shelf alone, so a carried
    // collection or privacy must not reach a batch nobody showed them for.
    expect(blankPending({ location: "Loft box 2" })).toEqual({
      draft: null,
      coverFile: null,
      isPrivate: false,
      location: "Loft box 2",
      format: "",
      tagIds: [],
      tagNames: [],
      collectionId: null,
      condition: "",
      ownership: "owned",
      purchaseSource: "",
      purchasedAt: "",
    });
  });

  it("starts from every carried value it is given", () => {
    const {
      draft: _draft,
      coverFile: _cover,
      tagNames: _names,
      ...carried
    } = PENDING;
    expect(blankPending(carried)).toEqual({
      ...carried,
      draft: null,
      coverFile: null,
      tagNames: [],
    });
  });
});

describe("toCopyRequest", () => {
  /**
   * The value half, which the schema guards structurally cannot reach.
   *
   * `puts every field of the pending book on the copy wire` compares **key
   * names**, so a `toCopyRequest` that names `format` and ignores the pending
   * value passes it. Proved by mutation: hard-coding `format: null` left all
   * 141 tests green. `location` was covered by accident, through an end to end
   * assertion in `hooks.test.tsx`; `format` was covered by nothing.
   */
  it("sends every per copy value chosen for this copy", () => {
    expect(
      toCopyRequest(
        pending({ location: "  Loft box 2  ", purchaseSource: "  Oxfam  " }),
      ),
    ).toEqual({
      location: "Loft box 2",
      collection_id: 4,
      format: "paperback",
      condition: "fair",
      purchase_source: "Oxfam",
      purchased_at: "2026-11-07",
    });
  });

  it("sends null rather than a blank value", () => {
    expect(toCopyRequest(blankPending({ location: "   " }))).toEqual({
      location: null,
      collection_id: null,
      format: null,
      condition: null,
      purchase_source: null,
      purchased_at: null,
    });
  });

  it("sends no purchase date that names no day", () => {
    // The server refuses it, so sending it would fail the press that adds.
    expect(
      toCopyRequest(pending({ purchasedAt: "2026-02-30" })).purchased_at,
    ).toBeNull();
  });
});

describe("toScanRequest", () => {
  it("sends the metadata the lookup produced", () => {
    expect(toScanRequest(pending())).toMatchObject({
      isbn: "9780441013593",
      title: "Dune",
      author: "Frank Herbert",
      publisher: "Chilton",
      year: 1965,
      language: "en",
      page_count: 412,
      series_name: "Dune",
      series_index: 1,
    });
  });

  it("posts the catalogue headings back", () => {
    // The half of a heading that survives a language. The server writes a row
    // each, so dropping them here loses a record already paid for.
    expect(toScanRequest(pending()).classifications).toEqual([
      { scheme: "ddc", number: "813.54", label: "Fiction" },
    ]);
  });

  it("sends the ownership chosen for this book", () => {
    expect(toScanRequest(pending()).ownership).toBe("not_owned");
  });

  it("sends the purchase date as the calendar date it was typed as", () => {
    // Never through `new Date`, which is the day before west of Greenwich.
    expect(toScanRequest(pending()).purchased_at).toBe("2026-11-07");
  });

  it("spells the privacy flag the way the column does", () => {
    const request = toScanRequest(pending({ isPrivate: true }));
    expect(request.is_private).toBe(true);
    expect(request).not.toHaveProperty("isPrivate");
  });

  it("drops the two client-only fields", () => {
    // Neither is a column. `notFound` decides which view the confirm card
    // shows and `suggested_tag_ids` is applied one call at a time afterwards.
    const request = toScanRequest(
      pending({ draft: { ...DRAFT, notFound: true } }),
    );
    expect(request).not.toHaveProperty("notFound");
    expect(request).not.toHaveProperty("suggested_tag_ids");
  });

  it("sends the names beside the line while the line is still them", () => {
    const draft = {
      ...DRAFT,
      author: "Tolkien, J. R. R., Christopher Tolkien",
      authors: ["Tolkien, J. R. R.", "Christopher Tolkien"],
    };

    expect(toScanRequest(pending({ draft })).authors).toEqual([
      "Tolkien, J. R. R.",
      "Christopher Tolkien",
    ]);
  });

  it("sends the line alone once a member edited it", () => {
    // The server refuses a pair naming two credits, so the edit wins and the
    // book is not lost to a 422.
    const draft = { ...DRAFT, author: "J. R. R. Tolkien" };
    const request = toScanRequest(pending({ draft }));

    expect(request.author).toBe("J. R. R. Tolkien");
    expect(request.authors).toBeNull();
  });

  it("normalises the shelf", () => {
    expect(
      toScanRequest(pending({ location: "  Loft box 2  " })).location,
    ).toBe("Loft box 2");
  });

  it("sends null rather than a blank shelf or format", () => {
    // The columns are nullable and an empty string is a value: a book filed at
    // "" would answer a location filter and show an empty shelf name.
    const request = toScanRequest(pending({ location: "   ", format: "" }));
    expect(request.location).toBeNull();
    expect(request.format).toBeNull();
  });
});

interface BodySchema {
  properties: Readonly<Record<string, SchemaNode>>;
  required: readonly string[];
}

/** The body one endpoint documents: what it accepts and what it insists on. */
function requestSchema(operationId: string, expectedRef: string): BodySchema {
  const declared = operationById(operationId).operation.requestBody;
  const body = declared === undefined ? undefined : resolved(declared);
  const ref = (
    body?.["content"] as Record<string, { schema?: SchemaNode }> | undefined
  )?.["application/json"]?.schema?.["$ref"];
  // Named rather than only followed: a route that starts taking a different
  // schema is a change somebody should have to make here as well.
  expect(ref).toBe(expectedRef);
  const name = expectedRef.split("/").pop()!;
  return { properties: propertiesOf(name), required: requiredOf(name) };
}

/**
 * Every field name the scan flow can put in a scan request.
 *
 * **Over more than one pending book, because a conditional send is invisible to
 * one.** Both halves were measured green against a single fixture, each by the
 * seat that did not write the arm reading this: `...(draft.notFound ? {
 * identifiers: [] } : {})` in `toScanRequest` sends identifiers on every file
 * import, 39 of 39, and `...(pending.isPrivate ? {} : { identifiers: [] })`
 * sends them on every scan nobody ticked, 58 of 58.
 *
 * **Two drafts, one per side of `notFound`, and two pending books, one with
 * every field set and one with none.** Not one per producer: `draftFromLookup`,
 * `draftFromName` and `draftFromAudiobook` are producers too, and they sit on
 * the `notFound` side `draftFromFile` already covers.
 *
 * The exclusion: a send conditioned on a **value** rather than on a field being
 * set or blank, `year > 2000` and the like, which no fixture set covers and
 * which the schema arms do not see either.
 */
function sentNames(): string[] {
  const drafts: BookDraft[] = [DRAFT, draftFromFile(record())];
  const books: (PendingBook & { draft: BookDraft })[] = drafts.flatMap(
    (draft) => [pending({ draft }), { ...blankPending(), draft }],
  );
  return [
    ...new Set(books.flatMap((book) => Object.keys(toScanRequest(book)))),
  ];
}

/**
 * Fields `POST /api/books/scan` accepts that the scan flow never sends.
 *
 * Each is a deliberate omission and says why. An addition here is a decision
 * somebody made, where a silent difference is a column one side can fill and
 * the other does not know about.
 */
const NOT_SENT_BY_THE_SCAN_FLOW: Record<string, string> = {
  // A field the endpoint gains that the scan flow should not send is a row
  // here with its reason.
  acquisition:
    "how a copy came is chosen on the book page's copy panel; a copy added " +
    "here counts its addition under its record's origin.",
};

/**
 * Fields the app holds that are not in the request body at all.
 *
 * **What the app holds and what the request carries are two vocabularies.**
 * These two are the case this exists for: both are real writes, and neither
 * can be made before the book has an id.
 */
const NOT_IN_THE_BODY: Record<string, string> = {
  coverFile: "a multipart POST to /cover once the book exists",
  tagIds: "one POST to /tags/{id} each once the book exists",
  // The names typed on the form, which no row exists for yet. They are not
  // ids because this flow stopped asking the server to invent a tag while
  // the book is still a draft: it left one behind on every cancelled scan.
  tagNames: "one POST to /tags each once the book exists",
};

describe("the scan request agrees with the API", () => {
  it("sends no field the endpoint does not accept", () => {
    // A field the app sends and the API ignores is silent: a 201, a book, and
    // nothing in any log to say a column was never written.
    const accepted = new Set(
      Object.keys(
        requestSchema("scan_add", "#/components/schemas/BookCreate").properties,
      ),
    );

    expect(sentNames().filter((name) => !accepted.has(name))).toEqual([]);
  });

  it("sends every field the endpoint accepts, or names why not", () => {
    // The other direction, and the one that goes stale on its own: a column
    // added to the API is something the scan flow cannot set until somebody
    // wires it up, and nothing else would say so.
    const sent = new Set(sentNames());
    const missing = Object.keys(
      requestSchema("scan_add", "#/components/schemas/BookCreate").properties,
    ).filter((name) => !sent.has(name) && !(name in NOT_SENT_BY_THE_SCAN_FLOW));

    expect(missing).toEqual([]);
  });

  it("keeps no excuse for a field it sends, or the endpoint does not accept", () => {
    // The direction both arms above are blind to, and the one this table rots
    // in. Each of them only ever **subtracts** these names from the endpoint's,
    // so a row that stopped being true costs nothing: an author who wires
    // `identifiers` into `draftFromFile` leaves the sentence denying it
    // standing, and a column renamed on the server leaves an excuse about a
    // field nothing has. Both are a decision recorded here that the code no
    // longer takes, which is the one thing this table exists to prevent.
    const accepted = new Set(
      Object.keys(
        requestSchema("scan_add", "#/components/schemas/BookCreate").properties,
      ),
    );
    const sent = new Set(sentNames());

    expect(
      Object.keys(NOT_SENT_BY_THE_SCAN_FLOW).filter(
        (name) => sent.has(name) || !accepted.has(name),
      ),
    ).toEqual([]);
    // The same question of the app side table, which is not keyed on the
    // endpoint at all: a field named here has to be one the pending book
    // actually holds, or the arm that reads it passes over a name nothing has.
    expect(
      Object.keys(NOT_IN_THE_BODY).filter(
        (field) => !(field in PENDING) || sent.has(field),
      ),
    ).toEqual([]);
  });

  it("sends every field the endpoint requires", () => {
    // A 422 on the last press of a scan, after the lookup and the tag picking,
    // is the most expensive place in the app to discover a missing field.
    const sent = new Set(sentNames());
    const missing = requestSchema(
      "scan_add",
      "#/components/schemas/BookCreate",
    ).required.filter((name) => !sent.has(name));

    expect(missing).toEqual([]);
  });

  it("puts every field of the pending book on the wire, or names why not", () => {
    // A field the confirm card collects, shows a control for and never sends
    // is a control that appears to do nothing.
    const blank = JSON.stringify(
      toScanRequest({ ...blankPending(), draft: { isbn: "", title: "" } }),
    );
    const fields = Object.keys(PENDING) as (keyof PendingBook)[];
    const unsent = fields.filter(
      (field) =>
        JSON.stringify(
          toScanRequest({
            ...blankPending(),
            draft: { isbn: "", title: "" },
            [field]: PENDING[field],
          }),
        ) === blank && !(field in NOT_IN_THE_BODY),
    );

    expect(unsent).toEqual([]);
  });
});

/** The pending fields whose value reaches the copy body, by changing one. */
function fieldsOnTheCopyWire(): Set<string> {
  // **By value rather than by key name**, because the two vocabularies
  // differ: `collectionId` is sent as `collection_id`, so a comparison of
  // names reads it as dropped. The scan request's arm has the same shape.
  const blank = JSON.stringify(toCopyRequest(blankPending()));
  const fields = Object.keys(PENDING) as (keyof PendingBook)[];
  return new Set(
    fields.filter(
      (field) =>
        JSON.stringify(
          toCopyRequest({ ...blankPending(), [field]: PENDING[field] }),
        ) !== blank,
    ),
  );
}

/**
 * The copy endpoint, guarded the same way and for the reason it was missed.
 *
 * `addCopy` built its request body from a literal, so the guard above saw the
 * scan request and nothing saw this one. `CopyCreate` and `BookCreate` do not
 * accept the same fields, so one function per endpoint is the only shape that
 * lets both be checked.
 */
describe("the copy request agrees with the API", () => {
  /** Fields `POST /api/books/{id}/copies` accepts that the scan flow omits. */
  const NOT_SENT_WHEN_COPYING: Record<string, string> = {
    purchase_price_minor:
      "no price on the scan screen: a price is per book, not carried along a " +
      "shelf, and is set on the book page with its currency.",
    purchase_currency: "set with the price, on the book page.",
    acquisition:
      "how a copy came is chosen on the book page's copy panel; a copy added " +
      "here counts its addition under its record's origin.",
    lending:
      "willingness to lend is a property of the copy and is set on the book " +
      "page afterwards, where the rest of the lending fields live.",
    call_number:
      "a copy's own call number is typed on the book page's copy panel; a " +
      "copy added here files under its title's class numbers.",
    volume:
      "which volume a copy is, is typed on the book page's copy panel; a new " +
      "copy starts with none, since another object may be another volume.",
    alert:
      "the alert the desk shows with a copy is typed on the book page's copy " +
      "panel; a new copy starts with none, never its sibling's.",
    materials:
      "what goes out with a copy is typed on the book page's copy panel; a " +
      "new copy starts with none, since another object may carry other parts.",
  };

  it("sends no field the endpoint does not accept", () => {
    const accepted = new Set(
      Object.keys(
        requestSchema("add_copy", "#/components/schemas/CopyCreate").properties,
      ),
    );
    const sent = Object.keys(toCopyRequest(pending()));

    expect(sent.filter((name) => !accepted.has(name))).toEqual([]);
  });

  it("sends every field the endpoint accepts, or names why not", () => {
    const accepted = Object.keys(
      requestSchema("add_copy", "#/components/schemas/CopyCreate").properties,
    );
    const sent = new Set(Object.keys(toCopyRequest(pending())));

    const unaccounted = accepted.filter(
      (name) => !sent.has(name) && !(name in NOT_SENT_WHEN_COPYING),
    );

    expect(unaccounted).toEqual([]);
  });

  /**
   * Fields of the pending book that a copy deliberately does not carry.
   *
   * **This table is where the privacy answer lives**, because it is the one a
   * test reads. `isPrivate` is collected by a control directly above the
   * add-copy button and `CopyCreate` has no such field, so the copy inherits
   * privacy from the book it copies and the tick is inert for that press.
   */
  const NOT_ON_THE_COPY: Record<string, string> = {
    draft:
      "the bibliographic record, which the copy takes from the book it copies.",
    coverFile:
      "a follow-up upload that needs a book id. A cover taken here would be a " +
      "photo of the same edition anyway.",
    tagIds:
      "a follow-up write that needs a book id, and the book being copied " +
      "already carries the tags.",
    tagNames:
      "the same, for a name typed on this form that no row exists for yet. " +
      "A copy takes its filing from the book it copies.",
    isPrivate:
      "`CopyCreate` has no privacy field: a copy inherits it from the book it " +
      "copies. The tick above the button is inert for this press, which is why " +
      "`copies.fromScanHint` says so before it is pressed.",
    ownership:
      "`CopyCreate` has no ownership field: the server records a copy as " +
      "owned, because somebody adding one is holding it.",
  };

  it("puts every field of the pending book on the copy wire, or names why not", () => {
    // Keyed on the pending book rather than on `CopyCreate`, which is what
    // stops a new field with a live control being silently dropped here while
    // the schema guards above stay green: they only compare against the
    // endpoint, and a field the endpoint never had is invisible to them.
    const sent = fieldsOnTheCopyWire();

    const unaccounted = Object.keys(PENDING).filter(
      (field) => !sent.has(field) && !(field in NOT_ON_THE_COPY),
    );

    expect(unaccounted).toEqual([]);
  });

  it("keeps no excuse for a field it sends, or the endpoint does not accept", () => {
    // Both of this endpoint's tables, asked the question its own arms cannot:
    // they subtract these names and never check that the name still describes
    // something. Same rot and the same cost as the scan request's.
    const accepted = new Set(
      Object.keys(
        requestSchema("add_copy", "#/components/schemas/CopyCreate").properties,
      ),
    );
    const sent = new Set(Object.keys(toCopyRequest(pending())));

    expect(
      Object.keys(NOT_SENT_WHEN_COPYING).filter(
        (name) => sent.has(name) || !accepted.has(name),
      ),
    ).toEqual([]);
    const carried = fieldsOnTheCopyWire();
    expect(
      Object.keys(NOT_ON_THE_COPY).filter(
        (field) => !(field in PENDING) || carried.has(field),
      ),
    ).toEqual([]);
  });

  it("sends every field the endpoint requires", () => {
    // `CopyCreate.required` is empty today, so this asserts on an empty list.
    // It is here anyway, for the reason its twin on the scan request is: a
    // required field added to the schema later would 422 on the add-copy
    // press, which is the second most expensive place in this flow to find
    // out, and nothing else in the tree would say so.
    const sent = new Set(Object.keys(toCopyRequest(pending())));
    const missing = requestSchema(
      "add_copy",
      "#/components/schemas/CopyCreate",
    ).required.filter((name) => !sent.has(name));

    expect(missing).toEqual([]);
  });
});

/** What a file said about a book, with every field present. */
const RECORD: { [K in keyof FileMetadata]-?: FileMetadata[K] } = {
  title: "Dune",
  subtitle: "A Novel",
  authors: ["Frank Herbert", "Brian Herbert"],
  authorsSeparated: true,
  categories: ["Fiction", "Science Fiction"],
  identifiers: [{ scheme: "ISBN", value: "9780441013593" }],
  isbn: "9780441013593",
  publisher: "Chilton",
  year: 1965,
  language: "en",
  description: "Desert planet politics.",
  seriesName: "Dune",
  seriesIndex: 1,
};

function record(patch: Partial<FileMetadata> = {}): FileMetadata {
  return { ...RECORD, ...patch };
}

describe("draftFromCalibre", () => {
  it("carries the record's own uuid, which a re-import is recognised by", () => {
    const uuid = "3f2a6c1e-8b4d-4e2a-9c7f-1d5e0b6a2c94";
    const book: CalibreBook = {
      id: 1,
      path: "x",
      uuid,
      title: "A record with no file",
      authors: [],
      authorsSeparated: true,
      identifiers: [],
      isbn: null,
      publisher: null,
      year: null,
      language: null,
      description: null,
      seriesName: null,
      seriesIndex: null,
      files: [],
    };

    expect(draftFromCalibre(book).identifiers).toEqual([
      { scheme: BookIdentifierScheme.calibre_uuid, value: uuid },
    ]);
  });
});

describe("draftFromFile", () => {
  it("carries what the file said into the confirm step", () => {
    expect(draftFromFile(record())).toMatchObject({
      isbn: "9780441013593",
      title: "Dune",
      subtitle: "A Novel",
      publisher: "Chilton",
      year: 1965,
      language: "en",
      series_name: "Dune",
      series_index: 1,
    });
  });

  it("carries the subjects the file stated, bounded on the way", () => {
    // **The field the queue row then draws.** Which of them the endpoint
    // will take is `lib/bookRequest.boundCategories`' rule and is guarded
    // there; what this arm holds is that the draft carries the file's own
    // subjects at all, which is the wiring a type cannot see.
    expect(draftFromFile(record()).categories).toEqual([
      "Fiction",
      "Science Fiction",
    ]);
  });

  it("sends an empty list rather than nothing for a file stating none", () => {
    // **Always set, never conditionally.** `sentNames` reads key names off a
    // draft, and a send conditioned on the list being non empty would be
    // invisible to it: that helper's own docstring records both halves of such
    // a condition passing against one fixture.
    expect(draftFromFile(record({ categories: [] })).categories).toEqual([]);
  });

  it("drops a subject the endpoint refuses rather than the book", () => {
    // The door is one rule and not a second copy of six, the same arrangement
    // `identifiers` has: this asks that the draft passes through it at all.
    expect(
      draftFromFile(record({ categories: ["Fiction; General", "Fiction"] }))
        .categories,
    ).toEqual(["Fiction"]);
  });

  it("joins the authors with the separator the server splits on", () => {
    // `backend/authors.py` splits an author line on a comma and on nothing
    // else, so this is the one join that round trips.
    expect(draftFromFile(record()).author).toBe("Frank Herbert, Brian Herbert");
  });

  it("keeps a creator with a comma of its own as one name", () => {
    // `dc:creator` written in catalogue order: joined, the server would split
    // it into two people, so the names travel beside the line.
    expect(
      draftFromFile(record({ authors: ["Tolkien, J. R. R."] })).authors,
    ).toEqual(["Tolkien, J. R. R."]);
  });

  it("sends an empty ISBN rather than none, which the server reads as absent", () => {
    // Measured over 79 real EPUBs: 4 carried one. A file with no ISBN is the
    // ordinary case and has to be addable.
    expect(draftFromFile(record({ isbn: null })).isbn).toBe("");
  });

  it("offers editable fields, because no catalogue was asked", () => {
    // What is on screen is the file's own claim, and the member is the one who
    // can correct it.
    expect(draftFromFile(record()).notFound).toBe(true);
  });

  it("carries no cover, which is the one thing this path must not send", () => {
    expect(draftFromFile(record())).not.toHaveProperty("cover_url");
  });

  it("cuts a title the column could not hold rather than losing the book", () => {
    const long = "a".repeat(TEXT_CEILINGS.title + 100);
    expect(draftFromFile(record({ title: long })).title).toHaveLength(
      TEXT_CEILINGS.title,
    );
  });

  it("drops a language code the column could not hold rather than cutting it", () => {
    // A cut code names a different language. The book still lands.
    const draft = draftFromFile(
      record({ language: "x".repeat(TEXT_CEILINGS.language + 1) }),
    );
    expect(draft.language).toBeNull();
    expect(draft.title).toBe("Dune");
  });

  it("drops a series index outside what the API accepts", () => {
    expect(draftFromFile(record({ seriesIndex: 1e9 })).series_index).toBeNull();
  });

  it("sends the identifiers the file labelled and this flow admits", () => {
    expect(
      draftFromFile(
        record({
          identifiers: [
            { scheme: "ASIN", value: "B000R34YKC" },
            { scheme: "GOOGLE", value: "s7NIrgEACAAJ" },
            { scheme: "ISBN", value: "9780441013593" },
          ],
        }),
      ).identifiers,
    ).toEqual([
      { scheme: "asin", value: "B000R34YKC" },
      { scheme: "google_books", value: "s7NIrgEACAAJ" },
    ]);
  });

  it("sends an empty list where the file labelled nothing this admits", () => {
    // The ordinary outcome, and the reason it is a list rather than an absent
    // field: a book with no store number still has to land.
    expect(draftFromFile(record()).identifiers).toEqual([]);
  });

  it("passes the identifiers through the door the store import passes", () => {
    // **The fold and the ceiling are `boundIdentifiers`' and not this flow's**,
    // which is only visible from here: a library filing one number under two
    // labels would otherwise spend two of the eight slots on one fact. The
    // canonical form is that door's too, so a lower cased ASIN arrives upper
    // cased.
    expect(
      draftFromFile(
        record({
          identifiers: [
            { scheme: "AMAZON", value: "b000r34ykc" },
            { scheme: "ASIN", value: "B000R34YKC" },
          ],
        }),
      ).identifiers,
    ).toEqual([{ scheme: "asin", value: "B000R34YKC" }]);
  });

  it("keeps a file from spending the whole request on its own labels", () => {
    // `BookCreate.identifiers` declares `maxItems`, and a payload over it is a
    // 422 for the whole book. **Read back rather than typed**, which is the
    // discipline `lib/bookBounds.ts` keeps for every number it holds and which
    // the sibling builder's test already keeps for this one: a literal here
    // would still pass the day the schema moved, a smaller count being a weaker
    // claim. Distinct values throughout, so the fold cannot be what shortens
    // this.
    const limit = statedBound(
      requestSchema("scan_add", "#/components/schemas/BookCreate").properties[
        "identifiers"
      ],
      "maxItems",
    );
    const identifiers = Array.from({ length: limit + 1 }, (_, index) => ({
      scheme: "AMAZON",
      value: `B000R34YK${index}`,
    }));

    expect(draftFromFile(record({ identifiers })).identifiers).toHaveLength(
      limit,
    );
  });

  it("produces a body the scan endpoint accepts", () => {
    // The half a field by field assertion cannot reach: this is what actually
    // goes on the wire.
    const draft = draftFromFile(record());
    const body = toScanRequest({ ...blankPending(), draft });
    expect(body).toMatchObject({ title: "Dune", is_private: false });
    expect(body).not.toHaveProperty("notFound");
  });
});

/**
 * Which of a file's own labels become an identifier row.
 *
 * **The refusals carry the weight, not the three admissions.** A label is free
 * text a member's file supplies, so what this describes is a closed set and
 * every spelling a real library was measured to hold beside it.
 */
describe("which of a file's labels reach the endpoint", () => {
  /** One identifier as a reader hands it over. */
  function labelled(scheme: string | null, value: string) {
    return identifiersFromFile([{ scheme, value }]);
  }

  for (const label of ["ASIN", "AMAZON", "amazon", "MOBI-ASIN"]) {
    it(`reads ${label} as an Amazon reference`, () => {
      // The three Amazon spellings that library carries, 4, 4 and 31
      // occurrences, and the lower cased arm because the column holds whatever
      // a producer felt like.
      expect(labelled(label, "B000R34YKC")).toEqual([
        { scheme: "asin", value: "B000R34YKC" },
      ]);
    });
  }

  it("reads GOOGLE as a volume id, on a mechanism and not a count", () => {
    // The one admission no occurrence supports: it is in none of the 931 and is
    // in Calibre's sidecars, from where a conversion carries a type into the
    // package document, which is how `GOODREADS` and `BARNESNOBLE` reached
    // files whose producer has no such notion.
    expect(labelled("GOOGLE", "s7NIrgEACAAJ")).toEqual([
      { scheme: "google_books", value: "s7NIrgEACAAJ" },
    ]);
  });

  it("declines the filler calibre mints into the MOBI-ASIN record", () => {
    // **The arm that carries the label being admitted at all.** Of that
    // library's 31 such rows, 16 are an ASIN and 15 are this: the uuid or hex
    // string calibre writes into EXTH 113 when a file has no ASIN, which is why
    // calibre refuses the whole type by default. **Refused on length**, both of
    // them being far longer than the shape admits, and there is no uuid matcher
    // on purpose. What that does not reach is a ten character filler, which
    // `lib/calibre.ts` states as the reason its own decline is on the type.
    expect(
      labelled("MOBI-ASIN", "0e8c1b52-8a4f-4f65-8a6b-7c4b1e0d2f11"),
    ).toEqual([]);
    expect(labelled("MOBI-ASIN", "a3f1c0de9b8847a2b6e5d4c3b2a19081")).toEqual(
      [],
    );
  });

  for (const label of ["ISBN", "isbn", "ISBN-10", "ISBN-13"]) {
    it(`declines ${label}, which belongs in the ISBN column`, () => {
      // 47 occurrences across the four spellings. `opf.readIsbn` already takes
      // it, check digit tested, and `BookIdentifierScheme` exists to keep an
      // ISBN out of itself. The value is one this shape rule would accept as an
      // ASIN, so the label is what declines it.
      expect(labelled(label, "043935806X")).toEqual([]);
    });
  }

  for (const label of ["uuid", "UUID", "calibre", "URI"]) {
    it(`declines ${label}, which no reader here produces a value for`, () => {
      // 134 occurrences together, the largest group in the library and the one
      // with nothing to be stored as: a member of `BookIdentifierScheme` has to
      // be a value some reader produces.
      expect(labelled(label, "B000R34YKC")).toEqual([]);
    });
  }

  for (const label of ["GOODREADS", "BARNESNOBLE"]) {
    it(`declines ${label}, a store with no scheme member`, () => {
      expect(labelled(label, "B000R34YKC")).toEqual([]);
    });
  }

  it("declines a label that is an identifier rather than a scheme name", () => {
    // Two of the fifteen spellings in that library are this: a bare ISBN and a
    // URN where a scheme name goes. Malformed input is what a closed set is
    // for, and a rule that parsed what it found would have to decide about
    // these.
    expect(labelled("9781641701709", "B000R34YKC")).toEqual([]);
    expect(labelled("URN:ISBN/9781407061597", "B000R34YKC")).toEqual([]);
  });

  for (const code of ["15", "22", "02", "01"]) {
    it(`declines the ONIX code list 5 value ${code}`, () => {
      // EPUB 3's second vocabulary, which `opf.readIdentifiers` puts in the
      // same field: an `identifier-type` refinement carries a number rather
      // than a name. Measured over the same library at `15` 28 times, `22` 4
      // and `uuid` 3. That list has no code for a store's own number, so the
      // closed set refuses every one of them without an arm of its own.
      expect(labelled(code, "B000R34YKC")).toEqual([]);
    });
  }

  it("differs from the Calibre vocabulary in both directions, on purpose", () => {
    // **Two rules over one word, and the reason is the producer.**
    // `lib/calibre.identifiersWithScheme` is grounded in the plugin that writes
    // that column, so every `amazon_<domain>` key holds an ASIN by
    // construction; no suffixed spelling occurs in the 931 files, so this rule
    // has no population to admit one on. The other direction is `mobi-asin`,
    // which that rule refuses on the type and this one admits and judges by the
    // value. Both arms are asserted here so neither difference can be closed by
    // accident.
    expect(labelled("AMAZON_DE", "B000R34YKC")).toEqual([]);
    expect(
      identifiersWithScheme([{ type: "amazon_de", value: "B000R34YKC" }]),
    ).toHaveLength(1);
    expect(labelled("MOBI-ASIN", "B000R34YKC")).toHaveLength(1);
    expect(
      identifiersWithScheme([{ type: "mobi-asin", value: "B000R34YKC" }]),
    ).toEqual([]);
  });

  it("declines an identifier the file did not label at all", () => {
    // The common shape: a bare `dc:identifier` with no `opf:scheme` and no
    // refinement. `opf.readIsbn` still reads it, which is where 4 of the 79
    // file corpus's ISBNs come from, and nothing here guesses a store from it.
    expect(labelled(null, "B000R34YKC")).toEqual([]);
  });

  it("takes a label the file padded", () => {
    // `opf.ts` reads `opf:scheme` with `getAttribute`, which trims nothing,
    // where its EPUB 3 route hands over a trimmed one. A reader that stopped
    // trimming would lose the row rather than widen anything.
    expect(labelled("  ASIN  ", "B000R34YKC")).toEqual([
      { scheme: "asin", value: "B000R34YKC" },
    ]);
  });

  it("refuses a value the file padded rather than trimming it", () => {
    // Whitespace inside an opaque token means the reader picked up something
    // that is not the identifier, which is the server's own rule. Closing it up
    // here would send a value this app invented.
    expect(labelled("ASIN", "  B000R34YKC  ")).toEqual([]);
  });

  it("keeps a printed edition's ASIN, which is its ISBN-10", () => {
    // Amazon issues one, so an alphabet narrowed to a `B` prefix would drop a
    // real row. The same string is also this book's ISBN, and `opf.readIsbn`
    // files it there: two columns stating one true thing.
    expect(labelled("AMAZON", "162380874X")).toEqual([
      { scheme: "asin", value: "162380874X" },
    ]);
  });

  it("declines a value the scheme's own readers would not produce", () => {
    // The direction a label being trusted could be wrong in: a file free to
    // write `AMAZON` is not free to make a store page URL an ASIN.
    expect(labelled("AMAZON", "https://www.amazon.de/dp/B000R34YKC")).toEqual(
      [],
    );
    expect(labelled("ASIN", "9780441013593")).toEqual([]);
    expect(labelled("GOOGLE", "s7NIrgEACAAJXX")).toEqual([]);
  });

  it("answers one entry a matching label, folding nothing", () => {
    // **The seam, asserted rather than assumed.** The fold and the ceiling are
    // `lib/bookRequest.boundIdentifiers`', because both are
    // properties of the scheme and every flow goes through that door; the arms
    // that pin them for this flow are in `draftFromFile` above.
    expect(
      identifiersFromFile([
        { scheme: "AMAZON", value: "b000r34ykc" },
        { scheme: "ASIN", value: "B000R34YKC" },
      ]),
    ).toEqual([
      { scheme: "asin", value: "b000r34ykc" },
      { scheme: "asin", value: "B000R34YKC" },
    ]);
  });

  it("keeps a row exactly where the shared value rule admits it", () => {
    // **The seam, and it is asserted in both directions.** The value rule and
    // its reasons live in `lib/stores.ts`, beside the scheme whose property
    // they are; `tests/lib/stores.test.ts` measures the rule. What only this
    // file can see is that **this walk consults it**, which is the evasion no
    // assertion over the table can reach: keep the table complete and have one
    // caller stop asking, and every other arm stays green.
    //
    // This replaced an arm that compared the two modules' tables as text, and
    // an earlier one that sampled 15 candidates: widening the ASIN class to
    // `[A-Za-z0-9.]` passed 88 of 88 there, because no candidate carried a `.`
    // at length 10. Neither instrument could say the rule was reached.
    const candidates = [
      "B000R34YKC",
      "162380874X",
      "B000R34YK.",
      "B000R34YK",
      "aB3-dE6_gH9j",
      "aB3-dE6_gH9",
    ];
    const swept = candidates.flatMap((value) =>
      (["AMAZON", "GOOGLE"] as const).map((label) => {
        const scheme = label === "AMAZON" ? "asin" : "google_books";
        return {
          at: `${label}: ${value}`,
          kept: labelled(label, value).length === 1,
          admitted: producedValue(scheme, value),
        };
      }),
    );

    expect(swept.filter((one) => one.kept !== one.admitted)).toEqual([]);
    // Both answers appear, so an agreement that held because nothing passed is
    // not what was measured.
    expect(new Set(swept.map((one) => one.kept))).toEqual(
      new Set([true, false]),
    );
  });
});

/**
 * One `File` in this module, and it is the cover the page sends on purpose.
 *
 * `tests/houseRules.test.ts` holds this over every draft builder the tree
 * declares, wherever it is written, and gives the reason: taking a `File` there
 * would compile, would pass every other test in the tree, and would put a
 * member's book one spread away from a request body. That guard stays. This one
 * is the same property over the whole module, and the two are not one check
 * twice: that one reads a parameter list, this one reads every name the
 * module spells and reports the line each sits on, so a builder holding a file
 * through a closure or a field is refused here and invisible there.
 *
 * **It is about a mention, not about custody.** A `File` does reach
 * `toScanRequest` and `toCopyRequest`, inside `PendingBook.coverFile`, and the
 * page sends a cover on purpose. `houseRules.test.ts` says so. What this refuses
 * is a second one appearing anywhere without somebody deciding it should, and a
 * new field or parameter naming one is meant to fail here and be argued for.
 *
 * **What counts as carrying a book is `CARRIES_A_BOOK`, in `tests/carriesABook.ts`
 * and explained there**, once, and imported by every rule that applies it.
 *
 * **Every name, not one signature.** It reads no function shape, so a
 * parameter list it cannot capture or a builder spelled as an arrow is no
 * evasion: any name the module spells is held, wherever it sits.
 */

describe("editedDraft", () => {
  it("files a source's record changed before filing as modified here", () => {
    const corrected = editedDraft(DRAFT, { title: "Dune Messiah" });

    expect(toScanRequest(pending({ draft: corrected }))).toMatchObject({
      record_origin: "dnb",
      record_modified_here: true,
    });
  });

  it("files a record being typed as unmodified", () => {
    const typed = editedDraft(blankDraft("9780441013593"), { title: "Dune" });

    expect(typed.record_modified_here).toBe(false);
  });
});

describe("enrichedDraft", () => {
  /** What a file stating its ISBN drafts: thin, and partly spelled its own way. */
  const FILE: BookDraft = {
    isbn: "9780441013593",
    title: "Dune (Calibre)",
    author: "Herbert, Frank",
    language: "en",
    description: "",
    classifications: [],
    suggested_tag_ids: [],
    categories: ["Science fiction"],
    identifiers: [{ scheme: BookIdentifierScheme.asin, value: "B00B7NPRY8" }],
    notFound: true,
  };

  /** What the catalogue answers for that ISBN. */
  const LOOKUP = {
    isbn: "9780441013593",
    title: "Dune",
    author: "Frank Herbert",
    publisher: "Ace",
    description: "Desert planet politics.",
    suggested_tag_ids: [],
  };

  it("takes the catalogue's value wherever it gave one", () => {
    expect(enrichedDraft(LOOKUP, FILE)).toMatchObject({
      title: "Dune",
      author: "Frank Herbert",
      publisher: "Ace",
      description: "Desert planet politics.",
    });
  });

  it("keeps the file's own value where the catalogue left the field blank", () => {
    const enriched = enrichedDraft(LOOKUP, FILE);

    expect(enriched.language).toBe("en");
    // No lookup answers these, so they are always the file's.
    expect(enriched.categories).toEqual(["Science fiction"]);
    expect(enriched.identifiers).toEqual(FILE.identifiers);
  });

  it("never carries the file's notFound onto a record that was found", () => {
    expect(enrichedDraft(LOOKUP, FILE).notFound).toBeUndefined();
  });

  it("takes the file's value where the catalogue answered a blank string or an empty list", () => {
    const classified: BookDraft = {
      ...FILE,
      classifications: [{ scheme: ClassificationScheme.ddc, number: "813.54" }],
    };

    const enriched = enrichedDraft(
      { ...LOOKUP, author: "", classifications: [] },
      classified,
    );

    expect(enriched.author).toBe("Herbert, Frank");
    expect(enriched.classifications).toEqual(classified.classifications);
  });

  it("is the catalogue's record whole for a row with no draft of its own", () => {
    expect(enrichedDraft(LOOKUP, null)).toEqual(LOOKUP);
  });

  it("files a catalogue's record whose description the file filled as changed here", () => {
    const enriched = enrichedDraft(
      { ...LOOKUP, record_origin: RecordOrigin.dnb },
      { ...FILE, record_origin: RecordOrigin.file },
    );

    expect(enriched.record_origin).toBe(RecordOrigin.dnb);
    expect(enriched.record_modified_here).toBe(true);
  });

  it("files a catalogue's record the file filled only beside the description as unchanged", () => {
    const beside: BookDraft = {
      isbn: LOOKUP.isbn,
      title: "Dune",
      classifications: [{ scheme: ClassificationScheme.ddc, number: "813.54" }],
      suggested_tag_ids: [],
      identifiers: FILE.identifiers,
      cover_url: "https://covers.example/dune.jpg",
      record_origin: RecordOrigin.file,
    };

    const enriched = enrichedDraft(
      { ...LOOKUP, record_origin: RecordOrigin.dnb },
      beside,
    );

    expect(enriched.identifiers).toEqual(FILE.identifiers);
    expect(enriched.record_modified_here).toBeFalsy();
  });

  it("leaves a file's record unflagged where the lookup named no catalogue", () => {
    const enriched = enrichedDraft(LOOKUP, {
      ...FILE,
      record_origin: RecordOrigin.file,
    });

    expect(enriched.record_origin).toBe(RecordOrigin.file);
    expect(enriched.record_modified_here).toBeFalsy();
  });
});

describe("titlesCouldAgree", () => {
  it("lets a record through that shares a significant word with the file", () => {
    expect(titlesCouldAgree("Dune: Deluxe Edition", "Dune (Calibre)")).toBe(
      true,
    );
  });

  it("lets another volume of the same series through, on the series word", () => {
    // The limit of the rule, pinned so nobody reads more into it.
    expect(titlesCouldAgree("Dune Messiah", "Dune")).toBe(true);
  });

  it("refuses two titles sharing only a word under four letters", () => {
    expect(titlesCouldAgree("The Silmarillion", "The Hobbit")).toBe(false);
  });

  it("refuses two titles sharing only a generic word", () => {
    expect(titlesCouldAgree("Hyperion: A Novel", "Foundation: A Novel")).toBe(
      false,
    );
    expect(titlesCouldAgree("Tannöd: Roman", "Der Schwarm: Roman")).toBe(false);
  });

  it("spells a sharp s as ss before comparing", () => {
    expect(titlesCouldAgree("Die Strasse", "Die Straße")).toBe(true);
  });

  it("cannot judge a record made only of short words, so lets it through", () => {
    expect(titlesCouldAgree("IT", "Dune")).toBe(true);
  });

  it("refuses a record whose title shares no significant word", () => {
    expect(titlesCouldAgree("The Left Hand of Darkness", "Dune")).toBe(false);
  });

  it("folds case and accents before comparing", () => {
    expect(titlesCouldAgree("LES MISÉRABLES", "Les Miserables")).toBe(true);
  });

  it("cannot judge a title made only of short words, so lets it through", () => {
    expect(titlesCouldAgree("Dune", "It")).toBe(true);
  });
});

describe("draftFromAudiobook", () => {
  /** One candidate book, as `groupAudiobooks` describes it. */
  function group(over: Partial<AudiobookGroup> = {}): AudiobookGroup {
    return {
      files: [],
      by: "album",
      album: "Robinson Crusoe",
      authors: ["Daniel Defoe"],
      title: null,
      ...over,
    };
  }

  it("takes the album as the book and the artists as its authors", () => {
    expect(draftFromAudiobook(group())).toMatchObject({
      title: "Robinson Crusoe",
      author: "Daniel Defoe",
      isbn: "",
      notFound: true,
    });
  });

  it("joins every author with the separator the server splits on", () => {
    // A collection is one audiobook by ten writers, and the line has to round
    // trip through `backend/authors.py`, which splits on a comma and nothing
    // else.
    const many = group({ authors: ["Saki", "Mark Twain", "Kate Chopin"] });

    expect(draftFromAudiobook(many)?.author).toBe(
      "Saki, Mark Twain, Kate Chopin",
    );
  });

  it("falls back to the one file's own title when no album was named", () => {
    expect(
      draftFromAudiobook(group({ album: null, title: "Mort" }))?.title,
    ).toBe("Mort");
  });

  it("answers null when the files named no book at all", () => {
    // The caller then derives the same draft from the folder's name. A blank
    // title here would be a 422 in the middle of somebody's batch.
    expect(draftFromAudiobook(group({ album: null, title: null }))).toBeNull();
  });

  it("answers null for a title that is only whitespace", () => {
    expect(draftFromAudiobook(group({ album: "   ", title: null }))).toBeNull();
  });

  it("cuts a title the column could not hold rather than losing the book", () => {
    const long = draftFromAudiobook(group({ album: "x".repeat(600) }));

    expect(long?.title).toHaveLength(500);
  });

  it("cuts an author line the column could not hold", () => {
    // Cut rather than dropped, the same as every other path into `BookCreate`:
    // `author` is in `CUT_TO_FIT`, and a cut author line still names the first
    // of them.
    const long = draftFromAudiobook(group({ authors: ["y".repeat(600)] }));

    expect(long?.author).toHaveLength(500);
  });

  it("sends an artist tag as a line, never as one name", () => {
    // A tagger writes two authors into one artist tag, and the server would
    // read one comma in a name as surname first.
    const pair = draftFromAudiobook(
      group({ authors: ["Terry Pratchett, Neil Gaiman"] }),
    );

    expect(pair?.author).toBe("Terry Pratchett, Neil Gaiman");
    expect(pair).not.toHaveProperty("authors");
  });

  it("names no year, because an audio tag's year is the recording's", () => {
    // Measured: Defoe's Robinson Crusoe carries `TYER 2006`. `lib/audiobook.ts`
    // does not read one, and this is the other end of that decision.
    expect(draftFromAudiobook(group())).not.toHaveProperty("year");
  });
});

describe("this module names a File exactly once", () => {
  /** The source with comments removed, so a rule cannot be satisfied by prose. */
  function withoutProse(source: string): string {
    return source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*/g, "");
  }

  /**
   * Each line of `source` holding a name `CARRIES_A_BOOK` refuses, once per
   * line and in order, without the comment trailing it.
   *
   * **Names, not words**: read off the parse by `namesSpelled`, so a string
   * such as a `"Files"` label is not a type. **One entry per line, keyed on
   * where the line starts**, so a line holding two refused names counts once
   * and two identical lines in sibling types count twice.
   */
  function linesNaming(source: string): string[] {
    const starts = new Set(
      namesSpelled(source, "ts")
        .filter(({ name }) => CARRIES_A_BOOK.test(name))
        .map(({ at }) => source.lastIndexOf("\n", at) + 1),
    );
    return [...starts].map((start) => {
      const end = source.indexOf("\n", start);
      return withoutProse(
        source.slice(start, end === -1 ? undefined : end),
      ).trim();
    });
  }

  // **Two armed corpora rather than one glob over both trees.** The pattern
  // this replaced was an array naming a module and a sibling test, and both
  // halves were read with a lookup defaulting to the empty string, which is
  // what a rename turns the rules below into: a rule about nothing. Each tree
  // has one enumeration that refuses a name it does not hold.
  function code(): string {
    return withoutProse(sourceText("pages/ScanPage/types.ts"));
  }

  it("is reading the module it claims to", () => {
    expect(code()).toContain("export function draftFromName");
  });

  it("spells the refusal the way the name side guard spells it", () => {
    // **One literal, and the one file that does not import it.** This rule and
    // the house rule over every draft builder both import `CARRIES_A_BOOK`, so
    // holding it is using it. `tests/lib/fileName.test.ts` writes it out, and
    // that pair shipped one commit apart naming different sets, `File` here and
    // `File|Blob` there, until both critic seats found the gap: a `File` is a
    // `Blob`, so the narrower admitted a parameter taking a member's book with
    // no cast. Two spellings of one rule is the defect `backend/targets.py`
    // records shipping once already, so this asserts that file carries this
    // exact source text rather than trusting that somebody kept them level.
    const sibling = testText("./lib/fileName.test.ts");
    // **Stripped, like every other reading here.** Against the raw source the
    // sibling satisfies this with a comment: narrow its pattern and leave the
    // full literal in a trailing comment on the same line, and the check passes
    // while the guard is weaker. That is exactly what `withoutProse` exists for.
    expect(withoutProse(sibling)).toContain(CARRIES_A_BOOK.source);
  });

  it("names a file type on the cover line and nowhere else", () => {
    // Two different reasons, and they are worth telling apart. `draftFromFile`
    // is not a mention because the pattern is word bounded and a name cannot
    // start mid-word. `FileMetadata`, which this module does import, is not one
    // because the predicate exempts this tree's own `File` types by name.
    // Asserted as the line rather than as a count, because a count that stays
    // right while the line moves is a guard that has stopped watching.
    const named = linesNaming(sourceText("pages/ScanPage/types.ts"));

    expect(named).toEqual(["coverFile: File | null;"]);
  });

  it("reports two identical lines naming a File twice", () => {
    const twice =
      "interface A {\n  coverFile: File | null;\n}\n" +
      "interface B {\n  coverFile: File | null;\n}\n";
    expect(linesNaming(twice)).toEqual([
      "coverFile: File | null;",
      "coverFile: File | null;",
    ]);
  });

  it("reports a line without the comment trailing it", () => {
    const commented = "interface A {\n  coverFile: File | null; // sent\n}\n";
    expect(linesNaming(commented)).toEqual(["coverFile: File | null;"]);
  });

  it("does not take a word in a string for a type", () => {
    expect(linesNaming('interface A {\n  kind: "Files";\n}\n')).toEqual([]);
  });
});
