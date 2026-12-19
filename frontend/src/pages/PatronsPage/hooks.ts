/**
 * Data for the patrons page: the register writes, the account writes and the
 * member's desk search. The admin's search, and the register write the loan
 * form shares, are `pages/hooks.ts`.
 *
 * There is no list of every patron to fetch. The endpoint requires a term and
 * caps the page, so no single request reads the register, and this page asks
 * nothing until somebody has typed one.
 */

import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { useListBooks } from "../../api/generated/endpoints/books/books";
import {
  useEditDueDate,
  useMintHoldCode,
  useRecordScan,
} from "../../api/generated/endpoints/loans/loans";
import {
  getFeeLogQueryKey,
  getGetPatronFeesQueryKey,
  getGetReceiptQueryKey,
  getPayForAnotherViewQueryKey,
  useChargeByHand,
  useGetPatronFees,
  useGiveRefund,
  usePayForAnotherView,
  useTakePayment,
  useTakePaymentForAnother,
  useVoidReceipt,
  useVoidRefund,
  useWaiveFee,
} from "../../api/generated/endpoints/fees/fees";
import { getReadCashUpQueryKey } from "../../api/generated/endpoints/statistics/statistics";
import { usePlaceHold as usePlaceHoldEndpoint } from "../../api/generated/endpoints/holds/holds";
import { useGetLibraryProfile } from "../../api/generated/endpoints/library/library";
import {
  getExportPatronUrl,
  getGetPatronQueryKey,
  getGetPatronRecordQueryKey,
  useAddPatronNote,
  useBatchEditPatrons,
  useClearGuarantor,
  useClosePatronAccount,
  useDeletePatron,
  useDeletePatronNote,
  useEditPatronNote,
  useGetPatronRecord,
  useImportPatrons,
  useInvitePatron,
  useLiftPatronBlock,
  usePlacePatronBlock,
  usePreviewPatronImport,
  useRemovePatronBlock,
  useReplaceCard,
  useRenewPatron,
  useSendPatronReset,
  useSetGuarantor,
  useUnlockPatron,
  useUpdatePatron,
} from "../../api/generated/endpoints/patrons/patrons";
import {
  type AccruedFeeOut,
  type BookOut,
  CodeDelivery,
  type DeskHoldCodeOut,
  type HandChargeIn,
  type HoldPlacedOut,
  type PatronBatchEdit,
  type PatronBatchOut,
  type PatronImportOut,
  type PatronImportPreviewOut,
  PatronCodePurpose,
  type PatronCodeOut,
  type PatronCreate,
  type PatronFeesOut,
  type PatronOut,
  type PatronRecordOut,
  type PatronRegisteredOut,
  type PatronUpdatedOut,
  type PayForAnotherOut,
  type PaymentMethod,
  type ReceiptForAnotherOut,
  type ReceiptOut,
  type RecordScanIn,
  type RecordScanOut,
  type RefundOut,
  type VoidIn,
  type WaiverIn,
} from "../../api/generated/model";
import { useInvalidate } from "../../api/invalidate";
import { downloadFile } from "../../api/mutator";
import { endOfDayInstant } from "../../lib/date";
import {
  EVERY_CARD_PLAN,
  EVERY_PATRON_SEARCH,
  useLoanLoss,
  useRegisterPatron,
  type UseLoanLossResult,
} from "../hooks";

export interface UsePatronWritesResult {
  /**
   * Register a patron; `onDone` receives the stored record, whose card number
   * the server issued where none was typed, so the page can offer to print it.
   */
  create: (
    body: PatronCreate,
    onDone: (patron: PatronRegisteredOut) => void,
  ) => void;
  isCreating: boolean;
  createError: unknown;

  /**
   * Save an admin's edit; `onDone` receives the saved record, whose
   * `contact_notice` says whether the patron was told of a contact change.
   */
  update: (
    patron: PatronOut,
    body: PatronCreate,
    onDone: (saved: PatronUpdatedOut) => void,
  ) => void;
  isUpdating: boolean;
  updateError: unknown;

  /** Erase the patron, which anonymises their loans and keeps the dates. */
  remove: (patron: PatronOut) => void;
  isRemoving: boolean;
  removeError: unknown;

  /**
   * Issue a new card number and withdraw the old one; `onDone` receives the
   * record carrying the new number, so the caller can offer to print it.
   */
  replaceCard: (patron: PatronOut, onDone: (patron: PatronOut) => void) => void;
  isReplacingCard: boolean;
  replaceCardError: unknown;

  /** Forget the last save's refusal, as the form closes or opens anew. */
  resetSaveErrors: () => void;
}

/**
 * Register, edit and erase.
 *
 * Every write invalidates the searches, since any of them can change which
 * patrons a term matches or what a match says. `EVERY_PATRON_SEARCH` matches
 * every search whatever its term and none of the single record keys, so an
 * edit or erasure names its own record as well.
 *
 * **An edit or an erasure also forgets the loans that name the patron.** An
 * admin's loan carries the patron's name and card (`LoanOut.patron`), so a
 * cached badge or loan row would go on naming an erased patron, or an old
 * name, until its next fetch. The loan lists go whole, and each book the
 * patron has out by its own key, which the row's `open_loans` lists.
 *
 * **An edit, an erasure or a card replaced also drops every card plan**
 * (`EVERY_CARD_PLAN`), since each changes a name, a card or a barcode a plan
 * placed.
 */
