import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type RefObject,
} from "react";

import { Link } from "react-router-dom";

import type {
  DeskResultOut,
  DeskResultOutOutcome,
} from "../../api/generated/model";
import { useLibraryMode, useWaitingAtTheDesk } from "../../app/hooks";
import { ApiError } from "../../api/mutator";
import { Button, ConfirmDialog, errorText } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { endOfDayInstant } from "../../lib/date";
import { routeScan, type Destination } from "../../lib/scanRouting";
import {
  BarcodeScanner,
  DeskCopyList,
  HeldFor,
  ScanModes,
  modeAccent,
  type StripMode,
} from "../components";
import FeesDue from "./components/FeesDue";
import HeldPatron from "./components/HeldPatron";
import {
  useCardRead,
  useDesk,
  useDeskHold,
  type DeskRequest,
  type DeskTarget,
  type UseBookDropResult,
  type UseCardReadResult,
  type UseDeskHoldResult,
  type UseDeskResult,
} from "./hooks";
import type { DeskMode } from "./types";

/** The refusals the desk words itself, by the `code` the server sent. */
const REFUSALS: Record<string, MessageKey> = {
  not_out: "desk.refused.notOut",
  loan_limit: "desk.refused.loanLimit",
  card_withdrawn: "desk.refused.cardWithdrawn",
  renewals_exhausted: "desk.refused.renewalsExhausted",
  too_soon: "desk.refused.tooSoon",
  renewed_just_now: "desk.refused.renewedJustNow",
  reading_room: "desk.refused.readingRoom",
  no_loan_period: "desk.refused.noLoanPeriod",
  not_lendable: "desk.refused.notLendable",
  damaged: "desk.refused.damaged",
  digital_copy: "desk.refused.digitalCopy",
  reserved_at_a_station: "desk.refused.reservedAtAStation",
  restricted: "desk.refused.restricted",
  approval_at_a_station: "desk.refused.approvalAtAStation",
  loan_already_requested: "desk.refused.alreadyRequested",
  wanted: "desk.refused.wanted",
  claimed_returned: "desk.refused.claimedReturned",
  fees_due: "desk.refused.feesDue",
  patron_blocked: "desk.refused.patronBlocked",
  already_out: "desk.refused.alreadyOut",
  held_for_another: "desk.refused.heldForAnother",
};

/**
 * The refusals with no `code`, worded by their status and the mode that drew
 * them. A declared 403 carries a string `detail` and so no code. Renew alone
 * words one, because the renew route's only 403 is another member's loan; a
 * 403 on another mode, such as checkout refusing a member demoted mid session,
 * reads as the general error, since there it means something else. Checkout
 * words a 422, the one a picked due date draws (ticket 857): past the
 * patron's hard due date, or a reading room copy, which is lent for the day.
 * Return words its own, the one a book drop day outside the last week draws
 * (ticket 852).
 */
const SHARED_BY_STATUS: Record<number, MessageKey> = {
  400: "desk.refused.unreadable",
  404: "desk.refused.notFound",
};
const BY_STATUS: Record<DeskMode, Record<number, MessageKey>> = {
  return: { ...SHARED_BY_STATUS, 422: "desk.refused.returnedOn" },
  renew: { ...SHARED_BY_STATUS, 403: "desk.refused.notYours" },
  checkout: { ...SHARED_BY_STATUS, 422: "desk.refused.dueDate" },
  lost: SHARED_BY_STATUS,
  use: SHARED_BY_STATUS,
};

/** How long a repeat of one code counts as the same scan. */
const REPEAT_WINDOW_MS = 3000;

/** How long a held card waits for the next scan before it is dropped. */
const CARD_IDLE_MS = 2 * 60 * 1000;

/** No card held. One object, so a clear of no card renders nothing again. */
const NO_CARD = { card: "" };

const MODES: {
  mode: DeskMode;
  label: MessageKey;
  lends?: boolean;
  declares?: boolean;
  /** Offered in library mode alone, whose statistics count it. */
  library?: boolean;
}[] = [
  { mode: "return", label: "desk.mode.return" },
  { mode: "renew", label: "desk.mode.renew" },
  { mode: "checkout", label: "desk.mode.checkout", lends: true },
  { mode: "lost", label: "desk.mode.lost", declares: true },
  { mode: "use", label: "desk.mode.use", library: true },
];

