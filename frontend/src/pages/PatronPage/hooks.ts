/**
 * Data for a patron's own page at home: signing in and out, who is signed in,
 * the idle that ends it (ticket 826, phase 2), their own loans (phase 4), the
 * queues they wait in (ticket 843, phase 5), their own private list (ticket
 * 886), their own purchase suggestions (ticket 879), their own fees (ticket 831,
 * phase 7), and their own contact details (ticket 825, phase 26).
 *
 * **The token is never here.** `api/mutator.ts` holds it, in the tab's
 * `sessionStorage` at home and in memory alone at a Lectern, and attaches it
 * to `/api/patron/` alone; this module only hands it over after a sign in and
 * asks whether one is held. The Lectern's panel draws the same session with
 * its own idle (`pages/VisitPage`).
 */

import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useSyncExternalStore } from "react";

import {
  getPatronContactQueryKey,
  getPatronDueFeedQueryKey,
  getPatronFeesQueryKey,
  getPatronHoldsQueryKey,
  getPatronListQueryKey,
  getPatronLoansQueryKey,
  getPatronSuggestionsQueryKey,
  usePatronAskEmailChange,
  usePatronCancelHold,
  usePatronCloseDueFeed,
  usePatronConfirmEmailChange,
  usePatronContact,
  usePatronDueFeed,
  usePatronEditContact,
  usePatronFees,
  usePatronGuaranteed,
  usePatronHolds,
  usePatronLibraryCard,
  usePatronList,
  usePatronListRemove,
  usePatronLoans,
  usePatronMe,
  usePatronOpenDueFeed,
  usePatronRenew,
  usePatronSetForgetting,
  usePatronSetHoldDates,
  usePatronSetNotices,
  usePatronSignIn,
  usePatronSignOut,
  usePatronSuggest,
  usePatronSuggestions,
} from "../../api/generated/endpoints/patron/patron";
import type {
  OwnSuggestionOut,
  PatronCardOut,
  PatronContactIn,
  PatronContactOut,
  PatronDueFeedOut,
  PatronGuaranteedListOut,
  PatronHoldDates,
  PatronHoldOut,
  PatronLibraryCardOut,
  PatronListedOut,
  PatronMeOut,
  PatronNotices,
  PatronOwnFeesOut,
  PatronSignIn,
  SuggestionIn,
} from "../../api/generated/model";
import {
  ApiError,
  clearPatronToken,
  onPatronTokenChanged,
  patronToken,
  setPatronToken,
} from "../../api/mutator";
import { usePurchaseSuggestionsTaken } from "../../app/hooks";
import { useIdleTimer } from "../hooks";

/** Idle at home before the page signs out: the server's own idle (`docs/security.md`). */
export const PATRON_HOME_IDLE_MS = 30 * 60_000;

/**
 * The least time between two rechecks of the session on use. Well inside the
 * server's idle, so the server's last sight of the page stays close to its
 * last touch.
 */
export const RECHECK_MS = 5 * 60_000;

/**
 * Why a sign in was refused, as the page words it. `notRecognised` is every
 * 401, whatever the cause, because the server will not say which; `tooMany`
 * every 429, a resting or held name and a busy address alike. `locked` is the
 * 403 of a patron the lifecycle locked, said only after the right password.
 */
export type SignInRefusal =
  | "notRecognised"
  | "tooMany"
  | "notOffered"
  | "locked"
  | "other";

const REFUSAL_BY_STATUS: Record<number, SignInRefusal> = {
  401: "notRecognised",
  429: "tooMany",
  403: "locked",
  404: "notOffered",
};

export function signInRefusalOf(error: unknown): SignInRefusal | null {
  if (error == null) return null;
  if (!(error instanceof ApiError)) return "other";
  return REFUSAL_BY_STATUS[error.status] ?? "other";
}

/** Whether a patron's token is held, kept current when one is set or cleared. */
function useSignedIn(): boolean {
  return useSyncExternalStore(
    onPatronTokenChanged,
    () => patronToken() !== null,
  );
}

