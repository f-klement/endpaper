/**
 * Hooks that belong to no single page: the session, going back, a screen left
 * idle, a write pressed on one row of a list, returning a loan, where a picked
 * file is, re-checking the files saved from a re-picked folder, printing
 * labels, and reading the library's legal pages. A library card prints here
 * too, though only the patrons page asks: its plan shares the label plan's
 * debounce, ration and retry, which live here.
 *
 * The session is hoisted to this level because App gates routing on it and
 * LoginPage writes it, so it belongs to neither.
 *
 * Where the identity comes from depends on how the server is configured:
 *
 *   local / ldap   a JWT this app issued, kept in localStorage. A login form
 *                  is shown; under `ldap` it has no signup tab, because the
 *                  directory owns the accounts.
 *   proxy          an upstream has already authenticated the request and says
 *                  who it is in a header, so the identity is read back from
 *                  /auth/me and no auth screen is ever shown. A token is not
 *                  absent from that mode any more: an admin can exchange a
 *                  password for a session on a test account, and that session
 *                  has to win over the header until it is discarded. The
 *                  server decides that (see `auth._switch_session`); here it
 *                  means /auth/me is asked again whenever a token appears or
 *                  goes away, because its answer depends on one.
 */

import {
  keepPreviousData,
  useMutation,
  useMutationState,
  useQueryClient,
  type InvalidateQueryFilters,
  type QueryClient,
  type UseMutationOptions,
} from "@tanstack/react-query";
import {
  useCallback,
  useEffectEvent,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useLocation, useNavigate } from "react-router-dom";

import {
  useAuthConfig,
  useLogout,
  useMe,
} from "../api/generated/endpoints/auth/auth";
import {
  getListDigitalReferencesQueryKey,
  getMarkFoundMutationOptions,
  getMarkLostMutationOptions,
  useBulkAction,
  getListMissingDigitalReferencesQueryKey,
  listDigitalReferencesUnderRoot,
  sweepDigitalReferences,
} from "../api/generated/endpoints/books/books";
import {
  getLabelPdfUrl,
  useConfirmLabelsPrinted,
  useListLabelStocks,
  useListPrinterProfiles,
  usePlanLabels,
} from "../api/generated/endpoints/labels/labels";
import {
  useGetFeeSettings,
  useListCategories,
} from "../api/generated/endpoints/fees/fees";
import { useGetPublicLegalPages } from "../api/generated/endpoints/library/library";
import {
  getApproveLoanRequestMutationOptions,
  getCancelLoanRequestMutationOptions,
  getClaimReturnedMutationOptions,
  getDeclareLostMutationOptions,
  getDeclineLoanRequestMutationOptions,
  getReturnLoanMutationOptions,
  getWithdrawClaimMutationOptions,
  useLostCharge,
} from "../api/generated/endpoints/loans/loans";
import {
  getCardPdfUrl,
  getFindPatronsQueryKey,
  getPlanCardsQueryKey,
  getSearchPatronsQueryKey,
  useCreatePatron,
  useFindPatrons,
  useListPatronFields,
  usePlanCards,
  useRegisterPatron as useRegisterPatronAtTheDesk,
  useSearchPatrons,
} from "../api/generated/endpoints/patrons/patrons";
import { useReadyPickup } from "../api/generated/endpoints/pickups/pickups";
import {
  getListPrintJobsQueryKey,
  useSendPrintJob,
} from "../api/generated/endpoints/printing/printing";
import { useListClassificationSchemes } from "../api/generated/endpoints/settings/settings";
import {
  AuthMode,
  BulkAction,
  LabelKind,
  LabelRefusal,
  type CardPlanOut,
  type CardRequest,
  type ClassificationSchemeOut,
  type LabelPlanOut,
  type LabelRequest,
  type LabelsPrintedOut,
  type LabelStockOut,
  type LegalPages,
  type BookOut,
  type LoanOut,
  type ReplacementOut,
  type LoanRequestOut,
  type PlannedLabel,
  type PrinterProfileOut,
  type PrintSendIn,
  type DigitalReferenceIn,
  type DigitalReferenceOut,
  type PatronCategoryOut,
  type PatronFieldOut,
  type PatronCreate,
  type PatronFoundOut,
  type PatronOut,
  type PatronRegisteredOut,
  type SightingIn,
  type UserOut,
} from "../api/generated/model";
import { useInvalidate } from "../api/invalidate";
import {
  ApiError,
  clearSession,
  downloadFile,
  setSession,
} from "../api/mutator";
import { retryQuery } from "../api/query-client";
import { useTranslation, type MessageKey, type Translate } from "../i18n";
import { referenceFor } from "../lib/digitalReference";
import { partialMd5 } from "../lib/fileDigest";
import { inChunks, reportEach } from "../lib/fileLanding";
import { feeExponent } from "../lib/money";
import { calendarToday } from "./types";

const USER_KEY = "user";

/**
 * Read the cached account, tolerating a corrupt value.
 *
 * A half-written localStorage entry would otherwise throw during the very
 * first render and white-screen the app, with no way back short of clearing
 * site data by hand.
 */
export function readStoredUser(): UserOut | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as UserOut) : null;
  } catch {
    return null;
  }
}

export interface Session {
  mode: AuthMode;
  user: UserOut | null;
  /** True until we know both the mode and, under proxy, who the caller is. */
  isResolving: boolean;
  /**
   * Proxy mode is configured but the upstream did not identify anyone. Almost
   * always a deployment mistake rather than something the reader can fix, so
   * it is reported as a failure instead of a login form they cannot use.
   */
  proxyUnidentified: boolean;
  /**
   * This session is a switch into a test account, and can be handed back.
   *
   * Only ever true under proxy, and not because switching is unavailable in
   * the other two modes: there it is indistinguishable from a sign-in, because
   * the admin's own token was replaced by the new one and getting back means
   * signing in again. Under proxy nothing replaced anything, so dropping the
   * token is enough and the interface has to offer that somewhere.
   */
  isSwitched: boolean;
  signIn: (user: UserOut, token: string) => void;
  signOut: () => void;
}

export function useSession(): Session {
  const queryClient = useQueryClient();
  const config = useAuthConfig({ query: { retry: false } });
  const mode = config.data?.auth_mode ?? AuthMode.local;
  const isProxy = mode === AuthMode.proxy;

  // The local session: written and cleared as one with the token, by
  // `setSession` and `clearSession`. Under proxy it is not the identity, only
  // the fact that a switch token exists.
  const [storedUser, setStoredUser] = useState<UserOut | null>(readStoredUser);

  // Only asked for under proxy: in the other modes the account travels in the
  // token and a request here would be a round trip for something we hold.
  const me = useMe({ query: { enabled: isProxy, retry: false } });
  const refetchMe = me.refetch;

  const { user, isResolving, proxyUnidentified, isSwitched } = whoIsHere(
    isProxy,
    config.isPending,
    me,
    storedUser,
  );

  useCacheClearedOnIdentityChange(user?.id ?? null, queryClient);

  const signIn = useCallback(
    (account: UserOut, token: string) => {
      setSession(token, account);
      setStoredUser(account);
      // /auth/me answers differently now that the request carries a token, and
      // under proxy its answer is the identity. Nothing else would ask.
      if (isProxy) void refetchMe();
    },
    [isProxy, refetchMe],
  );

  const logout = useLogout();

  // The token is a stateless JWT, so there is nothing server-side to expire,
  // but the cover cookie is the server's and outlives the tab: on a shared
  // machine the next person's first page load would still fetch covers as
  // whoever left. `mutate`, not `mutateAsync`, and the local state is cleared
  // regardless: a failed request must not leave somebody apparently signed in.
  //
  // Under proxy this is "return to my own account" rather than a sign-out:
  // signing out is the upstream's business, and what this drops is the switch
  // token and the cover cookie that came with it. The proxy names the admin
  // again on the very next request, which is why /auth/me is asked for one.
  const signOut = useCallback(() => {
    logout.mutate();
    clearSession();
    // The one clear the effect below cannot own, and the comment there says
    // why: signing out is a known identity becoming nobody, which is spelled
    // the same way as not knowing yet.
    queryClient.clear();
    setStoredUser(null);
    if (isProxy) void refetchMe();
  }, [logout, queryClient, isProxy, refetchMe]);

  return {
    mode,
    user,
    isResolving,
    proxyUnidentified,
    isSwitched,
    signIn,
    signOut,
  };
}

