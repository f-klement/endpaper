import { useRef, useState, type FormEvent, type RefObject } from "react";
import { Link } from "react-router-dom";

import {
  CollectionAccess,
  type StocktakeCandidateOut,
  type StocktakeOut,
} from "../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { longMonthDate } from "../../../lib/date";
import { shelfWalked } from "../../../lib/shelfWalked";
import {
  refusalText,
  routeScan,
  type ScanRefusal,
} from "../../../lib/scanRouting";
import { BarcodeScanner, modeAccent } from "../../components";
import { useCopyLoss, type UseCopyLossResult } from "../../hooks";
import {
  SEARCH_MIN,
  useCloseWalk,
  useCopySearch,
  useReturnNow,
  useSightings,
  useStocktake,
  type Refusal,
  type UseReturnNowResult,
  type UseSightingsResult,
} from "../hooks";
import type { FileHereSlot, FilingTarget } from "../types";
import Report from "./Report";

/**
 * How long the camera holding one code counts as one scan.
 *
 * The camera reports a barcode on every frame it stays in view, and two reads
 * of one ISBN are two copies of that title. A typed or wedged code is never
 * held back: two copies of one title scanned in a row are two scans.
 */
const CAMERA_REPEAT_MS = 3000;

/** What each refusal that will not change says; every one counts the scans dropped. */
const REFUSED: Record<Refusal["why"], MessageKey> = {
  closed: "stocktake.refused.closed",
  full: "stocktake.refused.full",
  gone: "stocktake.refused.gone",
  refused: "stocktake.refused.refused",
};

interface WalkProps {
  id: number;
  fileHere?: FileHereSlot;
  /** Whether the reader is an admin, who alone files into a marked collection. */
  isAdmin?: boolean;
}

/**
 * One walk by its id: scanning while it is open, its frozen result once closed.
 *
 * **The scans are held here rather than in the open view**, so a push refused
 * because the walk closed on another device is still counted and said once the
 * walk is drawn closed.
 */
export default function Walk({ id, fileHere, isAdmin = false }: WalkProps) {
  const sightings = useSightings(id);
  return (
    <>
      {sightings.refused && <Refused refusal={sightings.refused} />}
      <Shown
        id={id}
        sightings={sightings}
        fileHere={fileHere}
        isAdmin={isAdmin}
      />
    </>
  );
}

function Refused({ refusal }: { refusal: Refusal }) {
  const { t } = useTranslation();
  return (
    <p role="alert">{t(REFUSED[refusal.why], { count: refusal.dropped })}</p>
  );
}

function Shown({
  id,
  sightings,
  fileHere,
  isAdmin,
}: {
  id: number;
  sightings: UseSightingsResult;
  fileHere?: FileHereSlot;
  isAdmin: boolean;
}) {
  const { t } = useTranslation();
  const stocktake = useStocktake(id);
  const loss = useAdminCopyLoss(isAdmin, stocktake.reread);
  const returnNow = useReturnNow(stocktake.reread);
  if (stocktake.isLoading) return <Spinner label={t("common.loading")} />;
  // A walk that is gone keeps the copy last read, which would offer scanning;
  // `Refused` has said why.
  if (sightings.refused?.why === "gone") return <Another />;
  if (stocktake.walk === undefined)
    return (
      <ErrorState
        error={stocktake.error}
        fallback={t("stocktake.loadFailed")}
      />
    );
  return stocktake.walk.closed_at ? (
    <Closed walk={stocktake.walk} loss={loss} returnNow={returnNow} />
  ) : (
    <Open
      walk={stocktake.walk}
      sightings={sightings}
      fileHere={fileHere}
      target={filingTarget(stocktake.walk, isAdmin)}
      reread={stocktake.reread}
      loss={loss}
      returnNow={returnNow}
    />
  );
}

function Another() {
  const { t } = useTranslation();
  return (
    <Link to="/stocktake" className="text-sm underline">
      {t("stocktake.another")}
    </Link>
  );
}

function Closed({
  walk,
  loss,
  returnNow,
}: {
  walk: StocktakeOut;
  loss?: UseCopyLossResult;
  returnNow: UseReturnNowResult;
}) {
  const { t, locale } = useTranslation();
  return (
    <section className="space-y-4">
      <h2 className="text-xl font-semibold">
        {t("stocktake.checked", {
          location: shelfWalked(walk.location, walk.collection?.name, t),
          date: longMonthDate(walk.closed_at, locale),
        })}
      </h2>
      <p>{t("stocktake.scanned", { count: walk.report.sightings })}</p>
      <Report report={walk.report} loss={loss} returnNow={returnNow} />
      <Another />
    </section>
  );
}