/** Every cached answer from under `/api/patron/`, whichever phase added it. */
function forgetPatronAnswers(queryClient: QueryClient): void {
  queryClient.removeQueries({
    predicate: (query) => String(query.queryKey[0]).startsWith("/api/patron/"),
  });
}

export interface UsePatronResult {
  signedIn: boolean;
  me: PatronMeOut | undefined;
  meError: unknown;
  /** `onRefused` runs on any failure: the form clears the password field there. */
  signIn: (body: PatronSignIn, onRefused: () => void) => void;
  isSigningIn: boolean;
  refusal: SignInRefusal | null;
  error: unknown;
  /**
   * `afterwards` runs once the server answered, or failed to: whatever clears
   * the token after a sign out must wait for it, since the request reads the
   * token only when it goes, a tick after the press.
   */
  signOut: (afterwards?: () => void) => void;
  isSigningOut: boolean;
}

/** The session, and the `/me` query a page with an idle asks again on use. */
export interface UsePatronSessionResult extends UsePatronResult {
  recheck: {
    dataUpdatedAt: number;
    errorUpdatedAt: number;
    isFetching: boolean;
    refetch: () => Promise<unknown>;
  };
}

/**
 * Signing in and out, who is signed in, and forgetting every patron answer
 * once signed out, **with no idle of its own**: the page at home adds its
 * thirty minutes (`usePatron`), the Lectern's panel its ninety seconds.
 */
export function usePatronSession(): UsePatronSessionResult {
  const queryClient = useQueryClient();
  const signInMutation = usePatronSignIn({
    mutation: {
      // `gcTime: 0` with the reset: the call's variables are the password, and
      // a reset alone leaves the call in the mutation cache for five minutes.
      gcTime: 0,
      onSuccess: (out) => {
        setPatronToken(out.access_token);
        signInMutation.reset();
      },
    },
  });
  // Cleared once the server has answered, so the request still carries the
  // token it ends; cleared on a failure too, since a patron who pressed Sign
  // out is signed out here whatever the network did.
  const signOutMutation = usePatronSignOut({
    mutation: { onSettled: () => clearPatronToken() },
  });
  const signOut = (afterwards?: () => void) =>
    signOutMutation.mutate(undefined, { onSettled: afterwards });
  // Signed out on screen from the press, not from the answer: a sign out with
  // no answer would otherwise leave the name drawn for as long as it hangs.
  const signedIn = useSignedIn() && !signOutMutation.isPending;
  const me = usePatronMe({ query: { enabled: signedIn, retry: false } });

  // Whatever ended the session (Sign out, the page's idle, or a 401 on a
  // recheck once the server's own idle or cap passed), nothing of the patron
  // stays cached.
  useEffect(() => {
    if (!signedIn) forgetPatronAnswers(queryClient);
  }, [signedIn, queryClient]);

  return {
    signedIn,
    me: signedIn ? me.data : undefined,
    meError: me.error,
    signIn: (body, onRefused) =>
      signInMutation.mutate({ data: body }, { onError: onRefused }),
    isSigningIn: signInMutation.isPending,
    refusal: signInRefusalOf(signInMutation.error),
    error: signInMutation.error,
    signOut,
    isSigningOut: signOutMutation.isPending,
    recheck: me,
  };
}

/** A patron's own page at home: the session, signed out after `PATRON_HOME_IDLE_MS` untouched. */
export function usePatron(): UsePatronResult {
  const { recheck: me, ...patron } = usePatronSession();
  const { signedIn, signOut } = patron;

  useIdleTimer(
    () => {
      if (signedIn) signOut();
    },
    PATRON_HOME_IDLE_MS,
    {
      armAtOnce: true,
      // Asked again on use, so the server's idle counts the same use as this
      // page's, and a session the server ended (its idle, its cap, the desk)
      // answers 401 here, which clears the token (`api/mutator.ts`).
      onTouch: () => {
        const askedAt = Math.max(me.dataUpdatedAt, me.errorUpdatedAt);
        if (signedIn && !me.isFetching && Date.now() - askedAt >= RECHECK_MS)
          void me.refetch();
      },
    },
  );

  return patron;
}