export interface DeskPageProps {
  canCheckOut: boolean;
  /** Whether the session is an admin's: only an admin passes a loan limit. */
  isAdmin?: boolean;
  /** The scanning modes the strip offers; a joined station is offered fewer. */
  modes?: readonly StripMode[];
  /**
   * A joined station, where no loan limit is passed whoever the station acts
   * as: the server refuses the acknowledgement, since passing a limit is a
   * person's decision and the trace would name somebody who was not there.
   */
  atStation?: boolean;
  /**
   * Book drop mode (ticket 852), handed in by `MembersDesk`; none at a
   * station, which may not date a return (owner, Q410) and whose screen
   * never reaches the route that reads the book drop day.
   */
  bookDrop?: UseBookDropResult;
}

/**
 * The circulation desk: return, renew and check out by scanning (ticket 25).
 *
 * A keyboard wedge types into the code field and ends with Enter, so the field
 * is the scanner; the camera is there for a desk without one, and reads labels,
 * ISBNs and library cards alike. A card scanned either way is held for a check
 * out, never sent as a copy. **The screen faces the queue**: nothing on it names
 * a borrower, and the server sends none to name. A held card owing fees shows
 * a mark with no amount, and the payment panel behind it shows the amount.
 *
 * **Declare lost is a mode here** for an admin and at any station (owner,
 * Q233), since a station lists no loans: the copy is named by its code, asked
 * about first, and charged the computed replacement. Typing an amount is an
 * admin's, on the loan list or the patron's record (Q254).
 *
 * **Used here is a mode in library mode**: a copy read in the building and
 * left for the desk is counted as a use without a loan (analytics A16), for
 * the statistics alone: nothing about the copy changes.
 *
 * **A hold code off a patron's record holds that patron here** (ticket 825
 * phase 9, Q137): every copy scanned then is returned or lent for them, as on
 * the record, until Let go, a card, another mode, or ten minutes with no
 * scan (Q347).
 */
export default function DeskPage({
  canCheckOut,
  isAdmin = false,
  modes,
  atStation = false,
  bookDrop,
}: DeskPageProps) {
  const { t } = useTranslation();
  const desk = useDesk();
  const [mode, setMode] = useState<DeskMode>("return");
  const [code, setCode] = useState("");
  const [draft, setDraft] = useState("");
  const held = useHeldCard();
  const cardRead = useCardRead();
  const holding = useDeskHold();
  const scan = useDeskScans(
    mode,
    held,
    desk,
    cardRead,
    holding,
    returnedOn(bookDrop),
  );
  const [camera, setCamera] = useState(false);
  const { canDeclare, mayPassALimit } = deskRights(isAdmin, atStation);
  const codeField = useRef<HTMLInputElement>(null);

  // A mode chosen under a hold lets go of it: a held scan returns or lends by
  // the copy's state alone, so the mode shown would not be the one done.
  function changeMode(next: DeskMode) {
    setMode(next);
    setDraft("");
    scan.clearLocal();
    scan.letGoOfPatron();
  }

  // Typing in the card field lets go of the patron held, card or hold, so a
  // copy scanned before the typed card is committed is refused rather than
  // lent on the previous patron's.
  function typeCard(value: string) {
    setDraft(value);
    scan.letGoOfPatron();
  }

  function commitDraft() {
    if (draft.trim() !== "") scan.holdCard(draft.trim());
    setDraft("");
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (code.trim() === "") return;
    scan.scanned(code.trim());
    setCode("");
  }

  return (
    <div className="mx-auto max-w-2xl space-y-4 p-4">
      <ScanModes current="circulate" modes={modes} />
      <h1 className="text-2xl font-semibold">{t("desk.title")}</h1>
      <PickupsLink atStation={atStation} />
      <ModeTabs
        mode={mode}
        canCheckOut={canCheckOut}
        canDeclare={canDeclare}
        onChange={changeMode}
      />

      <form onSubmit={submit} className="space-y-2">
        {mode === "checkout" && (
          <CheckoutFields
            draft={draft}
            card={held.card}
            onType={typeCard}
            onCommit={commitDraft}
            cardRead={cardRead}
            holding={holding}
            dueOn={scan.dueOn}
            onDueOn={scan.setDueOn}
            codeField={codeField}
          />
        )}
        {mode === "return" && bookDrop !== undefined && (
          <BookDropFields bookDrop={bookDrop} next={codeField} />
        )}
        <TextField
          label={t("desk.code")}
          value={code}
          onChange={setCode}
          inputRef={codeField}
          autoFocus
          accent={modeAccent("circulate")}
        />
        <div className="flex gap-2">
          <Button type="submit" disabled={desk.isPending}>
            {t(labelOf(mode))}
          </Button>
          <Button
            type="button"
            variant="ghost"
            onClick={() => setCamera((on) => !on)}
          >
            {t(camera ? "desk.cameraOff" : "desk.cameraOn")}
          </Button>
        </div>
      </form>

      {camera && (
        <BarcodeScanner active reads="desk" onDetected={scan.scanned} />
      )}
      <Feedback
        holding={holding}
        local={scan.local}
        desk={desk}
        card={held.card}
        mayPassALimit={mayPassALimit}
        atStation={atStation}
        onPick={(bookId) => scan.sendCopy({ book_id: bookId })}
      />
      <DeclareQuestion
        asking={scan.asking}
        onDeclare={scan.declare}
        onClose={scan.dropAsking}
      />
    </div>
  );
}

