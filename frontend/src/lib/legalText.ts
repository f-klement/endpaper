/**
 * A legal page's text as blocks to draw: the small part of markdown an
 * imprint or a privacy notice needs, and plain text read the same way.
 *
 * **Parsed into data, never into HTML.** The text is an admin's and is drawn
 * to strangers, so nothing here builds markup: a `<script>` in it reaches the
 * page as the characters `<script>`, because React escapes every string it
 * draws. A link is kept only for `http:`, `https:` and `mailto:`, so a
 * `javascript:` one is drawn as its words.
 *
 * What is read: `#` headings, `-` or `*` list items, a blank line between
 * paragraphs, a line break kept inside one (an address is a paragraph),
 * `**bold**` and `[words](address)`. Everything else is text.
 */

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "strong"; text: string }
  | { kind: "link"; text: string; href: string };

export type LegalBlock =
  | { kind: "heading"; level: 2 | 3; inlines: Inline[] }
  | Paragraph
  | List;

interface Paragraph {
  kind: "paragraph";
  lines: Inline[][];
}

interface List {
  kind: "list";
  items: Inline[][];
}

/**
 * A heading, and a list item. **The words open on a non space**: with `(.*)`
 * there, a line whose spaces a `\r` or a U+2028 follows (each white space,
 * and neither crossed by `.`) gives back its spaces one at a time, each a scan
 * to the line's end, which is quadratic. With `\S` a given back space fails at
 * once, and the words read are the same.
 */
const HEADING = /^(#{1,6})\s+(\S.*)?$/;
const ITEM = /^[-*]\s+(\S.*)?$/;
/**
 * Bold, or a link. **Neither run of a link crosses a bracket**: without that a
 * line of many `[` with no `]` costs each `[` a scan to the line's end, which
 * is quadratic, and 50,000 characters freeze every visitor's tab. Stopped at
 * the next `[`, the scans from each `[` cover disjoint stretches, so a line is
 * read in linear time. The price is a link whose words or address hold a
 * bracket, which is read as text.
 */
const INLINE = /\*\*(.+?)\*\*|\[([^[\]]+)\]\(([^)[\]\s]+)\)/g;
const SAFE_SCHEMES = new Set(["http:", "https:", "mailto:"]);

/** `href` when it is an absolute address of a scheme a stranger may follow, or null. */
export function safeHref(href: string): string | null {
  try {
    return SAFE_SCHEMES.has(new URL(href).protocol) ? href : null;
  } catch {
    return null;
  }
}

/** One line's runs of text, bold and links. */
export function inlinesOf(line: string): Inline[] {
  const runs: Inline[] = [];
  let at = 0;
  for (const match of line.matchAll(INLINE)) {
    if (match.index > at) {
      runs.push({ kind: "text", text: line.slice(at, match.index) });
    }
    runs.push(inlineOf(match));
    at = match.index + match[0].length;
  }
  if (at < line.length) runs.push({ kind: "text", text: line.slice(at) });
  return runs;
}

function inlineOf(match: RegExpExecArray): Inline {
  // Either the bold group matched or the link's two did: the pattern's
  // alternatives leave the other undefined.
  const [whole, bold, words = "", href = ""] = match;
  if (bold !== undefined) return { kind: "strong", text: bold };
  const safe = safeHref(href);
  return safe === null
    ? { kind: "text", text: whole }
    : { kind: "link", text: words, href: safe };
}

/** The text's blocks, in order. */
export function legalBlocks(text: string): LegalBlock[] {
  const blocks: LegalBlock[] = [];
  let open: LegalBlock | null = null;
  for (const line of text.split("\n")) {
    open = addLine(blocks, open, line.trimEnd());
  }
  return blocks;
}

/**
 * Add one line to `blocks`, and answer the block the next line may join: null
 * after a blank line or a heading, which close whatever was open.
 */
function addLine(
  blocks: LegalBlock[],
  open: LegalBlock | null,
  line: string,
): LegalBlock | null {
  if (line.trim() === "") return null;
  const heading = HEADING.exec(line);
  if (heading) {
    blocks.push(headingOf(heading));
    return null;
  }
  const item = ITEM.exec(line);
  return item
    ? joinList(blocks, open, item[1] ?? "")
    : joinParagraph(blocks, open, line);
}

function headingOf([, marks = "", words = ""]: RegExpExecArray): LegalBlock {
  return {
    kind: "heading",
    level: marks.length === 1 ? 2 : 3,
    inlines: inlinesOf(words),
  };
}

function joinList(
  blocks: LegalBlock[],
  open: LegalBlock | null,
  words: string,
): LegalBlock {
  const list =
    open?.kind === "list"
      ? open
      : pushed<List>(blocks, { kind: "list", items: [] });
  list.items.push(inlinesOf(words));
  return list;
}

function joinParagraph(
  blocks: LegalBlock[],
  open: LegalBlock | null,
  line: string,
): LegalBlock {
  const paragraph =
    open?.kind === "paragraph"
      ? open
      : pushed<Paragraph>(blocks, { kind: "paragraph", lines: [] });
  paragraph.lines.push(inlinesOf(line));
  return paragraph;
}

function pushed<T extends LegalBlock>(blocks: LegalBlock[], block: T): T {
  blocks.push(block);
  return block;
}

/** The three legal pages, in the order a footer lists them. */
export const LEGAL_KINDS = ["imprint", "privacy", "accessibility"] as const;
export type LegalKind = (typeof LEGAL_KINDS)[number];

/** Where a legal page is drawn here. */
export const LEGAL_PATH = "/legal";

export function legalPathOf(kind: LegalKind): string {
  return `${LEGAL_PATH}/${kind}`;
}

/** `segment` when it names a legal page, or null. */
export function legalKindOf(segment: string | undefined): LegalKind | null {
  return LEGAL_KINDS.find((kind) => kind === segment) ?? null;
}

/**
 * Where a link to one page goes: the address the library hosts it at, which
 * wins over a text here since the library keeps that copy current; the page
 * here; or null where the admin gave neither, which hides the link.
 */
export type LegalTarget = { external: string } | { here: true } | null;

export function legalTargetOf(
  page: { text?: string; link?: string } | undefined,
): LegalTarget {
  const external = safeHref(page?.link ?? "");
  if (external !== null) return { external };
  return page?.text ? { here: true } : null;
}
