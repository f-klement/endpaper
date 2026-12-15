import {
  RecordOrigin,
  WorkFact,
  type BookCreate,
  type BookIdentifierIn,
  type BookLookup,
  type BookMatch,
  type CopyCreate,
} from "../../api/generated/model";
import { boundNumber, boundText } from "../../lib/bookBounds";
import { normaliseLocation } from "../../lib/lastLocation";
import {
  calendarDate,
  nothingCarried,
  type Carried,
} from "../../lib/carryOver";
import { identifiersOf, type CalibreBook } from "../../lib/calibre";
import type { FileIdentifier, FileMetadata } from "../../lib/fileReaders";
import type { StoreIdentifier, StoreIdentifierScheme } from "../../lib/stores";
// The value rule, beside the scheme whose property it is. This module spelled
// it a second time and `lib/calibre.ts` a third, held in agreement by tests
// that read each other's source text.
import { storeIdentifier } from "../../lib/stores";
import {
  authorsAgreeing,
  boundCategories,
  boundIdentifiers,
  boundRecord,
  creditLine,
} from "../../lib/bookRequest";
import type { NameClues } from "../../lib/fileName";
import type { AudiobookGroup } from "../../lib/audiobookGroups";

/**
 * What the confirm step is editing.
 *
 * Either the metadata a source returned, or (when neither knew the ISBN) a
 * blank draft the member fills in themselves. `notFound` is what tells the UI
 * to show editable fields instead of a read-only summary; it is client state
 * and is never sent to the API.
 */
export interface BookDraft extends BookLookup {
  notFound?: boolean;
  /**
   * What the file said this book is called elsewhere, already bounded.
   *
   * **Not part of `BookLookup`, because no catalogue answers one.** It is here
   * rather than beside `coverFile` on the pending book for the opposite reason
   * to that one: a cover is a second request after the book exists and this is
   * a field of the same body, so it rides the draft the confirm step edits and
   * reaches `toScanRequest` with the rest.
   *
   * Absent on every draft but a file's, which is what keeps it off the wire for
   * a barcode: `lib/isbn.ts` and the two catalogues name no store's number.
   */
  identifiers?: BookIdentifierIn[];
  /**
   * The subject words the file stated, already bounded, and editable here.
   *
   * **Not part of `BookLookup` either**, and for a second reason on top of
   * `identifiers`': a catalogue answers subjects on `BookMatch` rather than on
   * a lookup, and it answers them as one joined string. See `draftFromMatch`.
   *
   * **The one field a file supplies that the queue draws, and the only one
   * with a control that removes it.** Publisher, year, description, subtitle,
   * series and the identifiers all reach the wire from a file without being
   * shown, and every one of them can be edited on the book's own page
   * afterwards. This one cannot: `BookDetailsUpdate` takes `categories`, but
   * no page sends it, so the remedy after "Add all" is the API by hand.
   * `ScanPage/components/RapidQueue.tsx` draws it and `useRapidIntake`'s
   * `dropSubject` takes one off.
   *
   * **The queue and not the confirm card**, which is where the design round
   * put it: `pickFiles` settles every picked file into the queue, and
   * `LookupResult` is fed only by the barcode, the manual ISBN and the search
   * box. No draft carrying a subject ever reaches that card, so a block there
   * would have shown nobody anything.
   */
  categories?: string[];
  /**
   * The names `author` was joined from, where a file gave them one by one.
   *
   * **Sent only while `author` is still them joined**, because the confirm step
   * edits the line and a catalogue answer replaces it, and the server refuses
   * a pair that disagrees. `toScanRequest` applies that test at the one door,
   * rather than every edit site remembering to clear this.
   */
  authors?: string[] | null;
  /**
   * Whether the member changed this record before filing it, which the server
   * cannot see and so believes (`BookCreate.record_modified_here`).
   *
   * **Set by `editedDraft`, and by `enrichedDraft` where the file filled a gap
   * in the catalogue's description**, so an edit site that skips the first
   * files a corrected record as the catalogue's or the file's untouched.
   */
  record_modified_here?: boolean;
}

/**
 * A draft with a change the member made before filing it.
 *
 * **The flag follows the origin**: a draft that names where it came from is
 * that source's record changed here, and one that names none is being typed,
 * which is the record's creation rather than a change to it.
 */
export function editedDraft(
  draft: BookDraft,
  change: Partial<BookDraft>,
): BookDraft {
  return {
    ...draft,
    ...change,
    record_modified_here:
      draft.record_origin != null || draft.record_modified_here === true,
  };
}