/** The part of the /auth/me query an identity is read from. */
interface MeAnswer {
  data: UserOut | undefined;
  isPending: boolean;
  isError: boolean;
}

/**
 * Who is at the keyboard, from the config query, /auth/me and the account
 * stored with the token.
 */
function whoIsHere(
  isProxy: boolean,
  configPending: boolean,
  me: MeAnswer,
  storedUser: UserOut | null,
): Pick<Session, "user" | "isResolving" | "proxyUnidentified" | "isSwitched"> {
  // Under proxy the server is the authority on who this is, token or no token,
  // so nothing here has to reason about precedence: it asks again and reads
  // the answer. Storing the switched account and displaying it instead would
  // be a second opinion, and the two would disagree the moment a token expired.
  //
  // Nobody at all until the mode is known, rather than falling back to the
  // stored account while the config request is in flight. Under proxy that
  // fallback is a **different person**: whatever a previous session left in
  // localStorage, which is not who the upstream says is here. The app renders
  // a spinner throughout (`isResolving`), so this changes nothing on screen,
  // and it is what stops the identity flipping between two answers.
  const user = configPending ? null : isProxy ? (me.data ?? null) : storedUser;

  return {
    user,
    isResolving: configPending || (isProxy && me.isPending),
    proxyUnidentified: isProxy && me.isError,
    isSwitched: isSwitchedInto(isProxy, storedUser, me.data),
  };
}

/**
 * A switch into a test account that the server is still honouring.
 *
 * Both halves, because a stored token is not the same claim as a session the
 * server is honouring. It re-reads `is_switch_target` per request and falls
 * back to the header the moment a token stops qualifying: expiry, the flag
 * coming off the row, or a leftover entry from before this deployment moved
 * to proxy auth. On any of those the stored account and the server's answer
 * disagree, and offering "Return to my account" to somebody who already is
 * themselves is the same second opinion `whoIsHere` refuses.
 */
function isSwitchedInto(
  isProxy: boolean,
  storedUser: UserOut | null,
  current: UserOut | undefined,
): boolean {
  return isProxy && storedUser !== null && current?.id === storedUser.id;
}

/**
 * Drop the whole query cache when the person at the keyboard changes.
 *
 * React Query's client is created once per page load and does not care who is
 * signed in, and none of the ways the identity changes reloads the page:
 * signing out stays put, "Switch account" is a router link to /login that is
 * deliberately reachable while signed in, switching into a test account is a
 * button in Settings, and under proxy the identity can change with nothing
 * happening in this app at all. So without this the next member is handed the
 * previous one's answers back under identical keys, and at the default
 * staleTime nothing refetches for another thirty seconds.
 *
 * What that leaks is the whole shelf. `visible_to()` is "public or mine", so a
 * cached listing carries **private** books, and `my_status`, `my_rating` and
 * `active_loan` are computed per caller.
 *
 * Keyed on the account id rather than called from each path, because the
 * defect is not in any one of them: it is that a member-scoped answer outlives
 * the member. A path added later gets this for free, which is the half a call
 * at each site could not have, and the proxy path could not have at all: there
 * is no call site, because nothing in this app made the change.
 *
 * **Only between two known accounts**, and the reason is not caution. `null`
 * here means "nobody" *and* "not known yet", and the identity is itself two
 * cached queries, so clearing the cache produces a null. Treating that as a
 * change clears again, which produces another null: an app that refetches for
 * as long as it is open. Signing out is the one known account becoming nobody
 * that matters, and it is deliberate, so `signOut` says so itself.
 *
 * `mutator.ts::endSession` reaches the same place on the 401 path by doing a
 * full navigation instead.
 */
function useCacheClearedOnIdentityChange(
  accountId: number | null,
  queryClient: QueryClient,
): void {
  // The last account actually known, not the last value seen: a null in
  // between must not be able to hide a change from one member to another.
  const previous = useRef(accountId);

  // `useLayoutEffect`, not `useEffect`, and the difference is a painted frame.
  // A passive effect runs after commit and may run after paint, so the render
  // that first shows the new member can be painted from the previous one's
  // cached listing: `staleTime` keeps it fresh, so nothing refetches, and it
  // is their private books on screen. This runs before the browser paints.
  // Signing in used to clear synchronously, and that property has to survive
  // the move into an effect.
  useLayoutEffect(() => {
    if (accountId === null) return;
    if (previous.current !== null && previous.current !== accountId) {
      queryClient.clear();
    }
    previous.current = accountId;
  }, [accountId, queryClient]);
}

/**
 * Back, with somewhere to go.
 *
 * `navigate(-1)` is not a back button. On a deep link, a reload or a PWA cold
 * start there is no prior entry in this router's history and the control does
 * nothing at all: no navigation, no error, nothing on screen. React Router
 * marks that case, `location.key` is the string `"default"` for the first
 * entry, so the fallback is used exactly then and the browser's own history
 * the rest of the time.
 *
 * Here rather than inlined at the call site because "what does back mean"
 * is one decision, and a second page would otherwise answer it differently.
 */
export function useGoBack(fallback = "/"): () => void {
  const navigate = useNavigate();
  const { key } = useLocation();

  return useCallback(() => {
    if (key === "default") navigate(fallback);
    else navigate(-1);
  }, [key, navigate, fallback]);
}

/** What counts as somebody at the screen. Captured, so a control that stops one still counts. */
const ACTIVITY = [
  "pointerdown",
  "keydown",
  "input",
  "wheel",
  "touchstart",
] as const;

interface IdleOptions {
  armAtOnce?: boolean;
  onTouch?: () => void;
}

/**
 * Call `onIdle` once `waitMs` passes after the last touch or key.
 *
 * **Armed by activity, not by the clock**, unless `armAtOnce`: an untouched
 * Lectern is left alone rather than clearing and asking the server again every
 * two minutes all night. A patron's page arms at once, because a session that
 * survived a reload (Q52) must still end when nobody touches it.
 *
 * `onTouch` runs on every touch, so a page can tell its server it is in use
 * by the same measure of use the timer keeps.
 */
export function useIdleTimer(
  onIdle: () => void,
  waitMs: number,
  { armAtOnce = false, onTouch }: IdleOptions = {},
): void {
  const idle = useEffectEvent(onIdle);
  const touch = useEffectEvent(() => onTouch?.());

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const arm = () => {
      clearTimeout(timer);
      timer = setTimeout(() => idle(), waitMs);
    };
    const touched = () => {
      arm();
      touch();
    };
    for (const name of ACTIVITY)
      window.addEventListener(name, touched, { capture: true, passive: true });
    if (armAtOnce) arm();
    return () => {
      clearTimeout(timer);
      for (const name of ACTIVITY)
        window.removeEventListener(name, touched, { capture: true });
    };
  }, [waitMs, armAtOnce]);
}

/** The fields of a write's variables that hold a number, which a row id is. */
type RowKey<TVariables> = {
  [K in keyof TVariables]-?: TVariables[K] extends number ? K : never;
}[keyof TVariables] &
  string;

/**
 * A generated `get<Operation>MutationOptions`, which is what a row write is
 * built from. The hook of the same name would hide the mutation key, and the
 * key is what finds the calls still out.
 */
type WriteOptions<TData, TVariables> = (options?: {
  mutation?: UseMutationOptions<TData, unknown, TVariables>;
}) => UseMutationOptions<TData, unknown, TVariables>;

/**
 * What a write answers and what it is called with, read off its options.
 *
 * Read rather than inferred from `WriteOptions` at the call, because the
 * generated getters are generic in their error and context types and the
 * compiler then infers nothing at all for the other two.
 */
type Built<W> = W extends (...args: never) => infer R ? R : never;
// Every position inferred: `UseMutationOptions` is invariant in its variables,
// so matching one position against `unknown` would answer `never`.
type Parts<W> =
  Built<W> extends UseMutationOptions<infer D, infer E, infer V, infer C>
    ? { data: D; variables: V; others: [E, C] }
    : never;
