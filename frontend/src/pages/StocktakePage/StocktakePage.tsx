import { useSearchParams } from "react-router-dom";

import { useTranslation } from "../../i18n";
import { ScanModes, type StripMode } from "../components";
import Choose from "./components/Choose";
import Walk from "./components/Walk";
import type { FileHereSlot } from "./types";

interface StocktakePageProps {
  /** The scanning modes the strip offers; a joined station is offered fewer. */
  modes?: readonly StripMode[];
  /** Files the unexpected copies on the checked shelf; a station passes none. */
  fileHere?: FileHereSlot;
  /** Whether the reader is an admin, who alone files into a marked collection. */
  isAdmin?: boolean;
}

/** The walk's id from the address, or null when none is being walked. */
function walkId(raw: string | null): number | null {
  const id = Number(raw);
  return raw !== null && Number.isInteger(id) && id > 0 ? id : null;
}

/**
 * Stocktake: a shelf is chosen, then walked, scanning every copy on it
 * (ticket 26).
 *
 * **The walk lives on the server and its id in the URL** (`?id=`), so a
 * reload, a second device or a lost connection carries on the same walk, and
 * the server reconciles what was scanned against what the shelf should hold.
 * Scans not yet sent wait in this browser and go when the walk is drawn again
 * (`useSightings`); a second device sees only what was sent.
 * Closing freezes the result, so "this shelf was checked on this date and
 * these were missing" stays true however the books move afterwards.
 */
export default function StocktakePage({
  modes,
  fileHere,
  isAdmin,
}: StocktakePageProps) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const id = walkId(params.get("id"));

  return (
    <div className="mx-auto max-w-2xl space-y-4 p-4">
      <ScanModes current="stocktake" modes={modes} />
      <h1 className="text-2xl font-semibold">{t("stocktake.title")}</h1>
      {id === null ? (
        <Choose onStarted={(started) => setParams({ id: String(started) })} />
      ) : (
        <Walk key={id} id={id} fileHere={fileHere} isAdmin={isAdmin} />
      )}
    </div>
  );
}