/**
 * The whole book being added: the metadata, and everything chosen about this
 * copy of it.
 *
 * One value with one door rather than a state with a setter per field. A
 * setter each cost the hook's interface, the page and the confirm card a line
 * apiece to add a field, and no caller stopped knowing anything. Same shape and
 * same vocabulary as `BookFilters` and `useLibrary.update`, which is the point:
 * two of these in one app should read as one pattern.
 *
 * **Every field `Carried` names starts as the last book added left it**, and
 * `lib/carryOver.ts` owns which those are and how each is normalised. The shelf
 * was the first: a shelf is catalogued in one sitting. Format is offered here
 * because the person scanning is holding the book, which is the one moment
 * they can answer without going to look; the condition and the purchase are
 * offered for the same reason.
 *
 * `draft` is nullable because the page reads it to decide whether the scanner
 * or the confirm card is on screen. The value around it is not: the carried
 * fields survive a cancel, so there is always a pending book even before a
 * lookup.
 */
export interface PendingBook extends Carried {
  draft: BookDraft | null;
  coverFile: File | null;
  /**
   * Selected before the book exists, applied one call each after it does.
   * Carried, and joined by what a lookup suggests rather than replaced by it.
   */
  tagIds: number[];
  /**
   * Names typed into the picker on this form, held here and nowhere else.
   *
   * **Names rather than ids, because the tag may not exist yet and asking the
   * server to invent one is what this form stopped doing.** It used to create
   * the row on the keystroke, which left a tag carried by no book behind
   * every cancelled scan. These are applied by name once the book exists.
   */
  tagNames: string[];
}

/**
 * Nothing chosen yet but what is carried.
 *
 * **Partial, and blank for what it is not given**, because the rapid queue
 * builds its rows here from a shelf alone: it shows no control for the rest, so
 * carrying them there would file a batch into a collection, or hide it, with
 * nothing on screen to say so.
 */
export function blankPending(carried: Partial<Carried> = {}): PendingBook {
  return {
    ...nothingCarried(),
    ...carried,
    draft: null,
    coverFile: null,
    tagNames: [],
  };
}

/** The fields of a pending book the next one inherits. */
export function carriedOf(pending: PendingBook): Carried {
  return {
    location: pending.location,
    isPrivate: pending.isPrivate,
    collectionId: pending.collectionId,
    format: pending.format,
    condition: pending.condition,
    tagIds: pending.tagIds,
    ownership: pending.ownership,
    purchaseSource: pending.purchaseSource,
    purchasedAt: pending.purchasedAt,
  };
}

/**
 * What a copy carries: what it was filed with, which is every carried field
 * but these. A copy inherits its tags and privacy from the book it copies and
 * is given its ownership by the server, so the form's values for those were
 * never applied and are not carried.
 */
const A_COPY_INHERITS = [
  "tagIds",
  "isPrivate",
  "ownership",
] as const satisfies readonly (keyof Carried)[];

/** The carried fields a copy was filed with, derived from `carriedOf`. */
export function carriedByACopy(pending: PendingBook): Partial<Carried> {
  const filed: Partial<Carried> = carriedOf(pending);
  for (const field of A_COPY_INHERITS) delete filed[field];
  return filed;
}

/**
 * The tags on a form that the member chose, without what the lookup suggested.
 *
 * **A suggestion is about one book, so it is not carried to the next.** Joined
 * into what carries, every book's suggestions would land on every later book
 * until somebody removed them one at a time. A suggested tag that was also
 * carried in stays, because a member chose it on an earlier book.
 *
 * **A tag the member keeps or picks by hand that the lookup also suggested does
 * not carry**, because nothing on the form tells the two apart. Accepted rather
 * than built: recording which tags were picked would cost more than the edge,
 * which shows itself on the next form and ends once the member adds the tag
 * there, since a tag carried in is kept from then on.
 */
export function chosenTags(
  tagIds: readonly number[],
  draft: BookDraft | null,
  carriedIn: readonly number[],
): number[] {
  const suggested = new Set(draft?.suggested_tag_ids ?? []);
  return tagIds.filter((id) => !suggested.has(id) || carriedIn.includes(id));
}

