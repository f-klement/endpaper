/**
 * Data for the circulation desk: the five scan actions, the read of a held
 * card, and the payment panel that read opens.
 *
 * The answer is held here rather than read from a query, because a desk action
 * is a write that answers with the copies it touched, and the screen shows the
 * last answer until the next scan.
 */

import { useEffect, useEffectEvent, useRef, useState } from "react";

import { useQueryClient } from "@tanstack/react-query";

import {
  getGetPatronFeesQueryKey,
  useGetPatronFees,
  useTakePayment,
} from "../../api/generated/endpoints/fees/fees";
import { getReadCashUpQueryKey } from "../../api/generated/endpoints/statistics/statistics";
import {
  useDeskCard,
  useHeldScan,
  useSpendHoldCode,
  useDeskCheckout,
  useDeskLost,
  useDeskRenew,
  useDeskBookDrop,
  useDeskReturn,
  useDeskUse,
} from "../../api/generated/endpoints/loans/loans";
import type {
  AccruedFeeOut,
  BookDropOut,
  DeskCardOut,
  DeskCheckoutIn,
  DeskResultOut,
  DeskReturnIn,
  HeldScanIn,
  RecordScanOut,
  PatronFeesOut,
  PaymentMethod,
} from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
import { useInvalidate } from "../../api/invalidate";
import type { DeskMode } from "./types";

/** A scanned or typed code, or the copy picked from a list a scan returned. */
export type DeskTarget = { scanned: string } | { book_id: number };

export interface DeskRequest {
  mode: DeskMode;
  target: DeskTarget;
  /** The patron's card, read for a check out alone. */
  cardNumber: string;
  acknowledgeNotLendable?: boolean;
  /** Sent after a 409 `damaged`: the lender saw the copy is damaged (ticket 853). */
  acknowledgeDamaged?: boolean;
  /** Sent after a 409 `fees_due`: its own flag, as the server keeps it. */
  acknowledgeFeesDue?: boolean;
  /** An admin's acknowledgement of the patron's loan limit; a member's is refused. */
  acknowledgeLimit?: boolean;
  /**
   * Sent after a 409 `already_out`: return the copy and lend it in one step
   * (ticket 856). A station's is refused.
   */
  acknowledgeStillOut?: boolean;
  /**
   * The due date picked for a check out, as an instant (ticket 857), or none
   * for the patron's terms. The server holds it to their hard due date.
   */
  dueAt?: string | null;
  /**
   * The day a return is dated, as `YYYY-MM-DD`, from book drop mode (ticket
   * 852), or none for now. The server holds it to the loan's start.
   */
  returnedOn?: string | null;
}

export interface UseDeskResult {
  act: (request: DeskRequest) => void;
  /** The last answer, until the next action. */
  result: DeskResultOut | null;
  /** The last request, kept so a refusal can be sent again acknowledged. */
  last: DeskRequest | null;
  error: unknown;
  isPending: boolean;
}

export function useDesk(): UseDeskResult {
  const invalidate = useInvalidate();
  const [result, setResult] = useState<DeskResultOut | null>(null);
  const [last, setLast] = useState<DeskRequest | null>(null);
  const handlers = {
    mutation: {
      onSuccess: (answer: DeskResultOut) => {
        setResult(answer);
        // A request files no loan but joins the approval queue, which
        // `loans()` covers.
        if (answer.outcome !== "choose") invalidate.loans();
      },
    },
  };
  const returning = useDeskReturn(handlers);
  const renewing = useDeskRenew(handlers);
  const lending = useDeskCheckout(handlers);
  const declaring = useDeskLost(handlers);
  const using = useDeskUse(handlers);
  const mutations = [returning, renewing, lending, declaring, using];
  const send: Record<DeskMode, (request: DeskRequest) => void> = {
    return: (request) => returning.mutate({ data: returnBody(request) }),
    renew: (request) => renewing.mutate({ data: request.target }),
    checkout: (request) => lending.mutate({ data: checkoutBody(request) }),
    lost: (request) => declaring.mutate({ data: request.target }),
    use: (request) => using.mutate({ data: request.target }),
  };

  function act(request: DeskRequest) {
    setLast(request);
    setResult(null);
    for (const mutation of mutations) mutation.reset();
    send[request.mode](request);
  }

  return {
    act,
    result,
    last,
    error: mutations.find((mutation) => mutation.error)?.error ?? null,
    isPending: mutations.some((mutation) => mutation.isPending),
  };
}