/**
 * What the session may do at the desk: an admin, or anyone at a station,
 * declares a loan lost (Q233); an admin alone passes a loan limit, and never
 * at a station, where the server refuses the acknowledgement.
 */
function deskRights(isAdmin: boolean, atStation: boolean) {
  return {
    canDeclare: isAdmin || atStation,
    mayPassALimit: isAdmin && !atStation,
  };
}

/**
 * The way to the fetch inbox, with how many wait, in library mode alone
 * (Q109). A joined station reaches it at its own route, outside the shell.
 */
function PickupsLink({ atStation }: { atStation: boolean }) {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();
  const waiting = useWaitingAtTheDesk();
  if (!libraryMode) return null;
  return (
    <Link
      to={atStation ? "/pickups" : "/desk/pickups"}
      className="text-sm font-medium text-accent-700 dark:text-accent-200"
    >
      {waiting
        ? t("desk.pickupsWaiting", { count: waiting })
        : t("desk.pickups")}
    </Link>
  );
}

/** A scanned copy the desk asks about before declaring its loan lost. */
type AskedCopy = { scanned: string };

/**
 * The desk's question before a declare, naming the code it asks about, so the
 * copy confirmed is the copy the desk read.
 */
function DeclareQuestion({
  asking,
  onDeclare,
  onClose,
}: {
  asking: AskedCopy | null;
  onDeclare: (target: AskedCopy) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  if (asking === null) return null;
  return (
    <ConfirmDialog
      title={t("desk.lostTitle", { code: asking.scanned })}
      confirmLabel={t("loans.declareLost")}
      onConfirm={() => onDeclare(asking)}
      onClose={onClose}
    >
      <p>{t("desk.lostExplain")}</p>
    </ConfirmDialog>
  );
}

/**
 * Whether a copy sent in this mode is asked about first: a scan to declare
 * lost is. A copy picked from the list that scan answered is not asked about
 * again.
 */
function asksFirst(mode: DeskMode, target: DeskTarget): target is AskedCopy {
  return mode === "lost" && "scanned" in target;
}

/**
 * The day a return is dated, as `useDeskScans` takes it: empty for now (book
 * drop off, or none at a station), or null while book drop is on and its day
 * has not arrived (ticket 852).
 */
function returnedOn(bookDrop: UseBookDropResult | undefined): string | null {
  if (bookDrop?.waiting) return null;
  return bookDrop?.day ?? "";
}

/**
 * The refusal the desk makes before sending a copy, if any: a check out with
 * no card held, or a return while book drop's day is still on its way, which
 * sent would go out dated now while the switch shows it dated.
 */
function refusedBeforeSending(
  mode: DeskMode,
  card: string,
  droppedOn: string | null,
): MessageKey | null {
  if (mode === "checkout" && card === "") return "desk.refused.cardFirst";
  if (mode === "return" && droppedOn === null)
    return "desk.refused.bookDropWaiting";
  return null;
}

/**
 * What a read does at the desk, in the mode given: a card is held, a copy is
 * sent, and a refusal the desk makes before sending anything is `local`, shown
 * over the server's.
 */
function useDeskScans(
  mode: DeskMode,
  held: ReturnType<typeof useHeldCard>,
  desk: UseDeskResult,
  cardRead: UseCardReadResult,
  holding: UseDeskHoldResult,
  droppedOn: string | null,
) {
  const [local, setLocal] = useState<MessageKey | null>(null);
  const lastRead = useRef({ code: "", at: 0 });
  // A scan to declare lost waits here for its confirmation.
  const [asking, setAsking] = useState<AskedCopy | null>(null);
  // The day picked for a check out (ticket 857), empty for the patron's terms.
  const [dueOn, setDueOn] = useState("");

  // The desk holds one patron, however they came: a card scanned or typed,
  // or a hold code. Each lets go of the one before, a hold whose code is
  // still being spent included, so every lend reads the one patron held and
  // none goes to a patron the screen no longer shows. The day picked goes
  // with them, so the next patron is never lent to it unasked.
  function letGoOfPatron() {
    held.clear();
    holding.letGo();
    setDueOn("");
  }

  // A card is checkout's alone: in return or renew it names no copy, and
  // sending it would be worded as a code nothing carries. It still ends a
  // hold: it says another patron is at the desk.
  function takeCard(card: string) {
    if (mode === "checkout") return holdCard(card);
    letGoOfPatron();
    setLocal("desk.refused.cardHere");
  }

  // A card answers "Scan the card first.", so that alert goes with it. Held
  // in checkout alone, whose card read is the same lender's: an admin's, and
  // every member's in library mode.
  function holdCard(card: string) {
    setLocal(null);
    letGoOfPatron();
    held.hold(card);
    cardRead.read(card);
  }

  // Refused here rather than by the server's 422, so the desk says what to do.
  // A copy refused so was never sent, so its rescan once the card is held, or
  // once the book drop day has arrived, is no repeat: forgetting it keeps the
  // repeat window from swallowing that.
  function sendCopy(target: DeskTarget) {
    setLocal(null);
    const refusal = refusedBeforeSending(mode, held.card, droppedOn);
    if (refusal !== null) {
      lastRead.current = { code: "", at: 0 };
      setLocal(refusal);
    } else if (asksFirst(mode, target)) setAsking(target);
    else
      desk.act({
        mode,
        target,
        cardNumber: held.card,
        dueAt: dueAtFor(mode, dueOn),
        returnedOn: mode === "return" ? droppedOn : null,
      });
  }

  function declare(target: AskedCopy) {
    desk.act({ mode: "lost", target, cardNumber: "" });
  }

  // A hold code holds its patron and a card holds theirs, each in place of
  // the one before (`letGoOfPatron`); under a hold a copy goes to the patron
  // held. The card held before a code is let go of here rather than by
  // `letGoOfPatron`, whose Let go would forget the hold a repeat of its own
  // code must keep; kept, the card would outlive the hold, since every scan
  // under it touches the card, and take the next copy after Let go. The day
  // picked goes too: a held scan lends on the terms' date, and the field
  // hides while the hold is open, so a date left showing would be ignored.
  function routed(destination: Destination) {
    if (destination.to === "hold") {
      setLocal(null);
      held.clear();
      setDueOn("");
      return holding.take(destination.code);
    }
    if (destination.to === "card") return takeCard(destination.card);
    readOtherwise(destination, holding, sendCopy);
  }

  // A read under the declare question is dropped: a neighbouring label in
  // the camera's view would otherwise replace the copy asked about, and
  // Confirm would declare that one and charge its patron.
  function scanned(read: string) {
    if (asking !== null) return;
    const now = Date.now();
    const repeat = isRepeat(lastRead.current, read, now);
    lastRead.current = { code: read, at: now };
    if (repeat) return;
    held.touch();
    routed(routeScan("circulate", read));
  }

  return {
    local,
    clearLocal: () => setLocal(null),
    letGoOfPatron,
    holdCard,
    sendCopy,
    scanned,
    asking,
    declare,
    dropAsking: () => setAsking(null),
    dueOn,
    setDueOn,
  };
}

/**
 * The day picked goes as its last second here, as the book page's lend sends
 * it (`endOfDayInstant`), and with a check out alone.
 */
function dueAtFor(mode: DeskMode, dueOn: string): string | null {
  return mode === "checkout" ? endOfDayInstant(dueOn) : null;
}

/**
 * A read that is neither a hold code nor a card: a copy goes to the patron
 * held where a hold is live, and is sent as the mode says otherwise. Any read
 * clears what a hold that ended left on the screen.
 */
function readOtherwise(
  destination: Destination,
  holding: UseDeskHoldResult,
  sendCopy: (target: DeskTarget) => void,
) {
  const holdingNow = holding.until !== null;
  if (!holdingNow && holdShown(holding)) holding.letGo();
  if (destination.to !== "desk") return;
  if (holdingNow) holding.scan({ scanned: destination.scanned });
  else sendCopy({ scanned: destination.scanned });
}

/**
 * The camera reports a barcode on every frame it stays in view, and a
 * handheld scanner that double reads types the code twice. A second read of
 * the same code within the window is that same scan, and acting on it would
 * renew a loan twice or count one use in the building as two: the server
 * refuses a second return or checkout, and nothing refuses a second renewal
 * or a second use, since two real uses of one copy are two.
 */
function isRepeat(
  last: { code: string; at: number },
  read: string,
  now: number,
): boolean {
  return read === last.code && now - last.at < REPEAT_WINDOW_MS;
}

/**
 * What a check out adds above the code field: the card, its fees mark, and
 * the due date, which hides while a hold is open since a held scan lends on
 * the patron's terms. Enter in the card field moves on to the code field.
 */
function CheckoutFields({
  draft,
  card,
  onType,
  onCommit,
  cardRead,
  holding,
  dueOn,
  onDueOn,
  codeField,
}: {
  draft: string;
  card: string;
  onType: (value: string) => void;
  onCommit: () => void;
  cardRead: UseCardReadResult;
  holding: UseDeskHoldResult;
  dueOn: string;
  onDueOn: (value: string) => void;
  codeField: RefObject<HTMLInputElement | null>;
}) {
  return (
    <>
      <CardField
        draft={draft}
        card={card}
        onChange={onType}
        onBlur={onCommit}
        onEnter={() => codeField.current?.focus()}
      />
      <FeesMark card={card} cardRead={cardRead} />
      {holding.until === null && (
        <DayField
          label="desk.dueDate"
          value={dueOn}
          onChange={onDueOn}
          next={codeField}
        />
      )}
    </>
  );
}

/** The card field of a check out, and the card it holds. */
function CardField({
  draft,
  card,
  onChange,
  onBlur,
  onEnter,
}: {
  draft: string;
  card: string;
  onChange: (value: string) => void;
  onBlur: () => void;
  onEnter: () => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <TextField
        label={t("desk.card")}
        value={draft}
        onChange={onChange}
        onBlur={onBlur}
        onEnter={onEnter}
      />
      {card !== "" && (
        // The last four alone: the screen faces the queue, and a whole
        // number is enough to request a book in its holder's name.
        <p className="text-sm">
          {t("desk.cardHeld", { last: card.slice(-4) })}
        </p>
      )}
    </>
  );
}

/**
 * The due date of a check out (ticket 857): left empty, the patron's terms
 * set it; picked, the server holds it to their hard due date. Enter, a full
 * date picked or pasted from a context menu, and a full date typed and left
 * alone for `DUE_SETTLES_MS`, each hand focus to `next`: a keyboard wedge types into
 * the field with focus, so a scan landing here would overwrite the date and
 * lend nothing. Not on a typed full date at once:
 * retyping one segment of a date already set makes a full date at its first
 * digit, and the second would land in `next`. A year counts as full only at
 * four digits and no leading zero.
 *
 * The day a book drop return is dated (ticket 852) is the same field, for
 * the same wedge, held to the days the server allows by `min` and `max`.
 */
function DayField({
  label,
  value,
  onChange,
  next,
  min,
  max,
}: {
  label: MessageKey;
  value: string;
  onChange: (value: string) => void;
  next: RefObject<HTMLInputElement | null>;
  min?: string;
  max?: string;
}) {
  const { t } = useTranslation();
  const field = useRef<HTMLInputElement>(null);
  // Set by a key; cleared by the change it makes, by its keyup, and by a blur,
  // since Enter and Tab move the focus before their keyup. Left set, the next
  // calendar pick would wait as if typed.
  const typed = useRef(false);
  // The wait for a typed date to settle, restarted by every key and change in
  // the field, so a key restarts it. The date is read when the wait ends, so
  // a date cleared or left partial by then moves nothing.
  const wait = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const settle = () => {
    clearTimeout(wait.current);
    wait.current = setTimeout(() => {
      moveOnOnceSettled(field.current, next);
    }, DUE_SETTLES_MS);
  };
  useEffect(() => () => clearTimeout(wait.current), []);
  return (
    <label className="block">
      <span className="text-sm">{t(label)}</span>
      <input
        ref={field}
        type="date"
        min={min}
        max={max}
        className="w-full rounded-lg border border-paper-300 p-2"
        value={value}
        onChange={(event) => {
          const picked = !typed.current;
          typed.current = false;
          onChange(event.target.value);
          settle();
          // No key held since the last change: the calendar or a context menu
          // paste (Ctrl+V sends keys, so it waits), so no segment is being
          // retyped, and a scan may follow at once.
          if (picked && FULL_DATE.test(event.target.value))
            next.current?.focus();
        }}
        onKeyDown={(event) => {
          typed.current = true;
          settle();
          if (event.key !== "Enter") return;
          event.preventDefault();
          next.current?.focus();
        }}
        onKeyUp={() => {
          typed.current = false;
        }}
        onBlur={() => {
          typed.current = false;
        }}
      />
    </label>
  );
}

/**
 * The end of a typed date's wait: a full date in the field hands focus to
 * `next`. Only from the field: a date set while the focus is elsewhere moves
 * nothing. The field is read when the wait ends, not when it starts.
 */
function moveOnOnceSettled(
  input: HTMLInputElement | null,
  next: RefObject<HTMLInputElement | null>,
) {
  if (
    input !== null &&
    document.activeElement === input &&
    FULL_DATE.test(input.value)
  )
    next.current?.focus();
}

const FULL_DATE = /^[1-9]\d{3}-\d{2}-\d{2}$/;

/** How long a full due date waits without a key before the focus moves on. */
const DUE_SETTLES_MS = 1000;

/**
 * Book drop mode (ticket 852): a switch, and while on, the day every return
 * is dated, the last open day until another is picked within the last week
 * (owner, Q391). The switch hands focus back to the code field, so the
 * wedge's next scan is a copy rather than a keypress on the box. Emptying
 * the day goes back to the last open day rather than to now: only the
 * switch dates returns now again. A day the server failed to give leaves the
 * switch off and says so.
 */
function BookDropFields({
  bookDrop,
  next,
}: {
  bookDrop: UseBookDropResult;
  next: RefObject<HTMLInputElement | null>;
}) {
  const { t } = useTranslation();
  return (
    <>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={bookDrop.on}
          onChange={(event) => {
            bookDrop.turn(event.target.checked);
            next.current?.focus();
          }}
        />
        {t("desk.bookDrop")}
      </label>
      {bookDrop.failed && <p role="alert">{t("desk.bookDropFailed")}</p>}
      {bookDrop.on && bookDrop.window !== undefined && (
        <DayField
          label="desk.returnedOn"
          value={bookDrop.day}
          onChange={bookDrop.pick}
          next={next}
          min={bookDrop.window.earliest}
          max={bookDrop.window.today}
        />
      )}
    </>
  );
}

/**
 * The held card's fees due mark, once the server has answered for this card.
 * A payment reads the card again, so a settled bill takes the mark away.
 */
function FeesMark({
  card,
  cardRead,
}: {
  card: string;
  cardRead: UseCardReadResult;
}) {
  const answer = card === "" ? null : cardRead.answerFor(card);
  if (answer === null || !answer.fees_due) return null;
  return (
    <FeesDue
      key={answer.patron_id}
      patronId={answer.patron_id}
      onPaid={() => cardRead.read(card)}
    />
  );
}

/**
 * The hold where the desk shows it (`holdShown`); else the desk's own refusal
 * where it made one, and the server's answer otherwise.
 */
function Feedback({
  holding,
  local,
  desk,
  card,
  mayPassALimit,
  atStation,
  onPick,
}: {
  holding: UseDeskHoldResult;
  local: MessageKey | null;
  desk: UseDeskResult;
  card: string;
  mayPassALimit: boolean;
  atStation: boolean;
  onPick: (bookId: number) => void;
}) {
  const { t } = useTranslation();
  if (holdShown(holding))
    return <HeldPatron holding={holding} mayOverride={mayPassALimit} />;
  if (local) return <p role="alert">{t(local)}</p>;
  return (
    <>
      <Refusal
        desk={desk}
        card={card}
        mayPassALimit={mayPassALimit}
        atStation={atStation}
      />
      <Answer desk={desk} onPick={onPick} />
    </>
  );
}

/**
 * Whether the desk shows the hold rather than its own answer: while a patron
 * is held, and after a hold ends or a code is refused, until the next scan.
 */
function holdShown(holding: UseDeskHoldResult): boolean {
  return holding.until !== null || holding.ended || holding.error != null;
}

function labelOf(mode: DeskMode): MessageKey {
  return MODES.find((entry) => entry.mode === mode)!.label;
}

function ModeTabs({
  mode,
  canCheckOut,
  canDeclare,
  onChange,
}: {
  mode: DeskMode;
  canCheckOut: boolean;
  canDeclare: boolean;
  onChange: (mode: DeskMode) => void;
}) {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();
  const offered = MODES.filter(
    (entry) =>
      (canCheckOut || !entry.lends) &&
      (canDeclare || !entry.declares) &&
      (libraryMode || !entry.library),
  );
  return (
    <div role="tablist" className="flex gap-2">
      {offered.map((entry) => (
        <Button
          key={entry.mode}
          role="tab"
          aria-selected={mode === entry.mode}
          variant={mode === entry.mode ? "primary" : "secondary"}
          onClick={() => onChange(entry.mode)}
        >
          {t(entry.label)}
        </Button>
      ))}
    </div>
  );
}

/**
 * The patron's card, held for the patron at the counter so several books lend
 * on one scan of it. **Dropped after `CARD_IDLE_MS` without a scan**, so the
 * next patron is never lent on the last one's card; `touch` is a scan.
 */
function useHeldCard() {
  // A hold or a touch is a new object even for the same card, so the timer
  // starts again on every scan; the effect listing the card alone would leave
  // the two minutes counted from the card rather than from the last scan.
  const [held, setHeld] = useState(NO_CARD);
  useEffect(() => {
    if (held.card === "") return;
    const timer = setTimeout(() => setHeld(NO_CARD), CARD_IDLE_MS);
    return () => clearTimeout(timer);
  }, [held]);
  return {
    card: held.card,
    hold: (next: string) => setHeld({ card: next }),
    touch: () => setHeld((current) => ({ card: current.card })),
    clear: () => setHeld(NO_CARD),
  };
}

function TextField({
  label,
  value,
  onChange,
  onBlur,
  onEnter,
  inputRef,
  autoFocus = false,
  accent = "border-paper-300",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
  /** Enter in this field, in place of submitting the form. */
  onEnter?: () => void;
  inputRef?: RefObject<HTMLInputElement | null>;
  autoFocus?: boolean;
  /** The border class; the scan field takes its mode's accent. */
  accent?: string;
}) {
  return (
    <label className="block">
      <span className="text-sm">{label}</span>
      <input
        ref={inputRef}
        className={`w-full rounded-lg border p-2 ${accent}`}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onBlur={onBlur}
        onKeyDown={(event) => enterIn(event, onEnter)}
        autoComplete="off"
        autoFocus={autoFocus}
      />
    </label>
  );
}

/** Hands Enter to `onEnter` where a field has one; the form submits otherwise. */
function enterIn(
  event: KeyboardEvent<HTMLInputElement>,
  onEnter: (() => void) | undefined,
) {
  if (event.key !== "Enter" || onEnter === undefined) return;
  event.preventDefault();
  onEnter();
}

/**
 * The last action's refusal, worded by its code where the desk knows it.
 *
 * "Lend anyway" resends the refused request, whose card is a copy of the one
 * held then. **It is offered only while that same card is still held**: once
 * the card is dropped or replaced, or the mode changed, a click would lend to
 * the patron who has gone. Which refusal it passes is `wayPast`.
 */
function Refusal({
  desk,
  card,
  mayPassALimit,
  atStation,
}: {
  desk: UseDeskResult;
  card: string;
  mayPassALimit: boolean;
  atStation: boolean;
}) {
  const { t } = useTranslation();
  if (desk.error === null) return null;
  const refusal = afterAReturnFirst(
    refusalOf(desk.error, desk.last?.mode),
    desk.last,
  );
  return (
    <div role="alert" className="space-y-2">
      <p>{refusal ? t(refusal) : errorText(desk.error, t("desk.failed"), t)}</p>
      <PastTheRefusal
        desk={desk}
        card={card}
        way={wayPast(refusal, mayPassALimit, mayReturnFirst(desk, atStation))}
      />
    </div>
  );
}

/**
 * What the desk says of its answer. A checkout of a copy on an approval shelf
 * by a member is `requested`: no loan yet, and saying "Done" would send the
 * copy out of the door unlent.
 */
const ANSWER_TEXT: Record<DeskResultOutOutcome, MessageKey> = {
  done: "desk.done",
  choose: "desk.choose",
  requested: "desk.requested",
  found: "desk.found",
  held: "desk.held",
  used: "desk.used",
};

/**
 * The answer's sentence. A held copy names its patron in the slip's form
 * alone, never a card digit, since the screen may face the counter (Q113),
 * with Ready beside it: the copy is in hand (`HeldFor`).
 * A found copy whose replacement was paid says a refund is due, held for a
 * patron or not, with no amount and no name (ticket 844): the patron's fees
 * hold both. A checkout or renewal cut short by the category's hard due date
 * says so (Q318): the loan is due sooner than its period would make it.
 */
function AnswerLine({ result }: { result: DeskResultOut }) {
  const { t } = useTranslation();
  return (
    <>
      {result.held ? (
        <HeldFor key={result.held.pickup_id} held={result.held} />
      ) : (
        <p role="status">{t(ANSWER_TEXT[result.outcome])}</p>
      )}
      {result.refund_due === true && <p>{t("desk.refundDue")}</p>}
      {result.at_hard_due_date === true && <p>{t("desk.atHardDueDate")}</p>}
    </>
  );
}

/**
 * "Ask an admin" where only an admin's acknowledgement would pass, else "Lend
 * anyway", or "Return and lend" for a copy still out, while the refused
 * request's card is still the one held. Not offered again for a refusal the
 * request already acknowledged: a member's checkout of an approval copy still
 * out is refused `already_out` acknowledged or not, and would loop.
 */
function PastTheRefusal({
  desk,
  card,
  way,
}: {
  desk: UseDeskResult;
  card: string;
  way: ReturnType<typeof wayPast>;
}) {
  const { t } = useTranslation();
  if (way === "ask") return <p>{t("desk.askAnAdmin")}</p>;
  const last = desk.last;
  if (way === null || last === null || last.cardNumber !== card) return null;
  if (last[way] === true) return null;
  return (
    <Button size="sm" onClick={() => desk.act({ ...last, [way]: true })}>
      {t(
        way === "acknowledgeStillOut"
          ? "desk.returnAndLend"
          : "desk.lendAnyway",
      )}
    </Button>
  );
}

/**
 * The acknowledgement that passes this refusal, "ask" where only an admin's
 * would, or null where none does. One flag per refusal, as the server keeps
 * them, so acknowledging one never passes another. Past the loan limit it is
 * an admin's alone, in their own session and never at a station
 * (`_refuse_an_acknowledge_not_an_admins_own` in `backend/routers/loans.py`).
 * Returning a copy still out to lend it is never a station's either, which
 * the server refuses (`_refuse_a_relend_at_a_station`).
 */
function wayPast(
  refusal: MessageKey | null,
  mayPassALimit: boolean,
  mayRelend: boolean,
): Acknowledgement | "ask" | null {
  if (refusal === "desk.refused.alreadyOut")
    return mayRelend ? "acknowledgeStillOut" : null;
  if (refusal === "desk.refused.loanLimit")
    return mayPassALimit ? "acknowledgeLimit" : "ask";
  return (refusal && ASKED_ONCE[refusal]) ?? null;
}

/**
 * Whether a copy still out may be returned and lent in one step: a checkout's
 * alone, never a station's. Used here answers `already_out` too, and its
 * resend carries no flag, so a button there would be refused again unchanged.
 */
function mayReturnFirst(desk: UseDeskResult, atStation: boolean): boolean {
  return !atStation && desk.last?.mode === "checkout";
}

type Acknowledgement =
  | "acknowledgeNotLendable"
  | "acknowledgeDamaged"
  | "acknowledgeFeesDue"
  | "acknowledgeLimit"
  | "acknowledgeStillOut";

/** The refusals anyone at the desk passes by acknowledging them, a station included. */
const ASKED_ONCE: Partial<Record<MessageKey, Acknowledgement>> = {
  "desk.refused.notLendable": "acknowledgeNotLendable",
  "desk.refused.damaged": "acknowledgeDamaged",
  "desk.refused.feesDue": "acknowledgeFeesDue",
};

/**
 * A copy returned to be lent (ticket 856) whose title's queue takes it is
 * refused as set aside for another, though nothing was returned: the desk
 * says to return it, so it goes to the patron waiting.
 */
function afterAReturnFirst(
  refusal: MessageKey | null,
  last: DeskRequest | null,
): MessageKey | null {
  if (refusal === "desk.refused.heldForAnother" && last?.acknowledgeStillOut)
    return "desk.refused.waitedFor";
  return refusal;
}

/** The copies the last action touched, or the ones a scan offers to pick from. */
function Answer({
  desk,
  onPick,
}: {
  desk: UseDeskResult;
  onPick: (bookId: number) => void;
}) {
  if (desk.result === null) return null;
  const choosing = desk.result.outcome === "choose";
  return (
    <section className="space-y-2">
      <AnswerLine result={desk.result} />
      <DeskCopyList
        copies={desk.result.copies}
        onPick={choosing ? onPick : undefined}
      />
    </section>
  );
}

/** The message key for a refusal the desk words itself, or null. */
function refusalOf(
  error: unknown,
  mode: DeskMode | undefined,
): MessageKey | null {
  if (!(error instanceof ApiError)) return null;
  const byStatus = mode === undefined ? SHARED_BY_STATUS : BY_STATUS[mode];
  const key =
    error.code === undefined ? byStatus[error.status] : REFUSALS[error.code];
  return key ?? null;
}