/**
 * The pending book as `POST /api/books/scan` takes it.
 *
 * **What the app holds and what the request carries are two vocabularies**,
 * which is the whole reason this is one function rather than an inline
 * spread at each of the two call sites. `isPrivate` is `is_private`; an empty
 * shelf, format, condition, shop or date is `null` rather than `""`, because
 * the column is nullable and a blank string is a value; `coverFile`, `tagIds`
 * and `tagNames` are not
 * in the body at all, since each is a separate call made after the book has
 * an id; and
 * `notFound` and `suggested_tag_ids` are client state that no column matches.
 *
 * `tests/pages/ScanPage/types.test.ts` compares what this produces against the
 * committed `openapi.json`, in both directions.
 */
export function toScanRequest(
  pending: PendingBook & { draft: BookDraft },
): BookCreate {
  const {
    notFound: _notFound,
    suggested_tag_ids: _suggested,
    ...fields
  } = pending.draft;

  return {
    ...fields,
    authors: authorsAgreeing(fields.author, fields.authors),
    // A lookup whose leading record no catalogue on the roster answers names
    // none, and the body then says nothing, which the server files as typed.
    record_origin: fields.record_origin ?? undefined,
    is_private: pending.isPrivate,
    ...perCopy(pending),
    ownership: pending.ownership,
  };
}

/**
 * What both endpoints take about the object in hand, spelled once.
 *
 * The purchase date stays the string the date input gave, checked and never
 * parsed: see `carryOver.calendarDate`.
 */
function perCopy(pending: PendingBook) {
  return {
    location: normaliseLocation(pending.location) || null,
    collection_id: pending.collectionId,
    format: pending.format || null,
    condition: pending.condition || null,
    purchase_source: pending.purchaseSource.trim() || null,
    purchased_at: calendarDate(pending.purchasedAt) || null,
  } satisfies Partial<BookCreate> & CopyCreate;
}

/**
 * The same pending book, as the **copy** endpoint takes it.
 *
 * A sibling of `toScanRequest` rather than a branch of it, because the two
 * endpoints do not accept the same fields: `CopyCreate` takes
 * `purchase_price_minor`, `purchase_currency` and `lending`, which `BookCreate`
 * has not, and `BookCreate` takes the whole bibliographic record, its privacy
 * and its ownership, which a copy inherits or is given by the server. What the
 * two share is `perCopy`.
 *
 * **It exists because the second writer was a literal.** `addCopy` built its
 * body by hand from two fields, so a new per-copy field reached the scan
 * endpoint through `toScanRequest` and reached this one only if somebody
 * remembered the literal. `tests/pages/ScanPage/types.test.ts` guards both
 * against the schema now, which is the point of having one function per
 * endpoint rather than one per screen.
 *
 * **Only the per-copy fields.** The bibliographic work is taken from the book
 * being copied, which is what stops two rows claiming to be copies of each
 * other while naming different books.
 */
export function toCopyRequest(pending: PendingBook): CopyCreate {
  return perCopy(pending);
}

export function draftFromLookup(lookup: BookLookup): BookDraft {
  return { ...lookup };
}

/**
 * Which side a field of an enriched draft is taken from.
 *
 * `catalogue first` takes the catalogue's value and falls back to the row's own
 * where the catalogue has none. `catalogue alone` never falls back.
 */
type FieldSource = "catalogue first" | "catalogue alone";

/**
 * Per field, who wins when a catalogue record meets the draft a row already
 * carried.
 *
 * **The catalogue wins wherever it answers**, which is the barcode path's rule:
 * `draftFromLookup` takes the record whole and a scanned ISBN has nothing of its
 * own to keep. A file's metadata was written by whoever produced the file, and
 * the enrichment exists because that is often thin; a field it fills is
 * one the catalogue left empty, never one the catalogue spelled differently.
 * `identifiers` and `categories` are a file's alone, since no lookup answers
 * either, so they always survive.
 *
 * **`notFound` alone never falls back**: the catalogue did answer, and carrying
 * the file's `true` would put the confirm step into the editable form for a
 * record that was found.
 *
 * A total record, so a field added to `BookDraft` is a compile error until
 * somebody has said who wins it.
 */