export function usePatronWrites(): UsePatronWritesResult {
  const queryClient = useQueryClient();

  const refreshSearches = () =>
    void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
  const refreshRecord = (patronId: number) => {
    refreshSearches();
    void queryClient.invalidateQueries({ queryKey: EVERY_CARD_PLAN });
    void queryClient.invalidateQueries({
      queryKey: getGetPatronQueryKey(patronId),
    });
  };

  const invalidate = useInvalidate();
  const forgetLoansOf = (patron: PatronOut) => {
    invalidate.loans();
    for (const loan of patron.open_loans ?? []) invalidate.book(loan.book_id);
  };

  const registration = useRegisterPatron(true);
  const update = useUpdatePatron({
    mutation: { onSuccess: (_, { patronId }) => refreshRecord(patronId) },
  });
  const remove = useDeletePatron({
    mutation: { onSuccess: (_, { patronId }) => refreshRecord(patronId) },
  });
  const replacement = useReplaceCard({
    mutation: { onSuccess: (_, { patronId }) => refreshRecord(patronId) },
  });

  return {
    create: registration.register,
    isCreating: registration.isRegistering,
    createError: registration.error,

    update: (patron, body, onDone) =>
      update.mutate(
        { patronId: patron.id, data: body },
        {
          onSuccess: (saved) => {
            forgetLoansOf(patron);
            onDone(saved);
          },
        },
      ),
    isUpdating: update.isPending,
    updateError: update.error,

    remove: (patron) =>
      remove.mutate(
        { patronId: patron.id },
        { onSuccess: () => forgetLoansOf(patron) },
      ),
    isRemoving: remove.isPending,
    removeError: remove.error,

    replaceCard: (patron, onDone) =>
      replacement.mutate({ patronId: patron.id }, { onSuccess: onDone }),
    isReplacingCard: replacement.isPending,
    replaceCardError: replacement.error,

    resetSaveErrors: () => {
      registration.reset();
      update.reset();
    },
  };
}

export interface UsePatronBatchEditResult {
  /** Set the body's category, expiry or both on its patrons; `onDone` receives the counts. */
  edit: (body: PatronBatchEdit, onDone: (done: PatronBatchOut) => void) => void;
  isEditing: boolean;
  error: unknown;
}

/**
 * One category and one expiry set on many patrons (ticket 882). Drops the
 * searches and the card plans, whose rows show both, and each patron's own
 * record, as a single edit does for its one.
 */
export function usePatronBatchEdit(): UsePatronBatchEditResult {
  const queryClient = useQueryClient();
  const batch = useBatchEditPatrons({
    mutation: {
      onSuccess: (_, { data }) => {
        void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
        void queryClient.invalidateQueries({ queryKey: EVERY_CARD_PLAN });
        for (const patronId of data.patron_ids) {
          void queryClient.invalidateQueries({
            queryKey: getGetPatronQueryKey(patronId),
          });
          void queryClient.invalidateQueries({
            queryKey: getGetPatronRecordQueryKey(patronId),
          });
        }
      },
    },
  });
  return {
    edit: (body, onDone) =>
      batch.mutate({ data: body }, { onSuccess: (done) => onDone(done) }),
    isEditing: batch.isPending,
    error: batch.error,
  };
}

export interface UsePatronImportResult {
  /** Read one CSV file and store nothing; `onRead` receives its category codes. */
  read: (file: File, onRead: (read: PatronImportPreviewOut) => void) => void;
  isReading: boolean;
  readError: unknown;
  /**
   * Send one CSV file with the category each code is given, by id; `onDone`
   * receives the report of what it did.
   */
  send: (
    file: File,
    categories: Record<string, number>,
    onDone: (done: PatronImportOut) => void,
  ) => void;
  isImporting: boolean;
  error: unknown;
}

/**
 * Import another system's patrons from a CSV (ticket 862): read the file
 * first for its category codes (Q417), then send it with their mapping.
 * Drops the searches and the card plans, which may now find the patrons
 * imported.
 */
export function usePatronImport(): UsePatronImportResult {
  const queryClient = useQueryClient();
  const preview = usePreviewPatronImport();
  const upload = useImportPatrons({
    mutation: {
      onSuccess: () => {
        void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
        void queryClient.invalidateQueries({ queryKey: EVERY_CARD_PLAN });
      },
    },
  });
  return {
    read: (file, onRead) =>
      preview.mutate({ data: { file } }, { onSuccess: (read) => onRead(read) }),
    isReading: preview.isPending,
    readError: preview.error,
    send: (file, categories, onDone) =>
      upload.mutate(
        { data: { file, categories: JSON.stringify(categories) } },
        { onSuccess: (done) => onDone(done) },
      ),
    isImporting: upload.isPending,
    error: upload.error,
  };
}