/**
 * Why a renewal was refused, as the card words it. The 409s carry the loan
 * rule's own `code`, as at the desk; a 404 is one answer for a loan back, a
 * loan not this patron's and a copy removed, which the server will not tell
 * apart.
 */
export type RenewRefusal =
  | "renewalsExhausted"
  | "tooSoon"
  | "noLoanPeriod"
  | "renewedJustNow"
  | "wanted"
  | "readingRoom"
  | "claimedReturned"
  | "feeBlocked"
  | "gone"
  | "other";

const RENEW_REFUSAL_BY_CODE: Partial<Record<string, RenewRefusal>> = {
  renewals_exhausted: "renewalsExhausted",
  too_soon: "tooSoon",
  no_loan_period: "noLoanPeriod",
  renewed_just_now: "renewedJustNow",
  wanted: "wanted",
  reading_room: "readingRoom",
  claimed_returned: "claimedReturned",
  fee_blocked: "feeBlocked",
};

export function renewRefusalOf(error: unknown): RenewRefusal | null {
  if (error == null) return null;
  if (!(error instanceof ApiError)) return "other";
  if (error.status === 404) return "gone";
  return (
    (error.code !== undefined
      ? RENEW_REFUSAL_BY_CODE[error.code]
      : undefined) ?? "other"
  );
}

export interface UsePatronCardResult {
  card: PatronCardOut | undefined;
  error: unknown;
  /** Renew one open loan; the card is asked again once the server answers. */
  renew: (loanId: number) => void;
  /** The loan a renewal is out for, so only its button says so. */
  renewingId: number | null;
  /** The last refusal, and the loan it was about, until the next renewal. */
  renewRefused: { loanId: number; refusal: RenewRefusal } | null;
  setForgetting: (forgets: boolean) => void;
  isSettingForgetting: boolean;
  forgettingError: unknown;
  /** Choose which courtesy mails the patron takes, all three at once. */
  setNotices: (notices: PatronNotices) => void;
  isSettingNotices: boolean;
  noticesError: unknown;
}

/** What the card shows of the renewal in flight or last refused, off its mutation. */
function renewalState(renewal: {
  isPending: boolean;
  variables: { loanId: number } | undefined;
  error: unknown;
}): Pick<UsePatronCardResult, "renewingId" | "renewRefused"> {
  const loanId = renewal.variables?.loanId ?? null;
  const refusal = renewRefusalOf(renewal.error);
  return {
    renewingId: renewal.isPending ? loanId : null,
    renewRefused:
      refusal !== null && loanId !== null ? { loanId, refusal } : null,
  };
}

/**
 * The signed in patron's own loans, and the writes they make to their card.
 * Asked only while signed in, under `/api/patron/`, so `forgetPatronAnswers`
 * drops it with everything else at sign out.
 */
export function usePatronCard(signedIn: boolean): UsePatronCardResult {
  const queryClient = useQueryClient();
  const loans = usePatronLoans({ query: { enabled: signedIn, retry: false } });
  const renewal = usePatronRenew({
    mutation: {
      // A 404 is a loan that came back meanwhile: asked again on a refusal
      // too, so the card stops offering it. The fees too: a renewal of a late
      // loan freezes what it owed into a fee, and its estimate leaves.
      onSettled: () => {
        void queryClient.invalidateQueries({
          queryKey: getPatronLoansQueryKey(),
        });
        void queryClient.invalidateQueries({
          queryKey: getPatronFeesQueryKey(),
        });
      },
    },
  });
  // The server answers the whole card as it now reads, history forgotten included.
  const forgetting = usePatronSetForgetting({
    mutation: {
      onSuccess: (out) =>
        queryClient.setQueryData(getPatronLoansQueryKey(), out),
    },
  });
  const notices = usePatronSetNotices({
    mutation: {
      onSuccess: (out) =>
        queryClient.setQueryData(getPatronLoansQueryKey(), out),
    },
  });

  return {
    card: signedIn ? loans.data : undefined,
    error: loans.error,
    renew: (loanId) => renewal.mutate({ loanId }),
    ...renewalState(renewal),
    setForgetting: (forgets) =>
      forgetting.mutate({ data: { forgets_returned_loans: forgets } }),
    isSettingForgetting: forgetting.isPending,
    forgettingError: forgetting.error,
    setNotices: (data) => notices.mutate({ data }),
    isSettingNotices: notices.isPending,
    noticesError: notices.error,
  };
}