const WHO_WINS: { readonly [Field in keyof BookDraft]-?: FieldSource } = {
  isbn: "catalogue first",
  title: "catalogue first",
  subtitle: "catalogue first",
  author: "catalogue first",
  publisher: "catalogue first",
  year: "catalogue first",
  description: "catalogue first",
  contents_note: "catalogue first",
  cover_url: "catalogue first",
  language: "catalogue first",
  page_count: "catalogue first",
  series_name: "catalogue first",
  series_index: "catalogue first",
  classifications: "catalogue first",
  suggested_tag_ids: "catalogue first",
  identifiers: "catalogue first",
  categories: "catalogue first",
  // The catalogue's record replaces the row's, so where it answered it is the
  // origin; a file's `file` survives only a lookup that named no catalogue.
  record_origin: "catalogue first",
  // Which typed catalogue answered belongs to that answer alone: a row of
  // its own never names one, and a key beside another origin files as null.
  record_typed_catalogue: "catalogue alone",
  // The queue's one edit is a subject dropped, and the file's subjects survive
  // the catalogue's record, so the change it records survives with them.
  record_modified_here: "catalogue first",
  // A catalogue never answers one, so the file's list always survives, and
  // `toScanRequest` drops it where the catalogue's line replaced the file's.
  authors: "catalogue first",
  notFound: "catalogue alone",
};

/** Nothing a member would read as a value: absent, blank, or an empty list. */
function isBlank(value: BookDraft[keyof BookDraft]): boolean {
  if (value === undefined || value === null || value === "") return true;
  // The only objects a draft holds are its lists, which the type narrows to.
  return typeof value === "object" && value.length === 0;
}

/**
 * Copy one field across where the catalogue left it blank, and say whether it
 * did.
 */
function fillBlank<Field extends keyof BookDraft>(
  into: BookDraft,
  from: BookDraft,
  field: Field,
): boolean {
  if (!isBlank(into[field]) || isBlank(from[field])) return false;
  into[field] = from[field];
  return true;
}

/**
 * The work facts a draft has no field for, which the scan page therefore never
 * flags. Typed as exactly that set, so a column renamed on one side only (a
 * `WorkFact` no draft field matches, or a draft field gaining the name) fails
 * the type check rather than silently never flagging. That holds only while
 * `WorkFact` stays a literal union and `BookDraft` has no index signature: a
 * widened `WorkFact` or an index signature on the draft makes `keyof BookDraft`
 * accept any spelling, and the drift goes silent.
 */
const NOT_ON_A_DRAFT: {
  readonly [Fact in Exclude<WorkFact, keyof BookDraft>]: true;
} = {
  // The scan page keeps no Google Books volume id.
  google_books_id: true,
};

function isDraftField(
  fact: WorkFact,
): fact is Extract<WorkFact, keyof BookDraft> {
  return !Object.hasOwn(NOT_ON_A_DRAFT, fact);
}

/**
 * The fields that describe the work, from the generated client rather than a
 * list here: `backend/book_columns.py` owns the partition, and the server sets
 * the same flag when an import fills one of these.
 */
const WORK_FACTS: ReadonlySet<keyof BookDraft> = new Set(
  Object.values(WorkFact).filter(isDraftField),
);

/**
 * A catalogue record for a row's ISBN, filled from what the row already said.
 *
 * **The rapid queue's ISBN lookup and nothing else.** A barcode's row has no
 * draft when its answer arrives, so this is `draftFromLookup` for it; a file
 * that stated its ISBN, or a name that carried one, keeps what the catalogue
 * did not answer. `WHO_WINS` is the rule per field.
 *
 * **A file's value filling a work fact makes the record changed here**, where
 * the catalogue named itself as the origin: the record filed is then the
 * catalogue's with part of its description from elsewhere. A fill beside the
 * description (identifiers, a cover, a classification) leaves it unflagged,
 * which is the server's rule too (`evidence.touched`).
 */
export function enrichedDraft(
  lookup: BookLookup,
  own: BookDraft | null,
): BookDraft {
  const enriched = draftFromLookup(lookup);
  if (own === null) return enriched;
  const catalogued = lookup.record_origin != null;
  for (const field of Object.keys(WHO_WINS) as (keyof BookDraft)[]) {
    if (WHO_WINS[field] !== "catalogue first") continue;
    const filled = fillBlank(enriched, own, field);
    if (filled && catalogued && WORK_FACTS.has(field)) {
      enriched.record_modified_here = true;
    }
  }
  return enriched;
}

/**
 * Words of four letters or more that say what kind of thing a book is
 * rather than which book, in the two languages this app speaks.
 *
 * Without them "Foundation: A Novel" and "Hyperion: A Novel" share a word.
 */
const GENERIC_WORDS = new Set([
  "novel",
  "roman",
  "edition",
  "ausgabe",
  "book",
  "buch",
  "volume",
  "band",
  "teil",
  "part",
  "werke",
  "trilogy",
  "saga",
]);

