/** Tests for src/lib/legalText.ts: a legal page's text read into blocks, and where each page's link goes. */

import { describe, expect, it } from "vitest";

import {
  inlinesOf,
  legalBlocks,
  legalKindOf,
  legalTargetOf,
  safeHref,
} from "../../src/lib/legalText";

describe("legalBlocks", () => {
  it("reads a heading, a paragraph and a list, a blank line closing each", () => {
    expect(legalBlocks("# Imprint\n\nTown Library\n\n- one\n- two")).toEqual([
      {
        kind: "heading",
        level: 2,
        inlines: [{ kind: "text", text: "Imprint" }],
      },
      { kind: "paragraph", lines: [[{ kind: "text", text: "Town Library" }]] },
      {
        kind: "list",
        items: [
          [{ kind: "text", text: "one" }],
          [{ kind: "text", text: "two" }],
        ],
      },
    ]);
  });

  it("keeps each line of a paragraph, as an address is written", () => {
    const [block] = legalBlocks("Main Street 1\n12345 Town");
    expect(block).toEqual({
      kind: "paragraph",
      lines: [
        [{ kind: "text", text: "Main Street 1" }],
        [{ kind: "text", text: "12345 Town" }],
      ],
    });
  });

  it("reads a deeper heading as the third level", () => {
    expect(legalBlocks("### Data kept")[0]).toMatchObject({ level: 3 });
  });

  it("reads plain text with no markdown as one paragraph", () => {
    expect(legalBlocks("Nothing special here.")).toHaveLength(1);
  });
});

describe("inlinesOf", () => {
  it("reads bold and a link between text", () => {
    expect(inlinesOf("a **b** [c](https://x.example) d")).toEqual([
      { kind: "text", text: "a " },
      { kind: "strong", text: "b" },
      { kind: "text", text: " " },
      { kind: "link", text: "c", href: "https://x.example" },
      { kind: "text", text: " d" },
    ]);
  });

  it("keeps a script link as its characters", () => {
    expect(inlinesOf("[x](javascript:alert(1))")).toEqual([
      { kind: "text", text: "[x](javascript:alert(1)" },
      { kind: "text", text: ")" },
    ]);
  });

  it("reads a long line of unclosed brackets in linear time", () => {
    // Read quadratically, lines half this long took 3.5 s on a suite node, so
    // these take four times that; read linearly the whole file took 15 ms.
    // The bound sits an order of magnitude from each, so a starved node
    // stays green and a quadratic read stays red.
    const lines = ["[".repeat(100_000), "[x](".repeat(25_000)];
    const started = performance.now();
    for (const line of lines) inlinesOf(line);
    expect(performance.now() - started).toBeLessThan(1000);
  });

  it("reads a heading or item mark before a long space run in linear time", () => {
    // A `\r` after the run, then words, then another: no heading or item, as
    // before. Sized as the test above: the same run, read quadratically, took
    // seconds against the bound, while read linearly it takes milliseconds.
    const run = " ".repeat(100_000);
    const lines = [`#${run}\rx\ry`, `-${run}\rx\ry`];
    const started = performance.now();
    const blocks = lines.map((line) => legalBlocks(line));
    expect(performance.now() - started).toBeLessThan(1000);
    expect(blocks).toEqual(
      lines.map((line) => [
        { kind: "paragraph", lines: [[{ kind: "text", text: line }]] },
      ]),
    );
  });

  it("leaves markup as text", () => {
    expect(inlinesOf("<script>x</script>")).toEqual([
      { kind: "text", text: "<script>x</script>" },
    ]);
  });
});

describe("safeHref", () => {
  it.each(["https://a.example", "http://a.example", "mailto:a@b.example"])(
    "keeps %s",
    (href) => expect(safeHref(href)).toBe(href),
  );

  it.each(["javascript:alert(1)", "data:text/html,x", "/relative", ""])(
    "refuses %s",
    (href) => expect(safeHref(href)).toBeNull(),
  );
});

describe("legalTargetOf", () => {
  it("goes to the link where both are given", () => {
    expect(
      legalTargetOf({ text: "here", link: "https://a.example/imprint" }),
    ).toEqual({ external: "https://a.example/imprint" });
  });

  it("goes to the page here where there is only a text", () => {
    expect(legalTargetOf({ text: "here", link: "" })).toEqual({ here: true });
  });

  it("hides a page with neither", () => {
    expect(legalTargetOf({ text: "", link: "" })).toBeNull();
    expect(legalTargetOf(undefined)).toBeNull();
  });

  it("ignores a stored link that is not a web address", () => {
    expect(legalTargetOf({ text: "", link: "javascript:x" })).toBeNull();
  });
});

describe("legalKindOf", () => {
  it("names a legal page by its path segment and nothing else", () => {
    expect(legalKindOf("privacy")).toBe("privacy");
    expect(legalKindOf("terms")).toBeNull();
    expect(legalKindOf(undefined)).toBeNull();
  });
});