export interface UsePatronWaitingResult {
  /** The titles the patron waits for, each with their place in line. */
  waiting: PatronHoldOut[] | undefined;
  error: unknown;
  /** Leave one queue; the list is asked again once the server answers. */
  leave: (holdId: number) => void;
  /** The hold a leave is out for, so only its button says so. */
  leavingId: number | null;
  /** The hold the last leave failed for, until the next one. */
  leaveFailedId: number | null;
  /** Pause a hold or set its not wanted after date; both are written as sent. */
  setDates: (holdId: number, dates: PatronHoldDates) => void;
  /** The hold a change of dates is out for. */
  settingId: number | null;
  /** The last change of dates refused, and why, until the next one. */
  datesRefused: { holdId: number; refusal: DatesRefusal } | null;
}

/**
 * Why a change of dates was refused: a not wanted after date already past, a
 * pause running past it, a pause longer than the library allows, or anything
 * else.
 */
export type DatesRefusal =
  | "datePast"
  | "pauseAfterEnd"
  | "pauseTooLong"
  | "other";

const DATES_REFUSAL_BY_CODE: Record<string, DatesRefusal> = {
  date_past: "datePast",
  pause_after_end: "pauseAfterEnd",
};

function datesRefusalOf(error: unknown): DatesRefusal {
  // The cap (owner, Q270) answers 422 as a validation entry, a list the
  // mutator reads no `code` from, and nothing else in the body can be one.
  if (error instanceof ApiError && error.status === 422) return "pauseTooLong";
  if (!(error instanceof ApiError) || error.code === undefined) return "other";
  return DATES_REFUSAL_BY_CODE[error.code] ?? "other";
}

/** What the list shows of the change of dates in flight or last refused, off its mutation. */
function datesState(setting: {
  isPending: boolean;
  isError: boolean;
  variables: { holdId: number } | undefined;
  error: unknown;
}): Pick<UsePatronWaitingResult, "settingId" | "datesRefused"> {
  const holdId = setting.variables?.holdId ?? null;
  return {
    settingId: setting.isPending ? holdId : null,
    datesRefused:
      setting.isError && holdId !== null
        ? { holdId, refusal: datesRefusalOf(setting.error) }
        : null,
  };
}

/**
 * The signed in patron's places in the queues of titles with every copy out
 * (ticket 843, phase 5), and leaving one. Under `/api/patron/`, so
 * `forgetPatronAnswers` drops it at sign out. A 404 on leaving is a hold
 * filled or gone meanwhile: the list is asked again on any answer, so it
 * stops being offered.
 */
export function usePatronWaiting(signedIn: boolean): UsePatronWaitingResult {
  const queryClient = useQueryClient();
  const holds = usePatronHolds({ query: { enabled: signedIn, retry: false } });
  const leaving = usePatronCancelHold({
    mutation: {
      onSettled: () =>
        void queryClient.invalidateQueries({
          queryKey: getPatronHoldsQueryKey(),
        }),
    },
  });
  // The server answers the Waiting list as it now reads; a refusal asks it
  // again, since a 404 is a hold filled or gone meanwhile.
  const setting = usePatronSetHoldDates({
    mutation: {
      onSuccess: (out) =>
        queryClient.setQueryData(getPatronHoldsQueryKey(), out),
      onError: () =>
        void queryClient.invalidateQueries({
          queryKey: getPatronHoldsQueryKey(),
        }),
    },
  });
  const holdId = leaving.variables?.holdId ?? null;
  return {
    waiting: signedIn ? holds.data?.waiting : undefined,
    error: holds.error,
    leave: (id) => leaving.mutate({ holdId: id }),
    leavingId: leaving.isPending ? holdId : null,
    leaveFailedId: leaving.isError ? holdId : null,
    setDates: (id, dates) => setting.mutate({ holdId: id, data: dates }),
    ...datesState(setting),
  };
}

