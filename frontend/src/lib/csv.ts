/**
 * A table as CSV that a spreadsheet opens as it is, in the reader's locale.
 *
 * **A locale writing a decimal comma gets semicolons**, since a comma would
 * split every number in two; that is what Excel in German opens. A byte order
 * mark leads, or Excel reads UTF 8 as the machine's old code page.
 */

/**
 * The byte order mark, spelled by its code point: the formatter writes a
 * `\u` escape of it as the bare character, which no reader can see.
 */
export const BOM = String.fromCharCode(0xfeff);

/** One cell: text, a number written in the locale, or empty. */
export type CsvCell = string | number | null;

/**
 * Characters a spreadsheet reads at the start of a cell as a formula. A
 * title such as `=HYPERLINK(...)` typed into the catalogue would otherwise
 * run when the librarian opens the file.
 */
const FORMULA_LEADS = new Set(["=", "+", "-", "@", "\t", "\r"]);

/** The decimal separator the locale writes: `.` or `,`. */
function decimalOf(locale: string): string {
  const parts = new Intl.NumberFormat(locale).formatToParts(1.5);
  return parts.find((part) => part.type === "decimal")?.value ?? ".";
}

/** A text cell, made inert where it would read as a formula, then quoted where it must be. */
function textCell(text: string, separator: string): string {
  const inert = FORMULA_LEADS.has(text.charAt(0)) ? `'${text}` : text;
  const quoted =
    inert.includes(separator) ||
    inert.includes('"') ||
    inert.includes("\n") ||
    inert.includes("\r");
  return quoted ? `"${inert.replaceAll('"', '""')}"` : inert;
}

/** The rows as one CSV text, the header first, with the byte order mark. */
export function toCsv(rows: CsvCell[][], locale: string): string {
  const decimal = decimalOf(locale);
  const separator = decimal === "," ? ";" : ",";
  const number = new Intl.NumberFormat(locale, {
    useGrouping: false,
    maximumFractionDigits: 20,
  });
  const cell = (value: CsvCell): string => {
    if (value === null) return "";
    if (typeof value === "number") return number.format(value);
    return textCell(value, separator);
  };
  const lines = rows.map((row) => row.map(cell).join(separator));
  return `${BOM}${lines.join("\r\n")}\r\n`;
}
