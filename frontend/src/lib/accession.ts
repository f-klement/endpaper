/**
 * The accession number: the code on a copy's label, and its rules.
 *
 * Mirrors `backend/accession.py`, which says why the code has the shape it has:
 * nine ASCII digits, a lead `2`, the zero padded row id, a Damm check digit;
 * and the issued library card's, eleven digits with a lead `4`.
 * Duplicated rather than asked of the server for the ISBN's reason: a scanner
 * decides within a frame what it just read. `conformance/cases/accession.json`
 * pins the two to the same answers, so this module exports the shared surface
 * and nothing else (`tests/conformance/accession.test.ts` refuses a function
 * it does not wire).
 */
import { normalise, parseIsbn } from "./isbn";

const LEAD = "2";
const SERIAL_DIGITS = 7;
const MAX_SERIAL = 10 ** SERIAL_DIGITS - 1;
/** An issued library card: lead `4`, nine random digits, a Damm check digit. */
const CARD_LEAD = "4";
const CARD_SERIAL_DIGITS = 9;

/** Damm's quasigroup of order 10: the table every published implementation uses. */
const DAMM: readonly (readonly number[])[] = [
  [0, 3, 1, 7, 5, 9, 8, 6, 4, 2],
  [7, 0, 9, 2, 1, 5, 4, 8, 6, 3],
  [4, 2, 0, 6, 8, 7, 1, 3, 5, 9],
  [1, 7, 5, 0, 9, 8, 3, 4, 2, 6],
  [6, 1, 2, 3, 0, 4, 5, 9, 7, 8],
  [3, 6, 7, 4, 2, 0, 9, 5, 8, 1],
  [5, 8, 6, 9, 7, 2, 0, 1, 3, 4],
  [8, 9, 4, 5, 3, 6, 2, 0, 1, 7],
  [9, 4, 3, 8, 6, 1, 7, 2, 0, 5],
  [2, 5, 8, 1, 4, 3, 6, 7, 9, 0],
];

/** `[0-9]`, never `\d`: the backend's `re.ASCII` and this agree only so. */
const SHAPE = new RegExp(`^${LEAD}[0-9]{${SERIAL_DIGITS + 1}}$`);
/** The card's shape, private: `classify` and `isMistypedCard` read a card here. */
const CARD_SHAPE = new RegExp(`^${CARD_LEAD}[0-9]{${CARD_SERIAL_DIGITS + 1}}$`);

/** What a scanned or typed string is, before any lookup. */
export type Reading = "accession" | "isbn" | "card" | "unreadable";

/** The last code unit `classify` drops: ASCII space, after every C0 control. */
const WEDGE_NOISE_MAX = 0x20;

/**
 * `text` without ASCII space or any C0 control at either end.
 *
 * Pinned rather than `trim()`, whose set is not Python's `strip()`: `trim()`
 * keeps U+001C to U+001F and drops U+FEFF. A keyboard wedge sends U+001D for a
 * Code 128 FNC1, and `backend/accession.py` drops this same set.
 */
function withoutWedgeNoise(text: string): string {
  let start = 0;
  let end = text.length;
  while (start < end && text.charCodeAt(start) <= WEDGE_NOISE_MAX) start++;
  while (end > start && text.charCodeAt(end - 1) <= WEDGE_NOISE_MAX) end--;
  return text.slice(start, end);
}

function damm(digits: string): number {
  let interim = 0;
  for (const digit of digits) {
    interim = DAMM[interim]![Number(digit)]!;
  }
  return interim;
}

/**
 * The accession number of the Book with this id.
 *
 * Throws past the largest serial rather than widening: a tenth digit would make
 * the code an ISBN-10's length, the one property the shape exists for.
 */
export function mint(bookId: number): string {
  if (!Number.isInteger(bookId) || bookId < 1 || bookId > MAX_SERIAL) {
    throw new RangeError(
      `${bookId} is outside the range an accession number can carry`,
    );
  }
  const body = LEAD + String(bookId).padStart(SERIAL_DIGITS, "0");
  return body + String(damm(body));
}

/** Whether `text` is, exactly, a minted accession number with a sound check digit. */
export function isAccession(text: string): boolean {
  return SHAPE.test(text) && damm(text) === 0;
}

/**
 * What a scanned or typed string names: a copy, a book by ISBN, a library
 * card, or nothing.
 *
 * ASCII space and C0 controls are dropped from either end, since a keyboard
 * wedge ends its digits with a newline and may open them with a group
 * separator; nothing inside is.
 */
export function classify(text: string): Reading {
  const stripped = withoutWedgeNoise(text);
  if (isAccession(stripped)) return "accession";
  if (CARD_SHAPE.test(stripped) && damm(stripped) === 0) return "card";
  if (parseIsbn(stripped) !== null) return "isbn";
  return "unreadable";
}

/** A code a person types: `TYPED_CODE_PATTERN` in `backend/accession.py`. */
const TYPED_SHAPE = /^[0-9A-Za-z]+(?:[./-][0-9A-Za-z]+)*$/;
/** The widest existing number a copy carries. */
const EXISTING_NUMBER_MAX = 32;

/**
 * `text` as a copy's existing number is stored and looked up, upper cased
 * without the wedge's noise, or null where no copy can carry it: a space
 * inside, a character the shape refuses, or wider than the column.
 */
export function typedCode(text: string): string | null {
  const stripped = withoutWedgeNoise(text);
  if (stripped.length > EXISTING_NUMBER_MAX || !TYPED_SHAPE.test(stripped))
    return null;
  return stripped.toUpperCase();
}

/** An ISBN's shape whatever its check, read after `normalise`: `_ISBN_SHAPE` in the backend. */
const ISBN_SHAPE = /^(?:[0-9]{9}[0-9X]|97[89][0-9]{10})$/;

/**
 * `text` as `typedCode` spells it, or null where no copy may carry it as its
 * existing number: also wherever it has a label's, a card's or an ISBN's
 * shape, whatever its check digit. `existing_number` in the backend, the one
 * rule the write refuses by and a scan reads by, so a misread code is
 * unreadable rather than looked up.
 */
export function existingNumber(text: string): string | null {
  const typed = typedCode(text);
  if (typed === null) return null;
  const misread =
    SHAPE.test(typed) ||
    CARD_SHAPE.test(typed) ||
    ISBN_SHAPE.test(normalise(typed));
  return misread ? null : typed;
}

/**
 * Whether `text` has an issued card's shape and an unsound check digit:
 * `is_mistyped_card` in the backend. **The minted shape alone** (Q290), so a
 * legacy number is never refused here (Q159).
 */
export function isMistypedCard(text: string): boolean {
  const stripped = withoutWedgeNoise(text);
  return CARD_SHAPE.test(stripped) && damm(stripped) !== 0;
}