/**
 * The words of a title that say which book it is: four letters or more, not
 * generic, case and accents folded, and `ß` spelled `ss`, which NFKD leaves.
 *
 * **Four letters rather than a stop word list per language**: it drops the
 * articles and short function words of every language at once, so two titles
 * sharing only "the" do not agree. What it costs is a title made only of
 * short words, which cannot be judged, and `titlesCouldAgree` lets it through.
 */
function significantWords(title: string): Set<string> {
  return new Set(
    title
      .normalize("NFKD")
      .replace(/\p{M}/gu, "")
      .toLowerCase()
      .replaceAll("ß", "ss")
      .split(/[^\p{L}\p{N}]+/u)
      .filter((word) => word.length >= 4 && !GENERIC_WORDS.has(word)),
  );
}

/**
 * Whether a catalogue's title could name the book a file describes.
 *
 * **False only when both have a significant word and they share none**, which
 * is a record naming a different work: a stranger's ISBN, a publisher
 * template's, or an omnibus titled apart from the file. Its record would
 * otherwise replace the file's title in silence.
 *
 * **What it lets through, stated so nobody reads more into it:** any shared
 * significant word passes, so a subtitle or an edition passes, and so does
 * another volume of the same series ("Dune" against "Dune Messiah"), which
 * shares the series word. A hold on a title that is the same work in other
 * words ("1984" against "Nineteen Eighty Four") costs the member one press.
 */
export function titlesCouldAgree(record: string, own: string): boolean {
  const ours = significantWords(own);
  const theirs = significantWords(record);
  if (ours.size === 0 || theirs.size === 0) return true;
  return [...ours].some((word) => theirs.has(word));
}

export function blankDraft(isbn: string): BookDraft {
  return { isbn, title: "", suggested_tag_ids: [], notFound: true };
}

/**
 * Prefill the confirm step from a chosen search result.
 *
 * `notFound` is deliberately left off: the fields came from a real record, so
 * the summary view is right, and someone who wants to change one can still
 * edit it. The ISBN falls back to empty rather than being dropped, because a
 * book found by title genuinely may not have one, and the server treats a
 * blank ISBN as absent rather than invalid.
 *
 * **`categories` is the one field this deliberately does not carry**, where
 * `draftFromFile` does. `BookMatch.categories` is the column as it is stored,
 * one string joined on a separator, and splitting it back apart here would put
 * that separator rule in a second language, which `docs/data-model.md`,
 * `catalogue.py` and `schemas/book.py` each refuse in as many words. It is
 * written here because it used to be half of an excuse row in
 * `tests/pages/ScanPage/types.test.ts`, whose other half stopped being true
 * the day a reader started emitting a subject: deleting the row outright would
 * have dropped this refusal out of the tree with it.
 */
export function draftFromMatch(match: BookMatch): BookDraft {
  return {
    isbn: match.isbn13 ?? "",
    title: match.title ?? "",
    subtitle: match.subtitle,
    author: match.author,
    publisher: match.publisher,
    year: match.year,
    description: match.description,
    contents_note: match.contents_note,
    cover_url: match.cover_url,
    // Both sources carry these and the confirm step persists them, so dropping
    // them here would throw away a record already paid for.
    language: match.language,
    page_count: match.page_count,
    series_name: match.series_name,
    series_index: match.series_index,
    // Carried for the same reason, and it is the half of a catalogue heading
    // that survives a language: the confirm step posts these back and the
    // server writes a row each.
    classifications: match.classifications ?? [],
    suggested_tag_ids: match.suggested_tag_ids ?? [],
    record_origin: match.record_origin,
  };
}

