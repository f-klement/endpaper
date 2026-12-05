/**
 * Prices, which the API counts in minor units and people write with a decimal
 * point.
 *
 * The API stores an integer number of cents rather than a decimal, because
 * SQLite has no decimal type and a float round-trips 12.99 back as
 * 12.989999999999999. Somebody typing a price still writes "12.99", so the
 * conversion has to live somewhere, and one module is better than every form
 * that touches a price.
 */

import type { Locale } from "../api/generated/model";

/** Cents as a plain decimal string, or empty when there is no price. */
export function formatMinor(minor: number | null | undefined): string {
  if (minor === null || minor === undefined) return "";
  return (minor / 100).toFixed(2);
}

/**
 * A typed price as cents, `null` when cleared, `undefined` when unusable.
 *
 * The three-way answer is the point. An empty field means "no price" and must
 * clear the stored one; "12,99" with a comma is what a German keyboard
 * produces and is the same number; anything else is a typo and must not be
 * silently stored as zero.
 */
export function parseMinor(raw: string): number | null | undefined {
  const trimmed = raw.trim();
  if (!trimmed) return null;

  // A comma is a decimal separator in every language this app speaks.
  const normalised = trimmed.replace(",", ".");
  if (!/^\d+(\.\d{0,2})?$/.test(normalised)) return undefined;

  // Rounded rather than truncated, and computed on the string's own digits:
  // `Math.round(12.99 * 100)` is 1299 here but the same pattern is what makes
  // 8.29 come out as 828 in other currencies' worth of cases.
  return Math.round(Number(normalised) * 100);
}

/**
 * A stored total in its currency, spelled for the reader's locale.
 *
 * `minor` is hundredths whatever the currency, because that is what
 * `parseMinor` stores for every code. `Intl` then applies the currency's own
 * exponent, so yen show no decimals. The code is shown rather than a symbol:
 * `$` alone does not say which dollar.
 *
 * The stored code is any three characters and `Intl` throws on one that is
 * not three letters, so that case falls back to the plain amount and the code
 * as written, rather than losing the total.
 */
export function formatTotal(
  minor: number,
  currency: string,
  locale: Locale,
): string {
  try {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      currencyDisplay: "code",
    }).format(minor / 100);
  } catch {
    return `${formatMinor(minor)} ${currency}`;
  }
}

/**
 * A fee in its currency for the reader's locale, at the currency's own number
 * of decimals.
 *
 * **Fees are not prices.** A price above is always hundredths; a fee is in the
 * library currency's minor units, and `exponent` is how many of them make one
 * unit, as the server sends it beside the code (`currency_exponent`). So 150
 * is 1.50 EUR and 150 JPY alike, and nothing here holds a table of its own
 * that could disagree with the server's. Where no exponent is known, as for a
 * receipt in a currency the library has since left, `Intl`'s own for the code
 * stands in.
 *
 * The code is shown rather than a symbol, as for a total. A code `Intl` will
 * not take falls back to the plain amount and the code as written.
 */
export function formatFee(
  minor: number,
  currency: string,
  exponent: number | null,
  locale: Locale,
): string {
  const digits = exponent ?? intlExponent(currency);
  const units = minor / 10 ** digits;
  try {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      currencyDisplay: "code",
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(units);
  } catch {
    return `${units.toFixed(digits)} ${currency}`;
  }
}

/** The fraction digits `Intl` gives a code, or two where it knows none. */
function intlExponent(currency: string): number {
  try {
    return (
      new Intl.NumberFormat("en", {
        style: "currency",
        currency,
      }).resolvedOptions().maximumFractionDigits ?? 2
    );
  } catch {
    return 2;
  }
}

/**
 * The library currency's exponent as the fee helpers may be handed it, or
 * `null` for none.
 *
 * **Read through this, never raw.** The server stores 0 to 3
 * (`money.EXPONENT_MAX`), but its schema bounds nothing, and every helper
 * here pads or formats to the exponent: a negative one throws in `toFixed`,
 * and a huge one pads a string until the tab runs out of memory. One outside
 * the range is treated as no currency, so the screen asks for one.
 */
export function feeExponent(exponent: number | null): number | null {
  if (exponent === null || !Number.isInteger(exponent)) return null;
  return exponent >= 0 && exponent <= FEE_EXPONENT_MAX ? exponent : null;
}

/** `money.EXPONENT_MAX` on the server. */
const FEE_EXPONENT_MAX = 3;

/** The character this locale writes between units and their fraction. */
export function decimalSeparator(locale: Locale): string {
  const part = new Intl.NumberFormat(locale)
    .formatToParts(1.5)
    .find((each) => each.type === "decimal");
  return part?.value ?? ".";
}

/**
 * A stored fee as an input box holds it, for editing: digits and the locale's
 * own separator, no grouping and no code, so `parseFee` reads it back as the
 * same number. Empty for none.
 */
export function feeForInput(
  minor: number | null | undefined,
  exponent: number,
  locale: Locale,
): string {
  if (minor === null || minor === undefined) return "";
  const digits = String(minor).padStart(exponent + 1, "0");
  if (exponent === 0) return digits;
  const cut = digits.length - exponent;
  return `${digits.slice(0, cut)}${decimalSeparator(locale)}${digits.slice(cut)}`;
}

/**
 * A typed fee in minor units: `null` for an empty box, `undefined` for what
 * cannot be read as one.
 *
 * **The locale's separator alone, and never rounded.** "1,50" is 150 in
 * German; in English the comma is a thousands mark, so reading it as a
 * decimal would turn a typed 1,500 into 150, and it is refused instead. A
 * fraction longer than the currency has (`1.005` EUR, `1.5` JPY) is refused
 * rather than rounded, so what the admin saw is what the server stores, as
 * the server refuses it too. The digits are joined as a string, never
 * multiplied as a float, which is how 8.29 would become 828.
 */
export function parseFee(
  raw: string,
  exponent: number,
  locale: Locale,
): number | null | undefined {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const [units = "", fraction = "", ...rest] = trimmed.split(
    decimalSeparator(locale),
  );
  if (rest.length > 0 || !/^\d+$/.test(units) || !/^\d*$/.test(fraction)) {
    return undefined;
  }
  if (fraction.length > exponent) return undefined;
  const minor = Number(units + fraction.padEnd(exponent, "0"));
  return Number.isSafeInteger(minor) ? minor : undefined;
}
