import { useState, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  StatisticsComparison,
  StatisticsPeriod,
  StatisticsTab,
  type StatisticsTileOut,
} from "../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { feeExponent, formatFee } from "../../lib/money";
import { Page, PageHeader } from "../components";
import BusyTimes from "./components/BusyTimes";
import CollectionsUse from "./components/CollectionsUse";
import DeviceUptime from "./components/DeviceUptime";
import DoorCounter from "./components/DoorCounter";
import FileSaturation from "./components/FileSaturation";
import HoldQueues from "./components/HoldQueues";
import MostLent from "./components/MostLent";
import OverviewTile, { type Written } from "./components/OverviewTile";
import PeriodBar from "./components/PeriodBar";
import StocktakeWalks from "./components/StocktakeWalks";
import SystemFacts from "./components/SystemFacts";
import VisitsEntry from "./components/VisitsEntry";
import WeedingList from "./components/WeedingList";
import { useFigures } from "./hooks";
import { OVERVIEW, type PeriodChoice, type StatisticsView } from "./types";

const FIRST_CHOICE: PeriodChoice = {
  period: StatisticsPeriod.month,
  on: null,
  start: "",
  last: "",
  comparison: StatisticsComparison.previous,
};

const VIEW_NAMES: Record<StatisticsView, MessageKey> = {
  [OVERVIEW]: "libraryStats.tab.overview",
  [StatisticsTab.collection]: "libraryStats.tab.collection",
  [StatisticsTab.circulation]: "libraryStats.tab.circulation",
  [StatisticsTab.patrons]: "libraryStats.tab.patrons",
  [StatisticsTab.requests]: "libraryStats.tab.requests",
  [StatisticsTab.money]: "libraryStats.tab.money",
  [StatisticsTab.catalogue]: "libraryStats.tab.catalogue",
  [StatisticsTab.stocktake]: "libraryStats.tab.stocktake",
  [StatisticsTab.digital]: "libraryStats.tab.digital",
  [StatisticsTab.devices]: "libraryStats.tab.devices",
  [StatisticsTab.hours]: "libraryStats.tab.hours",
  [StatisticsTab.system]: "libraryStats.tab.system",
};

/**
 * The library's statistics, in library mode only: the overview's tiles, or
 * one tab's, over the period the bar chooses.
 *
 * **Which tiles and which tabs arrive is the server's decision**: a member is
 * sent no figure computed from patron data and offered no system tab, so this
 * page draws whatever it is sent and holds no list of what a member may see.
 * The exceptions are the visits' hand entry, the door counter and the devices'
 * uptime strip, whose routes refuse a member: they are drawn for `isAdmin`
 * alone, rather than drawn to fail.
 */
export default function LibraryStatisticsPage({
  isAdmin = false,
}: {
  isAdmin?: boolean;
}) {
  const { t } = useTranslation();
  const [choice, setChoice] = useState<PeriodChoice>(FIRST_CHOICE);
  const [view, setView] = useState<StatisticsView>(OVERVIEW);
  const { overview, tabs, isAsked, isLoading, error, refetch } = useFigures(
    choice,
    view,
  );
  return (
    <Page width="wide">
      <PageHeader icon="chart" title={t("libraryStats.title")} />
      <PeriodBar choice={choice} span={overview?.period} onChange={setChoice} />
      <ViewTabs views={[OVERVIEW, ...tabs]} view={view} onChange={setView} />
      <div
        id={PANEL_ID}
        role="tabpanel"
        aria-labelledby={tabId(view)}
        className="flex flex-col gap-4"
      >
        <Body
          isAsked={isAsked}
          isLoading={isLoading}
          error={error}
          refetch={refetch}
          tiles={overview?.tiles}
          money={moneyIn(overview?.currency, overview?.currency_exponent)}
        />
        <TabTables view={view} choice={choice} isAdmin={isAdmin} />
      </div>
    </Page>
  );
}

/** The panel every tab controls: one, redrawn for whichever is selected. */
const PANEL_ID = "library-stats-panel";

function tabId(view: StatisticsView): string {
  return `library-stats-tab-${view}`;
}

/**
 * The overview and each tab the server offered, as one strip.
 *
 * A tab list as the ARIA pattern has it: only the selected tab is in the tab
 * order, and the arrow keys, Home and End select another and move focus to
 * it, so the strip is one stop for a keyboard rather than one per tab.
 */
function ViewTabs({
  views,
  view,
  onChange,
}: {
  views: StatisticsView[];
  view: StatisticsView;
  onChange: (view: StatisticsView) => void;
}) {
  const { t } = useTranslation();
  const onKeyDown = (event: KeyboardEvent) => {
    const next = steppedTo(views, view, event.key);
    if (next === undefined) return;
    event.preventDefault();
    onChange(next);
    document.getElementById(tabId(next))?.focus();
  };
  return (
    <div
      role="tablist"
      aria-label={t("libraryStats.tabsLabel")}
      className="flex flex-wrap gap-2"
      onKeyDown={onKeyDown}
    >
      {views.map((entry) => (
        <Button
          key={entry}
          id={tabId(entry)}
          role="tab"
          aria-selected={view === entry}
          aria-controls={PANEL_ID}
          tabIndex={view === entry ? 0 : -1}
          variant={view === entry ? "primary" : "secondary"}
          onClick={() => onChange(entry)}
        >
          {t(VIEW_NAMES[entry])}
        </Button>
      ))}
    </div>
  );
}