export interface UsePatronListResult {
  /** The titles on the patron's own list, the latest kept first. */
  titles: PatronListedOut[] | undefined;
  error: unknown;
  /** Take one title off; the list is asked again once the server answers. */
  remove: (entryId: number) => void;
  /** The entry a removal is out for, so only its button says so. */
  removingId: number | null;
  /** The entry the last removal failed for, until the next one. */
  removeFailedId: number | null;
}

/**
 * The signed in patron's own private list (ticket 886), and taking a title
 * off it. Under `/api/patron/`, so `forgetPatronAnswers` drops it at sign
 * out. A 404 on removing is an entry gone meanwhile: the list is asked again
 * on any answer.
 */
export function usePatronOwnList(signedIn: boolean): UsePatronListResult {
  const queryClient = useQueryClient();
  const list = usePatronList({ query: { enabled: signedIn, retry: false } });
  const removing = usePatronListRemove({
    mutation: {
      onSettled: () =>
        void queryClient.invalidateQueries({
          queryKey: getPatronListQueryKey(),
        }),
    },
  });
  const entryId = removing.variables?.entryId ?? null;
  return {
    titles: signedIn ? list.data?.titles : undefined,
    error: list.error,
    remove: (id) => removing.mutate({ entryId: id }),
    removingId: removing.isPending ? entryId : null,
    removeFailedId: removing.isError ? entryId : null,
  };
}

export interface UsePatronOwnFeesResult {
  fees: PatronOwnFeesOut | undefined;
  error: unknown;
}

/**
 * The signed in patron's own fees: the balance, each fee with its title, the
 * late loans' estimates and terms, receipts and refunds (ticket 831, phase 7).
 *
 * **Asked afresh every time the card opens**, not only when stale: a payment,
 * a waiver or a void is made at the desk in another browser, whose
 * invalidation never reaches this one, so a cached answer would show a debt
 * already settled. The patron's own renewal drops it (`usePatronCard`), and
 * `forgetPatronAnswers` removes it at sign out with every other answer under
 * `/api/patron/`.
 */
export function usePatronOwnFees(signedIn: boolean): UsePatronOwnFeesResult {
  const fees = usePatronFees({
    query: { enabled: signedIn, retry: false, refetchOnMount: "always" },
  });
  return { fees: signedIn ? fees.data : undefined, error: fees.error };
}

/**
 * Why an email change was refused: no mail server to carry the code, a
 * wrong current password, an address the mail server will not take, a code
 * that confirms nothing, too many tries (the hour's, or the name resting), or
 * anything else.
 */
export type EmailRefusal =
  | "noMail"
  | "wrongPassword"
  | "addressRefused"
  | "wrongCode"
  | "tooMany"
  | "other";

/** By status, past a `wrong_password`: each route answers each status for one reason. */
const EMAIL_REFUSAL_BY_STATUS: Partial<Record<number, EmailRefusal>> = {
  409: "noMail",
  429: "tooMany",
};

function emailRefusalOf(error: unknown, on400: EmailRefusal): EmailRefusal {
  if (!(error instanceof ApiError)) return "other";
  if (error.code === "wrong_password") return "wrongPassword";
  if (error.status === 400) return on400;
  return EMAIL_REFUSAL_BY_STATUS[error.status] ?? "other";
}

