import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { useLibraryMode } from "../../app/hooks";
import { Button, ErrorState, Icon, Spinner } from "../../components";
import { FolderSweepNotice, LocationField } from "../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { fileableCollections } from "../../lib/fileableCollections";
import {
  refusalText,
  routeScan,
  type Destination,
} from "../../lib/scanRouting";
import {
  ALL_MODES,
  BarcodeScanner,
  ScanModes,
  modeAccent,
  type StripMode,
} from "../components";
import CarriedFields from "./components/CarriedFields";
import FilePickPanel from "./components/FilePickPanel";
import IsbnListPanel from "./components/IsbnListPanel";
import CatalogueNarrowing, {
  NarrowedTo,
} from "./components/CatalogueNarrowing";
import SearchPanel from "./components/SearchPanel";
import GoogleBooksHelp from "../components/GoogleBooksHelp";
import { useFolderSweep } from "../hooks";
import LookupResult from "./components/LookupResult";
import PrintedIsbnReader from "./components/PrintedIsbnReader";
import RapidQueue from "./components/RapidQueue";
import {
  useBookSearch,
  useRapidIntake,
  useScanFlow,
  type UseRapidIntakeResult,
  type UseScanFlowResult,
} from "./hooks";

/** The header's switch into and out of rapid scanning. */
function RapidSwitch({
  rapid,
  onSwitch,
}: {
  rapid: UseRapidIntakeResult;
  onSwitch: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Button
      variant="secondary"
      size="sm"
      onClick={() => {
        onSwitch();
        if (rapid.isActive) rapid.stop();
        else rapid.start();
      }}
    >
      {rapid.isActive ? t("rapid.stop") : t("rapid.start")}
    </Button>
  );
}

/** Rapid mode's camera, and the queue that rapid mode and the file picker fill. */
function RapidPanel({
  rapid,
  onRejected,
  libraryMode,
}: {
  rapid: UseRapidIntakeResult;
  onRejected: (code: string) => void;
  libraryMode: boolean;
}) {
  const { t } = useTranslation();

  // **The queue outlives rapid mode, because the file picker fills it too.**
  // It used to be rendered inside the rapid block, so a picked file joined a
  // queue nothing was showing. The result banner keeps it on screen for one
  // more render after the last entry leaves, which is where "12 added" is said.
  const showQueue =
    rapid.isActive || rapid.entries.length > 0 || rapid.result !== null;

  return (
    <>
      {rapid.isActive && (
        <>
          {/* Rapid mode has its own start and stop in the header, so the
              camera follows that switch rather than needing a second one. */}
          <BarcodeScanner
            active
            onDetected={rapid.capture}
            onRejected={onRejected}
          />
          <p className="text-xs text-paper-600 mt-3 leading-relaxed dark:text-paper-400">
            {t("rapid.explain")}
          </p>
        </>
      )}

      {showQueue && (
        <>
          {/* Above the queue rather than inside it, so the shelf can be named
              before the first barcode instead of remembered afterwards. */}
          <div className="mt-4">
            <LocationField
              value={rapid.location}
              onChange={rapid.setLocation}
              locations={rapid.locations}
              label={t("location.batchLabel")}
            />
          </div>
          <RapidQueue
            entries={rapid.entries}
            isAdding={rapid.isAdding}
            progress={rapid.addProgress}
            result={rapid.result}
            onRemove={rapid.remove}
            onAddAll={rapid.addAll}
            onDiscard={rapid.clear}
            onStopAdding={rapid.stopAdding}
            figures={rapid.figures}
            isLookingUp={rapid.isLookingUp}
            lookUpProgress={rapid.lookUpProgress}
            onLookUp={rapid.lookUpTheNames}
            onStopLookUp={rapid.stopLookingUp}
            onChoose={rapid.chooseFor}
            onKeepName={rapid.keepTheName}
            onTakeRecord={rapid.takeTheRecord}
            onKeepFile={rapid.keepTheFile}
            onKeepAllForNow={rapid.keepEveryNameForNow}
            onLookUpKept={rapid.lookUpTheKeptNames}
            onSplit={rapid.splitApart}
            onDropSubject={rapid.dropSubject}
            onAddAsCopy={rapid.addAsCopy}
            isAddingCopy={rapid.isAddingCopy}
            libraryMode={libraryMode}
          />
        </>
      )}
    </>
  );
}

