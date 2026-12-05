import { Link } from "react-router-dom";

import { useTranslation, type MessageKey } from "../../i18n";
import type { ScanMode } from "../../lib/scanRouting";

/** A scanning screen the strip links to: every mode has its own. */
export type StripMode = ScanMode;

interface ModeEntry {
  path: string;
  label: MessageKey;
  hint: MessageKey;
  /** The accent the strip and the page's scan field share; colour is never the only cue. */
  accent: string;
}

const MODES: Record<StripMode, ModeEntry> = {
  acquire: {
    path: "/scan",
    label: "scanModes.acquire",
    hint: "scanModes.hint.acquire",
    accent: "border-accent-500",
  },
  circulate: {
    path: "/desk",
    label: "scanModes.circulate",
    hint: "scanModes.hint.circulate",
    accent: "border-bloom-500",
  },
  maintain: {
    path: "/maintain",
    label: "scanModes.maintain",
    hint: "scanModes.hint.maintain",
    accent: "border-paper-500",
  },
  stocktake: {
    path: "/stocktake",
    label: "scanModes.stocktake",
    hint: "scanModes.hint.stocktake",
    accent: "border-paper-900 dark:border-paper-100",
  },
};

/** Every mode, in the order the strip draws them. */
export const ALL_MODES: readonly StripMode[] = [
  "acquire",
  "circulate",
  "maintain",
  "stocktake",
];

/** The border class a page gives its scan field, so the field and the strip agree. */
export function modeAccent(mode: StripMode): string {
  return MODES[mode].accent;
}

interface ScanModesProps {
  current: StripMode;
  /** The modes offered here; a joined station is offered fewer. */
  modes?: readonly StripMode[];
}

/**
 * The strip that says what a scan does on this screen (ticket 26).
 *
 * **Each mode is a route**, so the strip is links and the URL carries the
 * mode: a reload, a bookmark and a second tab keep it, and nothing remembers
 * a mode from one screen to the next. Links in a `nav`, marked
 * `aria-current`, rather than a tablist: each is a page, and a tablist
 * promises a panel and arrow keys a link does not have. Three cues tell the
 * modes apart, the marked link, the sentence under it and an accent, so none
 * rests on colour.
 */
export default function ScanModes({
  current,
  modes = ALL_MODES,
}: ScanModesProps) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("scanModes.label")} className="mb-4 space-y-2">
      <div className={`flex gap-2 border-b-4 pb-2 ${MODES[current].accent}`}>
        {modes.map((mode) => (
          <Link
            key={mode}
            to={MODES[mode].path}
            aria-current={mode === current ? "page" : undefined}
            className={
              mode === current
                ? "rounded-lg bg-paper-900 px-3 py-1.5 text-sm font-medium text-paper-50 dark:bg-paper-100 dark:text-paper-900"
                : "rounded-lg px-3 py-1.5 text-sm text-paper-700 hover:bg-paper-100 dark:text-paper-300 dark:hover:bg-paper-800"
            }
          >
            {t(MODES[mode].label)}
          </Link>
        ))}
      </div>
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t(MODES[current].hint)}
      </p>
    </nav>
  );
}
