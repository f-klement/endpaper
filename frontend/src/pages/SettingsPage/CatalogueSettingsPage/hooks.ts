/**
 * Data access for catalogue logins and the key that seals them.
 *
 * Beside the route rather than in the shared settings hook, which is the split
 * `SettingsPage/hooks.ts` describes: that file holds the one admin record four
 * routes share, and everything belonging to a single route lives next to it.
 *
 * Nothing outside a `hooks.ts` imports from `api/generated/endpoints`, so
 * regenerating the client cannot ripple into the components.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import {
  getGetCatalogueHistoryQueryKey,
  getGetCatalogueRegistryQueryKey,
  getGetCredentialKeyQueryKey,
  getGetSettingsQueryKey,
  useCreateCredentialKey,
  useDropRegistryCatalogue,
  useForgetCredentialKey,
  useForgetSourceCredential,
  useForkCatalogueSource,
  useGetCatalogueHistory,
  useGetCatalogueRegistry,
  useGetCredentialKey,
  usePickRegistryCatalogue,
  useProbeCatalogueSource,
  useResetCatalogueSources,
  useRestoreCredentialKey,
  useRevertCatalogueSource,
  useSetSourceCredential,
} from "../../../api/generated/endpoints/settings/settings";
import { useInvalidate } from "../../../api/invalidate";
import {
  acceptOpenAccessRun,
  getReadOpenAccessRunQueryKey,
  useReadOpenAccessRun,
  useStartOpenAccessRun,
  useStopOpenAccessRun,
} from "../../../api/generated/endpoints/open-access/open-access";
import type {
  CatalogueRegistryOut,
  CatalogueRosterEventOut,
  CredentialKeyOut,
  OpenAccessRunAcceptOut,
  OpenAccessRunOut,
  ProbeEvidenceOut,
  SettingsOut,
} from "../../../api/generated/model";

export interface UseCredentialKeyResult {
  key: CredentialKeyOut | undefined;
  isLoading: boolean;
  /**
   * The phrase, held only in this hook's state and only until it is dismissed.
   *
   * **Never read back from the server**, because there is no call that would
   * answer: `POST` refuses once a key exists. Losing it to a page reload is the
   * design working, not a defect, which is why the screen says to write it down
   * before it offers a way past.
   */
  phrase: string;
  dismissPhrase: () => void;
  create: () => void;
  /**
   * `onDone` runs only when the server accepted the phrase.
   *
   * **The caller needs that, and a fire and forget write could not give it.**
   * The checksum is the reason this encoding is a standard one, and a component
   * that cleared its field before the answer arrived threw away all 24 typed
   * words on the refusal the checksum exists to produce.
   */
  restore: (phrase: string, onDone?: () => void) => void;
  forget: () => void;
  isWorking: boolean;
  error: unknown;
}

/** The encryption key: what is in place, making one, taking one back in. */
export function useCredentialKey(): UseCredentialKeyResult {
  const queryClient = useQueryClient();
  const [phrase, setPhrase] = useState("");
  const query = useGetCredentialKey({ query: { retry: false } });

  // Both writes change what the settings screen can say about every source, so
  // both drop that record as well as this one.
  const refresh = () => {
    void queryClient.invalidateQueries({
      queryKey: getGetCredentialKeyQueryKey(),
    });
    void queryClient.invalidateQueries({ queryKey: getGetSettingsQueryKey() });
  };

  const create = useCreateCredentialKey({
    mutation: {
      onSuccess: (made) => {
        setPhrase(made.phrase);
        refresh();
      },
    },
  });
  const restore = useRestoreCredentialKey({ mutation: { onSuccess: refresh } });
  const forget = useForgetCredentialKey({ mutation: { onSuccess: refresh } });

  return {
    key: query.data,
    isLoading: query.isLoading,
    phrase,
    dismissPhrase: () => {
      setPhrase("");
      // The mutation cache holds the same words on `create.data`, and clearing
      // one copy while claiming the phrase is gone is a docstring that is not
      // true. Nothing renders that copy and nothing persists it, so this is an
      // accuracy fix rather than a leak closed.
      create.reset();
    },
    // `mutate`, not `mutateAsync`: nothing awaits these, and mutateAsync
    // rejects on failure, leaving an unhandled rejection on every failed write.
    create: () => create.mutate(),
    restore: (words: string, onDone?: () => void) =>
      restore.mutate({ data: { phrase: words } }, { onSuccess: onDone }),
    forget: () => forget.mutate(),
    isWorking: create.isPending || restore.isPending || forget.isPending,
    error: create.error ?? restore.error ?? forget.error,
  };
}

/**
 * Whether a key is in place, for a caller that only needs to know.
 *
 * The same query key as `useCredentialKey`, so react-query serves both from one
 * request. Separate because the logins section needs the answer and none of the
 * writes.
 */
export function useCredentialKeyStatus(): CredentialKeyOut | undefined {
  return useGetCredentialKey({ query: { retry: false } }).data;
}

export interface UseSourceCredentialsResult {
  /** `onDone` runs only on success, so the fields survive a refusal. */
  save: (
    source: string,
    username: string,
    password: string,
    onDone?: () => void,
  ) => void;
  remove: (source: string) => void;
  isWorking: boolean;
  error: unknown;
}