/**
 * Where this reader may file what the walk saw, or null: the location walked,
 * or the collection walked where it is open or the reader is an admin (owner,
 * Q263 of ticket 824). The walk's route refuses the rest on the server; this
 * keeps a member from being offered a button that answers 403. A walk of a
 * collection no longer named offers nothing.
 */
function filingTarget(
  walk: StocktakeOut,
  isAdmin: boolean,
): FilingTarget | null {
  if (walk.location != null) return { location: walk.location };
  const collection = walk.collection;
  if (collection == null) return null;
  if (collection.access !== CollectionAccess.open && !isAdmin) return null;
  return { walk: walk.id, collection: collection.name };
}

function Open({
  walk,
  sightings,
  fileHere: FileHere,
  target,
  reread,
  loss,
  returnNow,
}: {
  walk: StocktakeOut;
  sightings: UseSightingsResult;
  fileHere?: FileHereSlot;
  /** Where the slot files, or null where this walk files nothing for this reader. */
  target: FilingTarget | null;
  /** Read the live report again, once copies were filed on this shelf. */
  reread: () => void;
  /** Mark lost and Found on the lists, for an admin; absent for anybody else. */
  loss?: UseCopyLossResult;
  /** Return it now beside each copy seen while out (ticket 866). */
  returnNow: UseReturnNowResult;
}) {
  const { t } = useTranslation();
  const closing = useCloseWalk(walk.id);
  // A button that unmounts on success drops focus to the page, and the
  // wedge's next scan would be typed into nothing.
  const field = useRef<HTMLInputElement>(null);
  const refocus = () => field.current?.focus();
  const fileHere =
    FileHere == null || target == null
      ? undefined
      : (copies: StocktakeOut["report"]["unexpected"]) => (
          <FileHere
            copies={copies}
            target={target}
            onFiled={() => {
              reread();
              refocus();
            }}
          />
        );

  return (
    <section className="space-y-4">
      <h2 className="text-xl font-semibold">
        {t("stocktake.checking", {
          location: shelfWalked(walk.location, walk.collection?.name, t),
        })}
      </h2>
      {/* A scan taken while the close is out would land after the result froze. */}
      <ScanField
        onScan={sightings.scan}
        field={field}
        disabled={closing.isClosing}
      />
      <Count
        recorded={sightings.recorded ?? walk.report.sightings}
        waiting={sightings.waiting}
      />
      {sightings.error != null && (
        <div role="alert" className="space-y-2">
          <p>{t("stocktake.sendFailed")}</p>
          <Button
            size="sm"
            onClick={() => {
              sightings.sendAgain();
              refocus();
            }}
          >
            {t("stocktake.sendAgain")}
          </Button>
        </div>
      )}
      <CopySearch stocktakeId={walk.id} disabled={closing.isClosing} />
      <Report
        report={walk.report}
        fileHere={fileHere}
        loss={loss}
        returnNow={returnNow}
      />
      {closing.error != null && (
        <ErrorState
          error={closing.error}
          fallback={t("stocktake.closeFailed")}
        />
      )}
      {/* Closing with scans unsent would freeze a result without them. */}
      <Button
        variant="secondary"
        disabled={sightings.waiting > 0 || closing.isClosing}
        onClick={closing.close}
      >
        {t("stocktake.close")}
      </Button>
    </section>
  );
}

function Count({ recorded, waiting }: { recorded: number; waiting: number }) {
  const { t } = useTranslation();
  return (
    <p role="status">
      {t("stocktake.scanned", { count: recorded + waiting })}
      {waiting > 0 && ` · ${t("stocktake.waiting", { count: waiting })}`}
    </p>
  );
}

/** The scan field and the camera; an unreadable code is said and never sent. */
function ScanField({
  onScan,
  field,
  disabled,
}: {
  onScan: (code: string) => void;
  field: RefObject<HTMLInputElement | null>;
  disabled: boolean;
}) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState("");
  const [camera, setCamera] = useState(false);
  // Counted rather than a flag, so a second unreadable code redraws the alert
  // and a screen reader says it again.
  const [unreadable, setUnreadable] = useState(0);
  const [refused, setRefused] = useState<ScanRefusal>("unreadable");
  const lastRead = useRef({ code: "", at: 0 });

  function read(raw: string) {
    const destination = routeScan("stocktake", raw);
    setUnreadable((count) => (destination.to === "refused" ? count + 1 : 0));
    if (destination.to === "refused") setRefused(destination.reason);
    if (destination.to === "sighting") onScan(destination.code.trim());
  }

  function fromCamera(code: string) {
    const now = Date.now();
    const held = stillInView(lastRead.current, code, now);
    lastRead.current = { code, at: now };
    if (!held) read(code);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (typed.trim() === "") return;
    read(typed);
    setTyped("");
  }

  return (
    <>
      <form onSubmit={submit} className="space-y-2">
        <label className="block">
          <span className="text-sm">{t("desk.code")}</span>
          <input
            ref={field}
            className={`w-full rounded-lg border p-2 ${modeAccent("stocktake")}`}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            disabled={disabled}
            autoComplete="off"
            autoFocus
          />
        </label>
        <Button
          type="button"
          variant="ghost"
          onClick={() => setCamera((on) => !on)}
        >
          {t(camera ? "desk.cameraOff" : "desk.cameraOn")}
        </Button>
      </form>
      {camera && !disabled && (
        <BarcodeScanner active reads="labels" onDetected={fromCamera} />
      )}
      <Unreadable key={unreadable} times={unreadable} reason={refused} />
    </>
  );
}