type DataOf<W> = Parts<W>["data"];
type VariablesOf<W> = Parts<W>["variables"];

export interface RowWrite<TVariables> {
  mutate: (variables: TVariables) => void;
  /** Every row with a call of this write out, so each such row shows it. */
  pendingRows: ReadonlySet<number>;
  /** The most recent failure of any call, until the next press. */
  error: unknown;
}

/**
 * A write pressed on one row of a list, whichever row it was pressed on.
 *
 * A mutation hook's `error` and `isPending` describe its latest call only. So
 * a write pressed on a second row while the first is out unmarks the first,
 * and a failure on the first is silent once the second succeeds. This reads
 * the calls out of the mutation cache instead, by the key of the mutation it
 * runs, so the key cannot name a different write; and it reports failures
 * from the write's own options, which every call keeps.
 *
 * The cache match is by prefix and from anywhere, so a call still out from
 * another page marks its row here too. A press clears the failure, as the
 * latest call's `error` did, and a later failure replaces it: the slot holds
 * one failure, the most recent.
 *
 * `row` must be a number field of the write's variables, so a misspelt key
 * fails the type check rather than marking nothing. Any number field passes,
 * a sibling one too (`bookId` on a note's write), so which is the row is the
 * caller's to pick. The row is that id alone: a write whose row is the pair of
 * an id and a parent, such as a tag taken off one book, marks that id under
 * every parent, since a tag's id is the same on every book that carries it.
 */
export function useRowWrite<W extends (...args: never) => unknown>(
  write: W & WriteOptions<DataOf<W>, VariablesOf<W>>,
  row: RowKey<VariablesOf<W>>,
  onSuccess?: (data: DataOf<W>, variables: VariablesOf<W>) => void,
): RowWrite<VariablesOf<W>> {
  const build: WriteOptions<DataOf<W>, VariablesOf<W>> = write;
  const [error, setError] = useState<unknown>(null);
  const options = build({
    mutation: {
      onMutate: () => setError(null),
      // An updater, because `setError` would call a thrown function as one.
      onError: (failure) => setError(() => failure),
      onSuccess: (data, variables) => onSuccess?.(data, variables),
    },
  });
  // Without a key the filter below matches every write in the app.
  if (options.mutationKey === undefined)
    throw new Error("A row write needs a mutation key");
  const mutation = useMutation(options);
  const calls = useMutationState({
    filters: { mutationKey: options.mutationKey, status: "pending" },
    select: (call) => call.state.variables,
  });

  const pendingRows = new Set<number>();
  for (const call of calls) {
    // Typed, but read from a cache any write can reach, so checked: a call
    // with nothing under the key marks nothing, and row zero still marks.
    const id: unknown = (call as Record<string, unknown> | undefined)?.[row];
    if (typeof id === "number") pendingRows.add(id);
  }

  return {
    mutate: (variables) => mutation.mutate(variables),
    pendingRows,
    error,
  };
}

export interface UseLoanReturnResult {
  /** Every loan whose return is out, so each such row shows it. */
  returningIds: ReadonlySet<number>;
  markReturned: (loanId: number) => void;
  /** A return's failure, for the page's own error slot. */
  error: unknown;
}

/**
 * Marking a loan returned from a list of loans.
 *
 * Both loan lists draw `LoanRow` and return through this, so the write and
 * what it makes stale, `invalidate.loans()`, are named once.
 */
export function useLoanReturn(): UseLoanReturnResult {
  const invalidate = useInvalidate();
  const returning = useRowWrite(getReturnLoanMutationOptions, "loanId", () =>
    invalidate.loans(),
  );

  return {
    returningIds: returning.pendingRows,
    markReturned: (loanId) => returning.mutate({ loanId }),
    error: returning.error,
  };
}

export interface UseLoanLossResult {
  /** Every loan with a declare, a claim or a withdrawal on its way. */
  busyIds: ReadonlySet<number>;
  /**
   * `amount` left out charges the computed replacement; a number charges it
   * as typed, and null charges none. Only an admin in their own session sends
   * one (Q254).
   */
  declareLost: (loanId: number, amount?: number | null) => void;
  claimReturned: (loanId: number) => void;
  withdrawClaim: (loanId: number) => void;
  /** The last refusal, in the reader's words where the desk knows its code. */
  error: unknown;
}

/** The refusals of a declare or a claim, by the `code` in `backend/routers/loans.py`. */
const LOSS_REFUSALS: Record<string, MessageKey> = {
  not_out: "loans.refused.notOut",
  claimed: "loans.refused.claimed",
  not_claimed: "loans.refused.notClaimed",
  fees_not_in_force: "loans.refused.feesNotInForce",
};

/**
 * Declaring a loan lost, and taking or withdrawing a borrower's claim that it
 * came back (ticket 844), from any list of loans.
 *
 * **The declare sends a body only for an amount the admin chose**, so a
 * declare left alone charges the computed replacement and records where it
 * came from rather than calling it typed. Each write
 * makes its book stale as well as the loans, since a declare moves the copy
 * off the shelf. `onChanged` is the caller's own view of the loan, such as a
 * patron's record, which no general group names.
 */
export function useLoanLoss(onChanged?: () => void): UseLoanLossResult {
  const { t } = useTranslation();
  const invalidate = useInvalidate();
  const changed = (loan: LoanOut) => {
    invalidate.book(loan.book_id);
    onChanged?.();
  };
  const declaring = useRowWrite(
    getDeclareLostMutationOptions,
    "loanId",
    changed,
  );
  const claiming = useRowWrite(
    getClaimReturnedMutationOptions,
    "loanId",
    changed,
  );
  const withdrawing = useRowWrite(
    getWithdrawClaimMutationOptions,
    "loanId",
    changed,
  );
  return {
    busyIds: new Set([
      ...declaring.pendingRows,
      ...claiming.pendingRows,
      ...withdrawing.pendingRows,
    ]),
    declareLost: (loanId, amount) =>
      declaring.mutate(
        amount === undefined
          ? { loanId }
          : { loanId, data: { amount_minor: amount } },
      ),
    claimReturned: (loanId) => claiming.mutate({ loanId }),
    withdrawClaim: (loanId) => withdrawing.mutate({ loanId }),
    error: inOwnWords(
      declaring.error ?? claiming.error ?? withdrawing.error,
      LOSS_REFUSALS,
      t,
    ),
  };
}

export interface LostChargeQuote {
  /** What declaring the loan lost charges with no amount typed, once read. */
  quote: ReplacementOut | undefined;
  /** The library's currency and its decimals, which the amount is typed in. */
  currency: string | null;
  exponent: number | null;
  /** Whether a typed amount could be charged: fees in force, with a currency. */
  chargeable: boolean;
  error: unknown;
}

/**
 * What a declare lost would charge, for the dialog that lets an admin change
 * it (ticket 844): the replacement, where its figure comes from, and the
 * processing fee beside it, with the currency to read and type them in.
 *
 * **An admin's in library mode only**, as the caller decides: the fee
 * settings are admin only and 404 in a household, and only an admin in their
 * own session may type an amount (Q254).
 */
export function useLostChargeQuote(loanId: number): LostChargeQuote {
  const quote = useLostCharge(loanId);
  const settings = useGetFeeSettings();
  const exponent = feeExponent(settings.data?.currency_exponent ?? null);
  return {
    quote: quote.data,
    currency: settings.data?.currency ?? null,
    exponent,
    chargeable: settings.data?.in_force === true && exponent !== null,
    error: quote.error ?? settings.error,
  };
}

export interface UseCopyLossResult {
  /** Every copy with a mark lost or a found on its way. */
  busyIds: ReadonlySet<number>;
  /** What this screen did to each copy it marked, by book id. */
  settled: ReadonlyMap<number, "lost" | "found">;
  markLost: (bookId: number) => void;
  markFound: (bookId: number) => void;
  error: unknown;
}

/** The refusals of a mark lost or a found, by the `code` in `backend/routers/books.py`. */
const COPY_LOSS_REFUSALS: Record<string, MessageKey> = {
  copy_on_loan: "copyLoss.refused.copyOnLoan",
  not_on_the_shelf: "copyLoss.refused.notOnTheShelf",
  not_lost: "copyLoss.refused.notLost",
};