/** Storing and removing one catalogue's login. */
export function useSourceCredentials(): UseSourceCredentialsResult {
  const queryClient = useQueryClient();

  // Both answer with the whole settings record, so it is written into the cache
  // rather than invalidated: the response is already the fresh value.
  const onSuccess = (updated: SettingsOut) => {
    queryClient.setQueryData(getGetSettingsQueryKey(), updated);
    void queryClient.invalidateQueries({
      queryKey: getGetCredentialKeyQueryKey(),
    });
  };

  const save = useSetSourceCredential({ mutation: { onSuccess } });
  const remove = useForgetSourceCredential({ mutation: { onSuccess } });

  return {
    save: (source, username, password, onDone) =>
      save.mutate(
        { source, data: { username, password } },
        { onSuccess: onDone },
      ),
    remove: (source) => remove.mutate({ source }),
    isWorking: save.isPending || remove.isPending,
    error: save.error ?? remove.error,
  };
}

export interface UseCatalogueRegistryResult {
  registry: CatalogueRegistryOut | undefined;
  setPicked: (source: string, picked: boolean) => void;
  isWorking: boolean;
  error: unknown;
}

/** The curated registry this build ships, and picking from it. */
export function useCatalogueRegistry(): UseCatalogueRegistryResult {
  const queryClient = useQueryClient();
  const query = useGetCatalogueRegistry({ query: { retry: false } });

  // Both answer with the whole registry, so it goes straight into the cache.
  // A pick that changed something wrote a history row, which leaves the
  // settings record alone, so the history is dropped here by name.
  const onSuccess = (updated: CatalogueRegistryOut) => {
    queryClient.setQueryData(getGetCatalogueRegistryQueryKey(), updated);
    void queryClient.invalidateQueries({
      queryKey: getGetCatalogueHistoryQueryKey(),
    });
  };
  const pick = usePickRegistryCatalogue({ mutation: { onSuccess } });
  const drop = useDropRegistryCatalogue({ mutation: { onSuccess } });

  return {
    registry: query.data,
    setPicked: (source, picked) => (picked ? pick : drop).mutate({ source }),
    isWorking: pick.isPending || drop.isPending,
    error: query.error ?? pick.error ?? drop.error,
  };
}

export interface UseSourceTestResult {
  /** The last answer, a disposition and never what the catalogue sent. */
  result: ProbeEvidenceOut | undefined;
  run: () => void;
  isRunning: boolean;
  error: unknown;
}

/**
 * Testing one catalogue, seeded or from the registry.
 *
 * No ISBN is sent, so the server asks its default: a registry entry's own
 * evidence ISBN, which makes the result comparable with what the list shows.
 */
export function useSourceTest(source: string): UseSourceTestResult {
  const test = useProbeCatalogueSource();
  return {
    result: test.data,
    run: () => test.mutate({ source, data: {} }),
    isRunning: test.isPending,
    error: test.error,
  };
}

export interface UseSourceForksResult {
  /** `onDone` runs only on success, so a refused bound stays in the field. */
  fork: (source: string, timeoutSeconds: number, onDone?: () => void) => void;
  revert: (source: string) => void;
  reset: () => void;
  isWorking: boolean;
  error: unknown;
}

/**
 * A library's own timeout on a seeded source, putting one back, and going back
 * to the measured default. Library mode only: the server answers 404 elsewhere.
 *
 * All three answer with the whole settings record, which goes straight into the
 * cache; each also wrote a history row, so the history is dropped.
 *
 * **`error` is the last action's alone.** A mutation keeps its error until it
 * runs again, so a refused fork followed by a revert that worked still drew
 * the fork's refusal; each action clears all three before it runs.
 */
export function useSourceForks(): UseSourceForksResult {
  const queryClient = useQueryClient();
  const onSuccess = (updated: SettingsOut) => {
    queryClient.setQueryData(getGetSettingsQueryKey(), updated);
    void queryClient.invalidateQueries({
      queryKey: getGetCatalogueHistoryQueryKey(),
    });
  };
  const forking = useForkCatalogueSource({ mutation: { onSuccess } });
  const reverting = useRevertCatalogueSource({ mutation: { onSuccess } });
  const resetting = useResetCatalogueSources({ mutation: { onSuccess } });
  const cleared = () => {
    forking.reset();
    reverting.reset();
    resetting.reset();
  };
  return {
    fork: (source, timeoutSeconds, onDone) => {
      cleared();
      forking.mutate(
        { source, data: { timeout_seconds: timeoutSeconds } },
        { onSuccess: onDone },
      );
    },
    revert: (source) => {
      cleared();
      reverting.mutate({ source });
    },
    reset: () => {
      cleared();
      resetting.mutate();
    },
    isWorking: forking.isPending || reverting.isPending || resetting.isPending,
    error: forking.error ?? reverting.error ?? resetting.error,
  };
}

export interface UseCatalogueHistoryResult {
  /** Newest first, as the server sends them. */
  events: CatalogueRosterEventOut[] | undefined;
  isLoading: boolean;
  error: unknown;
}