/** Where each key moves along the strip, the arrows wrapping at either end. */
const STEPS: Readonly<Record<string, (at: number, count: number) => number>> = {
  ArrowRight: (at, count) => (at + 1) % count,
  ArrowLeft: (at, count) => (at - 1 + count) % count,
  Home: () => 0,
  End: (_at, count) => count - 1,
};

/** The view `key` selects from `view`, or undefined for a key the strip ignores. */
function steppedTo(
  views: StatisticsView[],
  view: StatisticsView,
  key: string,
): StatisticsView | undefined {
  const step = Object.hasOwn(STEPS, key) ? STEPS[key] : undefined;
  if (!step) return undefined;
  return views[step(views.indexOf(view), views.length)];
}

interface BodyProps {
  isAsked: boolean;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
  tiles: StatisticsTileOut[] | undefined;
  money: Written | undefined;
}

function Body({ isAsked, isLoading, error, refetch, tiles, money }: BodyProps) {
  const { t } = useTranslation();
  if (!isAsked) {
    return (
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("libraryStats.chooseDays")}
      </p>
    );
  }
  if (isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (error || !tiles) {
    return (
      <ErrorState
        error={error}
        fallback={t("libraryStats.couldNotLoad")}
        onRetry={refetch}
      />
    );
  }
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {tiles.map((tile) => (
        <OverviewTile key={tile.metric} tile={tile} money={money} />
      ))}
    </div>
  );
}

/**
 * The money figures' writer, in the currency the server names beside them, or
 * none where the library has chosen none.
 */
function moneyIn(
  currency: string | null | undefined,
  exponent: number | null | undefined,
): Written | undefined {
  if (!currency) return undefined;
  const digits = feeExponent(exponent ?? null);
  return (minor, locale) => formatFee(minor, currency, digits, locale);
}

/** The tables a tab draws under its tiles, each read only while its tab is open. */
function TabTables({
  view,
  choice,
  isAdmin,
}: {
  view: StatisticsView;
  choice: PeriodChoice;
  isAdmin: boolean;
}) {
  if (view === OVERVIEW) return isAdmin ? <YearlyReturnLink /> : null;
  if (view === StatisticsTab.hours)
    return <HoursTables choice={choice} isAdmin={isAdmin} />;
  // The uptime strip's route refuses a member: drawn for an admin alone, rather than drawn to fail.
  if (view === StatisticsTab.devices)
    return isAdmin ? <DeviceUptime choice={choice} /> : null;
  return PERIOD_TABLES[view]?.(choice) ?? null;
}

/** The tables of every other tab, by tab; a tab missing here draws none. */
const PERIOD_TABLES: Partial<
  Record<StatisticsView, (choice: PeriodChoice) => ReactNode>
> = {
  [StatisticsTab.stocktake]: (choice) => <StocktakeWalks choice={choice} />,
  [StatisticsTab.circulation]: (choice) => <MostLent choice={choice} />,
  [StatisticsTab.requests]: () => <HoldQueues />,
  [StatisticsTab.digital]: (choice) => <FileSaturation choice={choice} />,
  [StatisticsTab.money]: () => <CashUpLink />,
  [StatisticsTab.system]: () => <SystemFacts />,
  [StatisticsTab.collection]: (choice) => (
    <>
      <CollectionsUse choice={choice} />
      <WeedingList />
    </>
  ),
};

/** The hours tab's tables: the busy times, and for an admin the visits and the door counter. */
function HoursTables({
  choice,
  isAdmin,
}: {
  choice: PeriodChoice;
  isAdmin: boolean;
}) {
  // Read once: a clock read in render is impure, and the year moves once a year.
  const [thisYear] = useState(() => new Date().getFullYear());
  return (
    <>
      <BusyTimes choice={choice} />
      {isAdmin && (
        <>
          <VisitsEntry thisYear={thisYear} />
          <DoorCounter />
        </>
      )}
    </>
  );
}

/** The overview's way, for an admin, to the yearly return, which the yearly report mail names. */
function YearlyReturnLink() {
  const { t } = useTranslation();
  return (
    <p className="text-sm">
      <Link to="/statistics/return" className="link">
        {t("libraryStats.yearlyReturnLink")}
      </Link>
    </p>
  );
}

/** The money tab's way to the cash up of one day, which the page itself is not. */
function CashUpLink() {
  const { t } = useTranslation();
  return (
    <p className="text-sm">
      <Link to="/statistics/cash-up" className="link">
        {t("libraryStats.cashUpLink")}
      </Link>
    </p>
  );
}