/**
 * Marking a copy with no loan lost, and finding a lost one (ticket 844), from
 * the book page or a stocktake's lists.
 *
 * `settled` is for a list that is not read again, such as a closed walk's
 * frozen result: it says the copy was dealt with, where the list still names
 * it missing. `onChanged` is the caller's own view, such as the walk's report.
 */
export function useCopyLoss(onChanged?: () => void): UseCopyLossResult {
  const { t } = useTranslation();
  const invalidate = useInvalidate();
  const [settled, setSettled] = useState<ReadonlyMap<number, "lost" | "found">>(
    new Map(),
  );
  const changedTo = (how: "lost" | "found") => (book: BookOut) => {
    setSettled((before) => new Map(before).set(book.id, how));
    invalidate.book(book.id);
    // A found copy may be captured for a hold, which files a pickup: the
    // fetch inbox and its Desk count are in the loans set.
    invalidate.loans();
    onChanged?.();
  };
  const losing = useRowWrite(
    getMarkLostMutationOptions,
    "bookId",
    changedTo("lost"),
  );
  const finding = useRowWrite(
    getMarkFoundMutationOptions,
    "bookId",
    changedTo("found"),
  );
  return {
    busyIds: new Set([...losing.pendingRows, ...finding.pendingRows]),
    settled,
    markLost: (bookId) => losing.mutate({ bookId }),
    markFound: (bookId) => finding.mutate({ bookId }),
    error: inOwnWords(losing.error ?? finding.error, COPY_LOSS_REFUSALS, t),
  };
}

/** A refusal whose code `refusals` words, in the reader's language; any other error as it came. */
function inOwnWords(
  error: unknown,
  refusals: Record<string, MessageKey>,
  t: Translate,
): unknown {
  const code = refusalCode(error);
  const key = code ? refusals[code] : undefined;
  return key ? new Error(t(key)) : error;
}

export interface UseLoanRequestDecisionsResult {
  /** The requests with an answer on its way, so their buttons wait. */
  busyIds: ReadonlySet<number>;
  approve: (requestId: number) => void;
  decline: (requestId: number) => void;
  /** Withdraw a request, which only the member who asked may do. */
  cancel: (requestId: number) => void;
  error: unknown;
}

/**
 * The `code` of the 409 refusing to approve a copy marked never lent without
 * the acknowledgement; `NOT_LENDABLE` in `backend/routers/loans.py`.
 */
const NOT_LENDABLE = "not_lendable";

/**
 * The `code` of the 409 an answer meets on a request already closed;
 * `REQUEST_CLOSED` in `backend/routers/loans.py`.
 */
const REQUEST_CLOSED = "request_closed";

/**
 * The `code` of the 409 an approval meets when its copy went out, or was put
 * aside for another pickup, while the request waited; `COPY_TAKEN_MEANWHILE`
 * in `backend/routers/loans.py`.
 */
const COPY_TAKEN_MEANWHILE = "copy_taken_meanwhile";

/**
 * The `code` of the 409 an approval meets when the copy is put aside for
 * another borrower; `HELD_FOR_ANOTHER` in `backend/routers/loans.py`.
 */
const HELD_FOR_ANOTHER = "held_for_another";

/** The refusals an answer words itself, by the `code` the server sent. */
const DECISION_REFUSALS: Record<string, MessageKey> = {
  [NOT_LENDABLE]: "loanRequests.approveNotForLoan",
  [REQUEST_CLOSED]: "loanRequests.closed",
  [COPY_TAKEN_MEANWHILE]: "loanRequests.copyTaken",
  [HELD_FOR_ANOTHER]: "loanRequests.heldForAnother",
};

function refusalCode(error: unknown): string | undefined {
  return error instanceof ApiError ? error.code : undefined;
}

/**
 * Answering a request to lend a copy on an approval shelf, or withdrawing it.
 *
 * Both the book page and the loans page draw the queue and answer through
 * this, so what an answer makes stale is named once: the queue and the loans
 * through `loans()`, and the book through `book()`, since an approval puts the
 * copy aside.
 *
 * **A copy marked never lent is refused once, then approved**: the admin
 * presses approve again on the request just refused, and that press carries
 * the acknowledgement, as a lend on the book page does. The owner may mark
 * the copy after the member asked, so the member's own acknowledgement is not
 * the admin's.
 */
export function useLoanRequestDecisions(): UseLoanRequestDecisionsResult {
  const { t } = useTranslation();
  const [lastApproved, setLastApproved] = useState<number | null>(null);
  const invalidate = useInvalidate();
  const answered = (request: LoanRequestOut) => {
    invalidate.loans();
    invalidate.book(request.book_id);
  };
  const approving = useRowWrite(
    getApproveLoanRequestMutationOptions,
    "requestId",
    answered,
  );
  const declining = useRowWrite(
    getDeclineLoanRequestMutationOptions,
    "requestId",
    answered,
  );
  const cancelling = useRowWrite(
    getCancelLoanRequestMutationOptions,
    "requestId",
    answered,
  );
  // The request whose approval was just refused for want of the
  // acknowledgement, so the next press on it gives one.
  const refusedOnce =
    refusalCode(approving.error) === NOT_LENDABLE ? lastApproved : null;

  return {
    busyIds: new Set([
      ...approving.pendingRows,
      ...declining.pendingRows,
      ...cancelling.pendingRows,
    ]),
    approve: (requestId) => {
      const acknowledged = requestId === refusedOnce;
      setLastApproved(requestId);
      approving.mutate({
        requestId,
        data: acknowledged ? { acknowledge_not_lendable: true } : undefined,
      });
    },
    decline: (requestId) => declining.mutate({ requestId }),
    cancel: (requestId) => cancelling.mutate({ requestId }),
    error: inOwnWords(
      approving.error ?? declining.error ?? cancelling.error,
      DECISION_REFUSALS,
      t,
    ),
  };
}

// ── Where a picked file is ──────────────────────────────────────────────────
//
// **Here because three doors read it**: a folder picked on the scan page, the
// Calibre import on the library settings page, and the folder sweep below.
// What a landing does with the reference is `lib/fileLanding.ts`; this is the
// half that reads the `File`, which that module deliberately does not.

/**
 * Where this file is, now with its fingerprint, while the `File` is in hand.
 *
 * **Only for a file that has a location**: a file picked one at a time has no
 * reference to carry the digest, so nothing is read for it. A digest that
 * cannot be read leaves the reference without one rather than losing it.
 */
export async function locate(
  file: File,
): Promise<DigitalReferenceIn | undefined> {
  if (referenceFor(file) === null) return undefined;
  const digest = await partialMd5(file).catch(() => null);
  return referenceFor(file, digest) ?? undefined;
}

/** The most references one page of the listing under a root carries. */
export const REFERENCES_PER_PAGE = 200;

/** A stored reference a re-pick did not find, as the member is shown it. */
export interface NotFound {
  readonly referenceId: number;
  readonly bookId: number;
  /** The raw stored path. Rendered through `plainName`, never as it is. */
  readonly path: string;
}

/**
 * What re-picking one folder found among the files saved under its name.
 *
 * `checked`: sightings were written, and `notFound` waits for the member's
 * press before any of it is marked. `different`: the pick held none of the
 * saved paths, so it is taken for another folder sharing the name and
 * nothing was written.
 */
export type FolderSweep =
  | {
      readonly kind: "checked";
      readonly root: string;
      /** References whose file the pick held, so they were confirmed again. */
      readonly seen: number;
      /** Absent by path, found by fingerprint under another path. */
      readonly moved: number;
      readonly notFound: readonly NotFound[];
      /** How many the member's press marked, or `null` before the press. */
      readonly marked: number | null;
      /** Every Book whose references the sweep wrote, for the caches. */
      readonly bookIds: readonly number[];
    }
  | {
      readonly kind: "different";
      readonly root: string;
      readonly saved: number;
    };

