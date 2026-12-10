/**
 * The member's own address, and the whole list an admin may edit.
 *
 * Two queries rather than one, because they are two audiences: every member
 * may read their own, and only an admin may read anybody's. A single list
 * filtered in the browser would mean serving every address to every member,
 * which is the rule this feature exists to keep.
 *
 * Nothing outside a `hooks.ts` imports from `api/generated/endpoints`, so a
 * regeneration cannot ripple into the components.
 */

import { useQueryClient } from "@tanstack/react-query";

import {
  getGetMyEmailQueryKey,
  getGetMyReportsQueryKey,
  getListEmailsQueryKey,
  useGetMyEmail,
  useGetMyReports,
  useGetMySecurity,
  useListEmails,
  useSetMemberEmail,
  useSetMyEmail,
  useSetMyReports,
} from "../../../api/generated/endpoints/users/users";
import {
  getGetKosyncAccountQueryKey,
  useGetKosyncAccount,
  useListKosyncInbox,
  useMintKosyncPassword,
  useRevokeKosyncPassword,
} from "../../../api/generated/endpoints/kosync/kosync";
import {
  getGetReadwiseAccountQueryKey,
  useForgetReadwiseToken,
  useGetReadwiseAccount,
  useSaveReadwiseToken,
  useSyncReadwise,
} from "../../../api/generated/endpoints/readwise/readwise";
import {
  getGetLcpPassphraseQueryKey,
  useGetLcpPassphrase,
  useSetLcpPassphrase,
} from "../../../api/generated/endpoints/lcp/lcp";
import type {
  KosyncAccountOut,
  KosyncPasswordOut,
  LcpPassphraseOut,
  MemberEmailOut,
  MySecurityOut,
  ReadwiseAccountOut,
  ReadwiseSyncOut,
  ReportSwitchesOut,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { useLibraryMode } from "../../../app/hooks";

/** 409 is the one refusal this screen explains rather than reports. */
function isDirectoryOwned(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409;
}

export interface UseMyEmailResult {
  mine: MemberEmailOut | undefined;
  isLoading: boolean;
  error: unknown;
  save: (email: string | null) => void;
  isSaving: boolean;
  saveError: unknown;
  /** The save was refused because a directory owns the address. */
  isDirectoryOwned: boolean;
  hasSaved: boolean;
}

export function useMyEmail(): UseMyEmailResult {
  const queryClient = useQueryClient();
  const query = useGetMyEmail();

  const mutation = useSetMyEmail({
    mutation: {
      onSuccess: (updated: MemberEmailOut) => {
        queryClient.setQueryData(getGetMyEmailQueryKey(), updated);
        // An admin editing their own address is looking at both this field and
        // the list below it, and the list holds the same row.
        void queryClient.invalidateQueries({
          queryKey: getListEmailsQueryKey(),
        });
      },
    },
  });

  return {
    mine: query.data,
    isLoading: query.isLoading,
    error: query.error,
    // `mutate`, not `mutateAsync`: nothing awaits this, and mutateAsync rejects
    // on failure, leaving an unhandled promise rejection on every refusal.
    save: (email: string | null) => mutation.mutate({ data: { email } }),
    isSaving: mutation.isPending,
    saveError: mutation.error,
    isDirectoryOwned: isDirectoryOwned(mutation.error),
    hasSaved: mutation.isSuccess,
  };
}

export interface UseMemberEmailsResult {
  members: MemberEmailOut[] | undefined;
  /**
   * Whether this caller is offered the list at all.
   *
   * An explicit flag rather than reading react-query's state, because "the
   * request was never made" and "the request has not answered yet" are the same
   * `isPending` and the component has to draw different things for them.
   */
  isOffered: boolean;
  isLoading: boolean;
  /**
   * A member who is not an admin, which is a state rather than a failure.
   *
   * Still checked even though the request is no longer made for one: the prop
   * that gates it comes from the session and a stale one must not turn a 403
   * into an error banner.
   */
  isForbidden: boolean;
  error: unknown;
  save: (userId: number, email: string | null) => void;
  isSaving: boolean;
  saveError: unknown;
  isDirectoryOwned: boolean;
  hasSaved: boolean;
}

/**
 * Every member's address, for an admin.
 *
 * `isAdmin` gates the request rather than the rendering. It was rendering only,
 * and then every member's visit to this screen fired an admin endpoint and
 * threw the 403 away: a guaranteed refusal per page load, in the server log and
 * in the browser console, for the one screen every member is meant to use.
 *
 * It is not the authorisation. `require_admin` is, and `isForbidden` below
 * still handles the answer, because a prop is not a control.
 */
export function useMemberEmails(isAdmin: boolean): UseMemberEmailsResult {
  const queryClient = useQueryClient();
  // `retry: false` because a 403 here is the ordinary answer for a member who
  // reaches it anyway, and retrying it three times delays nothing useful.
  const query = useListEmails({ query: { retry: false, enabled: isAdmin } });

  const mutation = useSetMemberEmail({
    mutation: {
      onSuccess: () => {
        void queryClient.invalidateQueries({
          queryKey: getListEmailsQueryKey(),
        });
        // The admin's own row may be the one that changed.
        void queryClient.invalidateQueries({
          queryKey: getGetMyEmailQueryKey(),
        });
      },
    },
  });

  return {
    members: query.data,
    isOffered: isAdmin,
    isLoading: isAdmin && query.isLoading,
    // Orval types the error as the endpoint's declared body rather than what
    // the mutator throws, so the status is only reachable through the guard.
    isForbidden: query.error instanceof ApiError && query.error.status === 403,
    error: query.error,
    save: (userId: number, email: string | null) =>
      mutation.mutate({ userId, data: { email } }),
    isSaving: mutation.isPending,
    saveError: mutation.error,
    isDirectoryOwned: isDirectoryOwned(mutation.error),
    hasSaved: mutation.isSuccess,
  };
}

export interface UseMySecurityResult {
  security: MySecurityOut | undefined;
  isLoading: boolean;
  error: unknown;
}

/**
 * What has been done to the caller's own account.
 *
 * **The member's half of an admin confirmed reset.** A reset that left no mark
 * would be indistinguishable from a quiet takeover, so the account keeps the
 * completed request with the approver's name on it and this is where a member
 * reads it back.
 *
 * Its own query rather than a field on the session's account: `UserOut` is
 * served inside every book payload and by the member list, and who approved
 * whose reset is nobody else's business. The same reasoning keeps the address
 * off it.
 */
export function useMySecurity(): UseMySecurityResult {
  const query = useGetMySecurity();
  return {
    security: query.data,
    isLoading: query.isLoading,
    error: query.error,
  };
}

export interface UseKosyncAccountResult {
  account: KosyncAccountOut | undefined;
  /** The address a member types into KOReader as its sync server. */
  server: string;
  /** How many documents wait in the inbox for a book. */
  waiting: number;
  isLoading: boolean;
  error: unknown;
  /** The password just minted, held only in this hook's memory. */
  minted: KosyncPasswordOut | undefined;
  mint: () => void;
  revoke: () => void;
  isSaving: boolean;
  saveError: unknown;
}

/**
 * The member's KOReader sync password, and how much waits for a book.
 *
 * **A minted password lives in the mutation's result and nowhere else**: it is
 * shown once, never cached under a query key, and gone on the next visit,
 * because the server cannot give it back either. Revoking clears it.
 */
export function useKosyncAccount(): UseKosyncAccountResult {
  const queryClient = useQueryClient();
  const query = useGetKosyncAccount();
  const inbox = useListKosyncInbox();
  const refresh = () =>
    void queryClient.invalidateQueries({
      queryKey: getGetKosyncAccountQueryKey(),
    });
  const mint = useMintKosyncPassword({ mutation: { onSuccess: refresh } });
  const revoke = useRevokeKosyncPassword({
    mutation: {
      onSuccess: () => {
        mint.reset();
        refresh();
      },
    },
  });

  return {
    account: query.data,
    server: `${window.location.origin}/kosync`,
    waiting: inbox.data?.length ?? 0,
    isLoading: query.isLoading,
    error: query.error,
    minted: mint.data,
    // `mutate`, not `mutateAsync`: nothing awaits these.
    mint: () => mint.mutate(),
    revoke: () => revoke.mutate(),
    isSaving: mint.isPending || revoke.isPending,
    saveError: mint.error ?? revoke.error,
  };
}

export interface UseReadwiseAccountResult {
  account: ReadwiseAccountOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** `onSaved` runs once the server took it, so a refusal keeps the field. */
  save: (token: string, onSaved: () => void) => void;
  remove: () => void;
  sync: () => void;
  /** What the last pull from this page did, held only in this hook's memory. */
  synced: ReadwiseSyncOut | undefined;
  isSaving: boolean;
  isSyncing: boolean;
  saveError: unknown;
  syncError: unknown;
}

/**
 * The member's Readwise token, their pull, and the books waiting for a Book.
 *
 * **The token goes in and never comes back**: the account answer says only
 * whether one is saved, so the field is always empty and saving replaces.
 * Saving, removing and pulling each answer with or refresh the account, which
 * is the one key this page reads.
 */
export function useReadwiseAccount(): UseReadwiseAccountResult {
  const queryClient = useQueryClient();
  const query = useGetReadwiseAccount();
  const refresh = () =>
    void queryClient.invalidateQueries({
      queryKey: getGetReadwiseAccountQueryKey(),
    });
  const save = useSaveReadwiseToken({
    mutation: {
      onSuccess: (account: ReadwiseAccountOut) =>
        queryClient.setQueryData(getGetReadwiseAccountQueryKey(), account),
    },
  });
  const sync = useSyncReadwise({ mutation: { onSuccess: refresh } });
  const remove = useForgetReadwiseToken({
    mutation: {
      onSuccess: () => {
        sync.reset();
        refresh();
      },
    },
  });

  return {
    account: query.data,
    isLoading: query.isLoading,
    error: query.error,
    // `mutate`, not `mutateAsync`: nothing awaits these.
    save: (token: string, onSaved: () => void) =>
      save.mutate({ data: { token } }, { onSuccess: onSaved }),
    remove: () => remove.mutate(),
    sync: () => sync.mutate(),
    synced: sync.data,
    isSaving: save.isPending || remove.isPending,
    isSyncing: sync.isPending,
    saveError: save.error ?? remove.error,
    syncError: sync.error,
  };
}

export interface UseReportMailResult {
  /** Whether the section is shown: the reports go to admins alone. */
  isOffered: boolean;
  switches: ReportSwitchesOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** Replace all three switches; the server takes them whole. */
  save: (switches: ReportSwitchesOut) => void;
  isSaving: boolean;
  saveError: unknown;
}

/**
 * The admin's own scheduled report mails, one switch each.
 *
 * Asked for an admin alone, for `useMemberEmails`'s reason: a member is
 * refused, and a refusal per page load is noise in both logs.
 */
export function useReportMail(isAdmin: boolean): UseReportMailResult {
  const queryClient = useQueryClient();
  const query = useGetMyReports({ query: { retry: false, enabled: isAdmin } });

  const mutation = useSetMyReports({
    mutation: {
      onSuccess: (updated: ReportSwitchesOut) => {
        queryClient.setQueryData(getGetMyReportsQueryKey(), updated);
      },
    },
  });

  return {
    isOffered: isAdmin,
    switches: query.data,
    isLoading: isAdmin && query.isLoading,
    error: query.error,
    save: (switches: ReportSwitchesOut) => mutation.mutate({ data: switches }),
    isSaving: mutation.isPending,
    saveError: mutation.error,
  };
}

export interface UseLcpPassphraseResult {
  /**
   * Whether the section is shown: in library mode, while LCP is configured.
   * The route answers 404 otherwise, which hides it rather than reporting.
   */
  isOffered: boolean;
  passphrase: LcpPassphraseOut | undefined;
  isLoading: boolean;
  error: unknown;
  /** Set the passphrase and its hint; `onSaved` clears the fields. */
  save: (passphrase: string, hint: string, onSaved: () => void) => void;
  isSaving: boolean;
  saveError: unknown;
}

/**
 * The member's Readium LCP passphrase (experimental): whether one is set, and
 * its hint. The passphrase itself is never read back.
 *
 * Asked in library mode alone, for `useMemberEmails`'s reason: a household is
 * answered 404, and a refusal per page load is noise in both logs.
 */
export function useLcpPassphrase(): UseLcpPassphraseResult {
  const queryClient = useQueryClient();
  const libraryMode = useLibraryMode();
  const query = useGetLcpPassphrase({
    query: { retry: false, enabled: libraryMode },
  });
  const mutation = useSetLcpPassphrase({
    mutation: {
      onSuccess: (updated: LcpPassphraseOut) =>
        queryClient.setQueryData(getGetLcpPassphraseQueryKey(), updated),
    },
  });
  const unconfigured =
    query.error instanceof ApiError && query.error.status === 404;

  return {
    isOffered: libraryMode && !unconfigured,
    passphrase: query.data,
    isLoading: libraryMode && query.isLoading,
    error: unconfigured ? null : query.error,
    // `mutate`, not `mutateAsync`: nothing awaits it.
    save: (passphrase: string, hint: string, onSaved: () => void) =>
      mutation.mutate({ data: { passphrase, hint } }, { onSuccess: onSaved }),
    isSaving: mutation.isPending,
    saveError: mutation.error,
  };
}