/**
 * Labels a file may write that name a scheme this app stores.
 *
 * **Four spellings, closed, and every other label a real library carries is
 * refused.** The set is small because it was measured rather than reasoned
 * about: over 931 EPUBs of the household's own library, none unreadable, the
 * `opf:scheme` values are `uuid` in either case 79 times, `calibre` 51, the
 * four ISBN spellings 47 together, `MOBI-ASIN` 31, `ASIN` 4, `AMAZON` 4, `URI`
 * 4, `BARNESNOBLE` 2, `GOODREADS` 2, and two that are not scheme names at all.
 * **Three of those fifteen spellings are admitted and twelve are refused.**
 *
 * **`GOOGLE` is the fourth and occurs in none of the 931**, which is stated
 * because it is the one admission no count supports. It is admitted on the
 * mechanism rather than on a measurement: Calibre writes that type beside a
 * book, and a conversion carries a type into the package document, which is how
 * `GOODREADS` and `BARNESNOBLE` reached files whose producer has no such
 * notion.
 *
 * **`MOBI-ASIN` is admitted and judged by its value, which is a departure from
 * calibre's own default and not a correction of it.** Calibre refuses that type
 * unless asked, `use_mobi_asin` being `False`, with a help text warning that the
 * value may be another store's, and as a blanket rule over a whole field that
 * is right: the type names where a value was found, EXTH record 113, whose own
 * comment in calibre's reader says `ASIN or other id`. Measured over the same
 * library, the two halves separate by length: **16 values are a `B` followed by
 * nine alphanumerics and 15 are a uuid or hex string of 32 to 40 characters**,
 * which is the filler calibre mints into that record when a file has no ASIN.
 * A label cannot tell those apart and `stores.producedValue` can, so the row is
 * kept on the value and never on the label alone. Owner's decision, 2026-09-11.
 *
 * **What that buys and what it does not.** This library's filler is refused on
 * its length, and `lib/calibre.identifiersWithScheme` records the limit that
 * leaves: the shape cannot tell a ten character ASIN from a ten character
 * something else, which is why the decline there is on the type. So a filler
 * ten characters long would be kept, and that is the risk this admission
 * accepts rather than one it closes.
 *
 * **Why each of the refused spellings is refused**, stated here because a
 * refusal nobody wrote down is a gap somebody fills back in:
 *
 * - `uuid` in either case, `calibre` and `URI`. No reader here produces a value
 *   anything consumes, which is `BookIdentifierScheme`'s own gate on a member.
 *   The `calibre_uuid` scheme is not that: its value is read off `metadata.db`,
 *   where `books.uuid` is known to be the record's key, and a label a file
 *   wrote says only what its producer chose to call a value.
 * - The four ISBN spellings. An ISBN belongs in `instances.isbn`, and
 *   `opf.readIsbn` already puts it there having tested its check digit.
 * - `GOODREADS` and `BARNESNOBLE`, for the reason `goodreads` was refused a
 *   scheme member: nothing here reads one.
 * - `9781641701709` and `URN:ISBN/9781407061597`. **Two of the fifteen
 *   spellings a real library carries are an identifier in the slot where a
 *   scheme name goes**, which is the argument for admitting a closed set
 *   rather than parsing what is found.
 *
 * **EPUB 3 says this in a second vocabulary, and none of it lands here.** An
 * `identifier-type` refinement carries a number from ONIX code list 5, measured
 * over the same library as `15` 28 times, `22` 4 times and `uuid` 3 times. A
 * number names no store, so nothing here could tell which one a proprietary
 * code meant, and `opf.readIdentifiers` puts both spellings in one field, so
 * the closed set refuses the numbers without an arm of its own.
 *
 * **This vocabulary and `lib/calibre.CALIBRE_TYPES` differ in both directions,
 * deliberately, and the reason is the producer.** That rule admits a
 * marketplace suffix, `amazon_de` and its family, because the calibre plugin
 * writing that column was read and every such key holds an ASIN by
 * construction; no suffixed spelling occurs in the 931, so this one has no
 * population to admit it on. This rule admits `mobi-asin`, which that one
 * refuses on the type, because the value rule reaches a distinction a Calibre
 * type column cannot make on its own.
 */
const LABELS_OF_SCHEME: Record<StoreIdentifierScheme, readonly string[]> = {
  asin: ["asin", "amazon", "mobi-asin"],
  google_books: ["google"],
  // None, and the list above says why.
  calibre_uuid: [],
};

/**
 * The same, keyed the way a file is read: one lower cased label to one scheme.
 *
 * A `Map` rather than an object, so a file labelling itself `__proto__` or
 * `constructor` reaches no inherited member.
 */
const SCHEME_OF_LABEL = new Map<string, StoreIdentifierScheme>(
  Object.entries(LABELS_OF_SCHEME).flatMap(([scheme, labels]) =>
    labels.map((label) => [label, scheme as StoreIdentifierScheme] as const),
  ),
);

