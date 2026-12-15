/**
 * The patron's library card on their phone (ticket 881): the whole card
 * number and its Code 128 bars, the encoding a printed card carries, for the
 * desk's scanner. **Never drawn at a Lectern**, which stands in a public
 * room; the server refuses it there too.
 */

import type { PatronLibraryCardOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { usePatronOwnLibraryCard } from "../hooks";

/** Modules of white either side of the bars: a scanner needs ten to find the code's edges. */
const QUIET_ZONE = 10;
/** The bars' height in modules, tall enough to scan at a slant off a phone. */
const BAR_HEIGHT = 40;
/** CSS pixels the code may span: a narrow phone's width less the page's margins. */
const FIT_PX = 320;
/**
 * The narrowest module drawn, in CSS pixels. **A whole number per module**, so
 * every bar of one width is drawn alike; a fraction is rounded bar by bar,
 * and below this a scanner misreads. A code too long to fit scrolls instead.
 */
const MIN_MODULE_PX = 2;

export default function MyLibraryCard({ signedIn }: { signedIn: boolean }) {
  const { t } = useTranslation();
  const { card, error } = usePatronOwnLibraryCard(signedIn);
  return (
    <section aria-labelledby="my-library-card" className="space-y-2">
      <h3
        id="my-library-card"
        className="text-base font-semibold text-paper-900 dark:text-paper-100"
      >
        {t("patron.libraryCard.title")}
      </h3>
      <CardBody card={card} error={error} />
    </section>
  );
}

function CardBody({
  card,
  error,
}: {
  card: PatronLibraryCardOut | undefined;
  error: unknown;
}) {
  const { t } = useTranslation();
  if (card !== undefined) return <Card card={card} />;
  return error != null ? (
    <ErrorState error={error} fallback={t("patron.libraryCard.couldNotLoad")} />
  ) : (
    <Spinner label={t("common.loading")} />
  );
}

function Card({ card }: { card: PatronLibraryCardOut }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-1 text-sm text-paper-700 dark:text-paper-300">
      <Bars runs={card.bars} number={card.card_number} />
      <p className="text-center font-mono tracking-widest">
        {card.card_number}
      </p>
      <p>{t("patron.libraryCard.hint")}</p>
    </div>
  );
}

/**
 * The runs drawn as rectangles, an even index a bar and an odd one a space,
 * on white whatever the theme: a scanner reads dark on light, and a dark
 * mode background behind the bars would read as one more bar.
 */
function Bars({ runs, number }: { runs: number[]; number: string }) {
  const { t } = useTranslation();
  const width = runs.reduce((sum, run) => sum + run, 0) + 2 * QUIET_ZONE;
  const modulePx = Math.max(MIN_MODULE_PX, Math.floor(FIT_PX / width));
  return (
    <div className="overflow-x-auto">
      <svg
        role="img"
        aria-label={t("patron.libraryCard.bars", { number })}
        viewBox={`0 0 ${width} ${BAR_HEIGHT}`}
        width={width * modulePx}
        preserveAspectRatio="none"
        shapeRendering="crispEdges"
        className="block h-24 mx-auto bg-white"
      >
        {barsOf(runs).map(([x, run]) => (
          <rect
            key={x}
            x={x}
            y={0}
            width={run}
            height={BAR_HEIGHT}
            fill="#000"
          />
        ))}
      </svg>
    </div>
  );
}

/** Each bar's left edge and width, in modules from the left of the quiet zone. */
function barsOf(runs: number[]): [number, number][] {
  const out: [number, number][] = [];
  let x = QUIET_ZONE;
  runs.forEach((run, index) => {
    if (index % 2 === 0) out.push([x, run]);
    x += run;
  });
  return out;
}