/**
 * Who changed the catalogue configuration, and when.
 *
 * Asked only while `enabled`, which the caller sets to library mode: outside it
 * the route answers 404 and there is nothing to draw.
 *
 * **`settings` is the record the panel is drawn beside**, so a save that
 * replaced it (a reorder, a switch, a fork) refetches the history: the list
 * save goes through the shared settings hook, which knows nothing of this one.
 * The record the panel mounted beside is skipped, where the query is already
 * asking; compared by identity, so a second run of the effect on one record
 * asks nothing either.
 */
export function useCatalogueHistory(
  enabled: boolean,
  settings: SettingsOut,
): UseCatalogueHistoryResult {
  const queryClient = useQueryClient();
  const query = useGetCatalogueHistory(undefined, {
    query: { enabled, retry: false },
  });
  const seen = useRef(settings);
  useEffect(() => {
    if (seen.current === settings) return;
    seen.current = settings;
    void queryClient.invalidateQueries({
      queryKey: getGetCatalogueHistoryQueryKey(),
    });
  }, [settings, queryClient]);
  return {
    events: query.data,
    isLoading: query.isLoading,
    error: query.error,
  };
}

/** How often the run is read again while it goes: a Book takes a second. */
export const RUN_POLL_MS = 3000;

export interface OpenAccessHalves {
  doi: boolean;
  link: boolean;
}

interface Accepting {
  bookIds: readonly number[];
  halves: OpenAccessHalves;
}

export interface UseOpenAccessRunResult {
  /** The run in hand; null where none has run since the server started. */
  run: OpenAccessRunOut | null | undefined;
  isLoading: boolean;
  start: () => void;
  stop: () => void;
  accept: (bookIds: number[], halves: OpenAccessHalves) => void;
  /** What the last accept wrote and did not. */
  accepted: OpenAccessRunAcceptOut | undefined;
  isWorking: boolean;
  error: unknown;
}

/** The most Books one accept names: `OpenAccessRunAcceptIn.book_ids`' `maxItems`. */
export const ACCEPT_PER_REQUEST = 500;

/**
 * Keep `bookIds`' offers in requests of `ACCEPT_PER_REQUEST`, one after
 * another, answered as one.
 *
 * **Split, or a select all over the cap keeps nothing**: the whole request is
 * a 422. **One after another** rather than at once, since the server holds
 * each Book while it writes and the run's offers are many.
 */
export function acceptInChunks(
  bookIds: readonly number[],
  halves: OpenAccessHalves,
): Promise<OpenAccessRunAcceptOut> {
  const chunks: number[][] = [];
  for (let at = 0; at < bookIds.length; at += ACCEPT_PER_REQUEST)
    chunks.push(bookIds.slice(at, at + ACCEPT_PER_REQUEST));
  return chunks.reduce<Promise<OpenAccessRunAcceptOut>>(
    async (before, chunk) => {
      const total = await before;
      const answer = await acceptOpenAccessRun({ book_ids: chunk, ...halves });
      return {
        kept: [...total.kept, ...answer.kept],
        not_kept: [...total.not_kept, ...answer.not_kept],
      };
    },
    Promise.resolve({ kept: [], not_kept: [] }),
  );
}

/** Whether a run is still asking, so the page reads it again. */
export function isGoing(run: OpenAccessRunOut | null | undefined): boolean {
  return run?.state === "running" || run?.state === "stopping";
}

/**
 * An admin's open access run over the library: its progress, and its writes.
 *
 * **Read again every few seconds only while it goes**, so a finished run
 * costs nothing on an open page. Start and stop answer the run itself, which
 * replaces the cached one. An accept drops the run, so its kept offers leave
 * the list, even where a later request of it failed; and the catalogue,
 * since each kept Book now shows a DOI or a link.
 */
export function useOpenAccessRun(): UseOpenAccessRunResult {
  const queryClient = useQueryClient();
  const key = getReadOpenAccessRunQueryKey();
  const query = useReadOpenAccessRun({
    query: {
      refetchInterval: (read) =>
        isGoing(read.state.data) ? RUN_POLL_MS : false,
    },
  });
  const replace = (run: OpenAccessRunOut | null) =>
    queryClient.setQueryData(key, run);
  const start = useStartOpenAccessRun({ mutation: { onSuccess: replace } });
  const stop = useStopOpenAccessRun({ mutation: { onSuccess: replace } });
  const invalidate = useInvalidate();
  const accept = useMutation({
    mutationFn: ({ bookIds, halves }: Accepting) =>
      acceptInChunks(bookIds, halves),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: key });
      invalidate.catalogue();
    },
  });

  return {
    run: query.data,
    isLoading: query.isLoading,
    // `mutate`, not `mutateAsync`: nothing awaits these.
    start: () => start.mutate(),
    stop: () => stop.mutate(),
    accept: (bookIds, halves) => accept.mutate({ bookIds, halves }),
    accepted: accept.data,
    isWorking: start.isPending || stop.isPending || accept.isPending,
    error: start.error ?? stop.error ?? accept.error,
  };
}