/**
 * The identifiers a picked file labelled with a scheme this app stores.
 *
 * **A name rule decides the scheme and a value rule decides whether the row is
 * kept**, which is `lib/calibre.identifiersWithScheme`'s shape and its reason: a
 * label is a claim a file makes, and a file is untrusted input. The name rule is
 * `LABELS_OF_SCHEME` above; the value rule is `stores.storeIdentifier`, beside
 * the scheme whose property it is.
 *
 * **The label is trimmed and the value is not.** `opf.ts` reads `opf:scheme`
 * with `getAttribute`, which trims nothing, while its EPUB 3 route and every
 * other reader in the family hand over a label that is already trimmed; the
 * value needs no trim because the value rule refuses whitespace outright.
 * Lower cased for the reason calibre's own readers lower case a type: the
 * spelling is whatever a producer felt like, and this library holds `ASIN`
 * beside `isbn`.
 *
 * **One entry a matching label, folded and capped nowhere here.**
 * `lib/bookRequest.boundIdentifiers` is where a repeat of one scheme
 * and value becomes one row and where the request's ceiling of eight is, and
 * the two belong together: the ceiling truncates, so a repeat left standing
 * would spend a slot. Two labels naming **different** values stay two rows,
 * which is what `models.BookIdentifier` says two rows are for.
 *
 * **A file carrying no label this admits yields an empty list and never a
 * missing book.** That is `lib/bookBounds.ts`' rule on a field it does not
 * cover, and it is the ordinary outcome. Across the 931 files measured the
 * admitted labels occur 39 times, of which the value rule keeps 24.
 */
export function identifiersFromFile(
  identifiers: readonly FileIdentifier[],
): StoreIdentifier[] {
  const kept: StoreIdentifier[] = [];
  for (const identifier of identifiers) {
    if (identifier.scheme === null) continue;
    const scheme = SCHEME_OF_LABEL.get(identifier.scheme.trim().toLowerCase());
    if (scheme === undefined) continue;
    const row = storeIdentifier(scheme, identifier.value);
    if (row === null) continue;
    kept.push(row);
  }
  return kept;
}

/**
 * The confirm step, prefilled from a file the member picked.
 *
 * A sibling of `draftFromLookup` and `draftFromMatch` rather than a branch of
 * either, and it lives here for the reason those do: this module is where what
 * the app holds becomes what the request carries. **Every value is bounded on
 * the way through**, because the file is untrusted input and the alternative is
 * a 422 on the member's own batch rather than a book with one field missing.
 * `lib/bookBounds.ts` carries that rule and the reason for the cut or drop
 * split.
 *
 * **Most of those values are not this flow's to bound**, and
 * `lib/bookRequest.boundRecord` is where a `SourceRecord` becomes them: a
 * store's import and a Calibre library's pass through the same door, so the
 * mapping from what a source said to what the request calls it is one
 * expression rather than three. `subtitle` is bounded here because only a file
 * states one.
 *
 * **What this path does not hand the door is the missing title.** A blank one
 * is `""` here and is `null` for both imports, and the difference is who is
 * watching: the member is on this screen and can type a title, where an import
 * of nine hundred books has to report the row instead. `BookLookup` requires
 * both `title` and `isbn` as strings, which is what the two fallbacks are.
 *
 * **The identifiers a file labelled `ASIN`, `AMAZON` or `GOOGLE` are sent, and
 * every other label is refused.** `identifiersFromFile` is that rule and says
 * what each refusal was measured against; `boundIdentifiers` is the same door
 * the store import passes through, so what may cross the wire is one rule
 * rather than a second copy of four.
 *
 * **Four of the five readers can still produce nothing this admits**, and that
 * is a property of the code rather than of a corpus. Three write `ISBN` and
 * `cbz.ts` writes `GTIN`, a barcode that is an ISBN on a collected volume and a
 * product code on an issue; `BookIdentifierScheme` has a member for neither, an
 * ISBN being the thing that enum exists to keep out of itself. **The fifth is
 * `opf.ts`, which repeats whatever label the file wrote**, so the whole of this
 * flow's yield is what an EPUB says about itself.
 *
 * `tests/lib/fileReaders.test.ts` fails if a reader starts writing a scheme
 * this app stores instead of repeating the file's own label, which is what
 * stops a reader inventing a row out of a record that names a different fact.
 *
 * `notFound` is set, which is what puts the confirm step into editable fields:
 * no catalogue was asked, so what is on screen is the file's own claim and the
 * member is the one who can correct it.
 *
 * **No cover, and that is scope rather than a rule.** An EPUB carries a cover
 * image inside the archive, and an image is not the book: `POST
 * /api/books/{id}/cover` already takes one. Lifting it out is a second entry
 * read with its own bounds and a second request per book, and whether an import
 * should make them is a decision about the import flow rather than about this
 * reader.
 */