/**
 * Every reference the member can see under one root, from this page on.
 *
 * Page after page rather than together, because the total is learned from
 * the first answer. Ends on a short page as well as on the total, so a total
 * that moved under the walk cannot keep it asking.
 */
async function storedUnder(
  root: string,
  page = 1,
): Promise<DigitalReferenceOut[]> {
  const answer = await listDigitalReferencesUnderRoot({
    root_label: root,
    page,
    page_size: REFERENCES_PER_PAGE,
  });
  const done =
    answer.items.length < REFERENCES_PER_PAGE ||
    page * REFERENCES_PER_PAGE >= answer.total;
  return done
    ? answer.items
    : [...answer.items, ...(await storedUnder(root, page + 1))];
}

/**
 * The absent references whose file the pick holds under another path.
 *
 * Matched on KOReader's digest, read only for a held file at no saved path
 * whose size equals an absent reference's: a size that matches nothing
 * cannot carry the digest, so a large folder is not read through for one
 * moved file.
 */
async function movedAmong(
  absent: readonly DigitalReferenceOut[],
  unclaimed: readonly File[],
): Promise<Set<number>> {
  const sized = absent.filter(
    (one) => one.partial_md5 != null && one.size_bytes != null,
  );
  const sizes = new Set(sized.map((one) => one.size_bytes));
  const candidates = unclaimed.filter((file) => sizes.has(file.size));
  const digests = new Set(
    await Promise.all(
      candidates.map((file) => partialMd5(file).catch(() => null)),
    ),
  );
  return new Set(
    sized.filter((one) => digests.has(one.partial_md5!)).map((one) => one.id),
  );
}

/**
 * A saved reference confirmed again by the file found at its path, carrying
 * what this look at the file saw. A field it could not read goes as `null`.
 */
async function sightingOf(
  reference: DigitalReferenceOut,
  file: File,
): Promise<SightingIn> {
  const look = await locate(file);
  return {
    reference_id: reference.id,
    size_bytes: look?.size_bytes ?? null,
    file_modified_at: look?.file_modified_at ?? null,
    partial_md5: look?.partial_md5 ?? null,
  };
}

/**
 * Compare one root's saved references with the files a pick holds under it,
 * and write the sightings.
 *
 * **A file is matched by its path beneath the root, as raw text**, the same
 * text `referenceFor` sent when the reference was written.
 *
 * **Misses are not written here.** A root is only a folder name, and two
 * members' folders can share one (Calibre names every library alike), so a
 * pick cannot tell another member's file from a file that is gone. The
 * absent ones are returned for a person to mark. A pick holding none of the
 * saved paths is taken for a different folder and writes nothing at all.
 *
 * Sent in chunks of `FILES_PER_LOOKUP` (`lib/fileLanding.ts`), one after
 * another, for the reason `reportEach` is sequential: one SQLite writer.
 */
async function sweepRoot(
  root: string,
  held: ReadonlyMap<string, File>,
): Promise<FolderSweep | null> {
  const stored = await storedUnder(root);
  if (stored.length === 0) return null;
  const present = stored.filter((one) => held.has(one.relative_path));
  if (present.length === 0) {
    return { kind: "different", root, saved: stored.length };
  }
  const absent = stored.filter((one) => !held.has(one.relative_path));
  const saved = new Set(stored.map((one) => one.relative_path));
  const unclaimed = [...held]
    .filter(([path]) => !saved.has(path))
    .map(([, file]) => file);

  const [sightings, moved] = await Promise.all([
    Promise.all(
      present.map((one) => sightingOf(one, held.get(one.relative_path)!)),
    ),
    movedAmong(absent, unclaimed),
  ]);

  const byId = new Map(stored.map((one) => [one.id, one]));
  const seen: number[] = [];
  await reportEach(inChunks(sightings), async (chunk) => {
    const answer = await sweepDigitalReferences({
      root_label: root,
      seen: chunk,
      missing: [],
    });
    seen.push(...answer.seen);
  });

  return {
    kind: "checked",
    root,
    seen: seen.length,
    moved: moved.size,
    notFound: absent
      .filter((one) => !moved.has(one.id))
      .map((one) => ({
        referenceId: one.id,
        bookId: one.book_id,
        path: one.relative_path,
      })),
    marked: null,
    bookIds: [
      ...new Set(
        seen.flatMap((id) => {
          const bookId = byId.get(id)?.book_id;
          return bookId === undefined ? [] : [bookId];
        }),
      ),
    ],
  };
}

/**
 * Re-check the references saved under each folder this pick names, writing
 * the sightings and returning what was not found.
 *
 * **Only a folder pick has a root**, so a pick of single files sweeps
 * nothing: `referenceFor` answers `null` for a file with no path, and a
 * browser that ignores `webkitdirectory` hands over exactly those.
 *
 * A root with nothing saved under it answers no sweep at all, so a first
 * pick of a folder says nothing.
 */
export async function sweepFolder(
  files: readonly File[],
): Promise<FolderSweep[]> {
  const roots = new Map<string, Map<string, File>>();
  for (const file of files) {
    const where = referenceFor(file);
    if (where === null) continue;
    const under = roots.get(where.root_label) ?? new Map<string, File>();
    under.set(where.relative_path, file);
    roots.set(where.root_label, under);
  }
  const swept: FolderSweep[] = [];
  await reportEach([...roots], async ([root, held]) => {
    const one = await sweepRoot(root, held);
    if (one !== null) swept.push(one);
  });
  return swept;
}

/**
 * Mark what a sweep did not find as missing, on the member's press.
 *
 * The server writes only references under `root` on Books the member may
 * write; the answer is the ids it flagged. A flag never deletes.
 */
export async function markMissing(
  root: string,
  notFound: readonly NotFound[],
): Promise<number[]> {
  const marked: number[] = [];
  await reportEach(
    inChunks(notFound.map((one) => one.referenceId)),
    async (chunk) => {
      const answer = await sweepDigitalReferences({
        root_label: root,
        seen: [],
        missing: chunk,
      });
      marked.push(...answer.missing);
    },
  );
  return marked;
}

export interface UseFolderSweepResult {
  /** Sweep the folders a pick names. Fire and forget. */
  sweep: (files: readonly File[]) => void;
  /** What the last sweep found, or `null` before one has finished. */
  swept: readonly FolderSweep[] | null;
  /** Mark what one root's sweep did not find as missing. */
  markMissing: (root: string) => void;
  isMarking: boolean;
  /** The last sweep or press stopped on a refusal; what it wrote stays. */
  failed: boolean;
}

/**
 * A re-picked folder confirms the files still in it and lists the ones that
 * are not, for the member to mark as missing.
 *
 * Shared by every door that takes a folder of book files, so the scan page
 * and the Calibre card sweep the same way.
 *
 * **Only the latest pick's answer is shown.** Two picks close together race,
 * and the earlier one finishing last would otherwise replace the later one's
 * notice with a stale one.
 */