export interface UsePatronMyContactResult {
  contact: PatronContactOut | undefined;
  error: unknown;
  /** Phone and postal address as sent, null clearing one; the server answers the contact. */
  edit: (body: PatronContactIn, onDone: () => void) => void;
  isEditing: boolean;
  editFailed: boolean;
  /** Mail a code to `email`, given the current password; the record keeps the old address until it comes back. */
  askEmail: (email: string, password: string, onDone: () => void) => void;
  isAsking: boolean;
  askRefusal: EmailRefusal | null;
  /** Type the code back; the server answers the contact with the new address. */
  confirmEmail: (code: string, onDone: () => void) => void;
  isConfirming: boolean;
  confirmRefusal: EmailRefusal | null;
}

/**
 * The signed in patron's own contact details, **at home only**: the server
 * refuses them to a session opened at a Lectern, and the Lectern's panel
 * never draws the component that asks. Under `/api/patron/`, so
 * `forgetPatronAnswers` drops them at sign out.
 */
export function usePatronMyContact(
  signedIn: boolean,
): UsePatronMyContactResult {
  const queryClient = useQueryClient();
  const contact = usePatronContact({
    query: { enabled: signedIn, retry: false },
  });
  const answered = {
    mutation: {
      onSuccess: (out: PatronContactOut) =>
        queryClient.setQueryData(getPatronContactQueryKey(), out),
    },
  };
  const editing = usePatronEditContact(answered);
  const confirming = usePatronConfirmEmailChange(answered);
  // The answer is empty: asked again, so the address waiting for its code shows.
  // `gcTime: 0` and the reset, as at sign in: the call's variables hold the password.
  const asking = usePatronAskEmailChange({
    mutation: {
      gcTime: 0,
      onSuccess: () =>
        void queryClient.invalidateQueries({
          queryKey: getPatronContactQueryKey(),
        }),
    },
  });
  return {
    contact: signedIn ? contact.data : undefined,
    error: contact.error,
    edit: (body, onDone) =>
      editing.mutate({ data: body }, { onSuccess: onDone }),
    isEditing: editing.isPending,
    editFailed: editing.isError,
    askEmail: (email, password, onDone) =>
      asking.mutate(
        { data: { email, password } },
        {
          onSuccess: () => {
            onDone();
            asking.reset();
          },
        },
      ),
    isAsking: asking.isPending,
    askRefusal: asking.isError
      ? emailRefusalOf(asking.error, "addressRefused")
      : null,
    confirmEmail: (code, onDone) =>
      confirming.mutate({ data: { code } }, { onSuccess: onDone }),
    isConfirming: confirming.isPending,
    confirmRefusal: confirming.isError
      ? emailRefusalOf(confirming.error, "wrongCode")
      : null,
  };
}

export interface UsePatronLibraryCardResult {
  card: PatronLibraryCardOut | undefined;
  error: unknown;
}

/**
 * The signed in patron's whole card number and its Code 128 bars, for the
 * desk to scan off their phone (ticket 881). **At home only**: the server
 * refuses it to a session opened at a Lectern, and the Lectern's panel never
 * draws the component that asks.
 */
export function usePatronOwnLibraryCard(
  signedIn: boolean,
): UsePatronLibraryCardResult {
  const card = usePatronLibraryCard({
    query: { enabled: signedIn, retry: false },
  });
  return { card: signedIn ? card.data : undefined, error: card.error };
}

export interface UsePatronDueFeedResult {
  /** Whether a feed is on; undefined while the first answer is out. */
  on: boolean | undefined;
  error: unknown;
  /** The new address's path, held only until the page leaves or the feed changes: the server never says it again. */
  path: string | null;
  /** A new address, ending the one before. */
  open: () => void;
  isOpening: boolean;
  /** End the feed, so its address answers nothing. */
  close: () => void;
  isClosing: boolean;
  failed: boolean;
}

/**
 * The patron's due dates feed (ticket 881), **at home only**, as
 * `usePatronOwnLibraryCard`. The address is in the one answer that opens it,
 * so it is read off that mutation's data and never written to the state
 * query, whose own answer never names it.
 */