export function draftFromFile(record: FileMetadata): BookDraft {
  const bound = boundRecord(record);
  return {
    ...bound,
    isbn: bound.isbn ?? "",
    title: bound.title ?? "",
    subtitle: boundText("subtitle", record.subtitle),
    // The file names neither, and an empty list is what the confirm step and
    // the batch both already handle.
    classifications: [],
    suggested_tag_ids: [],
    // **Always set, never conditionally**, which is the shape
    // `classifications` above already has: a send conditioned on a field being
    // non empty is invisible to a guard reading key names off one fixture, and
    // that guard's own docstring records both halves of such a condition going
    // green.
    categories: boundCategories(record.categories),
    // **Two rules and not one**, the same pair the Calibre import builds with:
    // which scheme a label names is this flow's decision and what may cross the
    // wire is one door both flows pass.
    identifiers: boundIdentifiers(identifiersFromFile(record.identifiers)),
    record_origin: RecordOrigin.file,
    notFound: true,
  };
}

/**
 * The confirm step, prefilled from one book of a Calibre library's index.
 *
 * `draftFromFile`'s sibling for a library folder picked on the scan page, and
 * built from the same two rules the Settings import's `toBookCreate` uses:
 * `boundRecord` for what every source states, and
 * `calibre.identifiersOf` for which identifiers reach the endpoint.
 * So a library read through either door files the same book.
 *
 * No subtitle and no subjects, because the index is not read for either.
 */
export function draftFromCalibre(book: CalibreBook): BookDraft {
  const bound = boundRecord(book);
  return {
    ...bound,
    isbn: bound.isbn ?? "",
    title: bound.title ?? "",
    classifications: [],
    suggested_tag_ids: [],
    identifiers: boundIdentifiers(identifiersOf(book)),
    record_origin: RecordOrigin.calibre_import,
    notFound: true,
  };
}

/**
 * The confirm step, prefilled from what a file's **name** said.
 *
 * The third sibling of `draftFromLookup` and `draftFromMatch`, and it is here
 * for the reason the other two are: this module is where what the app holds
 * becomes what the request carries. Every value is bounded on the way through
 * for the reason `draftFromFile` states, and more so: a name is somebody else's
 * text with no producer at all behind it.
 *
 * **A name answers four of the minimum field set and the exclusion is the
 * point**: title, author, ISBN and year, and never publisher, language, series,
 * description or page count. That is what the catalogue lookup is for, and what
 * a member sees when the catalogue answers nothing is a row that says only what
 * the name said.
 *
 * `notFound` is set, so the confirm step shows editable fields: no catalogue has
 * been asked yet, and the member is the one who can correct a name.
 */
export function draftFromName(clues: NameClues): BookDraft {
  return {
    isbn: boundText("isbn", clues.isbn) ?? "",
    title: boundText("title", clues.title) ?? "",
    author: boundText("author", clues.author),
    year: boundNumber("year", clues.year),
    // A name names neither, and an empty list is what the confirm step and the
    // batch both already handle.
    classifications: [],
    suggested_tag_ids: [],
    record_origin: RecordOrigin.file,
    notFound: true,
  };
}

/**
 * The confirm step, prefilled from **several files that are one audiobook**.
 *
 * The fourth sibling of `draftFromLookup`, and the only one whose input is more
 * than one file: an audiobook is usually a folder of chapters, and
 * `lib/audiobookGroups.ts` holds the rule that decided which ones.
 *
 * **The album is the title and the artists are the authors**, which is what the
 * corpus says and is also why this is a function rather than a spread: the
 * mapping is a claim about real files and it belongs beside the other three.
 *
 * **Every distinct artist, joined**, because a collection is one audiobook by
 * ten writers and taking the first would file nine of them under the wrong one.
 * `creditLine` cuts the line at what `BookCreate.author` holds.
 *
 * **`null` when the files named no book**, and the caller then derives the same
 * draft from the folder's name instead. Returning a blank title here would be a
 * row the API refuses in the middle of somebody's batch.
 *
 * **No year**, and it is the one omission worth naming here as well as at the
 * reader: an audiobook's date tag is the year of the recording, not of the
 * book. `lib/audiobook.ts` carries the measurement.
 */
export function draftFromAudiobook(group: AudiobookGroup): BookDraft | null {
  const title = boundText("title", group.album ?? group.title);
  if (title === null) return null;
  return {
    isbn: "",
    title,
    // No `authors` beside it: an artist tag is one string a tagger wrote, and
    // may name several people.
    author: creditLine(group.authors),
    classifications: [],
    suggested_tag_ids: [],
    record_origin: RecordOrigin.file,
    notFound: true,
  };
}
