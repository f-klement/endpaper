import { Fragment, createContext, useContext, type ReactNode } from "react";

import { legalBlocks, type Inline, type LegalBlock } from "../../lib/legalText";

const LINK = "font-medium text-accent-700 underline dark:text-accent-300";

/** Whether a link in the text may be followed; read by each link, deep in the tree. */
const Followable = createContext(true);

/**
 * A legal page's text, drawn from the blocks `legalBlocks` reads. **Every
 * string goes through React as text**, never as markup: the text is an
 * admin's and the reader a stranger (`lib/legalText.ts`).
 *
 * With `followable` false, as on a Lectern, which leaves its own screen for
 * no address, a link is printed as its words and its address.
 */
export default function LegalText({
  text,
  followable = true,
}: {
  text: string;
  followable?: boolean;
}) {
  return (
    <Followable value={followable}>
      <div className="space-y-3 text-sm text-paper-800 dark:text-paper-200">
        {keyed(legalBlocks(text)).map(({ item, key }) => (
          <Block key={key} block={item} />
        ))}
      </div>
    </Followable>
  );
}

/**
 * Each part with a key made of what it holds and how often that has already
 * appeared: a text may repeat a line or a list item, so the content alone
 * collides, and the array index is what `react/no-array-index-key` refuses.
 */
function keyed<T>(items: readonly T[]): { item: T; key: string }[] {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const content = JSON.stringify(item);
    const occurrence = seen.get(content) ?? 0;
    seen.set(content, occurrence + 1);
    return { item, key: `${content}\u0000${occurrence}` };
  });
}

function Block({ block }: { block: LegalBlock }) {
  if (block.kind === "heading") {
    const Heading = block.level === 2 ? "h2" : "h3";
    return (
      <Heading className="font-semibold text-paper-900 dark:text-paper-100">
        <Runs inlines={block.inlines} />
      </Heading>
    );
  }
  if (block.kind === "list") {
    return (
      <ul className="list-disc pl-5 space-y-1">
        {keyed(block.items).map(({ item, key }) => (
          <li key={key}>
            <Runs inlines={item} />
          </li>
        ))}
      </ul>
    );
  }
  return <p>{withBreaks(block.lines)}</p>;
}

/** A paragraph's lines, a break between each, as an address is written. */
function withBreaks(lines: Inline[][]): ReactNode[] {
  return keyed(lines).map(({ item, key }, index) => (
    <Fragment key={key}>
      {index > 0 && <br />}
      <Runs inlines={item} />
    </Fragment>
  ));
}

function Runs({ inlines }: { inlines: Inline[] }) {
  return keyed(inlines).map(({ item, key }) => <Run key={key} run={item} />);
}

function Run({ run }: { run: Inline }) {
  const followable = useContext(Followable);
  if (run.kind === "strong") return <strong>{run.text}</strong>;
  if (run.kind === "link" && !followable) return `${run.text} (${run.href})`;
  if (run.kind === "link") {
    return (
      <a href={run.href} className={LINK} rel="noopener noreferrer">
        {run.text}
      </a>
    );
  }
  return run.text;
}