export function useFolderSweep(): UseFolderSweepResult {
  const queryClient = useQueryClient();
  const [swept, setSwept] = useState<readonly FolderSweep[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [isMarking, setIsMarking] = useState(false);
  const latest = useRef(0);

  const sweep = useCallback(
    (files: readonly File[]) => {
      const pick = (latest.current += 1);
      setSwept(null);
      setFailed(false);
      sweepFolder(files).then(
        (result) => {
          if (pick !== latest.current) return;
          setSwept(result);
          refreshReferences(queryClient, sweptBookIds(result));
        },
        () => {
          if (pick === latest.current) setFailed(true);
        },
      );
    },
    [queryClient],
  );

  const mark = useCallback(
    (root: string) => {
      const one = markableUnder(swept, root);
      if (one === undefined) return;
      const pick = latest.current;
      setIsMarking(true);
      setFailed(false);
      markMissing(root, one.notFound)
        .then(
          (ids) => {
            if (pick !== latest.current) return;
            setSwept((current) => withMarked(current, one, ids.length));
            refreshReferences(
              queryClient,
              one.notFound.map((file) => file.bookId),
            );
          },
          () => {
            if (pick === latest.current) setFailed(true);
          },
        )
        .finally(() => setIsMarking(false));
    },
    [swept, queryClient],
  );

  return { sweep, swept, markMissing: mark, isMarking, failed };
}

type CheckedSweep = Extract<FolderSweep, { kind: "checked" }>;

/** Every Book whose references a sweep wrote. */
function sweptBookIds(swept: readonly FolderSweep[]): number[] {
  return swept.flatMap((one) => (one.kind === "checked" ? one.bookIds : []));
}

/**
 * The checked sweep of `root`, when it left anything to mark. A root taken
 * for a different folder wrote nothing and has nothing to mark.
 */
function markableUnder(
  swept: readonly FolderSweep[] | null,
  root: string,
): CheckedSweep | undefined {
  const one = swept?.find(
    (each): each is CheckedSweep =>
      each.kind === "checked" && each.root === root,
  );
  return one?.notFound.length ? one : undefined;
}

/** The sweeps with `one` replaced by itself carrying how many were marked. */
function withMarked(
  current: readonly FolderSweep[] | null,
  one: CheckedSweep,
  marked: number,
): FolderSweep[] {
  const done = { ...one, marked };
  return (current ?? []).map((each) => (each === one ? done : each));
}

/**
 * Make stale what a sweep or a press wrote: each Book's own list of
 * references, and the list of every reference flagged missing.
 */
function refreshReferences(
  queryClient: QueryClient,
  bookIds: Iterable<number>,
): void {
  for (const bookId of new Set(bookIds)) {
    void queryClient.invalidateQueries({
      queryKey: getListDigitalReferencesQueryKey(bookId),
    });
  }
  void queryClient.invalidateQueries({
    queryKey: getListMissingDigitalReferencesQueryKey(),
  });
}

/** The paths of the two patron searches: the admin's register and the desk's. */
const PATRON_SEARCH_PATHS: ReadonlySet<unknown> = new Set([
  getSearchPatronsQueryKey()[1],
  getFindPatronsQueryKey()[1],
]);

/**
 * Every patron search, whatever its term: the admin's register search and
 * the member's desk search, matched by method and path.
 *
 * **Both paths**, because the two live under different prefixes
 * (`/api/patrons/search`, `/api/patron-search`), so no one key prefix holds
 * both, and a patron written while the desk search is cached would otherwise
 * show stale there until the cache aged out. Matched on the key's first two
 * elements rather than the generated key whole, which with no body ends in
 * `undefined` and so matches no search's body.
 */
export const EVERY_PATRON_SEARCH: InvalidateQueryFilters = {
  predicate: ({ queryKey }) =>
    queryKey[0] === "POST" && PATRON_SEARCH_PATHS.has(queryKey[1]),
};

/**
 * The key every card plan shares, whatever its body, cut for
 * `EVERY_PATRON_SEARCH`'s reason.
 *
 * Dropped by each write that changes what a plan answers: a patron edited or
 * erased (the name, the number), a card replaced (the bars), the library
 * profile (the name every card prints, whose absence is the 409) and the
 * settings (the valid until line, which can turn a fit into a refusal), and a
 * label sheet saved, which a card job may name. A cached plan outliving one
 * shows an old barcode, or a refusal the admin has already fixed.
 */
export const EVERY_CARD_PLAN = getPlanCardsQueryKey().slice(0, 2);

/**
 * How many matches one patron search asks for: the endpoint's own ceiling.
 *
 * A full page is the only sign more exist, since the endpoint returns no
 * total (a count of matching people is itself something it declines to say).
 */
export const PATRON_SEARCH_LIMIT = 50;

export interface UsePatronSearchResult {
  /** The matches, or empty while there is no term or no answer yet. */
  patrons: PatronOut[];
  /** True once a term has been sent, so "no match" and "not asked" differ. */
  hasTerm: boolean;
  isLoading: boolean;
  /** The search came back as full as it may, so there may be more. */
  isCapped: boolean;
  /**
   * The reader's calendar day when the matches arrived, `YYYY-MM-DD`, which
   * decides whether a registration has expired.
   *
   * Taken from the answer's own timestamp rather than a clock read during
   * render, so a render stays pure and every row is judged against one day.
   */
  today: string;
  error: unknown;
  refetch: () => void;
}

/**
 * The patrons matching `term`, which arrives trimmed from the search box.
 *
 * Shared by the patron register and the loan form, which find a patron the
 * same way. The term goes in a POST body, never a URL, so no proxy or server
 * request log records whom staff looked up.
 *
 * Disabled while the term is empty, because the endpoint refuses an empty one
 * and an empty one would otherwise be a request whose only answer is a 422.
 */
export function usePatronSearch(term: string): UsePatronSearchResult {
  const hasTerm = term !== "";
  const query = useSearchPatrons(
    { q: term, limit: PATRON_SEARCH_LIMIT },
    { query: { enabled: hasTerm, retry: false } },
  );
  const patrons = hasTerm ? (query.data ?? []) : [];
  return {
    patrons,
    hasTerm,
    isLoading: hasTerm && query.isPending,
    isCapped: patrons.length >= PATRON_SEARCH_LIMIT,
    today: calendarToday(new Date(query.dataUpdatedAt)),
    error: hasTerm ? query.error : null,
    refetch: () => void query.refetch(),
  };
}

export interface UseRegisterPatronResult {
  /** Register a patron; `onDone` receives who was stored and their whole card. */
  register: (
    body: PatronCreate,
    onDone: (patron: PatronRegisteredOut) => void,
  ) => void;
  isRegistering: boolean;
  error: unknown;
  /** Forget the last refusal, as the form closes or opens anew. */
  reset: () => void;
}

/**
 * Register a patron, from the register or from the loan form: an admin at
 * the register's door, a member at the desk's (Q231).
 *
 * `onDone` is handed the stored patron, so the loan form lends to the patron
 * it has just registered rather than finding them again. Every search is
 * invalidated, since a new patron may match any term.
 *
 * **A member's body goes as it is**: the desk's door reads no fee terms
 * (`PatronRegister`), and the form offers a member none to set.
 */
export function useRegisterPatron(asAdmin: boolean): UseRegisterPatronResult {
  const queryClient = useQueryClient();
  const mutation = {
    onSuccess: () => void queryClient.invalidateQueries(EVERY_PATRON_SEARCH),
  };
  const create = useCreatePatron({ mutation });
  const desk = useRegisterPatronAtTheDesk({ mutation });
  const used = asAdmin ? create : desk;
  return {
    register: (body, onDone) =>
      used.mutate({ data: body }, { onSuccess: onDone }),
    isRegistering: used.isPending,
    error: used.error,
    reset: used.reset,
  };
}

export interface UseDeskPatronSearchResult {
  /** The matches, or empty while there is no term or no answer yet. */
  patrons: PatronFoundOut[];
  /** True once a term has been sent, so "no match" and "not asked" differ. */
  hasTerm: boolean;
  isLoading: boolean;
  /** More matched than the server shows; there is no next page to ask for. */
  more: boolean;
  /** The reader's calendar day when the matches arrived, as `usePatronSearch` takes it. */
  today: string;
  error: unknown;
  refetch: () => void;
}

/**
 * A member's search at the desk (Q138): the name, the whole card or its last
 * four, capped by the server with no paging. The patrons page and the loan
 * form both ask it.
 *
 * The term goes in a POST body for `usePatronSearch`'s reason. Disabled while
 * the term is empty, which the endpoint would refuse.
 */
export function useDeskPatronSearch(term: string): UseDeskPatronSearchResult {
  const hasTerm = term !== "";
  const query = useFindPatrons(
    { q: term },
    { query: { enabled: hasTerm, retry: false } },
  );
  const answer = hasTerm ? query.data : undefined;
  return {
    patrons: answer?.patrons ?? [],
    hasTerm,
    isLoading: hasTerm && query.isPending,
    more: answer?.more ?? false,
    today: calendarToday(new Date(query.dataUpdatedAt)),
    error: hasTerm ? query.error : null,
    refetch: () => void query.refetch(),
  };
}

/**
 * The patron categories the patron form offers, or `undefined` where it
 * offers none: in a household, where fees do not exist and every fee route
 * is 404, and while the list has not arrived or was refused.
 *
 * Retired ones are left out: the server refuses one on a patron. The list
 * shares its key with the fees screen's, so a category added there is
 * offered here without a reload.
 */
export function usePatronCategories(
  libraryMode: boolean,
): PatronCategoryOut[] | undefined {
  const list = useListCategories({
    query: { enabled: libraryMode, retry: false },
  });
  return useMemo(
    () => list.data?.filter((category) => category.retired_at == null),
    [list.data],
  );
}

/**
 * The fields an admin defined for every patron, which the patron form draws
 * a box each for, or `undefined` while the list has not arrived or was
 * refused, as it is to anybody but an admin. Shares its key with the
 * settings section, so a field defined there is drawn here without a reload.
 */
export function usePatronFields(
  enabled: boolean,
): PatronFieldOut[] | undefined {
  return useListPatronFields({ query: { enabled, retry: false } }).data;
}

/** What a print job asks for beside the copies: everything the dialog sets. */
export type LabelChoices = Omit<LabelRequest, "book_ids">;

/**
 * How long the dialog's inputs stand still before a plan is asked for. Typing
 * "12" into the start position is one plan, not two, so the ration
 * (`ratelimit.LABEL_PLAN_LIMIT`) counts a person's changes, not keystrokes.
 */
export const LABEL_PLAN_DEBOUNCE_MS = 400;

export interface LabelSheets {
  stocks: LabelStockOut[] | undefined;
  /** Offered beside the sheets; a job names none until one is chosen. */
  profiles: PrinterProfileOut[] | undefined;
  schemes: ClassificationSchemeOut[] | undefined;
  /** Until the sheets and the schemes have answered or one has failed. */
  isLoading: boolean;
  /** The first of those two to fail: the dialog cannot name a job without both. */
  error: unknown;
}

/**
 * What a print job may name: the sheets the label doors take, the printer
 * profiles, and the classification schemes a spine may print. Asked for
 * rather than written into the dialog, so it offers exactly what the doors
 * accept. The profiles are not waited on: a job prints without one.
 */
export function useLabelSheets(): LabelSheets {
  const stocks = useListLabelStocks();
  const profiles = useListPrinterProfiles();
  const schemes = useListClassificationSchemes();
  return {
    stocks: stocks.data,
    profiles: profiles.data,
    schemes: schemes.data,
    isLoading: stocks.isLoading || schemes.isLoading,
    error: stocks.error ?? schemes.error,
  };
}

export interface UseLabelPrintResult {
  /** What the sheets will hold for the settled choices; absent until asked. */
  plan: LabelPlanOut | undefined;
  /**
   * Until the inputs settle and the plan for them answers, including while a
   * job just made whole or unwhole waits out the debounce: the plan shown
   * then is the previous job's, and must not be printed.
   */
  isPlanning: boolean;
  planError: unknown;
  /** Number every copy refused `no_accession`; the plan is asked again. */
  assign: () => void;
  isAssigning: boolean;
  assignError: unknown;
  /** The PDF for the plan shown, saved as a download. */
  download: () => void;
  isFetchingFile: boolean;
  fileError: unknown;
  /** The last PDF saved, for the member to confirm; null before any. */
  downloaded: DownloadedLabels | null;
  /**
   * Stamp these copies' labels of the downloaded kind as printed. Only on the
   * member's word: a saved PDF may have jammed or never been printed.
   */
  confirm: (bookIds: readonly number[]) => void;
  isConfirming: boolean;
  confirmError: unknown;
  /** What the last confirmation stamped; absent until one answers. */
  confirmed: LabelsPrintedOut | undefined;
}

/** The labels of one saved PDF, as the plan placed them. */
export interface DownloadedLabels {
  /** Counted from one per dialog, so a second download starts a fresh list. */
  job: number;
  kind: LabelKind;
  labels: PlannedLabel[];
}

/**
 * The print dialog's requests: the plan for what is chosen, the assign action,
 * the PDF, and the member's word that its labels came out.
 *
 * `choices` is null while the dialog cannot yet name a whole job, such as a
 * start position outside the sheet; nothing is asked then. **The plan may be
 * asked again while the dialog is open without anybody touching it**: every
 * book write drops it (`invalidate.ts`, `LIBRARY_WIDE`), so a copy numbered
 * or trashed elsewhere moves the list under the reader, which is the point.
 */
export function useLabelPrint(
  bookIds: readonly number[],
  choices: LabelChoices | null,
): UseLabelPrintResult {
  const invalidate = useInvalidate();
  const asked =
    choices === null ? null : { ...choices, book_ids: [...bookIds] };
  const settled = useSettled(asked, LABEL_PLAN_DEBOUNCE_MS);
  const plan = usePlanLabels(settled ?? EMPTY_JOB, {
    query: {
      enabled: settled !== null,
      placeholderData: keepPreviousData,
      retry: retryUnlessRationed,
    },
  });
  const assigning = useBulkAction({
    mutation: { onSuccess: () => invalidate.catalogue() },
  });
  const confirming = useLabelConfirm();
  const file = useLabelFile(settled, settledLabels(plan), confirming.reset);
  const unsettled = JSON.stringify(asked) !== JSON.stringify(settled);

  return {
    plan: settled === null ? undefined : plan.data,
    isPlanning: unsettled || (settled !== null && plan.isFetching),
    planError: plan.error,
    assign: () => {
      const unnumbered = unnumberedIn(plan.data);
      if (unnumbered.length === 0) return;
      assigning.mutate({
        data: { book_ids: unnumbered, action: BulkAction.assign_accession },
      });
    },
    isAssigning: assigning.isPending,
    assignError: assigning.error,
    ...file,
    confirm: (ids) => confirmDownloaded(file.downloaded, ids, confirming.stamp),
    isConfirming: confirming.isPending,
    confirmError: confirming.error,
    confirmed: confirming.data,
  };
}

/**
 * The labels a download may list: none from a placeholder plan, which is the
 * previous choices' labels kept on screen while the new plan loads; handed to
 * the download it would list labels the PDF of the new job does not hold. The
 * button's gate stops that today, but the pairing is the hook's to keep right
 * for any caller.
 */
function settledLabels(plan: {
  isPlaceholderData: boolean;
  data?: LabelPlanOut;
}): PlannedLabel[] | undefined {
  return plan.isPlaceholderData ? undefined : plan.data?.labels;
}

/** The copies the plan refused for want of an accession number. */
function unnumberedIn(plan: LabelPlanOut | undefined): number[] {
  return (plan?.refused ?? [])
    .filter((row) => row.reason === LabelRefusal.no_accession)
    .map((row) => row.book_id);
}

/** Stamp the chosen copies under the downloaded sheet's kind, if any. */
function confirmDownloaded(
  downloaded: DownloadedLabels | null,
  ids: readonly number[],
  stamp: (data: { book_ids: number[]; kind: LabelKind }) => void,
): void {
  if (downloaded === null || ids.length === 0) return;
  stamp({ book_ids: [...ids], kind: downloaded.kind });
}

/**
 * The confirm door, `POST /api/labels/printed`. The catalogue is dropped on
 * success, so a library filtered to copies with no label yet loses the ones
 * just stamped.
 */
function useLabelConfirm() {
  const invalidate = useInvalidate();
  const stamping = useConfirmLabelsPrinted({
    mutation: { onSuccess: () => invalidate.catalogue() },
  });
  return {
    stamp: (data: { book_ids: number[]; kind: LabelKind }) =>
      stamping.mutate({ data }),
    reset: stamping.reset,
    isPending: stamping.isPending,
    error: stamping.error,
    data: stamping.data,
  };
}

/**
 * The plan's retry: the shared one, except a 429 is shown at once. The dialog
 * says how long `Retry-After` asks for; a retry behind "Laying out the sheet"
 * would only hold that back.
 */
function retryUnlessRationed(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status === 429) return false;
  return retryQuery(failureCount, error);
}