/**
 * **No catalogue answered, which is not "nobody knows it"**, so this offers
 * the retry a 503 is for, and the hand entry the server's own sentence names.
 */
function LookupFailure({
  scan,
}: {
  scan: Pick<
    UseScanFlowResult,
    | "lookupError"
    | "retryLookup"
    | "enterByHand"
    | "lookupAskedOnly"
    | "lookupNarrowingRefused"
  >;
}) {
  const { t } = useTranslation();
  if (scan.lookupError == null) return null;
  return (
    <div className="mb-4 space-y-2">
      {/* A refused narrowing offers no retry: it would send the same names
          and be refused again. The boxes below are the roster asked afresh. */}
      {scan.lookupNarrowingRefused ? (
        <ErrorState error={t("search.narrow.refused")} />
      ) : (
        <ErrorState error={scan.lookupError} onRetry={scan.retryLookup} />
      )}
      <NarrowedTo asked={scan.lookupAskedOnly} />
      <Button variant="secondary" size="sm" onClick={scan.enterByHand}>
        {t("scan.addByHand")}
      </Button>
    </div>
  );
}

/** The spinner shown while a code is being looked up. */
function LookingUp({ scan }: { scan: Pick<UseScanFlowResult, "isLookingUp"> }) {
  const { t } = useTranslation();
  if (!scan.isLookingUp) return null;
  return (
    <div className="text-center py-12">
      <Spinner label={t("scan.lookingUp")} />
      <p className="text-paper-600 text-sm mt-3 dark:text-paper-400">
        {t("scan.lookingUp")}
      </p>
    </div>
  );
}

/**
 * The pending book once there is a draft: the fields carried over from the
 * last one, then the card that confirms it.
 *
 * One condition over both, as a fragment, so they stay siblings: the carried
 * fields sit above the confirm card rather than inside it, so the privacy
 * notice is read before the book is, and before the button that adds it.
 */
function Drafted({
  scan,
  isAdmin,
  onCancel,
}: {
  scan: UseScanFlowResult;
  isAdmin: boolean;
  onCancel: () => void;
}) {
  const { draft } = scan.pending;
  if (!draft) return null;
  return (
    <>
      <NarrowedTo asked={scan.lookupAskedOnly} />
      <CarriedFields
        pending={scan.pending}
        onChange={scan.update}
        collections={fileableCollections(scan.collections, isAdmin)}
        privacyCarried={scan.privacyCarried}
      />
      <LookupResult
        pending={{ ...scan.pending, draft }}
        onChange={scan.update}
        tags={scan.tags}
        locations={scan.locations}
        isAdding={scan.isAdding}
        error={scan.error}
        onToggleTag={scan.toggleTag}
        onCreateTag={scan.createTag}
        onForgetTagName={scan.forgetTagName}
        onConfirm={scan.confirm}
        onCancel={onCancel}
        onAddCopy={scan.addCopy}
        isAddingCopy={scan.isAddingCopy}
        enteredByHand={scan.enteredByHand}
      />
    </>
  );
}

/**
 * What the entry panel's camera is doing: nothing, decoding barcodes, or
 * reading the printed number for a barcode that will not scan.
 */
type CameraMode = "off" | "barcode" | "printed";

/** The camera's picture while it is off. */
function CameraIdle() {
  const { t } = useTranslation();
  return (
    <div className="w-full aspect-[4/3] rounded-2xl border border-dashed border-paper-300 bg-paper-100/50 flex flex-col items-center justify-center gap-3 dark:border-paper-700 dark:bg-paper-900/50">
      <span className="grid place-items-center w-11 h-11 rounded-full bg-paper-200/60 text-paper-600 dark:bg-paper-800 dark:text-paper-400">
        <Icon name="camera" className="w-5 h-5" />
      </span>
      <p className="text-sm font-medium text-paper-600 dark:text-paper-300">
        {t("scan.cameraIdle")}
      </p>
      <p className="text-xs text-paper-600 text-center px-8 dark:text-paper-400">
        {t("scan.cameraIdleHint")}
      </p>
    </div>
  );
}