/**
 * Whether the camera is still on the code it last read, so a code held in view
 * counts once while the same code read again later counts again.
 */
function stillInView(
  last: { code: string; at: number },
  code: string,
  now: number,
): boolean {
  return code === last.code && now - last.at < CAMERA_REPEAT_MS;
}

/**
 * Says an unreadable code was not sent. Its caller keys it on the count, so a
 * second one redraws the alert and a screen reader says it again.
 */
function Unreadable({ times, reason }: { times: number; reason: ScanRefusal }) {
  const { t } = useTranslation();
  if (times === 0) return null;
  return <p role="alert">{t(refusalText(reason))}</p>;
}

/**
 * Finding a copy that carries no code: search the walk's owned copies, then
 * choose the one in hand. Each shows its number, its old number and its shelf,
 * so two copies of one title are told apart.
 */
function CopySearch({
  stocktakeId,
  disabled,
}: {
  stocktakeId: number;
  /** A tick taken while the close is out would land after the result froze. */
  disabled: boolean;
}) {
  const { t } = useTranslation();
  const copies = useCopySearch(stocktakeId);
  const [typed, setTyped] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    copies.search(typed);
  }

  return (
    <section aria-label={t("stocktake.search.title")} className="space-y-2">
      <form onSubmit={submit} className="space-y-2">
        <label className="block">
          <span className="text-sm">{t("stocktake.search.label")}</span>
          <input
            className="w-full rounded-lg border p-2"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
          />
        </label>
        <Button
          type="submit"
          variant="secondary"
          disabled={typed.trim().length < SEARCH_MIN}
        >
          {t("stocktake.search.submit")}
        </Button>
      </form>
      {copies.isSearching && <Spinner label={t("common.loading")} />}
      {copies.searchError != null && (
        <ErrorState
          error={copies.searchError}
          fallback={t("stocktake.search.failed")}
        />
      )}
      {copies.found?.length === 0 && <p>{t("stocktake.search.none")}</p>}
      {copies.found !== undefined && copies.found.length > 0 && (
        <ul className="space-y-2">
          {copies.found.map((copy) => (
            <Candidate
              key={copy.book_id}
              copy={copy}
              ticked={copies.ticked.has(copy.book_id)}
              disabled={disabled || copies.ticking !== null}
              onChoose={() => copies.tick(copy.book_id)}
            />
          ))}
        </ul>
      )}
      {copies.tickError != null && (
        <ErrorState
          error={copies.tickError}
          fallback={t("stocktake.search.tickFailed")}
        />
      )}
    </section>
  );
}

function Candidate({
  copy,
  ticked,
  disabled,
  onChoose,
}: {
  copy: StocktakeCandidateOut;
  ticked: boolean;
  disabled: boolean;
  onChoose: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li className="flex items-center justify-between gap-2 rounded-lg border p-2">
      <div>
        <p className="font-medium">{copy.title}</p>
        {copy.author && <p className="text-sm">{copy.author}</p>}
        <p className="text-sm">
          {copy.accession
            ? t("stocktake.search.number", { number: copy.accession })
            : t("stocktake.search.unnumbered")}
          {copy.existing_number &&
            ` · ${t("stocktake.search.oldNumber", { number: copy.existing_number })}`}
        </p>
        <p className="text-sm">
          {copy.location
            ? t("stocktake.shelvedAt", { location: copy.location })
            : t("stocktake.noShelf")}
        </p>
      </div>
      {ticked ? (
        <span>{t("stocktake.search.ticked")}</span>
      ) : (
        <Button size="sm" disabled={disabled} onClick={onChoose}>
          {t("stocktake.search.choose")}
        </Button>
      )}
    </li>
  );
}

/**
 * Mark lost on the missing list and Found on the unexpected one, for an admin
 * in their own session (ticket 844); a station passes no admin, and the book
 * routes refuse a member in library mode. A mark reads the open walk again,
 * since a lost copy is no longer expected on the shelf.
 */
function useAdminCopyLoss(
  isAdmin: boolean,
  reread: () => void,
): UseCopyLossResult | undefined {
  const loss = useCopyLoss(reread);
  return isAdmin ? loss : undefined;
}