/** A check out's body: the copy, the card, each acknowledgement, off unless given, and the date picked. */
function checkoutBody(request: DeskRequest): DeskCheckoutIn {
  return {
    ...request.target,
    card_number: request.cardNumber,
    acknowledge_not_lendable: request.acknowledgeNotLendable ?? false,
    acknowledge_damaged: request.acknowledgeDamaged ?? false,
    acknowledge_fees_due: request.acknowledgeFeesDue ?? false,
    acknowledge_limit: request.acknowledgeLimit ?? false,
    acknowledge_still_out: request.acknowledgeStillOut ?? false,
    ...(request.dueAt ? { due_at: request.dueAt } : {}),
  };
}

/** A return's body: the copy, and the day it is dated where book drop mode dates it. */
function returnBody(request: DeskRequest): DeskReturnIn {
  return {
    ...request.target,
    ...(request.returnedOn ? { returned_on: request.returnedOn } : {}),
  };
}

export interface UseBookDropResult {
  /** Whether returns are dated: turned on, and the server did not fail to answer. */
  on: boolean;
  /**
   * The day returns are dated while on: the one picked, else the last open
   * day; empty while off, and until the server has answered.
   */
  day: string;
  /**
   * On with no day yet, while the server has not answered: a return scanned
   * now is refused at the desk rather than sent undated.
   */
  waiting: boolean;
  /** The server failed to answer the day: the switch shows off, and says why. */
  failed: boolean;
  /** The days a return may be dated, once the server has answered. */
  window: BookDropOut | undefined;
  turn: (on: boolean) => void;
  pick: (day: string) => void;
}

/**
 * Book drop mode (ticket 852): every return dated to one earlier day, the
 * last open day unless another is picked (owner, Q391). **Held by the page,
 * not by a mode or a patron**, so it stays for the desk session: changing
 * mode or letting go of a patron leaves it on. Asked of the server only once
 * turned on, so a desk that never uses it reads nothing more. **Never on
 * without a day**: until the day arrives a scan is refused (`waiting`), and
 * once the read fails the switch shows off, so the screen never shows book
 * drop on while a return goes out dated now. Turning it on again asks again.
 */
export function useBookDrop(): UseBookDropResult {
  const [on, setOn] = useState(false);
  const [picked, setPicked] = useState("");
  // No refetch on reconnect: after a failed read the switch shows off, and a
  // read succeeding on its own would turn book drop on and date returns back
  // with nobody asking. `turn` asks again by hand.
  const query = useDeskBookDrop({
    query: { enabled: on, refetchOnReconnect: false },
  });
  const live = on && !query.isError;
  const day = live ? bookDropDay(picked, query.data) : "";
  return {
    on: live,
    day,
    waiting: live && day === "",
    failed: on && query.isError,
    window: query.data,
    turn: (next) => {
      setOn(next);
      setPicked("");
      if (next && query.isError) void query.refetch();
    },
    pick: setPicked,
  };
}

/** The day picked, else the last open day once the server answers, else none. */
function bookDropDay(picked: string, window: BookDropOut | undefined): string {
  return picked || (window?.day ?? "");
}

export interface UseCardReadResult {
  /** Ask the server about this card: whose it is, as an id, and whether fees are due. */
  read: (card: string) => void;
  /** The answer for this card, or null where the last answer was another card's. */
  answerFor: (card: string) => DeskCardOut | null;
}

/**
 * The fees due mark's read of a held card. **The answer is kept with the card
 * it answered**, so a card dropped by the idle timer, typed over or replaced
 * shows no mark from the previous patron, without every path that lets go of
 * a card having to clear it. A refusal (an unknown or replaced card) shows
 * nothing here: the checkout that follows words it.
 */