/**
 * The camera's picture for its mode.
 *
 * Not routed through `routeScan`, unlike the typed field: the scanner here
 * reads `books`, which decodes none of a copy's label symbologies
 * (`ACCESSION_FORMATS`), so only an ISBN ever arrives. A scanner reading
 * labels here must route through it first.
 */
function CameraView({
  mode,
  onDetected,
  onRejected,
}: {
  mode: CameraMode;
  onDetected: (isbn: string) => void;
  onRejected: (code: string) => void;
}) {
  if (mode === "barcode") {
    return (
      <BarcodeScanner active onDetected={onDetected} onRejected={onRejected} />
    );
  }
  if (mode === "printed") return <PrintedIsbnReader onConfirm={onDetected} />;
  return <CameraIdle />;
}

/** Starts the barcode camera, or stops whichever reading is on. */
function CameraSwitch({
  mode,
  onMode,
}: {
  mode: CameraMode;
  onMode: (mode: CameraMode) => void;
}) {
  const { t } = useTranslation();
  const look =
    mode === "off"
      ? {
          variant: "primary" as const,
          icon: <Icon name="camera" className="w-4 h-4" />,
          next: "barcode" as const,
          label: t("scan.startScanning"),
        }
      : {
          variant: "secondary" as const,
          icon: null,
          next: "off" as const,
          label: t("scan.stopScanning"),
        };
  return (
    <Button
      variant={look.variant}
      fullWidth
      className="mt-3"
      icon={look.icon}
      onClick={() => onMode(look.next)}
    >
      {look.label}
    </Button>
  );
}

/**
 * The fallback for a barcode that is damaged, creased past reading or
 * missing: the same camera reads the digits printed with it. Offered from the
 * idle camera too, for a book that never had a barcode.
 */
function PrintedSwitch({
  mode,
  onMode,
}: {
  mode: CameraMode;
  onMode: (mode: CameraMode) => void;
}) {
  const { t } = useTranslation();
  const look =
    mode === "printed"
      ? { next: "barcode" as const, label: t("scan.printed.close") }
      : { next: "printed" as const, label: t("scan.printed.open") };
  return (
    <Button
      variant="ghost"
      fullWidth
      className="mt-2"
      onClick={() => onMode(look.next)}
    >
      {look.label}
    </Button>
  );
}

/** The camera, idle or reading, its switches, and what it last refused. */
function CameraPanel({
  mode,
  onMode,
  onDetected,
  rejectedCode,
  onRejected,
}: {
  mode: CameraMode;
  onMode: (mode: CameraMode) => void;
  onDetected: (isbn: string) => void;
  rejectedCode: string | null;
  onRejected: (code: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <CameraView mode={mode} onDetected={onDetected} onRejected={onRejected} />
      <CameraSwitch mode={mode} onMode={onMode} />
      <PrintedSwitch mode={mode} onMode={onMode} />

      {/* A barcode that decoded but is not a book. Saying so is the whole
          point: silence here reads as a scanner that does not work, when
          what actually happened is that the price code was read instead of
          the ISBN. */}
      {rejectedCode && (
        <p
          role="status"
          className="mt-2 text-xs text-amber-700 bg-amber-50 rounded-lg px-3 py-2 dark:text-amber-300 dark:bg-amber-950/40"
        >
          {t("scan.notABook", { code: rejectedCode })}
        </p>
      )}
    </>
  );
}

/** The refusal a typed code that is no ISBN to look up draws: a card is named as one. */
function notAnIsbn(destination: Destination): MessageKey {
  return destination.to === "refused"
    ? refusalText(destination.reason, "scan.invalidIsbn")
    : "scan.invalidIsbn";
}

/**
 * The typed ISBN, or what a keyboard wedge types. Its value and its error are
 * the page's, so a cancel clears them and a failed lookup leaves the typing
 * where it was.
 *
 * A wedge reads a copy's label as readily as an ISBN, so `routeScan` decides:
 * a label is refused, with a way to the copy in maintenance where this screen
 * offers it, since looking it up would catalogue the copy twice.
 */
function ManualIsbnForm({
  value,
  onChange,
  error,
  onError,
  onLookup,
  canMaintain,
}: {
  value: string;
  onChange: (value: string) => void;
  error: MessageKey | null;
  onError: (error: MessageKey | null) => void;
  onLookup: (isbn: string) => void;
  /** Whether this screen offers maintenance, where a refused label is opened. */
  canMaintain: boolean;
}) {
  const { t } = useTranslation();
  // The label a refusal named, for the link to it; held beside the error.
  const [label, setLabel] = useState<string | null>(null);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed) return;

    // Validated here rather than at the server: a typo should be told to the
    // reader immediately, and the parser accepts the hyphenated form people
    // paste from a copyright page.
    const destination = routeScan("acquire", trimmed);
    setLabel(null);
    if (destination.to === "lookup") {
      onError(null);
      onLookup(destination.isbn);
      return;
    }
    if (
      destination.to === "refused" &&
      destination.reason === "label_in_acquisition"
    ) {
      setLabel(trimmed);
      onError("scan.labelInAcquisition");
      return;
    }
    onError(notAnIsbn(destination));
  }

  return (
    <>
      <form onSubmit={handleSubmit} className="flex gap-2">
        <input
          type="text"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder="9780743273565"
          aria-label={t("scan.isbnLabel")}
          className={`field flex-1 ${modeAccent("acquire")}`}
        />
        <Button type="submit">{t("scan.lookUp")}</Button>
      </form>
      {error && (
        <div className="mt-2">
          <ErrorState error={t(error)} />
          {error === "scan.labelInAcquisition" &&
            label !== null &&
            canMaintain && (
              <Link
                to={`/maintain?code=${encodeURIComponent(label)}`}
                className="mt-2 inline-block text-sm underline"
              >
                {t("scan.openInMaintenance")}
              </Link>
            )}
        </div>
      )}
    </>
  );
}