/** What the desk does to a patron's own account. */
export interface UsePatronAccountResult {
  /** Mail an invite to the address on the record. */
  inviteByMail: (patron: PatronOut) => void;
  /** Issue a code for a printed slip; it arrives in `slip` and nowhere else. */
  printSlip: (patron: PatronOut) => void;
  /** Mail a reset code to the address on the record of a patron holding an account. */
  resetByMail: (patron: PatronOut) => void;
  /** Issue a reset code for a printed slip; it arrives in `slip` as an invite's does. */
  printResetSlip: (patron: PatronOut) => void;
  /** Close the account, or withdraw the invite still waiting. */
  close: (patron: PatronOut) => void;
  isBusy: boolean;
  /** The last failure: whose box shows it, and which write, so it is worded. */
  error: {
    patronId: number;
    write: "invite" | "reset" | "close";
    cause: unknown;
  } | null;
  /** The code just mailed: to whom, and which, for the one line saying so. */
  mailed: { patronId: number; purpose: PatronCodePurpose } | null;
  /** The slip just issued, held in this component's state alone. */
  slip: PatronCodeOut | null;
  /** Forget the slip, which loses its code for good. */
  dropSlip: () => void;
}

/**
 * Invite a patron, send them a reset, print either slip, close their account.
 *
 * **A slip's code lives in React state and nowhere else**: never a query
 * cache entry, which would outlive the dialog and could be persisted, and
 * never storage. Dropping the slip is the end of it; the server keeps only
 * the code's digest, so not even the desk can show it again.
 */
export function usePatronAccount(): UsePatronAccountResult {
  const queryClient = useQueryClient();
  const [slip, setSlip] = useState<PatronCodeOut | null>(null);
  const [mailed, setMailed] = useState<UsePatronAccountResult["mailed"]>(null);
  const [error, setError] = useState<UsePatronAccountResult["error"]>(null);

  const refresh = (patronId: number) => {
    void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
    void queryClient.invalidateQueries({
      queryKey: getGetPatronQueryKey(patronId),
    });
  };
  const invite = useInvitePatron();
  const reset = useSendPatronReset();
  const close = useClosePatronAccount();

  // An invite and a reset are one write each, the same shape: the code for a
  // slip comes back on the response, a mailed one never does.
  const send = (
    patron: PatronOut,
    purpose: PatronCodePurpose,
    delivery: CodeDelivery,
  ) => {
    setError(null);
    setMailed(null);
    const write = purpose === PatronCodePurpose.reset ? reset : invite;
    write.mutate(
      { patronId: patron.id, data: { delivery } },
      {
        onSuccess: (issued) => {
          refresh(patron.id);
          if (delivery === CodeDelivery.slip) setSlip(issued);
          else setMailed({ patronId: patron.id, purpose });
        },
        onError: (cause) =>
          setError({ patronId: patron.id, write: purpose, cause }),
      },
    );
  };

  return {
    inviteByMail: (patron) =>
      send(patron, PatronCodePurpose.invite, CodeDelivery.mail),
    printSlip: (patron) =>
      send(patron, PatronCodePurpose.invite, CodeDelivery.slip),
    resetByMail: (patron) =>
      send(patron, PatronCodePurpose.reset, CodeDelivery.mail),
    printResetSlip: (patron) =>
      send(patron, PatronCodePurpose.reset, CodeDelivery.slip),
    close: (patron) => {
      setError(null);
      setMailed(null);
      close.mutate(
        { patronId: patron.id },
        {
          onSuccess: () => refresh(patron.id),
          onError: (cause) =>
            setError({ patronId: patron.id, write: "close", cause }),
        },
      );
    },
    isBusy: invite.isPending || reset.isPending || close.isPending,
    error,
    mailed,
    slip,
    dropSlip: () => setSlip(null),
  };
}

/** Who answers for a patron (ticket 885), as an admin sets it at the register. */
export interface UseGuarantorResult {
  /** Name the patron carrying `cardNumber` as this patron's guarantor. */
  set: (patron: PatronOut, cardNumber: string, onDone: () => void) => void;
  /** Take this patron's guarantor away. */
  clear: (patron: PatronOut) => void;
  isBusy: boolean;
  /** The last write's failure, and which write it was. */
  error: { write: "set" | "clear"; cause: unknown } | null;
}

/**
 * Set or clear a patron's guarantor. Each drops the searches, since both rows
 * of the pair change (`guaranteed_by` on the child, `guarantees` on the
 * guarantor), and the single record of each.
 */
export function useGuarantor(): UseGuarantorResult {
  const queryClient = useQueryClient();
  const [error, setError] = useState<UseGuarantorResult["error"]>(null);
  const refresh = (...patronIds: (number | undefined)[]) => {
    void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
    for (const patronId of patronIds) {
      if (patronId === undefined) continue;
      void queryClient.invalidateQueries({
        queryKey: getGetPatronQueryKey(patronId),
      });
    }
  };
  const setting = useSetGuarantor();
  const clearing = useClearGuarantor();
  return {
    set: (patron, cardNumber, onDone) => {
      setError(null);
      setting.mutate(
        { patronId: patron.id, data: { card_number: cardNumber } },
        {
          onSuccess: (saved) => {
            refresh(patron.id, saved.guaranteed_by?.id);
            onDone();
          },
          onError: (cause) => setError({ write: "set", cause }),
        },
      );
    },
    clear: (patron) => {
      setError(null);
      clearing.mutate(
        { patronId: patron.id },
        {
          onSuccess: () => refresh(patron.id, patron.guaranteed_by?.id),
          onError: (cause) => setError({ write: "clear", cause }),
        },
      );
    },
    isBusy: setting.isPending || clearing.isPending,
    error,
  };
}