export function usePatronOwnDueFeed(signedIn: boolean): UsePatronDueFeedResult {
  const queryClient = useQueryClient();
  const state = usePatronDueFeed({
    query: { enabled: signedIn, retry: false },
  });
  const settle = (out: PatronDueFeedOut) =>
    queryClient.setQueryData(getPatronDueFeedQueryKey(), {
      on: out.on,
      path: null,
    });
  // `gcTime: 0`: the answer holds the secret, so it leaves the cache with the component.
  const opening = usePatronOpenDueFeed({
    mutation: { gcTime: 0, onSuccess: settle },
  });
  const closing = usePatronCloseDueFeed({
    mutation: {
      onSuccess: () => {
        opening.reset();
        settle({ on: false });
      },
    },
  });
  return {
    on: signedIn ? state.data?.on : undefined,
    error: state.error,
    path: opening.data?.path ?? null,
    open: () => opening.mutate(),
    isOpening: opening.isPending,
    close: () => closing.mutate(),
    isClosing: closing.isPending,
    failed: opening.isError || closing.isError,
  };
}

export interface UsePatronSuggestionsResult {
  /** Whether the library takes suggestions at all; nothing is drawn while not. */
  taken: boolean;
  /** The patron's own suggestions, the latest first, each with its state. */
  suggestions: OwnSuggestionOut[] | undefined;
  error: unknown;
  /** Send one, calling `onSent` once the server takes it; the list is asked again then. */
  suggest: (suggestion: SuggestionIn, onSent: () => void) => void;
  isSuggesting: boolean;
  /** Why the last send was refused, or `null`: too many this hour, or anything else. */
  refusal: "tooMany" | "other" | null;
  /** True once a send was taken, until the next one starts. */
  sent: boolean;
}

/**
 * The signed in patron's own purchase suggestions (ticket 879, Q401) and
 * sending one. **Asked only while the library takes them**, since the routes
 * answer 404 otherwise. Under `/api/patron/`, so `forgetPatronAnswers` drops
 * the list at sign out.
 */
export function usePatronOwnSuggestions(
  signedIn: boolean,
): UsePatronSuggestionsResult {
  const taken = usePurchaseSuggestionsTaken();
  const queryClient = useQueryClient();
  const asked = signedIn && taken;
  const list = usePatronSuggestions({
    query: { enabled: asked, retry: false },
  });
  const sending = usePatronSuggest({
    mutation: {
      onSuccess: () =>
        void queryClient.invalidateQueries({
          queryKey: getPatronSuggestionsQueryKey(),
        }),
    },
  });
  return {
    taken,
    suggestions: asked ? list.data?.suggestions : undefined,
    error: list.error,
    suggest: (suggestion, onSent) =>
      sending.mutate({ data: suggestion }, { onSuccess: onSent }),
    isSuggesting: sending.isPending,
    refusal: suggestRefusalOf(sending.error),
    sent: sending.isSuccess,
  };
}

function suggestRefusalOf(error: unknown): "tooMany" | "other" | null {
  if (error == null) return null;
  return error instanceof ApiError && error.status === 429
    ? "tooMany"
    : "other";
}

export interface UsePatronGuaranteedResult {
  guaranteed: PatronGuaranteedListOut | undefined;
}

/**
 * Those the signed in patron answers for, each with their open loans and open
 * fees (ticket 885), **at home only**: the server refuses a Lectern's session,
 * and the Lectern's panel never draws the component that asks. Asked afresh
 * when the card opens, as `usePatronOwnFees` is, since a payment at the desk
 * never invalidates this browser.
 */
export function usePatronOwnGuaranteed(
  signedIn: boolean,
): UsePatronGuaranteedResult {
  const answer = usePatronGuaranteed({
    query: { enabled: signedIn, retry: false, refetchOnMount: "always" },
  });
  return {
    guaranteed: signedIn ? answer.data : undefined,
  };
}
