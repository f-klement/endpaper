import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { Button, ErrorState, Spinner } from "../../components";
import { useTranslation } from "../../i18n";
import { classify } from "../../lib/accession";
import {
  refusalText,
  routeScan,
  type ScanRefusal,
} from "../../lib/scanRouting";
import {
  BarcodeScanner,
  DeskCopyList,
  ScanModes,
  modeAccent,
} from "../components";
import PurchaseSuggestions from "./components/PurchaseSuggestions";
import RecordReports from "./components/RecordReports";
import {
  usePurchaseSuggestions,
  useRecordReports,
  useScannedCopies,
} from "./hooks";

/** Where a copy opens for correcting: its Book page, in maintenance. */
function maintainHref(bookId: number): string {
  return `/book/${bookId}?maintain=1`;
}

/**
 * Maintenance: a scan opens the record (ticket 26).
 *
 * **The scanned code lives in the URL** (`?code=`), so the acquisition
 * screen can send a refused label here and a reload asks again. One copy opens
 * at once, replacing this entry in the history, so going back from the record
 * returns to the scan field rather than to a URL that would open the record
 * again. Several copies are a pick, as at the desk; none is said, and nothing
 * is created.
 *
 * The record editor is the Book page, never a second one, so every field's
 * validation lives in one place. Under the scan field are the reports patrons
 * sent about records (ticket 887), each opening its copy here, and the titles
 * they suggest the library buy (ticket 879).
 */
export default function MaintainPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const code = params.get("code");
  const [refused, setRefused] = useState<ScanRefusal | null>(null);
  const scanned = useScannedCopies(code);
  const reports = useRecordReports();
  const suggestions = usePurchaseSuggestions();
  const only = scanned.copies?.length === 1 ? scanned.copies[0]! : null;

  useEffect(() => {
    if (only !== null) navigate(maintainHref(only.book_id), { replace: true });
  }, [only, navigate]);

  function read(raw: string) {
    const destination = routeScan("maintain", raw);
    setRefused(destination.to === "refused" ? destination.reason : null);
    if (destination.to === "resolve")
      setParams({ code: destination.scanned.trim() });
  }

  return (
    <div className="mx-auto max-w-2xl space-y-4 p-4">
      <ScanModes current="maintain" />
      <h1 className="text-2xl font-semibold">{t("maintain.title")}</h1>
      <div role="tablist" className="flex gap-2">
        <Button role="tab" aria-selected variant="primary">
          {t("maintain.tab.correct")}
        </Button>
      </div>

      <ScanEntry onRead={read} />
      {refused ? (
        <p role="alert">{t(refusalText(refused))}</p>
      ) : (
        <Answer
          code={code}
          scanned={scanned}
          onPick={(bookId) => navigate(maintainHref(bookId))}
        />
      )}
      <RecordReports {...reports} maintainHref={maintainHref} />
      <PurchaseSuggestions {...suggestions} />
    </div>
  );
}

/** The code field and the camera, each handing what it read to `onRead`. */
function ScanEntry({ onRead }: { onRead: (raw: string) => void }) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState("");
  const [camera, setCamera] = useState(false);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (typed.trim() === "") return;
    onRead(typed);
    setTyped("");
  }

  return (
    <>
      <form onSubmit={submit} className="space-y-2">
        <label className="block">
          <span className="text-sm">{t("desk.code")}</span>
          <input
            className={`w-full rounded-lg border p-2 ${modeAccent("maintain")}`}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
            autoFocus
          />
        </label>
        <div className="flex gap-2">
          <Button type="submit">{t("maintain.open")}</Button>
          <Button
            type="button"
            variant="ghost"
            onClick={() => setCamera((on) => !on)}
          >
            {t(camera ? "desk.cameraOff" : "desk.cameraOn")}
          </Button>
        </div>
      </form>

      {camera && <BarcodeScanner active reads="labels" onDetected={onRead} />}
    </>
  );
}

/** What the last scan resolved to: nothing, a pick, or a failure. One copy has already opened. */
function Answer({
  code,
  scanned,
  onPick,
}: {
  code: string | null;
  scanned: ReturnType<typeof useScannedCopies>;
  onPick: (bookId: number) => void;
}) {
  const { t } = useTranslation();
  if (code === null) return null;
  if (scanned.isLoading) return <Spinner label={t("common.loading")} />;
  if (scanned.error)
    return <ErrorState error={scanned.error} fallback={t("maintain.failed")} />;
  const copies = scanned.copies ?? [];
  if (copies.length === 0)
    return (
      <div role="status" className="space-y-2">
        <p>{t("maintain.notFound")}</p>
        {classify(code) === "isbn" && (
          <Link
            to={`/scan?isbn=${encodeURIComponent(code)}`}
            className="text-sm underline"
          >
            {t("maintain.lookUpInstead")}
          </Link>
        )}
      </div>
    );
  if (copies.length === 1) return null;
  return (
    <section className="space-y-2">
      <p role="status">{t("maintain.choose")}</p>
      <DeskCopyList copies={copies} onPick={onPick} />
    </section>
  );
}
