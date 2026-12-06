/**
 * Data access for the mail texts screen.
 *
 * Every write answers the whole listing, so each one replaces the cached read
 * with its answer rather than asking again. The preview is a POST that saves
 * nothing, asked again a moment after the admin stops typing.
 */

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  getListMailTextsQueryKey,
  useListMailTexts,
  usePreviewMailText,
  useResetMailTexts,
  useSaveMailTexts,
} from "../../../api/generated/endpoints/mail-texts/mail-texts";
import type {
  Locale,
  MailPreviewOut,
  MailTextsOut,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";

/** How long the drafts rest before the preview is asked again. */
export const PREVIEW_DEBOUNCE_MS = 400;

const NO_REFUSALS: Readonly<Record<string, string>> = {};

/** Each refused key's code a save or a preview answered, or none. */
export function refusalsOf(error: unknown): Readonly<Record<string, string>> {
  return error instanceof ApiError
    ? (error.refusals ?? NO_REFUSALS)
    : NO_REFUSALS;
}

export interface WriteCallbacks {
  /** Once the server has stored the write. */
  onDone?: () => void;
  /** The write's refusal, to the editor that asked and no other. */
  onError?: (error: unknown) => void;
}

export interface UseMailTextsResult {
  listing: MailTextsOut | undefined;
  /** A member asking: a sentence, not an error. */
  isForbidden: boolean;
  loadError: unknown;
  isWriting: boolean;
  /** Save `texts` on `card` in `locale`. */
  save: (
    locale: Locale,
    card: string,
    texts: Record<string, string>,
    callbacks?: WriteCallbacks,
  ) => void;
  /** Delete the saved texts of `card` in `locale`, or of its one `key`. */
  reset: (
    locale: Locale,
    card: string,
    key: string | null,
    callbacks?: WriteCallbacks,
  ) => void;
}

export function useMailTexts(): UseMailTextsResult {
  const queryClient = useQueryClient();
  const query = useListMailTexts();
  const stored = {
    mutation: {
      onSuccess: (answer: MailTextsOut) => {
        queryClient.setQueryData(getListMailTextsQueryKey(), answer);
      },
    },
  };
  const saving = useSaveMailTexts(stored);
  const resetting = useResetMailTexts(stored);
  return {
    listing: query.data,
    isForbidden: query.error instanceof ApiError && query.error.status === 403,
    loadError: query.error,
    isWriting: saving.isPending || resetting.isPending,
    save: (locale, card, texts, callbacks) => {
      saving.mutate({ locale, card, data: { texts } }, answered(callbacks));
    },
    reset: (locale, card, key, callbacks) => {
      resetting.mutate(
        { locale, card, params: key === null ? undefined : { key } },
        answered(callbacks),
      );
    },
  };
}

// A write's error goes to the caller's own callback rather than living here:
// held at page level, a refused save outlived its edit and showed on the same
// key of another language. Each editor is keyed by its card and language, so
// the state these set goes with it.
function answered(callbacks: WriteCallbacks | undefined) {
  return {
    onSuccess: () => callbacks?.onDone?.(),
    onError: (error: unknown) => callbacks?.onError?.(error),
  };
}

export interface UseMailPreviewResult {
  /** The last message the server wrote from these drafts; undefined before one. */
  preview: MailPreviewOut | undefined;
  /** Each draft the server refused, by key; the preview waits on them. */
  refusals: Readonly<Record<string, string>>;
  /** A preview that failed for another reason than a refused draft. */
  error: unknown;
}

/**
 * `message` written in `locale` with `drafts` over the saved texts, asked
 * `PREVIEW_DEBOUNCE_MS` after the drafts last changed. Null asks nothing.
 */
export function useMailPreview(
  locale: Locale,
  message: string | null,
  drafts: Readonly<Record<string, string>>,
): UseMailPreviewResult {
  const previewing = usePreviewMailText();
  const { mutate } = previewing;
  // The last message written, kept while the next is asked, so the pane does
  // not empty on every keystroke. Only the latest call's callback fires.
  const [last, setLast] = useState<MailPreviewOut | undefined>(undefined);
  // The drafts as one value, so an equal object from a new render asks nothing.
  const asked = JSON.stringify(drafts);

  useEffect(() => {
    if (message === null) return undefined;
    const timer = setTimeout(() => {
      mutate(
        {
          data: {
            locale,
            message,
            drafts: JSON.parse(asked) as Record<string, string>,
          },
        },
        { onSuccess: setLast },
      );
    }, PREVIEW_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [locale, message, asked, mutate]);

  const refusals = refusalsOf(previewing.error);
  return {
    preview: last,
    refusals,
    error: Object.keys(refusals).length > 0 ? null : (previewing.error ?? null),
  };
}