export function useCardRead(): UseCardReadResult {
  const reading = useDeskCard();
  const [answer, setAnswer] = useState<{
    card: string;
    out: DeskCardOut;
  } | null>(null);
  return {
    read: (card) =>
      reading.mutate(
        { data: { card_number: card } },
        { onSuccess: (out) => setAnswer({ card, out }) },
      ),
    answerFor: (card) =>
      answer !== null && answer.card === card ? answer.out : null,
  };
}

/** One patron's bill, for the desk's payment panel. */
export function useDeskBill(patronId: number): {
  bill: PatronFeesOut | undefined;
  isLoading: boolean;
  error: unknown;
} {
  const query = useGetPatronFees(patronId);
  return { bill: query.data, isLoading: query.isLoading, error: query.error };
}

export interface UseDeskPaymentResult {
  /**
   * Send the payment, to `feeIds` alone where given; a second call while one
   * is in flight sends nothing.
   */
  pay: (totalMinor: number, method: PaymentMethod, feeIds?: number[]) => void;
  isPaying: boolean;
  error: unknown;
}

/**
 * One payment from the desk's panel. **The `request_key` is made once, when
 * the panel mounts**, and every send reuses it, so a double click or a retry
 * after a lost answer is one receipt: the server answers a key it has seen
 * with that receipt. The in flight guard is a ref, since a mutation's pending
 * state reaches React a tick late. `onPaid` sits on the hook rather than on
 * `mutate`, so it runs even when the panel was closed while the money was in
 * flight.
 */
export function useDeskPayment(
  patronId: number,
  onPaid: () => void,
): UseDeskPaymentResult {
  const [requestKey] = useState(newRequestKey);
  const sending = useRef(false);
  const queryClient = useQueryClient();
  const payment = useTakePayment({
    mutation: {
      onSuccess: () => {
        void queryClient.invalidateQueries({
          queryKey: getGetPatronFeesQueryKey(patronId),
        });
        // A receipt moves the cash up.
        void queryClient.invalidateQueries({
          queryKey: getReadCashUpQueryKey(),
        });
        onPaid();
      },
      onError: () => {
        sending.current = false;
      },
    },
  });
  return {
    pay: (totalMinor, method, feeIds) => {
      if (sending.current) return;
      sending.current = true;
      payment.mutate({
        patronId,
        data: {
          total_minor: totalMinor,
          method,
          request_key: requestKey,
          fee_ids: feeIds,
        },
      });
    },
    isPaying: payment.isPending,
    error: payment.error,
  };
}

/**
 * A fresh UUID, version 4. From `getRandomValues` rather than `randomUUID`,
 * which a browser offers on HTTPS alone, and a desk may be plain HTTP on the
 * library's own network.
 */
function newRequestKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6]! & 0x0f) | 0x40;
  bytes[8] = (bytes[8]! & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0"));
  return [
    [0, 4],
    [4, 6],
    [6, 8],
    [8, 10],
    [10, 16],
  ]
    .map(([from, to]) => hex.slice(from, to).join(""))
    .join("-");
}

/** A scan sent for the patron a device holds: the record's scan, without the hold. */
export type HeldScan = Omit<HeldScanIn, "hold">;

/** The `detail.code` of a held scan whose hold is over (`HOLD_ENDED` on the server). */
const HOLD_ENDED = "hold_ended";

/**
 * How long a hold lasts with no scan (`desk_holds.HOLD_FOR`, Q347). The
 * server keeps its own end and refuses a scan past it; this clock only lets
 * go on screen, so the two may differ by a request's time without harm.
 */
export const HOLD_IDLE_MS = 10 * 60 * 1000;

export interface UseDeskHoldResult {
  /** When the hold this device has ends, as epoch milliseconds, or null where it holds nobody. */
  until: number | null;
  /** Spend a hold code read off a patron's record. */
  take: (code: string) => void;
  letGo: () => void;
  scan: (body: HeldScan) => void;
  /** The last scan, kept so a refusal can be sent again acknowledged. */
  last: HeldScan | null;
  result: RecordScanOut | null;
  /** The last scan's refusal, or the code's where spending it failed. */
  error: unknown;
  /** The fee the last return charged, until the popup closes; never sent to a station (Q348). */
  fee: AccruedFeeOut | null;
  dismissFee: () => void;
  /** Whether the last hold ended on its own rather than by Let go. */
  ended: boolean;
  isPending: boolean;
}