export interface UseUnlockResult {
  /** Lift the lock the patron lifecycle set on this patron. */
  unlock: (patron: PatronOut) => void;
  isBusy: boolean;
  error: unknown;
}

/**
 * Lift a lifecycle lock (ticket 875). The server also counts it as the
 * library seeing them, so the next tick does not lock them again. Drops the
 * searches and the record, which both show the lock.
 */
export function useUnlock(): UseUnlockResult {
  const queryClient = useQueryClient();
  const unlocking = useUnlockPatron();
  return {
    unlock: (patron) =>
      unlocking.mutate(
        { patronId: patron.id },
        {
          onSuccess: () => {
            void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
            void queryClient.invalidateQueries({
              queryKey: getGetPatronQueryKey(patron.id),
            });
          },
        },
      ),
    isBusy: unlocking.isPending,
    error: unlocking.error,
  };
}

/** One patron's bill: the balance, the fees, the receipts. */
export interface UsePatronFeesResult {
  ledger: PatronFeesOut | undefined;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
}

/**
 * The patron's fees and receipts, read once the desk opens the Fees box.
 *
 * **Asked for only when opened**, as the box mounts its bill, never on the search: a search
 * lists up to a page of patrons, and a bill per row would be a page of
 * requests for figures nobody asked to see.
 *
 * **Never stale once opened** (`staleTime: 0`): a return at the desk freezes a
 * late fee without touching this key, and money taken against a figure half a
 * minute old is the one place a cached answer costs somebody.
 */
export function usePatronFees(patronId: number): UsePatronFeesResult {
  const query = useGetPatronFees(patronId, { query: { staleTime: 0 } });
  return {
    ledger: query.data,
    isLoading: query.isLoading,
    error: query.error,
    refetch: () => void query.refetch(),
  };
}

/**
 * Drop what a fee write makes stale: this patron's bill, every page of the
 * fee log, and, for a void, the receipt itself, plus the cash up, which a payment, a refund
 * or either void moves.
 */
function useRefreshLedger() {
  const queryClient = useQueryClient();
  return (patronId: number, receiptId?: number) => {
    void queryClient.invalidateQueries({
      queryKey: getGetPatronFeesQueryKey(patronId),
    });
    void queryClient.invalidateQueries({ queryKey: getFeeLogQueryKey() });
    void queryClient.invalidateQueries({ queryKey: getReadCashUpQueryKey() });
    if (receiptId !== undefined) {
      void queryClient.invalidateQueries({
        queryKey: getGetReceiptQueryKey(receiptId),
      });
    }
  };
}

/** What taking one payment holds: its key, the send, and how it went. */
export interface UsePaymentResult {
  /** The `request_key` every send from this dialog carries. */
  requestKey: string;
  /**
   * Send the payment, to `feeIds` where given and else oldest first; a
   * second call while one is in flight sends nothing.
   */
  pay: (totalMinor: number, method: PaymentMethod, feeIds?: number[]) => void;
  isPaying: boolean;
  error: unknown;
}

/**
 * One payment, from the dialog that takes it. `onPaid` hears of the receipt,
 * and must outlive the dialog: it is called even when the dialog has closed.
 *
 * **The key is made once, when the dialog mounts, and every send reuses it**,
 * so a double click or a retry after a lost answer is one receipt: the server
 * answers a key it has seen with that receipt (200) rather than taking the
 * money twice. A key made per send would undo that. Closing the dialog
 * unmounts this hook, so the next payment gets a new key.
 *
 * **The in flight guard is a ref, not `isPending`**: a mutation's state
 * reaches React a tick late, so a second submit in the same tick would still
 * find it idle and send. The key makes that harmless; the ref makes it not
 * happen.
 *
 * **What a payment does once taken sits on the hook, not on `mutate`**:
 * TanStack runs a `mutate` call's own callbacks only while the dialog is
 * mounted, so a Cancel while the money was in flight would lose the receipt
 * and leave the bill showing what was owed before. The hook's run whatever.
 */