/** Never sent: the plan's key while the query is off. */
const EMPTY_JOB: LabelRequest = {
  book_ids: [],
  kind: LabelKind.spine,
  stock: "",
  scheme: "",
};

/** `value` once it has stood unchanged for `ms`, compared by its JSON. */
function useSettled<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  const key = JSON.stringify(value);
  useEffect(() => {
    // Read back from the key rather than closed over, so the effect depends
    // on the value's content and not on a new object every render.
    const timer = setTimeout(() => setSettled(JSON.parse(key) as T), ms);
    return () => clearTimeout(timer);
  }, [key, ms]);
  return settled;
}

/**
 * The PDF door, for the job the plan describes, saved as a download.
 *
 * **A download, not a tab.** A blob URL opened in a tab is a document that
 * inherits the app's CSP, `object-src 'none'` (`middleware.py`), under which
 * a browser's PDF viewer may draw nothing, and a blank tab reports no
 * failure to fall back from. A download renders nothing here, so no policy
 * of this page applies to it.
 */
function useLabelFile(
  job: LabelRequest | null,
  labels: PlannedLabel[] | undefined,
  onStart: () => void,
): Pick<
  UseLabelPrintResult,
  "download" | "isFetchingFile" | "fileError" | "downloaded"
> {
  const [isFetchingFile, setIsFetchingFile] = useState(false);
  const [fileError, setFileError] = useState<unknown>(null);
  const [downloaded, setDownloaded] = useState<DownloadedLabels | null>(null);
  const jobs = useRef(0);

  return {
    download: () => {
      if (job === null) return;
      // The labels are read now, with the job: the plan may be asked again
      // while the PDF is fetched, and the list confirmed must be this sheet's.
      const placed = labels ?? [];
      onStart();
      setIsFetchingFile(true);
      setFileError(null);
      setDownloaded(null);
      downloadFile(getLabelPdfUrl(), `endpaper-${job.kind}-labels.pdf`, job)
        .then(() => {
          jobs.current += 1;
          setDownloaded({ job: jobs.current, kind: job.kind, labels: placed });
        })
        .catch(setFileError)
        .finally(() => setIsFetchingFile(false));
    },
    isFetchingFile,
    fileError,
    downloaded,
  };
}

