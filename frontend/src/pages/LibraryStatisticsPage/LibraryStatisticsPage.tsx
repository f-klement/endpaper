import { useState } from "react";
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
import CollectionsUse from "./components/CollectionsUse";
import MostLent from "./components/MostLent";
import OverviewTile, { type Written } from "./components/OverviewTile";
import PeriodBar from "./components/PeriodBar";
import StocktakeWalks from "./components/StocktakeWalks";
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
  [StatisticsTab.devices]: "libraryStats.tab.devices",
  [StatisticsTab.system]: "libraryStats.tab.system",
};

/**
 * The library's statistics, in library mode only: the overview's tiles, or
 * one tab's, over the period the bar chooses.
 *
 * **Which tiles and which tabs arrive is the server's decision**: a member is
 * sent no figure computed from patron data and offered no system tab, so this
 * page draws whatever it is sent and holds no list of what a member may see.
 */
export default function LibraryStatisticsPage() {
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
      <Body
        isAsked={isAsked}
        isLoading={isLoading}
        error={error}
        refetch={refetch}
        tiles={overview?.tiles}
        money={moneyIn(overview?.currency, overview?.currency_exponent)}
      />
      <TabTables view={view} choice={choice} />
    </Page>
  );
}

/** The overview and each tab the server offered, as one strip. */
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
  return (
    <div
      role="tablist"
      aria-label={t("libraryStats.tabsLabel")}
      className="flex flex-wrap gap-2"
    >
      {views.map((entry) => (
        <Button
          key={entry}
          role="tab"
          aria-selected={view === entry}
          variant={view === entry ? "primary" : "secondary"}
          onClick={() => onChange(entry)}
        >
          {t(VIEW_NAMES[entry])}
        </Button>
      ))}
    </div>
  );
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
}: {
  view: StatisticsView;
  choice: PeriodChoice;
}) {
  if (view === StatisticsTab.stocktake)
    return <StocktakeWalks choice={choice} />;
  if (view === StatisticsTab.circulation) return <MostLent choice={choice} />;
  if (view === StatisticsTab.money) return <CashUpLink />;
  if (view !== StatisticsTab.collection) return null;
  return (
    <>
      <CollectionsUse choice={choice} />
      <WeedingList />
    </>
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