export function usePayment(
  patronId: number,
  onPaid: (receipt: ReceiptOut) => void,
): UsePaymentResult {
  const [requestKey] = useState(newRequestKey);
  const sending = useRef(false);
  const refresh = useRefreshLedger();
  const payment = useTakePayment({
    mutation: {
      onSuccess: (receipt) => {
        refresh(patronId);
        onPaid(receipt);
      },
      onError: () => {
        sending.current = false;
      },
    },
  });
  return {
    requestKey,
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

/** What giving one refund holds: the send, and how it went. */
export interface UseRefundResult {
  /** Send the refund; a second call while one is in flight sends nothing. */
  give: (feeId: number, amountMinor: number, method: PaymentMethod) => void;
  isGiving: boolean;
  error: unknown;
}

/**
 * One refund, from the dialog that gives it: money back on a found copy's
 * paid replacement. A member's own session is refused 403 by the server.
 *
 * **Keyed, guarded and told of its outcome as `usePayment` is**, for its
 * reasons: the key is made as the dialog mounts, so a double click or a retry
 * after a lost answer is one refund, never money handed back twice.
 */
export function useRefund(
  patronId: number,
  onGiven: (refund: RefundOut) => void,
): UseRefundResult {
  const [requestKey] = useState(newRequestKey);
  const sending = useRef(false);
  const refresh = useRefreshLedger();
  const refund = useGiveRefund({
    mutation: {
      onSuccess: (given) => {
        refresh(patronId);
        onGiven(given);
      },
      onError: () => {
        sending.current = false;
      },
    },
  });
  return {
    give: (feeId, amountMinor, method) => {
      if (sending.current) return;
      sending.current = true;
      refund.mutate({
        patronId,
        data: {
          fee_id: feeId,
          amount_minor: amountMinor,
          method,
          request_key: requestKey,
        },
      });
    },
    isGiving: refund.isPending,
    error: refund.error,
  };
}

/** What paying for another patron holds: what the payer may be told, the send, and how it went. */
export interface UsePayForAnotherResult {
  /** The open total, its currency and the late items: nothing else (Q160). */
  owing: PayForAnotherOut | undefined;
  isLoading: boolean;
  loadError: unknown;
  refetch: () => void;
  /**
   * Send the payment, oldest fees first, naming `payerName` where the payer
   * asked to be named; a second call while one is in flight sends nothing.
   */
  pay: (
    totalMinor: number,
    method: PaymentMethod,
    payerName: string | null,
  ) => void;
  isPaying: boolean;
  error: unknown;
}

/**
 * Money another person brought for this patron (ticket 825 phase 10): the
 * pay view's own read, never the bill, and the payment it takes.
 *
 * **Keyed, guarded and told of its outcome as `usePayment` is**, for its
 * reasons: a double click or a retry after a lost answer is one receipt.
 * Once taken it drops the record, whose total and payment lines moved, and
 * what a payment moves on the desk's bill.
 */
export function usePayForAnother(
  patronId: number,
  onPaid: (receipt: ReceiptForAnotherOut) => void,
): UsePayForAnotherResult {
  const [requestKey] = useState(newRequestKey);
  const sending = useRef(false);
  const refresh = useRefreshLedger();
  const queryClient = useQueryClient();
  const view = usePayForAnotherView(patronId, { query: { staleTime: 0 } });
  const payment = useTakePaymentForAnother({
    mutation: {
      onSuccess: (receipt) => {
        refresh(patronId);
        for (const queryKey of [
          getPayForAnotherViewQueryKey(patronId),
          getGetPatronRecordQueryKey(patronId),
        ]) {
          void queryClient.invalidateQueries({ queryKey });
        }
        onPaid(receipt);
      },
      onError: () => {
        sending.current = false;
      },
    },
  });
  return {
    owing: view.data,
    isLoading: view.isLoading,
    loadError: view.error,
    refetch: () => void view.refetch(),
    pay: (totalMinor, method, payerName) => {
      if (sending.current) return;
      sending.current = true;
      payment.mutate({
        patronId,
        data: {
          total_minor: totalMinor,
          method,
          request_key: requestKey,
          payer_name: payerName,
        },
      });
    },
    isPaying: payment.isPending,
    error: payment.error,
  };
}

/**
 * A fresh UUID, version 4.
 *
 * From `getRandomValues` rather than `randomUUID`, which a browser offers on
 * HTTPS alone, and a library's desk may be plain HTTP on its own network.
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

/** The judgements on a bill an admin's own session makes, never a station. */
export interface UseFeeJudgementsResult {
  waive: (feeId: number, body: WaiverIn, onDone: () => void) => void;
  charge: (body: HandChargeIn, onDone: () => void) => void;
  voidReceipt: (receiptId: number, body: VoidIn, onDone: () => void) => void;
  voidRefund: (refundId: number, body: VoidIn, onDone: () => void) => void;
  isBusy: boolean;
  /** The refusal of whichever of the four failed last, or null. */
  error: unknown;
  /** Forget it, as a dialog opens. */
  reset: () => void;
}

/**
 * Waive, charge by hand, void a receipt or a refund: each with its reason.
 * The server refuses all four to a station whatever this page offers.
 *
 * **One write at a time, held by a ref** for the reason `usePayment` gives,
 * and here it is the only guard: a hand charge and a waiver carry no key, so
 * a second submit in the same tick would charge twice, or waive twice the
 * amount. Released once the write settles, either way.
 */
export function useFeeJudgements(patronId: number): UseFeeJudgementsResult {
  const refresh = useRefreshLedger();
  const sending = useRef(false);
  const waive = useWaiveFee();
  const charge = useChargeByHand();
  const voiding = useVoidReceipt();
  const unrefunding = useVoidRefund();
  const writes = [waive, charge, voiding, unrefunding];
  const once = (send: () => void) => {
    if (sending.current) return;
    sending.current = true;
    send();
  };
  const then = (onDone: () => void, receiptId?: number) => ({
    onSuccess: () => {
      refresh(patronId, receiptId);
      onDone();
    },
    onSettled: () => {
      sending.current = false;
    },
  });
  return {
    waive: (feeId, data, onDone) =>
      once(() => waive.mutate({ feeId, data }, then(onDone))),
    charge: (data, onDone) =>
      once(() => charge.mutate({ patronId, data }, then(onDone))),
    voidReceipt: (receiptId, data, onDone) =>
      once(() => voiding.mutate({ receiptId, data }, then(onDone, receiptId))),
    voidRefund: (refundId, data, onDone) =>
      once(() => unrefunding.mutate({ refundId, data }, then(onDone))),
    isBusy: writes.some((write) => write.isPending),
    error: writes.find((write) => write.error != null)?.error ?? null,
    reset: () => {
      for (const write of writes) write.reset();
    },
  };
}

/** The library's name for a receipt's head, or empty where none is set. */
export function useLibraryName(): string {
  return useGetLibraryProfile().data?.name ?? "";
}

/** One patron's staff record, as the desk reads it. */
export interface UsePatronRecordResult {
  record: PatronRecordOut | undefined;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
}

/**
 * The staff record of one patron (Q132), read as the record opens.
 *
 * **Never stale once opened** (`staleTime: 0`), for `usePatronFees`' reason:
 * the desk acts on what it owes and has out, and a return elsewhere changes
 * both without touching this key.
 */
export function usePatronRecord(patronId: number): UsePatronRecordResult {
  const query = useGetPatronRecord(patronId, { query: { staleTime: 0 } });
  return {
    record: query.data,
    isLoading: query.isLoading,
    error: query.error,
    refetch: () => void query.refetch(),
  };
}

/**
 * Declare lost and the claim's verbs from a patron's record (ticket 844).
 * Each one drops the record, which lists the loan, and the patron's fees,
 * which a declare charges.
 */
export function usePatronRecordLoss(patronId: number): UseLoanLossResult {
  const queryClient = useQueryClient();
  return useLoanLoss(() => {
    void queryClient.invalidateQueries({
      queryKey: getGetPatronRecordQueryKey(patronId),
    });
    void queryClient.invalidateQueries({
      queryKey: getGetPatronFeesQueryKey(patronId),
    });
  });
}

/** A new due date typed on one of the record's open loans (ticket 857). */
export interface UseDueDateEditResult {
  /** Send the day picked for this loan, `onDone` once it is stored; the server holds it to the hard due date. */
  edit: (loanId: number, day: string, onDone: () => void) => void;
  /** The loan whose edit is in flight, else null. */
  editingId: number | null;
  /** The last refusal, until the next edit. */
  error: unknown;
}

/**
 * Edit an open loan's due date from a patron's record (ticket 857). The day
 * goes as its last second where the desk is, as the book page's lend sends
 * it (`endOfDayInstant`). A success drops the record, which shows the date,
 * and every loan read (`invalidate.loans`).
 */
export function useDueDateEdit(patronId: number): UseDueDateEditResult {
  const queryClient = useQueryClient();
  const invalidate = useInvalidate();
  const mutation = useEditDueDate({
    mutation: {
      onSuccess: () => {
        void queryClient.invalidateQueries({
          queryKey: getGetPatronRecordQueryKey(patronId),
        });
        invalidate.loans();
      },
    },
  });
  return {
    edit: (loanId, day, onDone) => {
      const dueAt = endOfDayInstant(day);
      if (dueAt === null) return;
      mutation.mutate(
        { loanId, data: { due_at: dueAt } },
        { onSuccess: onDone },
      );
    },
    editingId: mutation.isPending ? (mutation.variables?.loanId ?? null) : null,
    error: mutation.error,
  };
}
/** A free registration's renewal from the record (ticket 877). */
export interface UseRenewalResult {
  /** Renew from the end the record shows, which the server checks is still the end. */
  renew: (expiresOn: string) => void;
  isRenewing: boolean;
  error: unknown;
}

/**
 * Renew a patron no card fee is charged for, a year on, from their record.
 *
 * **Every answer drops the record, a refusal too**: `registration_moved`
 * means another desk renewed first, and the record then shows the end it set
 * rather than offering the year again. A renewal also drops the admin's
 * record, every search (each shows the expiry) and every card plan (which
 * prints it).
 */
export function useRenewal(patronId: number): UseRenewalResult {
  const queryClient = useQueryClient();
  const renewal = useRenewPatron({
    mutation: {
      onSettled: () =>
        void queryClient.invalidateQueries({
          queryKey: getGetPatronRecordQueryKey(patronId),
        }),
      onSuccess: () => {
        void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
        void queryClient.invalidateQueries({ queryKey: EVERY_CARD_PLAN });
        void queryClient.invalidateQueries({
          queryKey: getGetPatronQueryKey(patronId),
        });
      },
    },
  });
  return {
    renew: (expiresOn) =>
      renewal.mutate({ patronId, data: { expires_on: expiresOn } }),
    isRenewing: renewal.isPending,
    error: renewal.error,
  };
}

/** The staff notes' writes: a member adds, an admin also edits and deletes. */
export interface UsePatronNotesResult {
  add: (body: string, onDone: () => void) => void;
  edit: (noteId: number, body: string, onDone: () => void) => void;
  remove: (noteId: number) => void;
  isBusy: boolean;
  /** The refusal of whichever write failed last, or null. */
  error: unknown;
}

/**
 * Write a patron's staff notes (Q133). The server refuses a member the edit
 * and the delete whatever this offers.
 *
 * Every write drops the record, which is where the notes are read: no other
 * payload carries one.
 */
export function usePatronNotes(patronId: number): UsePatronNotesResult {
  const queryClient = useQueryClient();
  const refresh = {
    onSuccess: () =>
      void queryClient.invalidateQueries({
        queryKey: getGetPatronRecordQueryKey(patronId),
      }),
  };
  const adding = useAddPatronNote({ mutation: refresh });
  const editing = useEditPatronNote({ mutation: refresh });
  const removing = useDeletePatronNote({ mutation: refresh });
  const writes = [adding, editing, removing];
  return {
    add: (body, onDone) =>
      adding.mutate({ patronId, data: { body } }, { onSuccess: onDone }),
    edit: (noteId, body, onDone) =>
      editing.mutate(
        { patronId, noteId, data: { body } },
        { onSuccess: onDone },
      ),
    remove: (noteId) => removing.mutate({ patronId, noteId }),
    isBusy: writes.some((write) => write.isPending),
    error: writes.find((write) => write.error != null)?.error ?? null,
  };
}

/** A block as the record's form sends it: the reason, the message and the last day. */
export interface BlockDraft {
  reason: string;
  message: string | null;
  endsOn: string | null;
}

/** The blocks' writes: any member at the record places and lifts one, an admin removes one. */
export interface UsePatronBlocksResult {
  place: (draft: BlockDraft, onDone: () => void) => void;
  lift: (blockId: number) => void;
  remove: (blockId: number) => void;
  isBusy: boolean;
  /** The refusal of whichever write failed last, or null. */
  error: unknown;
}

/**
 * Place, lift and remove a patron's blocks (ticket 851, Q407). Every write drops the
 * record, which carries the blocks and the block in force.
 */
export function usePatronBlocks(patronId: number): UsePatronBlocksResult {
  const queryClient = useQueryClient();
  const refresh = {
    onSuccess: () =>
      void queryClient.invalidateQueries({
        queryKey: getGetPatronRecordQueryKey(patronId),
      }),
  };
  const placing = usePlacePatronBlock({ mutation: refresh });
  const lifting = useLiftPatronBlock({ mutation: refresh });
  const removing = useRemovePatronBlock({ mutation: refresh });
  const writes = [placing, lifting, removing];
  return {
    place: (draft, onDone) =>
      placing.mutate(
        {
          patronId,
          data: {
            reason: draft.reason,
            message: draft.message,
            ends_on: draft.endsOn,
          },
        },
        { onSuccess: onDone },
      ),
    lift: (blockId) => lifting.mutate({ patronId, blockId }),
    remove: (blockId) => removing.mutate({ patronId, blockId }),
    isBusy: writes.some((write) => write.isPending),
    error: writes.find((write) => write.error != null)?.error ?? null,
  };
}

/** The admin's right of access export of one patron. */
export interface UsePatronExportResult {
  download: () => void;
  isDownloading: boolean;
  error: unknown;
}

/**
 * Download what is held about one patron as JSON (Q133), for an admin
 * answering a right of access request.
 *
 * **A download, never a query**: the file carries contact, notes and every
 * loan, and a query cache entry would keep all of it in memory, and wherever
 * the cache is persisted, after the file is saved. The server names the file.
 */
export function usePatronExport(patronId: number): UsePatronExportResult {
  const [isDownloading, setIsDownloading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return {
    download: () => {
      setIsDownloading(true);
      setError(null);
      downloadFile(getExportPatronUrl(patronId), "endpaper-patron.json")
        .catch(setError)
        .finally(() => setIsDownloading(false));
    },
    isDownloading,
    error,
  };
}

/** The titles a search on the record found, to place a hold on one. */
export interface UseTitleSearchResult {
  books: BookOut[];
  hasTerm: boolean;
  isLoading: boolean;
  error: unknown;
}

/** How many copies the record's title search lists: a hold needs one. */
const TITLES_SHOWN = 10;

/**
 * The copies matching `term`, through the viewer's own shelf as every book
 * search is, so a hold is never offered on a copy the viewer cannot see.
 */
export function useTitleSearch(term: string): UseTitleSearchResult {
  const hasTerm = term !== "";
  const query = useListBooks(
    { q: term, page_size: TITLES_SHOWN },
    { query: { enabled: hasTerm, retry: false } },
  );
  return {
    books: hasTerm ? (query.data?.items ?? []) : [],
    hasTerm,
    isLoading: hasTerm && query.isPending,
    error: hasTerm ? query.error : null,
  };
}

/** One placing and what the server answered, for the copy it was asked on. */
export type HoldAnswer =
  | { bookId: number; placed: HoldPlacedOut }
  | { bookId: number; refused: unknown };

export interface UsePlaceHoldResult {
  /** Place a hold; an admin passes the request limit with `overrideLimit`. */
  place: (bookId: number, overrideLimit?: boolean) => void;
  isPlacing: boolean;
  /** The last answer, until the next placing. */
  answer: HoldAnswer | null;
}

/**
 * Put this patron in a title's queue at the desk (ticket 843), or have the
 * copy that is in put aside for them: the server decides which. A placing
 * drops every loan read (`invalidate.loans`): the book page shows the patron
 * in line, and a copy put aside joins the fetch inbox and its count.
 */
export function usePlaceHold(patronId: number): UsePlaceHoldResult {
  const invalidate = useInvalidate();
  const [answer, setAnswer] = useState<HoldAnswer | null>(null);
  // On the hook rather than the call: a per call callback is skipped once
  // the record closes, and the queue would then miss the patron placed.
  const mutation = usePlaceHoldEndpoint({
    mutation: {
      onSuccess: () => invalidate.loans(),
    },
  });
  return {
    place: (bookId, overrideLimit = false) => {
      setAnswer(null);
      mutation.mutate(
        {
          data: {
            book_id: bookId,
            patron_id: patronId,
            override_limit: overrideLimit,
          },
        },
        {
          onSuccess: (placed) => setAnswer({ bookId, placed }),
          onError: (refused) => setAnswer({ bookId, refused }),
        },
      );
    },
    isPlacing: mutation.isPending,
    answer,
  };
}

/** The desk on one patron's record: the last scan, its answer, and the fee popup. */
export interface UseRecordDeskResult {
  /** Send a scan; the acknowledgements ride on it after a refusal. */
  scan: (body: RecordScanIn) => void;
  /** What was last sent, so a refusal can be passed by sending it again. */
  last: RecordScanIn | null;
  result: RecordScanOut | null;
  error: unknown;
  isScanning: boolean;
  /** The fee the last return charged, until the popup is answered. */
  fee: AccruedFeeOut | null;
  dismissFee: () => void;
}

/**
 * Scan copies and cards on one patron's record (ticket 825 phase 8).
 *
 * **The fee is held from the answer, never read off the record**, so it pops
 * up once, for the return that charged it, and a refetch of the record
 * never raises it again. Every answer drops the record and the patron's fees,
 * which a return or a lend changes. Another card calls `onSwitch` with its
 * holder, and nothing else changes here.
 */
export function useRecordDesk(
  patronId: number,
  onSwitch: (patronId: number) => void,
): UseRecordDeskResult {
  const queryClient = useQueryClient();
  const [last, setLast] = useState<RecordScanIn | null>(null);
  const [fee, setFee] = useState<AccruedFeeOut | null>(null);
  const mutation = useRecordScan({
    mutation: {
      onSuccess: (answer) => {
        if (answer.outcome === "switch" && answer.patron_id != null) {
          onSwitch(answer.patron_id);
          return;
        }
        if (answer.fee != null) setFee(answer.fee);
        void queryClient.invalidateQueries({
          queryKey: getGetPatronRecordQueryKey(patronId),
        });
        void queryClient.invalidateQueries({
          queryKey: getGetPatronFeesQueryKey(patronId),
        });
      },
    },
  });
  return {
    scan: (body) => {
      setLast(body);
      mutation.mutate({ patronId, data: body });
    },
    last,
    result: mutation.data ?? null,
    error: mutation.error,
    isScanning: mutation.isPending,
    fee,
    dismissFee: () => setFee(null),
  };
}

/** A desk hold code for one patron, for their record to show as a QR code. */
export interface UsePhoneHandOffResult {
  /** Ask for a new code; it cancels the last one shown, if unspent. */
  mint: () => void;
  code: DeskHoldCodeOut | null;
  error: unknown;
  isMinting: boolean;
}

/**
 * The record's hand off to a phone or station (ticket 825 phase 9, Q137): a
 * code the first device to read it spends, within ten minutes, to hold this
 * patron. Nothing is cached, since the code is a secret shown once.
 */
export function usePhoneHandOff(patronId: number): UsePhoneHandOffResult {
  const minting = useMintHoldCode();
  return {
    mint: () => minting.mutate({ patronId }),
    code: minting.data ?? null,
    error: minting.error,
    isMinting: minting.isPending,
  };
}

/**
 * Collect the fee a return just charged, from the popup (Q136): one payment
 * of its amount, to that fee alone, so an older fee is not paid in its
 * place. `usePayment`'s key and guard; the record is dropped too, since it
 * shows what is owed.
 */
export function useCollectFee(
  patronId: number,
  onCollected: () => void,
): UsePaymentResult {
  const queryClient = useQueryClient();
  return usePayment(patronId, () => {
    void queryClient.invalidateQueries({
      queryKey: getGetPatronRecordQueryKey(patronId),
    });
    onCollected();
  });
}
