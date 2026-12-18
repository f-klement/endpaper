import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";

import { useLibraryMode } from "../../app/hooks";
import { Button, ErrorState } from "../../components";
import { useTranslation } from "../../i18n";
import { type StripMode } from "../components";
// The desk without book drop mode, which a station may not use (owner,
// Q410 of ticket 852), rather than the barrel's member desk.
import DeskPage from "../DeskPage/DeskPage";
import PickupsPage from "../PickupsPage";
import ScanPage from "../ScanPage";
import StocktakePage from "../StocktakePage";
import Catalogue from "./components/Catalogue";
import { useLeave, useStationReport } from "./hooks";

/** The scanning modes a joined station offers. */
const STATION_MODES: readonly StripMode[] = [
  "acquire",
  "circulate",
  "stocktake",
];

interface StationPageProps {
  /** The member the station acts as, whose account the scan page writes under. */
  accountId: number;
  /** Whether that member is an admin, who may check a copy out in a household too, and look for a USB printer. */
  isAdmin: boolean;
  /** The station's name, from the marker. */
  label: string;
  /** The session's sign out, which ends the token once the station has left. */
  onLeave: () => void;
}

/**
 * The whole app, as a joined scanning station sees it: the scanning modes a
 * station may use, the catalogue in the building, and a way to leave.
 *
 * **No navigation bar and no appearance sync**, because both call routes the
 * station's token may not, and the client ends the session on any 401. Every
 * request this screen makes is one the server marks `station_route`; widening
 * what is drawn here means marking the route it calls.
 *
 * **Acquisition, the desk and stocktake, never maintenance** (owner,
 * 2026-11-26): record editing is a member's, so the strip here offers
 * `STATION_MODES` and the routes below draw nothing else. The stocktake is
 * drawn without its `fileHere`, whose bulk shelf write is a member's too.
 *
 * **The Catalogue mode sits in the header, not in the strip**, because the
 * strip says what a scan does and a search of the catalogue is not a scan.
 * It reads `/api/visit`, the public rows, never the member's shelf (ticket
 * 825, Q10 of ticket 26).
 */
export default function StationPage({
  accountId,
  isAdmin,
  label,
  onLeave,
}: StationPageProps) {
  const { t } = useTranslation();
  const leaving = useLeave(onLeave);
  const report = useStationReport();
  // Check out is every member's in library mode and an admin's in a
  // household, at a station as at the desk (owner, Q94 of ticket 824).
  const libraryMode = useLibraryMode();

  return (
    <>
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-paper-100 px-4 py-2 dark:border-paper-800">
        <p className="text-sm font-medium text-paper-900 dark:text-paper-100">
          {t("station.banner", { label })}
        </p>
        <StationModes libraryMode={libraryMode} />
        {isAdmin && report.findUsbPrinter !== null && (
          <Button variant="secondary" size="sm" onClick={report.findUsbPrinter}>
            {t("station.findUsbPrinter")}
          </Button>
        )}
        <Button
          variant="secondary"
          size="sm"
          disabled={leaving.isLeaving}
          onClick={leaving.leave}
        >
          {t("station.leave")}
        </Button>
      </header>
      {leaving.error != null && (
        <ErrorState error={leaving.error} fallback={t("station.leaveFailed")} />
      )}
      <Routes>
        {/* The start path names its mode, as every other screen's does. */}
        <Route path="/" element={<Navigate to="/scan" replace />} />
        <Route
          path="/desk"
          element={
            <DeskPage
              canCheckOut={isAdmin || libraryMode}
              isAdmin={isAdmin}
              modes={STATION_MODES}
              atStation
            />
          }
        />
        <Route
          path="/stocktake"
          element={<StocktakePage modes={STATION_MODES} />}
        />
        <Route path="/catalogue" element={<Catalogue />} />
        {libraryMode && (
          <Route path="/pickups" element={<PickupsPage atStation />} />
        )}
        {/* Any other path, /scan and the record a save navigates to among them,
            stays on the scan page: a station opens no record. */}
        <Route
          path="*"
          element={
            <ScanPage
              accountId={accountId}
              modes={STATION_MODES}
              isAdmin={isAdmin}
            />
          }
        />
      </Routes>
    </>
  );
}

/**
 * Scanning or the catalogue: the two things a station is for, and in library
 * mode the fetch inbox (Q109), which is a list rather than a scan as well.
 */
function StationModes({ libraryMode }: { libraryMode: boolean }) {
  const { t } = useTranslation();
  const path = useLocation().pathname;
  const inCatalogue = path.startsWith("/catalogue");
  const inPickups = path.startsWith("/pickups");
  const link =
    "rounded-lg px-3 py-1 text-sm font-medium text-paper-700 hover:bg-paper-100 aria-[current=page]:bg-accent-100 aria-[current=page]:text-accent-800 dark:text-paper-200 dark:hover:bg-paper-800 dark:aria-[current=page]:bg-accent-900 dark:aria-[current=page]:text-accent-100";
  return (
    <nav aria-label={t("station.modes")} className="flex gap-1">
      <Link
        to="/scan"
        aria-current={inCatalogue || inPickups ? undefined : "page"}
        className={link}
      >
        {t("station.scanning")}
      </Link>
      <Link
        to="/catalogue"
        aria-current={inCatalogue ? "page" : undefined}
        className={link}
      >
        {t("station.catalogue")}
      </Link>
      {libraryMode && (
        <Link
          to="/pickups"
          aria-current={inPickups ? "page" : undefined}
          className={link}
        >
          {t("station.pickups")}
        </Link>
      )}
    </nav>
  );
}