interface ScanPageProps {
  /** The signed in account, whose carried fields the add form starts from. */
  accountId: number;
  /** The scanning modes the strip offers; a joined station is offered fewer. */
  modes?: readonly StripMode[];
  /** Whether the account is an admin's, who alone files into a marked collection. */
  isAdmin: boolean;
}

export default function ScanPage({
  accountId,
  modes = ALL_MODES,
  isAdmin,
}: ScanPageProps) {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const scan = useScanFlow((bookId) => navigate(`/book/${bookId}`), accountId);
  const search = useBookSearch();
  const libraryMode = useLibraryMode();
  const rapid = useRapidIntake();
  const folderSweep = useFolderSweep();
  const [showSearchHelp, setShowSearchHelp] = useState(false);
  // Maintenance links here with the ISBN it found nothing for, so the field
  // arrives holding it; the lookup itself waits for the member.
  const [searchParams] = useSearchParams();
  const [manualIsbn, setManualIsbn] = useState(
    () => searchParams.get("isbn") ?? "",
  );
  const [manualError, setManualError] = useState<MessageKey | null>(null);

  // The camera is opened on request, never on arrival.
  //
  // It used to start the moment this tab was opened and run until the tab was
  // left, so walking past the Scan tab lit the phone's camera indicator and
  // held it there. Opening a camera is not something a page should do because
  // somebody looked at it.
  const [camera, setCamera] = useState<CameraMode>("off");
  const [rejectedCode, setRejectedCode] = useState<string | null>(null);

  // The one field of the pending book this page reads for itself: it decides
  // which of the three panels is on screen. The rest of it is the confirm
  // card's business and is handed over whole.
  const { draft } = scan.pending;

  // The scanner and the search box are both ways of choosing *which* book.
  // Once a draft exists that question is answered, so both step aside.
  const showEntry = draft === null && !scan.isLookingUp && !rapid.isActive;

  function handleCancel() {
    scan.reset();
    setManualIsbn("");
    setManualError(null);
    setRejectedCode(null);
    search.clear();
  }

  function handleDetected(isbn: string) {
    // Close the camera on a hit. The next step is confirming a draft, and
    // leaving the stream running behind that form keeps the indicator lit for
    // as long as somebody takes to check a title.
    setCamera("off");
    setRejectedCode(null);
    scan.lookup(isbn);
  }

  return (
    <div className="max-w-lg mx-auto px-4 pt-5">
      <ScanModes current="acquire" modes={modes} />
      <div className="flex items-center justify-between mb-4">
        <h1 className="text-xl font-semibold text-paper-900 dark:text-paper-100">
          {t("scan.title")}
        </h1>
        {draft === null && (
          <RapidSwitch
            rapid={rapid}
            onSwitch={() => {
              setCamera("off");
              setRejectedCode(null);
            }}
          />
        )}
      </div>

      <RapidPanel
        rapid={rapid}
        onRejected={setRejectedCode}
        libraryMode={libraryMode}
      />

      {/* Above the entry panel, which is back on screen so a different book
          can be scanned instead. */}
      <LookupFailure scan={scan} />

      {showEntry && (
        <>
          <CameraPanel
            mode={camera}
            onMode={(mode) => {
              setRejectedCode(null);
              setCamera(mode);
            }}
            onDetected={handleDetected}
            rejectedCode={rejectedCode}
            onRejected={setRejectedCode}
          />

          <p className="text-center text-sm text-paper-600 mt-4 mb-4 dark:text-paper-400">
            {t("scan.orEnterManually")}
          </p>
          <ManualIsbnForm
            value={manualIsbn}
            onChange={setManualIsbn}
            error={manualError}
            onError={setManualError}
            onLookup={scan.lookup}
            canMaintain={modes.includes("maintain")}
          />
          {/* Narrows the camera's next ISBN as well as a typed one: both
              reach the same lookup. */}
          <CatalogueNarrowing
            catalogues={scan.lookupCatalogues}
            chosen={scan.lookupOnly}
            onChange={scan.setLookupOnly}
            hint="search.narrow.lookupHint"
          />

          {/* The third way in, for a book with no barcode, a damaged one, or
              one printed before ISBNs existed. Always available: it no longer
              needs an API key, and hiding it from a library without one left
              them unable to add such a book at all. */}
          <SearchPanel
            isConfigured={search.isConfigured}
            onOpenHelp={() => setShowSearchHelp(true)}
            query={search.query}
            matches={search.matches}
            isSearching={search.isSearching}
            isEmpty={search.isEmpty}
            error={
              search.narrowingRefused
                ? t("search.narrow.refused")
                : search.error
            }
            onQueryChange={search.setQuery}
            onSubmit={search.submit}
            onChoose={scan.chooseMatch}
            unasked={search.unasked}
            askedNothing={search.askedNothing}
            onSearchHarder={search.searchHarder}
            isSearchingHarder={search.isSearchingHarder}
            hasSearchedHarder={search.hasSearchedHarder}
            libraryMode={libraryMode}
            narrowing={
              <CatalogueNarrowing
                catalogues={search.catalogues}
                chosen={search.only}
                onChange={search.setOnly}
                hint="search.narrow.searchHint"
              />
            }
            narrowedTo={<NarrowedTo asked={search.askedOnly} />}
          />

          {/* The fourth way in, and the only one that starts from something
              the member already owns rather than from a catalogue. It fills the
              same queue as rapid scanning: a file answers the same question a
              barcode does. */}
          <FilePickPanel
            onPick={(files) => {
              rapid.pickFiles(files);
              // A re-picked folder is also a look at every file saved from a
              // folder of its name: the ones not found are listed beside the
              // queue, for the member to mark.
              folderSweep.sweep(files);
            }}
            isReading={rapid.isReading}
            skipped={rapid.skipped}
            libraryNotice={rapid.libraryNotice}
          />
          <FolderSweepNotice
            swept={folderSweep.swept}
            failed={folderSweep.failed}
            isMarking={folderSweep.isMarking}
            onMarkMissing={folderSweep.markMissing}
          />
          {/* The fifth way in, for a list kept somewhere else: a spreadsheet,
              another app's export, or ISBNs typed off a shelf. It fills the
              same queue and the same paced run as the file picker, and sits
              after the sweep notice, which reports on that picker. */}
          <IsbnListPanel
            onList={rapid.listIsbns}
            waiting={rapid.figures.waiting}
          />
        </>
      )}

      <LookingUp scan={scan} />

      {showSearchHelp && (
        <GoogleBooksHelp
          isUnconfigured={!search.isConfigured}
          onClose={() => setShowSearchHelp(false)}
        />
      )}

      <Drafted scan={scan} isAdmin={isAdmin} onCancel={handleCancel} />
    </div>
  );
}
