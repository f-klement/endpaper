/** Tests for src/lib/csv.ts: a table as CSV a spreadsheet opens as it is. */

import { describe, expect, it } from "vitest";

import { BOM, toCsv } from "../../src/lib/csv";

describe("toCsv", () => {
  it("leads with a byte order mark and ends each row with CRLF", () => {
    expect(toCsv([["a", "b"]], "en")).toBe(`${BOM}a,b\r\n`);
  });

  it("writes semicolons and a decimal comma in German", () => {
    expect(toCsv([["Titel", 1.5]], "de")).toBe(`${BOM}Titel;1,5\r\n`);
  });

  it("writes a number with no grouping", () => {
    expect(toCsv([[12345]], "en")).toBe(`${BOM}12345\r\n`);
  });

  it("writes an empty cell for nothing", () => {
    expect(toCsv([["a", null, "b"]], "en")).toBe(`${BOM}a,,b\r\n`);
  });

  it("quotes a cell holding the separator and doubles its quotes", () => {
    expect(toCsv([['Say "hi", then go']], "en")).toBe(
      `${BOM}"Say ""hi"", then go"\r\n`,
    );
  });

  it("quotes a cell holding a line break", () => {
    expect(toCsv([["one\ntwo"]], "en")).toBe(`${BOM}"one\ntwo"\r\n`);
  });

  it.each(["=SUM(A1)", "+1", "-1", "@cmd"])(
    "makes %s inert so a spreadsheet does not run it",
    (text) => {
      expect(toCsv([[text]], "en")).toBe(`${BOM}'${text}\r\n`);
    },
  );

  it("leaves a negative number a number", () => {
    expect(toCsv([[-2]], "en")).toBe(`${BOM}-2\r\n`);
  });
});