/** What a card job asks for beside the patrons: the sheet the dialog sets. */
export type CardChoices = Omit<CardRequest, "patron_ids">;

export interface CardSheets {
  stocks: LabelStockOut[] | undefined;
  /** Offered beside the sheets; a job names none until one is chosen. */
  profiles: PrinterProfileOut[] | undefined;
  /** Until the sheets have answered or failed. */
  isLoading: boolean;
  /** The sheets' failure: the dialog cannot name a job without them. */
  error: unknown;
}

/**
 * What a card job may name: the label doors' sheets and printer profiles,
 * since a card prints on the same stocks (`routers.labels.sheet`). No scheme:
 * a card carries no call number.
 */
export function useCardSheets(): CardSheets {
  const stocks = useListLabelStocks();
  const profiles = useListPrinterProfiles();
  return {
    stocks: stocks.data,
    profiles: profiles.data,
    isLoading: stocks.isLoading,
    error: stocks.error,
  };
}

export interface UseCardPrintResult {
  /** What the sheets will hold for the settled choices; absent until asked. */
  plan: CardPlanOut | undefined;
  /** As the label dialog's: the plan shown meanwhile must not be printed. */
  isPlanning: boolean;
  planError: unknown;
  /** The PDF for the plan shown, saved as a download. */
  download: () => void;
  isFetchingFile: boolean;
  fileError: unknown;
}

/**
 * The card dialog's requests: the plan for what is chosen and the PDF.
 *
 * The plan is debounced and rationed exactly as a label plan is, on the same
 * counters (`label_plan_limiter`, `label_limiter`). Nothing is stamped
 * afterwards, unlike a label job: the server keeps no record that a card was
 * printed or handed over, so there is nothing to confirm.
 */
export function useCardPrint(
  patronIds: readonly number[],
  choices: CardChoices | null,
): UseCardPrintResult {
  const asked =
    choices === null ? null : { ...choices, patron_ids: [...patronIds] };
  const settled = useSettled(asked, LABEL_PLAN_DEBOUNCE_MS);
  const plan = usePlanCards(settled ?? EMPTY_CARD_JOB, {
    query: {
      enabled: settled !== null,
      placeholderData: keepPreviousData,
      retry: retryUnlessRationed,
    },
  });
  const [isFetchingFile, setIsFetchingFile] = useState(false);
  const [fileError, setFileError] = useState<unknown>(null);
  const unsettled = JSON.stringify(asked) !== JSON.stringify(settled);

  return {
    plan: settled === null ? undefined : plan.data,
    isPlanning: unsettled || (settled !== null && plan.isFetching),
    planError: plan.error,
    download: () => {
      if (settled === null) return;
      setIsFetchingFile(true);
      setFileError(null);
      // A download, not a tab, for the reason `useLabelFile` gives. The
      // server names the file by the date, never by a patron.
      downloadFile(getCardPdfUrl(), "endpaper-cards.pdf", settled)
        .catch(setFileError)
        .finally(() => setIsFetchingFile(false));
    },
    isFetchingFile,
    fileError,
  };
}

export interface UseSendToLabelPrinterResult {
  /** Queue this selection as one job of its role, for the role's printer. */
  send: (job: PrintSendIn) => void;
  isSending: boolean;
  /** How many the last send queued; null before one answered. */
  queued: number | null;
  error: unknown;
}

/**
 * *Send to the label printer* (Q128): the label or card dialog's selection
 * queued as one job, which the role's printer claims, or a member prints by
 * hand from the queue. The queue's list is asked again, since it holds the
 * job now.
 */
export function useSendToLabelPrinter(): UseSendToLabelPrinterResult {
  const queryClient = useQueryClient();
  const sending = useSendPrintJob({
    mutation: {
      onSuccess: () =>
        void queryClient.invalidateQueries({
          queryKey: getListPrintJobsQueryKey(),
        }),
    },
  });
  return {
    send: (job) => sending.mutate({ data: job }),
    isSending: sending.isPending,
    queued: sending.data?.items ?? null,
    error: sending.error,
  };
}

/** Never sent: the card plan's key while the query is off. */
const EMPTY_CARD_JOB: CardRequest = { patron_ids: [], stock: "" };

/**
 * The library's legal pages and its address, from the public read: what
 * `LegalFooter` and the Lectern link to (ticket 872). Only `enabled` in
 * library mode: a household publishes none, and the read is rationed by the
 * public catalogue's limiter, so a household's every page view would spend a
 * stranger's allowance on a 404.
 *
 * It is not retried, for the same ration. With `askAgainAfterFailureMs` a
 * failed read is asked again that often until it answers: a screen that never
 * remounts nor regains focus, as a Lectern, would otherwise lose its links for
 * good to one refusal.
 */
export function usePublicLegalPages(
  enabled: boolean,
  askAgainAfterFailureMs?: number,
): PublicLegalPages {
  const read = useGetPublicLegalPages({
    query: {
      enabled,
      retry: false,
      staleTime: 60_000,
      refetchInterval: (query) =>
        query.state.status === "error"
          ? (askAgainAfterFailureMs ?? false)
          : false,
    },
  });
  return { pages: read.data, failed: read.isError };
}

export interface PublicLegalPages {
  /** Undefined until answered, where the read failed, and while not asked. */
  pages: LegalPages | undefined;
  /** The read failed: a 404 in a household, or no answer. */
  failed: boolean;
}

export interface UseMakeReadyResult {
  /** Put the copy on the counter: the inbox's Ready, from the copy in hand. */
  ready: () => void;
  isPending: boolean;
  /** The date it waits on the counter until, once the server answered. */
  readyUntil: string | null;
  error: unknown;
}

/**
 * Ready on a copy just put aside for the next in its queue (ticket 843): the
 * desk return and the inbox's put back both hand the copy over in hand, so
 * the member marks it ready there rather than walking it to the inbox. Drops
 * every loan read (`invalidate.loans`), the inbox and its count among them.
 */
export function useMakeReady(pickupId: number): UseMakeReadyResult {
  const invalidate = useInvalidate();
  const mutation = useReadyPickup({
    mutation: { onSettled: () => invalidate.loans() },
  });
  return {
    ready: () => mutation.mutate({ pickupId }),
    isPending: mutation.isPending,
    readyUntil: mutation.data?.expires_at ?? null,
    error: mutation.error,
  };
}