/**
 * The patron this device holds by a desk hold code off their record (ticket
 * 825 phase 9, Q137). The hold secret lives in this state alone, so a reload
 * or another device holds nobody. **It ends after ten idle minutes** (Q347):
 * the spend and every scan answered under it start them again, a refused scan
 * too, as on the server; the server's `hold_ended` lets go at once.
 *
 * **An answer is acted on only while its hold or spend is still the live
 * one** (`live`): an answer landing after Let go would otherwise open a fee
 * popup over the desk's own mode, hold the patron again, or let go of a hold
 * taken since.
 */
export function useDeskHold(): UseDeskHoldResult {
  const invalidate = useInvalidate();
  const [held, setHeld] = useState<{
    hold: string;
    code: string;
    until: number;
  } | null>(null);
  const [ended, setEnded] = useState(false);
  const [last, setLast] = useState<HeldScan | null>(null);
  const [fee, setFee] = useState<AccruedFeeOut | null>(null);
  // The hold secret held, or the code whose spend is awaited.
  const live = useRef<{ hold: string } | { code: string } | null>(null);
  const scanning = useHeldScan({
    mutation: {
      onSuccess: (answer, { data }) => {
        if (!isLive(live.current, data)) return;
        if (answer.fee != null) setFee(answer.fee);
        if (answer.outcome !== "choose") invalidate.loans();
      },
      onError: (error, { data }) => {
        if (!isLive(live.current, data)) return;
        if (error instanceof ApiError && error.code === HOLD_ENDED) end();
      },
    },
  });
  const spending = useSpendHoldCode({
    mutation: {
      onSuccess: (answer, { data }) => {
        if (!isLive(live.current, data)) return;
        live.current = { hold: answer.hold };
        scanning.reset();
        setLast(null);
        setFee(null);
        setEnded(false);
        setHeld({
          hold: answer.hold,
          code: data.code,
          until: Date.now() + HOLD_IDLE_MS,
        });
      },
    },
  });

  function drop() {
    live.current = null;
    setHeld(null);
    setFee(null);
  }

  function end() {
    drop();
    setEnded(true);
  }

  // An effect event, so the timer restarts on a new `held` alone and not on
  // every render's new `end`.
  const endOnTime = useEffectEvent(end);

  useEffect(() => {
    if (held === null) return;
    const timer = setTimeout(() => endOnTime(), held.until - Date.now());
    return () => clearTimeout(timer);
  }, [held]);

  return {
    until: held?.until ?? null,
    take: (code) => {
      // The code that gave this hold, read again by a camera still on the
      // record's screen, is a repeat and ignored: spending it again would be
      // refused and let go of the patron.
      if (held !== null && held.code === code) return;
      drop();
      live.current = { code };
      spending.mutate({ data: { code } });
    },
    letGo: () => {
      drop();
      setEnded(false);
      scanning.reset();
      spending.reset();
    },
    scan: (body) => {
      if (held === null) return;
      setLast(body);
      // Counted from the send, as the server counts from its read: a clock
      // counted from the answer would outlast the server's by the round trip.
      setHeld({ ...held, until: Date.now() + HOLD_IDLE_MS });
      scanning.mutate({ data: { ...body, hold: held.hold } });
    },
    last,
    result: held === null ? null : (scanning.data ?? null),
    error: spending.error ?? (held === null ? null : scanning.error),
    fee,
    dismissFee: () => setFee(null),
    ended,
    isPending: spending.isPending || scanning.isPending,
  };
}

/** Whether a request's body names the hold or the code `live` awaits. */
function isLive(
  live: { hold: string } | { code: string } | null,
  sent: { hold: string } | { code: string },
): boolean {
  if (live === null) return false;
  if ("hold" in live) return "hold" in sent && sent.hold === live.hold;
  return "code" in sent && sent.code === live.code;
}
