/**
 * Data access for the Your library route.
 *
 * Bringing books in, repairing the covers they arrived without, and the field
 * definitions, classification schemes and subject vocabularies this household
 * adds on top, and a library's overdue fees. Nothing outside this file imports
 * from `api/generated`, so regenerating the client cannot ripple into the
 * components.
 *
 * Its own file rather than a shared one, and that is what this route split was
 * for: the settings page used to hold every hook on the screen in one 554 line
 * module, so two unrelated changes to two unrelated sections collided in it.
 */

import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";

import {
  findFileHolders,
  getGetHighlightsQueryKey,
  getListCustomFieldsQueryKey,
  importKoreaderHighlights,
  listCopies,
  useBackfillCovers,
  useBackfillFromIdentifiers,
  useDefineCustomField,
  useDeleteCustomField,
  useListCustomFields,
  useRenameCustomField,
  useReportDigitalReference,
  useScanAdd,
  useTrashImportBatch,
} from "../../../api/generated/endpoints/books/books";
import {
  getResumableHarvestQueryKey,
  useApplyHarvest,
  useImportBatches,
  useImportCsv,
  useImportMarc,
  usePreviewHarvest,
  usePreviewImport,
  usePreviewMarc,
  useResumableHarvest,
} from "../../../api/generated/endpoints/imports/imports";
import { useListCollections } from "../../../api/generated/endpoints/collections/collections";
import {
  getGetFeeSettingsQueryKey,
  getListCategoriesQueryKey,
  getListRulesQueryKey,
  useCreateCategory,
  useGetFeeSettings,
  useListCategories,
  useListRules,
  useRemoveRule,
  useRenameCategory,
  useRetireCategory,
  useSetFeeSettings,
  useSetRule,
} from "../../../api/generated/endpoints/fees/fees";
import {
  getListClassificationSchemesQueryKey,
  getGetSettingsQueryKey,
  getListVocabulariesQueryKey,
  useDefineClassificationScheme,
  useDeleteClassificationScheme,
  useDownloadVocabulary,
  useListClassificationSchemes,
  useListVocabularies,
  useRenameClassificationScheme,
} from "../../../api/generated/endpoints/settings/settings";
import {
  getGetLegalPagesQueryKey,
  getGetLibraryProfileQueryKey,
  getGetPublicLegalPagesQueryKey,
  getGetPublicLibraryProfileQueryKey,
  useGetLegalPages,
  useGetLibraryProfile,
  useSetLegalPages,
  useSetLibraryProfile,
} from "../../../api/generated/endpoints/library/library";
import { useMoveOffClosedDays } from "../../../api/generated/endpoints/loans/loans";
import {
  getListPatronFieldsQueryKey,
  useCreatePatronField,
  useDeletePatronField,
  useListPatronFields,
  useRenamePatronField,
} from "../../../api/generated/endpoints/patrons/patrons";
import type {
  BookCreate,
  ClassificationSchemeCreate,
  ClassificationSchemeOut,
  CollectionOut,
  CoverBackfillOut,
  IdentifierBackfillOut,
  CustomFieldKind,
  CustomFieldOut,
  DigitalReferenceIn,
  FeeRuleOut,
  FeeSettingsIn,
  FeeSettingsOut,
  FeeTermsIn,
  HarvestPreviewOut,
  HarvestResultOut,
  HighlightImportOut,
  ImportBatchOut,
  ImportPreviewOut,
  ImportResultOut,
  KoreaderHighlightIn,
  MarcPreviewOut,
  ResumableHarvestOut,
  LabelStockIn,
  LabelStockOut,
  LibraryEditorOut,
  LegalPages,
  LibraryProfileIn,
  PatronCategoryOut,
  PatronFieldOut,
  PrinterProfileIn,
  PrinterProfileOut,
  VocabularyOut,
} from "../../../api/generated/model";
import {
  getCalibrationPdfUrl,
  getListLabelStocksQueryKey,
  getListPrinterProfilesQueryKey,
  getPlanLabelsQueryKey,
  useListLabelStocks,
  useListPrinterProfiles,
  useSetLabelStocks,
  useSetPrinterProfiles,
} from "../../../api/generated/endpoints/labels/labels";
import { useInvalidate } from "../../../api/invalidate";
import { ApiError, downloadFile } from "../../../api/mutator";
import { useToast } from "../../../app/toast";
import { useTranslation } from "../../../i18n";
import {
  readCalibreLibrary,
  type CalibreBook,
  type CalibreFailure,
  type CalibreReading,
} from "../../../lib/calibre";
import {
  readSidecar,
  type SidecarHighlight,
  type SidecarReading,
} from "../../../lib/koreaderSidecar";
import { MAX_SOURCE_LENGTH } from "../../../lib/luaTable";
import type { SqliteFailure } from "../../../lib/sqlite";
import {
  STORE_IDS,
  STORES,
  type StoreFailure,
  type StoreId,
  type StoreLibrary,
} from "../../../lib/stores";
import {
  writeBooks,
  type ImportFailureRow,
  type ImportOutcome,
  type ImportProgress,
} from "./importing";
import {
  storeToBookCreate,
  toBookCreate,
  type StoreBookFromSource,
} from "./types";
import {
  askWhoHolds,
  countLandings,
  HeldUnnamed,
  land,
  lookUpHolders,
  type Held,
  type HolderQuestion,
  type Landing,
  type LandingRequest,
} from "../../../lib/fileLanding";
import { EVERY_CARD_PLAN, EVERY_PATRON_SEARCH, locate } from "../../hooks";
import { pathSide, type RuleKey } from "./fees";

/**
 * What a two step import offers its card, over the two things that differ.
 *
 * **One declaration rather than two, because the contract is where these hooks
 * are identical.** `useLibraryImport` and `useMarcImport` wire different
 * generated mutations and take different confirm options; the eight members
 * here, and what each of them means, are the same in both. Written once, a hook
 * that drifts out of the family stops compiling. Written twice, or left
 * inferred, the only thing saying they are a family is a comment.
 *
 * Deliberately not a shared *hook*. The seam a runtime fold needs runs through
 * the React Query wiring, where each `onSuccess` closes over the state the
 * shared hook would have to own, and every shape that reaches it either calls a
 * hook through a callback or leaves half the body at the call site.
 */
export interface UseTwoStepImportResult<TPreview, TConfirmOptions> {
  /** What the file turned out to hold. Null until the preview lands. */
  preview: TPreview | null;
  /** What the write did. Null until it finishes. */
  result: ImportResultOut | null;
  /** Preview a picked file. Writes nothing. */
  choose: (chosen: File) => void;
  /** Write the previewed file. Does nothing when no file is chosen. */
  confirm: (options: TConfirmOptions) => void;
  isPreviewing: boolean;
  isImporting: boolean;
  /**
   * Whichever step failed, preview first.
   *
   * **`unknown`, and not because nobody looked.** The generated mutations behind
   * this family declare `TError = HTTPValidationError`, so the inferred type of
   * this member is `HTTPValidationError | null`, and that type is never true:
   * `api/mutator.ts` throws `ApiError` and `NetworkError`, both real `Error`
   * subclasses, and nothing in this tree ever constructs an
   * `HTTPValidationError`. Writing the generated type here would publish a
   * `detail` field that is `undefined` for every failure this app can produce.
   * Narrow with `classifyError` in `components/ErrorState.tsx`, which every card
   * already does.
   */
  error: unknown;
  /** Forget the file, the preview and the result. */
  reset: () => void;
}

/** A CSV import: every column is a guess, so both flags are offered. */
export type UseLibraryImportResult = UseTwoStepImportResult<
  ImportPreviewOut,
  { createMissing: boolean; applyTags: boolean }
>;

/** A MARC import, which writes no reading record, so there are no tags to apply. */
export type UseMarcImportResult = UseTwoStepImportResult<
  MarcPreviewOut,
  { createMissing: boolean }
>;

/**
 * Bringing a library across from another service.
 *
 * Two steps rather than one, and the first is the point: a column guessed
 * wrong is invisible until after the import, and after the import the fix is
 * finding and deleting a few hundred books. So the file is read and reported
 * on before anything is written.
 */
export function useLibraryImport(): UseLibraryImportResult {
  const invalidate = useInvalidate();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreviewOut | null>(null);
  const [result, setResult] = useState<ImportResultOut | null>(null);

  const previewing = usePreviewImport({
    mutation: { onSuccess: (data: ImportPreviewOut) => setPreview(data) },
  });

  const importing = useImportCsv({
    mutation: {
      onSuccess: (data: ImportResultOut) => {
        setResult(data);
        setPreview(null);
        setFile(null);
        // An import creates books, tags, authors and shelves, so every
        // catalogue view is now stale. Not the accounts or the settings: a
        // CSV import writes neither.
        invalidate.catalogue();
      },
    },
  });

  return {
    preview,
    result,

    // `mutate` for the same reason as above: the failure is surfaced through
    // `error`, not by rejecting a promise nobody is holding.
    choose: (chosen: File) => {
      setFile(chosen);
      setResult(null);
      importing.reset();
      previewing.mutate({ data: { file: chosen } });
    },

    confirm: (options: { createMissing: boolean; applyTags: boolean }) => {
      if (!file) return;
      importing.mutate({
        data: { file },
        params: {
          create_missing: options.createMissing,
          apply_tags: options.applyTags,
        },
      });
    },

    isPreviewing: previewing.isPending,
    isImporting: importing.isPending,
    error: previewing.error ?? importing.error,

    reset: () => {
      setFile(null);
      setPreview(null);
      setResult(null);
      previewing.reset();
      importing.reset();
    },
  };
}

/**
 * A repair a person presses, batched server side and resumed by a cursor.
 *
 * **The second family in this file, and the one nothing named.**
 * `useStoreIdentifierBackfill`'s docstring says it is "the same shape as
 * `useCoverBackfill` above, deliberately", which is a comment doing a type's
 * job: the two are identical but for the generated mutation and what its result
 * is. The cursor is deliberately **not** a member. It is how pressing again
 * makes progress and belongs to the hook; a caller that could read it is a
 * caller that could be handed it.
 */
export interface UseBackfillResult<TResult> {
  /** What the last run did. Null until one finishes. */
  result: TResult | null;
  /** Run the next batch, from wherever the last one stopped. */
  run: () => void;
  isRunning: boolean;
  /** `unknown` for the reason `UseTwoStepImportResult.error` gives above. */
  error: unknown;
}

/** Covers for books that arrived without one, mostly through a CSV import. */
export type UseCoverBackfillResult = UseBackfillResult<CoverBackfillOut>;

/** Fields for books a store import left holding an identifier and nothing else. */
export type UseStoreIdentifierBackfillResult =
  UseBackfillResult<IdentifierBackfillOut>;

/**
 * Fetching the covers of books that have none.
 *
 * This is the repair for a library that already exists. Storing covers as
 * books are added only ever helps books added afterwards, and the ones that
 * need it most arrived through a CSV import, which never resolved a cover.
 *
 * The run is bounded server side, so the result says how many are left and the
 * reader presses again. Deliberately not looped here: an automatic retry would
 * hammer two free public image services from a button nobody is watching.
 *
 * **The cursor is what lets pressing again make progress.** The server picks
 * its batch by book id, and a book it could not fix is still a candidate next
 * time, so without carrying `next_after_id` back the same unfixable hundred
 * would be retried for ever and the counter would never move. It comes back as
 * 0 at the end of the library, which starts the next press over and re-tries
 * the failures, since a service that was down may not be.
 */
export function useCoverBackfill(): UseCoverBackfillResult {
  const invalidate = useInvalidate();
  const [result, setResult] = useState<CoverBackfillOut | null>(null);
  const [cursor, setCursor] = useState(0);

  const backfill = useBackfillCovers({
    mutation: {
      onSuccess: (data: CoverBackfillOut) => {
        setResult(data);
        setCursor(data.next_after_id);
        // A run rewrites `cover_url` on up to a hundred books at once, and
        // every list and detail view renders it. Covers themselves are `<img>`
        // elements rather than queries, so what goes stale is the catalogue.
        invalidate.catalogue();
      },
    },
  });

  return {
    result,
    // `mutate`, not `mutateAsync`: the failure is reported through `error`.
    run: () => backfill.mutate({ params: { after_id: cursor } }),
    isRunning: backfill.isPending,
    error: backfill.error,
  };
}

/**
 * Filling in books a store import left with an identifier and nothing else.
 *
 * The same shape as `useCoverBackfill` above, deliberately: batched server
 * side, resumed by a cursor, pressed again by a person. Read that hook's
 * comment for why the cursor is load bearing; the reason is identical and the
 * consequence is sharper here, since a book re-fetched for nothing costs a
 * metered request rather than a free one.
 *
 * **Not looped automatically**, for the same reason and one more: this spends
 * a Google Books quota this household pays for, so every request has to be one
 * somebody asked for.
 */
export function useStoreIdentifierBackfill(): UseStoreIdentifierBackfillResult {
  const invalidate = useInvalidate();
  const [result, setResult] = useState<IdentifierBackfillOut | null>(null);
  const [cursor, setCursor] = useState(0);

  const backfill = useBackfillFromIdentifiers({
    mutation: {
      onSuccess: (data: IdentifierBackfillOut) => {
        setResult(data);
        setCursor(data.next_after_id);
        // A run rewrites up to fifty books' scalar fields at once, which is
        // what every list and detail view renders.
        invalidate.catalogue();
      },
    },
  });

  return {
    result,
    // `mutate`, not `mutateAsync`: the failure is reported through `error`.
    run: () => backfill.mutate({ params: { after_id: cursor } }),
    isRunning: backfill.isPending,
    error: backfill.error,
  };
}
/**
 * What one rename reports back, so the edit row can stay open on a refusal.
 *
 * `mutate` with per-call callbacks rather than `mutateAsync`, which is the
 * choice `BookDetail`'s `SaveCallbacks` already makes and for the same reason:
 * the house rule against the latter is that it rejects and leaves an unhandled
 * rejection on every failure, and these are handled by react-query rather than
 * by a caller remembering to catch.
 *
 * **It carries the error where that one does not**, and the difference is
 * where the sentence is rendered. The book panel prints a refusal from the
 * hook's section level `error`; a rename is refused for one row out of up to
 * twenty five, so the sentence has to reach that row.
 */
export interface RenameCallbacks {
  onSuccess: () => void;
  onError: (error: unknown) => void;
}

export interface UseCustomFieldsResult {
  fields: CustomFieldOut[];
  define: (name: string, kind: CustomFieldKind) => void;
  rename: (fieldId: number, name: string, callbacks: RenameCallbacks) => void;
  remove: (fieldId: number) => void;
  isBusy: boolean;
  error: unknown;
}

/**
 * The path of one book's custom field values, as a pattern.
 *
 * A pattern rather than a key because the book id is **inside the path**, so
 * there is no prefix a key filter could match and no id to hand here anyway: a
 * rename changes the label every book draws and a delete removes rows from
 * every book. Same shape and same reason as `BOOK_RECORD` in
 * `api/invalidate.ts`.
 *
 * Deliberately not part of the `catalogue()` vocabulary there: these rows are
 * not derived from the books table, they change only when written, and
 * `tests/api/invalidate.test.ts` is where that classification is recorded.
 */
const BOOK_CUSTOM_FIELDS = /^\/api\/books\/\d+\/custom-fields$/;

/**
 * Any one book's headings a harvest suggested, by path, as `BOOK_CUSTOM_FIELDS`
 * is: a harvest raises them on books it does not name to this tab, and like
 * the values they are outside `catalogue()`.
 */
const BOOK_PENDING_HEADINGS = /^\/api\/books\/\d+\/pending-headings$/;

/** Drop one child list of every book, matched by its path. */
function dropOnEveryBook(queryClient: QueryClient, path: RegExp) {
  void queryClient.invalidateQueries({
    predicate: (query) => {
      const key = query.queryKey[0];
      return typeof key === "string" && path.test(key);
    },
  });
}

/**
 * The library's own field definitions.
 *
 * Every write drops the list and every book's values with it: a renamed field
 * is the label a book draws, and a deleted one takes its values off every
 * book, so leaving those cached would show a name nobody uses any more.
 */
export function useCustomFields(): UseCustomFieldsResult {
  const queryClient = useQueryClient();
  const fields = useListCustomFields();

  const mutation = {
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: getListCustomFieldsQueryKey(),
      });
      dropOnEveryBook(queryClient, BOOK_CUSTOM_FIELDS);
    },
  };

  const define = useDefineCustomField({ mutation });
  const rename = useRenameCustomField({ mutation });
  const remove = useDeleteCustomField({ mutation });

  return {
    fields: fields.data ?? [],
    define: (name, kind) => define.mutate({ data: { name, kind } }),
    // Per-call callbacks beside the hook level ones, which react-query runs
    // as well rather than instead, so the invalidation above still happens on
    // a rename.
    rename: (fieldId, name, callbacks) =>
      rename.mutate(
        { fieldId, data: { name } },
        { onSuccess: () => callbacks.onSuccess(), onError: callbacks.onError },
      ),
    remove: (fieldId) => remove.mutate({ fieldId }),
    isBusy: define.isPending || rename.isPending || remove.isPending,
    // **`rename.error` is deliberately not folded in.** A refused rename is
    // rendered beside the row it was typed in, from the error this hook hands
    // that row; folding it here as well would print the server's sentence
    // twice, once of them at the top of a section holding every other field.
    error: fields.error ?? define.error ?? remove.error,
  };
}

export interface UsePatronFieldDefinitionsResult {
  fields: PatronFieldOut[];
  define: (name: string) => void;
  rename: (fieldId: number, name: string, callbacks: RenameCallbacks) => void;
  remove: (fieldId: number) => void;
  isBusy: boolean;
  error: unknown;
}

/** One patron's own record, by path: it carries every field's name and value. */
const ONE_PATRON = /^\/api\/patrons\/\d+$/;

/**
 * The fields an admin defines for every patron's record (ticket 880).
 *
 * Every write drops the list, every patron search and every patron's own
 * record: each row draws a value under its field's name, so a renamed or
 * deleted field left cached would show a label that no longer exists.
 * `enabled` is whether this account is an admin; the routes refuse anybody else.
 */
export function usePatronFieldDefinitions(
  enabled: boolean,
): UsePatronFieldDefinitionsResult {
  const queryClient = useQueryClient();
  const fields = useListPatronFields({ query: { enabled, retry: false } });

  const mutation = {
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: getListPatronFieldsQueryKey(),
      });
      void queryClient.invalidateQueries(EVERY_PATRON_SEARCH);
      void queryClient.invalidateQueries({
        predicate: ({ queryKey }) =>
          typeof queryKey[0] === "string" && ONE_PATRON.test(queryKey[0]),
      });
    },
  };

  const define = useCreatePatronField({ mutation });
  const rename = useRenamePatronField({ mutation });
  const remove = useDeletePatronField({ mutation });

  return {
    fields: fields.data ?? [],
    define: (name) => define.mutate({ data: { name } }),
    rename: (fieldId, name, callbacks) =>
      rename.mutate(
        { fieldId, data: { name } },
        { onSuccess: () => callbacks.onSuccess(), onError: callbacks.onError },
      ),
    remove: (fieldId) => remove.mutate({ fieldId }),
    isBusy: define.isPending || rename.isPending || remove.isPending,
    // The rename's error is the row's, as in `useCustomFields`.
    error: fields.error ?? define.error ?? remove.error,
  };
}

/**
 * Taking a catalogue across from another library.
 *
 * The same two steps as `useLibraryImport` and for a sharper reason. A CSV
 * preview exists so a column guessed wrong can be corrected; MARC has no
 * columns to guess, so what the preview answers instead is "will this double
 * my catalogue". `already_held` is that answer, and it has to be visible
 * before the write rather than in the result afterwards.
 *
 * A separate hook rather than a mode on the one above, because the two write
 * different things: a CSV import writes the member's reading record and a MARC
 * import writes none at all. Sharing the state would mean one `result` object
 * whose `statuses_updated` means something on one path and nothing on the
 * other.
 */
export function useMarcImport(): UseMarcImportResult {
  const invalidate = useInvalidate();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<MarcPreviewOut | null>(null);
  const [result, setResult] = useState<ImportResultOut | null>(null);

  const previewing = usePreviewMarc({
    mutation: { onSuccess: (data: MarcPreviewOut) => setPreview(data) },
  });

  const importing = useImportMarc({
    mutation: {
      onSuccess: (data: ImportResultOut) => {
        setResult(data);
        setPreview(null);
        setFile(null);
        // Books, authors and classifications, so every catalogue view is
        // stale. Not the accounts or the settings: a MARC import writes
        // neither, and it writes no reading record either.
        invalidate.catalogue();
      },
    },
  });

  return {
    preview,
    result,

    // `mutate`, not `mutateAsync`: the failure is surfaced through `error`
    // rather than by rejecting a promise nobody is holding.
    choose: (chosen: File) => {
      setFile(chosen);
      setResult(null);
      importing.reset();
      previewing.mutate({ data: { file: chosen } });
    },

    confirm: (options: { createMissing: boolean }) => {
      if (!file) return;
      importing.mutate({
        data: { file },
        params: { create_missing: options.createMissing },
      });
    },

    isPreviewing: previewing.isPending,
    isImporting: importing.isPending,
    error: previewing.error ?? importing.error,

    reset: () => {
      setFile(null);
      setPreview(null);
      setResult(null);
      previewing.reset();
      importing.reset();
    },
  };
}

/** What the harvest card is offered: `UseTwoStepImportResult`'s shape over a repository. */
export interface UseHarvestImportResult {
  /** What a run over the repository read. Null until the preview lands. */
  preview: HarvestPreviewOut | null;
  /** What the harvest wrote. Null until it finishes. */
  result: HarvestResultOut | null;
  /** Read the repository, or only the named set of it. Writes nothing. */
  read: (setSpec: string) => void;
  /**
   * The last run of the repository, while it was cut short and may be carried
   * on from. Null otherwise, and while the switch is off.
   */
  resumable: ResumableHarvestOut | null;
  /** Read on from where `resumable` stopped, in its set. Writes nothing. */
  carryOn: () => void;
  /** Harvest what the preview read. Does nothing before a preview. */
  confirm: () => void;
  isPreviewing: boolean;
  isImporting: boolean;
  /**
   * What the read was refused with, apart from the apply's refusal: the two
   * steps answer 409 for different reasons, and the card words them apart.
   */
  readError: unknown;
  harvestError: unknown;
  /** Forget the preview, the result and the set. */
  reset: () => void;
}

/**
 * One read of the repository: the address and set it asked, the truncated run
 * it carries on from if any, and its answer.
 */
interface HarvestRead {
  repository: string | null;
  setSpec: string | undefined;
  continues: number | undefined;
  preview: HarvestPreviewOut | null;
}

/**
 * Harvesting the configured OAI-PMH repository into the catalogue.
 *
 * The MARC import's two steps over a repository rather than a file. **The
 * apply harvests the set the preview read**, held here, and not whatever the
 * field holds by then: a set typed after the preview would write records
 * nobody saw counted. The apply reads the repository again, so its counts may
 * differ from the preview's when the repository changed in between.
 *
 * **A preview answers for the repository it read, and for no other.**
 * `repository` is the stored address as this tab's settings hold it, null
 * while the switch is off: any change to it discards the read and the
 * result, and a preview that lands after the change is dropped. An address
 * saved in another tab never reaches this tab's settings, and the preview
 * route does not say which address it read, so the apply names the address
 * this tab held when it read and the server refuses it with
 * `repository_changed` when another is stored, whether that one was saved
 * before the read or after it; that refusal drops the read and asks the
 * settings again.
 *
 * **A run cut short may be carried on from**, as a new run starting where it
 * stopped: `resumable` is the server's answer to which run that is, asked
 * again after every apply and every refusal, since either may have changed it
 * (a run made in another tab is refused as `not_resumable`).
 */
export function useHarvestImport(
  repository: string | null,
): UseHarvestImportResult {
  const invalidate = useInvalidate();
  const queryClient = useQueryClient();
  const [held, setHeld] = useState<HarvestRead | null>(null);
  const [result, setResult] = useState<HarvestResultOut | null>(null);
  const [seen, setSeen] = useState(repository);

  // Adjusted while rendering, as React's "storing information from previous
  // renders" does, so no render ever offers the old read under a new address.
  // Keyed on the address and not on the read, so a result that landed after
  // one change is cleared by the next.
  if (seen !== repository) {
    setSeen(repository);
    setHeld(null);
    setResult(null);
  }

  const resumable = useResumableHarvest({
    query: { enabled: repository !== null },
  });
  const askResumableAgain = () =>
    void queryClient.invalidateQueries({
      queryKey: getResumableHarvestQueryKey(),
    });

  const previewing = usePreviewHarvest({
    mutation: { onError: askResumableAgain },
  });
  const harvesting = useApplyHarvest({
    mutation: {
      onSettled: askResumableAgain,
      onSuccess: (data: HarvestResultOut) => {
        setResult(data);
        setHeld(spent);
        // A harvest writes Books and authors, no reading record and no
        // setting. Its headings wait as suggestions, which no catalogue
        // write moves, so every book's list of them is dropped here.
        invalidate.catalogue();
        dropOnEveryBook(queryClient, BOOK_PENDING_HEADINGS);
      },
      onError: (error: unknown) => {
        if (!isRepositoryChanged(error)) return;
        setHeld(null);
        void queryClient.invalidateQueries({
          queryKey: getGetSettingsQueryKey(),
        });
      },
    },
  });

  const ask = (asked: HarvestRead) => {
    setHeld(asked);
    setResult(null);
    harvesting.reset();
    previewing.mutate(
      { params: paramsOf(asked) },
      {
        // Kept only while this read is still the one held: a reset or a
        // changed address since has replaced it.
        onSuccess: (data: HarvestPreviewOut) =>
          setHeld((now) => landed(now, asked, data)),
      },
    );
  };
  const offered = repository === null ? null : (resumable.data ?? null);

  return {
    preview: previewOf(held),
    result,
    resumable: offered,

    read: (typed: string) => ask(readOf(repository, typed)),

    carryOn: () => {
      if (offered !== null) ask(continuationOf(repository, offered));
    },

    confirm: () => {
      const params = applyParamsOf(held);
      if (params !== undefined) harvesting.mutate({ params });
    },

    isPreviewing: previewing.isPending,
    isImporting: harvesting.isPending,
    readError: held === null ? null : previewing.error,
    // Not gated on the read: an apply refused after the address changed
    // still harvested nothing, and saying so is true under any address.
    harvestError: harvesting.error,

    reset: () => {
      setHeld(null);
      setResult(null);
      previewing.reset();
      harvesting.reset();
    },
  };
}

/** The read of `typed` under `repository`, a blank set being no set. */
function readOf(repository: string | null, typed: string): HarvestRead {
  const trimmed = typed.trim();
  return {
    repository,
    setSpec: trimmed === "" ? undefined : trimmed,
    continues: undefined,
    preview: null,
  };
}

/**
 * The read carrying on from `run`. No set of its own: the server reads the
 * set the run read, and refuses one named beside it.
 */
function continuationOf(
  repository: string | null,
  run: ResumableHarvestOut,
): HarvestRead {
  return {
    repository,
    setSpec: undefined,
    continues: run.harvest_id,
    preview: null,
  };
}

/** `asked` with its answer, unless another read has replaced it since. */
function landed(
  now: HarvestRead | null,
  asked: HarvestRead,
  data: HarvestPreviewOut,
): HarvestRead | null {
  return now === asked ? { ...asked, preview: data } : now;
}

/** The read after its harvest: the preview is spent, the set kept. */
function spent(now: HarvestRead | null): HarvestRead | null {
  return now && { ...now, preview: null };
}

function previewOf(held: HarvestRead | null): HarvestPreviewOut | null {
  return held?.preview ?? null;
}

/**
 * What the apply asks for, or nothing before a preview: the address this tab
 * held when it read and the set it read, so the server can refuse a harvest
 * of another address.
 */
function applyParamsOf(
  held: HarvestRead | null,
): { repository: string; set_spec?: string; continues?: number } | undefined {
  if (held?.preview == null || held.repository === null) return undefined;
  return { repository: held.repository, ...paramsOf(held) };
}

/** The apply's refusal for an address stored since this tab read it. */
function isRepositoryChanged(error: unknown): boolean {
  return error instanceof ApiError && error.code === "repository_changed";
}

/**
 * What a read asks beside the address: no `set_spec` at all for the whole
 * repository, rather than an empty one, and `continues` only on a
 * continuation.
 */
function paramsOf(read: HarvestRead): {
  set_spec?: string;
  continues?: number;
} {
  return {
    ...(read.setSpec === undefined ? {} : { set_spec: read.setSpec }),
    ...(read.continues === undefined ? {} : { continues: read.continues }),
  };
}

/**
 * The three names the Calibre card spells, over the shared shapes.
 *
 * Aliases rather than a rename: what the loop does is one thing for every
 * import on this page, and what this card calls it is the card's own
 * vocabulary. `./importing` is the one home of the behaviour.
 */
export type CalibreProgress = ImportProgress;
export type CalibreFailureRow = ImportFailureRow;

/**
 * What the Calibre write did, which is the shared outcome and three counts
 * only a library with files can produce.
 *
 * `added` is books made. `already` is books whose files a Book the member can
 * see already held, so nothing was added and where the files are was
 * recorded there. `otherFormat` is books carrying files that only a Book of
 * another kind holds, by a file or by the ISBN: the landing rule refuses the
 * files there, and this card has no press to add the book as its own copy, so
 * it adds neither. `unreferenced` is books
 * added whose files were not all recorded. `atCeiling` is books already held
 * whose files the server refused past its per book ceiling: not added, and
 * not every file recorded. `filesLeft` is files of the books added or
 * already held that another Book holds the location of, so they were left
 * there.
 */
export interface CalibreResult extends ImportOutcome {
  readonly already: number;
  readonly otherFormat: number;
  readonly unreferenced: number;
  readonly atCeiling: number;
  readonly filesLeft: number;
}

/** One row of the sample the preview shows, so a wrong reading is visible. */
export interface CalibrePreviewRow {
  readonly title: string;
  readonly author: string | null;
  readonly isbn: string | null;
}

/**
 * What the library turned out to hold, before anything is written.
 *
 * **The counts are the reason this screen exists.** A Calibre import is the
 * expensive route and it was chosen for the identifiers, so the number of books
 * carrying one is the fact that says whether it paid: a library reporting zero
 * ISBNs is a library that should have arrived through the feed.
 */
export interface CalibrePreview {
  readonly total: number;
  /** Books with a title, which is the one field the API requires. */
  readonly importable: number;
  readonly withIsbn: number;
  readonly withSeries: number;
  readonly withFile: number;
  /** Books whose files the picked folder holds, so where they are is recorded. */
  readonly located: number;
  /** Books that had a `metadata.opf` beside them and were checked against it. */
  readonly crossChecked: number;
  /** Fields the files supplied where the database had none. */
  readonly filled: number;
  /** Fields both carried, differently. The database kept its own. */
  readonly disagreed: number;
  readonly rows: readonly CalibrePreviewRow[];
}

/** Every way the pick can fail before there is a library to look at. */
export type CalibreIntakeFailure = CalibreFailure | SqliteFailure;

/** How many rows the preview samples. The same five the CSV preview shows. */
const PREVIEW_ROWS = 5;

/**
 * The Calibre card.
 *
 * Two picks and the second is optional, which is the shape the extra members
 * are: `crossCheck` is the second pick and `failure` is what a file turned out
 * not to be.
 *
 * **Flat, and not sharing a declared base with `UseStoreImportResult`.** The two
 * hooks both drive `importing.ts::writeBooks`, so seven of their members coincide
 * in type, and a base over those seven was written here and then removed. Three
 * of the seven do not mean the same thing in the two hooks: `progress` here is
 * also written by the cross check pass and not only by the write loop, `confirm`
 * here refuses an empty library where the store card's runs and reports a result
 * over nothing, and `isReading` is state here and derived there. What the base
 * would have protected, that both spell `result` as `ImportOutcome`, is already
 * pinned by `writeBooks`'s own return type. So the base bought a second
 * enforcement of a settled rule at the price of two docstrings that were false
 * of one member each, and it would have stood in the way of the resumption this
 * file already defers.
 */
export interface UseCalibreImportResult {
  /** What the write did. Null until it finishes. */
  result: CalibreResult | null;
  /**
   * What the index turned out to hold.
   *
   * Null before a pick, and after a write **that was not stopped**: a member who
   * stops keeps the preview, so that pressing Import again does not mean picking
   * the file a second time.
   */
  preview: CalibrePreview | null;
  /** How far through the read, the cross check, or the write. Null when idle. */
  progress: ImportProgress | null;
  /** Reading or cross checking a picked file, both entirely in the browser. */
  isReading: boolean;
  isImporting: boolean;
  /**
   * The file was read and was not a Calibre library, with the reason.
   *
   * Separate from `error` below, and the split is the point: this is an answer
   * about a file a member picked, and a reader returns it rather than throwing.
   */
  failure: CalibreIntakeFailure | null;
  /**
   * Something threw.
   *
   * **`unknown` rather than a type, and here that is the honest one**, unlike
   * the two step family above whose `error` comes from a generated mutation with
   * a declared shape. This one is whatever reached a `catch`, so a reader bug, a
   * file that went away, and a WebAssembly engine that would not compile all
   * arrive through it.
   */
  error: unknown;
  /** Read a picked database file. Writes nothing. */
  choose: (file: File) => void;
  /**
   * The optional second pick, the library folder: the `metadata.opf` beside
   * each book, and each book's own files.
   */
  crossCheck: (files: readonly File[]) => void;
  /** Write what was read. Does nothing with no library read, or mid write. */
  confirm: () => void;
  /** Stop the write loop between requests. What it wrote stays written. */
  stop: () => void;
  reset: () => void;
}

/** The preview's counts and sample over the books read so far. */
function summariseCalibre(
  read: readonly CalibreBook[],
  locatedBooks: number,
  crossChecked: number,
  filled: number,
  disagreed: number,
): CalibrePreview {
  return {
    total: read.length,
    importable: read.filter((book) => toBookCreate(book) !== null).length,
    withIsbn: read.filter((book) => book.isbn !== null).length,
    withSeries: read.filter((book) => book.seriesName !== null).length,
    withFile: read.filter((book) => book.files.length > 0).length,
    located: locatedBooks,
    crossChecked,
    filled,
    disagreed,
    rows: read.slice(0, PREVIEW_ROWS).map((book) => ({
      title: book.title ?? "",
      author: book.authors[0] ?? null,
      isbn: book.isbn,
    })),
  };
}

/**
 * Open a picked database file and read it as a Calibre library.
 *
 * **The engine is imported here rather than at the top of the module**, so a
 * session that never opens this card never downloads a third of a megabyte of
 * WebAssembly. It is resolved once per pick; the module graph is cached after
 * the first await. The reader of its tables is static: this page's types
 * import it already, so an `import()` here would move nothing.
 */
async function openCalibreLibrary(
  file: File,
): Promise<CalibreReading | { readonly ok: false; failure: SqliteFailure }> {
  const { openSqliteFile } = await import("../../../lib/sqlite");
  const opened = await openSqliteFile(file);
  if (!opened.ok) return opened;
  try {
    return readCalibreLibrary(opened.database);
  } finally {
    // Always, a library that failed to read included: the engine holds the
    // whole file in WebAssembly memory until it is told not to.
    opened.database.close();
  }
}

/**
 * Each book's files as references, by Calibre id, leaving out a book none of
 * whose files could be located.
 */
async function locateEachBook(
  held: ReadonlyMap<number, readonly File[]>,
): Promise<Map<number, DigitalReferenceIn[]>> {
  const references = new Map<number, DigitalReferenceIn[]>();
  await Promise.all(
    [...held].map(async ([id, files]) => {
      const found = await Promise.all(files.map(locate));
      const usable = found.filter((one) => one !== undefined);
      if (usable.length > 0) references.set(id, usable);
    }),
  );
  return references;
}

/** Where one importable Calibre book's files are, keyed for the holder lookup. */
interface CalibreFiles {
  readonly key: string;
  readonly references: readonly DigitalReferenceIn[];
}

/**
 * The books a write sends, each book's files keyed by its body, which is what
 * the shared loop hands back, and the holder lookup's question for each book
 * with files.
 */
function calibreBatch(
  books: readonly CalibreBook[],
  located: ReadonlyMap<number, readonly DigitalReferenceIn[]>,
): {
  readonly bodies: BookCreate[];
  readonly filesOf: ReadonlyMap<BookCreate, CalibreFiles>;
  readonly questions: HolderQuestion[];
} {
  const filesOf = new Map<BookCreate, CalibreFiles>();
  const bodies: BookCreate[] = [];
  for (const book of books) {
    const body = toBookCreate(book);
    if (body === null) continue;
    bodies.push(body);
    const references = located.get(book.id);
    if (references !== undefined) {
      filesOf.set(body, { key: String(book.id), references });
    }
  }
  const questions: HolderQuestion[] = [...filesOf].map(
    ([body, { key, references }]) => ({
      key,
      references,
      format: body.format ?? "",
    }),
  );
  return { bodies, filesOf, questions };
}

/**
 * What `land` is asked for one book. A book with no located files was never
 * asked about, so its holder is `undefined`, which `land` adds.
 */
function calibreLandingRequest(
  body: BookCreate,
  files: CalibreFiles | undefined,
  held: ReadonlyMap<string, Held | null>,
): LandingRequest<BookCreate> {
  return {
    body,
    references: files?.references ?? [],
    format: body.format ?? "",
    held: files === undefined ? undefined : held.get(files.key),
    // A Calibre record's identifiers are the library's own fields, never read
    // out of a file's name.
    identifierWasRead: true,
  };
}

/**
 * What a landing makes of the row on the Calibre card: a count for each
 * outcome but three. A tie, the trash refusal and a failure are thrown, so the
 * loop lists the book: a failure with the status the server answered, a tie as
 * `HeldUnnamed`, and the trash refusal as itself, each of the last two with its
 * own sentence.
 *
 * **A book of another format is counted, not offered**: this card has no press
 * for the copy the scan page offers.
 */
function throwUnlessLanded(landing: Landing): void {
  switch (landing.kind) {
    case "tie":
      throw new HeldUnnamed();
    case "in-trash":
    case "failed":
      // Rethrown as the server answered, so `writeBooks` lists the row with
      // its status, and the trash refusal as in the trash.
      throw landing.thrown;
    default:
      // A kind added to `Landing` and not named in `Landed` is a compile error
      // here rather than a book silently counted as written.
      landing.kind satisfies Landed;
  }
}

/**
 * The `Landing` kinds that put the book on the shelf. Each must still be a
 * kind of `Landing`, so one removed from it is a compile error here.
 */
type Landed = KindOf<
  Landing,
  "added" | "added-unreferenced" | "on-holder" | "other-format" | "at-ceiling"
>;
type KindOf<Union extends { kind: string }, Kind extends Union["kind"]> = Kind;

/**
 * One of the Calibre card's two reads, under the reading flag: the error
 * cleared before it, set to whatever it throws, and the flag down after it
 * whichever way it ends.
 */
async function whileReading(
  setIsReading: (reading: boolean) => void,
  setError: (error: unknown) => void,
  step: () => Promise<void>,
): Promise<void> {
  setIsReading(true);
  setError(null);
  try {
    await step();
  } catch (thrown) {
    setError(thrown);
  } finally {
    setIsReading(false);
  }
}

/**
 * Bringing a Calibre library across, by the route that holds no lock on it.
 *
 * **The safety rule is the shape of this hook.** The household's library has
 * exactly one writer by design, and the member hands over a file the browser
 * cannot write back to: nothing here opens a library, takes a lock, or knows
 * where one is. `lib/sqlite.ts` carries the full statement at the site that
 * would have to break it.
 *
 * Two picks and the second is optional. The database is the primary route and
 * carries the identifiers this route was chosen for. The second is the library
 * folder: its `metadata.opf` files fill what the database left empty, and each
 * book's own files are recorded on the book as references, with KOReader's
 * fingerprint, which is how the household's files come to be found again.
 * **They are two picks rather than one folder** because a directory picker
 * hands the browser every book file, which is a large grant to ask for on a
 * step not every import needs. The scan page takes the other shape: a folder
 * holding `metadata.db` at its root is read as a library in one pick.
 *
 * **A file already in the library is recognised before anything is added**,
 * by the lookup the scan page asks (`lib/fileLanding.askWhoHolds`): a book whose
 * file a Book the member can see holds is a sighting there, not a second Book,
 * and the landing rule decides whether the file may land on it.
 *
 * Nothing is written until `confirm`, for `useLibraryImport`'s reason: a library
 * read wrong is invisible until afterwards, and afterwards the fix is finding
 * and deleting nine hundred books.
 */
export function useCalibreImport(): UseCalibreImportResult {
  const invalidate = useInvalidate();
  const scanAdd = useScanAdd();

  const reportReference = useReportDigitalReference();

  const [books, setBooks] = useState<readonly CalibreBook[] | null>(null);
  // Where each book's files are, by Calibre id, taken while the folder's
  // `File`s are in hand: the fingerprint cannot be read after the pick.
  const [located, setLocated] = useState<
    ReadonlyMap<number, readonly DigitalReferenceIn[]>
  >(new Map());
  const [preview, setPreview] = useState<CalibrePreview | null>(null);
  const [failure, setFailure] = useState<CalibreIntakeFailure | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [progress, setProgress] = useState<CalibreProgress | null>(null);
  const [isReading, setIsReading] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [result, setResult] = useState<CalibreResult | null>(null);
  // A ref rather than state: the loop below reads it between requests, and a
  // state value captured when the loop started would say `false` for ever.
  const stopped = useRef(false);

  /** Read the index, and report what it turned out to be. */
  async function read(file: File) {
    setFailure(null);
    setResult(null);
    setBooks(null);
    setLocated(new Map());
    setPreview(null);
    await whileReading(setIsReading, setError, async () => {
      const reading = await openCalibreLibrary(file);
      if (!reading.ok) {
        setFailure(reading.failure);
        return;
      }
      setBooks(reading.books);
      setPreview(summariseCalibre(reading.books, 0, 0, 0, 0));
    });
  }

  /**
   * Read the library folder: the `metadata.opf` beside each book, and where
   * each book's own files are.
   *
   * `lib/calibreFolder.ts` does both, the same way for the scan page's door.
   * **The fingerprints are read here, while the `File`s are in hand**: twelve
   * small slices a file, together, and a file whose slices cannot be read
   * keeps its location without one.
   */
  async function check(files: readonly File[]) {
    if (books === null) return;
    await whileReading(setIsReading, setError, async () => {
      try {
        const { crossCheckFolder, filesOfEachBook } =
          await import("../../../lib/calibreFolder");
        const merged = await crossCheckFolder(books, files, (done, total) =>
          setProgress({ done, total }),
        );
        const references = await locateEachBook(
          filesOfEachBook(merged.books, files),
        );

        setBooks(merged.books);
        setLocated(references);
        setPreview(
          summariseCalibre(
            merged.books,
            references.size,
            merged.crossChecked,
            merged.filled,
            merged.disagreed,
          ),
        );
      } finally {
        setProgress(null);
      }
    });
  }

  /**
   * Write them, through the loop every import on this page shares, and say
   * where each book's files are.
   */
  async function confirm() {
    if (books === null || isImporting) return;
    stopped.current = false;
    setIsImporting(true);
    setResult(null);

    const { bodies, filesOf, questions } = calibreBatch(books, located);
    // **Asked once for the batch, before anything is added**, so a library
    // imported twice adds nothing twice, whatever its books carry. Every file
    // of a book is asked about, in the same batched requests.
    const held: ReadonlyMap<string, Held | null> = await askWhoHolds(
      questions,
      (files) => findFileHolders({ files }),
    );
    const landings: Landing[] = [];

    /**
     * One book, landed by `lib/fileLanding.land`, and what that makes of it
     * on this card: `throwUnlessLanded` says which outcomes the loop lists.
     */
    async function addOne(body: BookCreate) {
      const landing = await land(
        calibreLandingRequest(body, filesOf.get(body), held),
        {
          create: (data) => scanAdd.mutateAsync({ data }),
          report: (bookId, data) =>
            reportReference.mutateAsync({ bookId, data }),
          copiesOf: listCopies,
        },
      );
      landings.push(landing);
      throwUnlessLanded(landing);
    }

    const outcome = await writeBooks(bodies, {
      post: addOne,
      onProgress: setProgress,
      stopped: () => stopped.current,
    });

    // Once for the batch rather than once a book: nine hundred invalidations
    // would refetch every catalogue view nine hundred times.
    invalidate.catalogue();
    setProgress(null);
    setIsImporting(false);
    const { added, already, otherFormat, unreferenced, atCeiling, filesLeft } =
      countLandings(landings);
    setResult({
      ...outcome,
      // From the landings rather than the shared loop, which counts every
      // book that did not throw, a book already in the library among them.
      added,
      already,
      otherFormat,
      unreferenced,
      atCeiling,
      filesLeft,
    });
    if (!outcome.stopped) {
      setBooks(null);
      setLocated(new Map());
      setPreview(null);
    }
  }

  return {
    preview,
    result,
    failure,
    error,
    progress,
    isReading,
    isImporting,
    choose: (file: File) => void read(file),
    crossCheck: (files: readonly File[]) => void check(files),
    confirm: () => void confirm(),
    stop: () => {
      stopped.current = true;
    },
    reset: () => {
      stopped.current = false;
      setBooks(null);
      setLocated(new Map());
      setPreview(null);
      setResult(null);
      setFailure(null);
      setError(null);
      setProgress(null);
    },
  };
}

/**
 * What one picked source is doing, or turned out to be.
 *
 * **Four states and not three**, and the fourth is the one this rule is for. A
 * reader answers a `StoreFailure` for everything a file can contain, so `error`
 * is a bug in a reader rather than a bad file; without it such a bug would have
 * to reject out of the read and take every other source with it, which is
 * exactly the failure "one skipped source, never a broken import" names.
 */
export type StoreSource =
  | { readonly status: "reading"; readonly fileName: string }
  | {
      readonly status: "read";
      readonly fileName: string;
      readonly library: StoreLibrary;
    }
  | {
      readonly status: "failed";
      readonly fileName: string;
      readonly failure: StoreFailure;
    }
  | {
      readonly status: "error";
      readonly fileName: string;
      readonly error: unknown;
    };

/**
 * The sources this member has picked, by store.
 *
 * `Partial` because most stores are not picked, `fileReaders.READERS`'s reason:
 * a total map would need an entry per store meaning "not chosen", which reads
 * as though the absent ones were an oversight.
 */
export type StoreSources = Partial<Record<StoreId, StoreSource>>;

/**
 * What the picked sources hold together, before anything is written.
 *
 * **Two numbers, and they are the two the confirm button asks for**: how many
 * books arrived and how many of them can be written. What each source held on
 * its own, including what it skipped and what it refused, is on that source's
 * own row, which is where a member reads which device a number came from. An
 * aggregate of those here would be a second home for a fact with no screen.
 */
export interface StorePreview {
  readonly total: number;
  /** Books with a title, which is the one field the API requires. */
  readonly importable: number;
}

/**
 * The store card.
 *
 * **Its failures are per source and there is no top level `error`.** One
 * store's file that has moved, or that a firmware update changed, costs that one
 * source, so what went wrong is a property of the row it went wrong on:
 * `StoreSource` carries all four states, the reader bug case included, and says
 * why that fourth one exists.
 *
 * Flat rather than sharing a base with `UseCalibreImportResult`, whose docstring
 * carries the reason.
 */
export interface UseStoreImportResult {
  /** What each picked store is doing, or turned out to be. */
  sources: StoreSources;
  /** What the sources that read hold together. Null while none has. */
  preview: StorePreview | null;
  /** How far through the write loop. Null when it is not running. */
  progress: ImportProgress | null;
  /** What the write did. Null until it finishes. */
  result: ImportOutcome | null;
  /** Any source is still reading. Derived from `sources`, not held. */
  isReading: boolean;
  isImporting: boolean;
  /** Read a file picked for one store. Every other source is untouched. */
  choose: (id: StoreId, file: File) => void;
  /**
   * Write every book that read.
   *
   * **Guarded only against a write already running.** With nothing read it still
   * runs, and reports a result over zero books rather than refusing; the card
   * decides whether to offer the button.
   */
  confirm: () => void;
  /** Stop the write loop between requests. What it wrote stays written. */
  stop: () => void;
  reset: () => void;
}

/**
 * Open one picked file with its store's reader, as the state its row shows.
 * Only `error` comes from a throw.
 */
async function readStore(id: StoreId, file: File): Promise<StoreSource> {
  try {
    const reading = await STORES[id].open(file);
    return reading.ok
      ? { status: "read", fileName: file.name, library: reading.library }
      : { status: "failed", fileName: file.name, failure: reading.failure };
  } catch (thrown) {
    // A reader answers rather than throws, so reaching here is a bug in one.
    // It still costs one source: see `StoreSource`.
    return { status: "error", fileName: file.name, error: thrown };
  }
}

/** Every book that read, in the order the stores are offered. */
function storeBooksOf(sources: StoreSources): readonly StoreBookFromSource[] {
  return STORE_IDS.flatMap((id) => {
    const source = sources[id];
    if (source?.status !== "read") return [];
    // **Paired with its source's ownership claim rather than flattened away.**
    // Whether a store established ownership is a fact about the read, and this
    // is the one place several reads become one list: dropping it here is what
    // made every store import write `owned`, a library loan included.
    const { ownershipStated } = source.library;
    return source.library.books.map((book) => ({ book, ownershipStated }));
  });
}

/** What the sources that read hold together, or null while none has. */
function storePreviewOf(sources: StoreSources): StorePreview | null {
  const read = STORE_IDS.map((id) => sources[id]).filter(
    (source): source is Extract<StoreSource, { status: "read" }> =>
      source?.status === "read",
  );
  if (read.length === 0) return null;
  const books = read.flatMap((source) => [...source.library.books]);
  return {
    total: books.length,
    // The ownership flag does not change whether a book is importable, which
    // turns on a title, so the cheaper call is right here.
    importable: books.filter((book) => storeToBookCreate(book, true) !== null)
      .length,
  };
}

/**
 * Importing from the stores a member's own devices and exports carry.
 *
 * **Several sources in one pass, and that is the shape of the rule.** A member
 * with a Kobo and a Play Books export picks both, and a file that has moved or
 * that a firmware update changed costs that one source: the others are read,
 * the totals are theirs, and the row that failed says which store it was and
 * why. `lib/stores.ts` carries the same statement at the seam it is enforced
 * at.
 *
 * Nothing is written until `confirm`, `useLibraryImport`'s reason: a library
 * read wrong is invisible until afterwards, and afterwards the fix is finding
 * and deleting the books it made.
 *
 * **Nothing is uploaded.** Every read happens in the browser, and the reader
 * modules that hold a member's bytes cannot reach the network at all.
 */
export function useStoreImport(): UseStoreImportResult {
  const invalidate = useInvalidate();
  const scanAdd = useScanAdd();

  const [sources, setSources] = useState<StoreSources>({});
  const [progress, setProgress] = useState<ImportProgress | null>(null);
  const [isImporting, setIsImporting] = useState(false);
  const [result, setResult] = useState<ImportOutcome | null>(null);
  // A ref rather than state, `useCalibreImport`'s reason: the loop reads it
  // between requests, and a state value captured when it started says `false`
  // for ever.
  const stopped = useRef(false);
  /**
   * The pick each store's answer is owed to.
   *
   * **A read writes its answer only where the pick it came from is still the
   * current one.** Two picks for one store, or a pick and then a cancel, leave
   * a read running whose file the member has already replaced: without this it
   * lands whenever it finishes, so a slow first read overwrites the pick that
   * replaced it, and a read still running when an import finishes puts a
   * preview and an Import button back on a card that has just reported its
   * result. Identity rather than a counter, so nothing has to be reset.
   */
  const picks = useRef(new Map<StoreId, object>());

  /** Let go of every read in flight, so none of them writes after this. */
  function abandonReads() {
    picks.current.clear();
  }

  /**
   * Read one picked file, and report what it turned out to be.
   *
   * **Every update is functional**, because two sources can be reading at once:
   * a member picks a Kobo and an export in either order without waiting, and a
   * write built from a snapshot taken when this read started would drop the
   * other one's answer.
   */
  async function read(id: StoreId, file: File) {
    const pick = {};
    picks.current.set(id, pick);
    setResult(null);
    setSources((current) => ({
      ...current,
      [id]: { status: "reading", fileName: file.name },
    }));

    const answer = await readStore(id, file);

    // **What the read found is decided first and written once**, so that the
    // check below is one site rather than one per outcome. Written per outcome
    // it was two arms of an open set, and only the arm somebody thought to
    // test was tested: a reader that throws is the case least likely to be
    // noticed in the wild and was the one arm no test reached.
    if (picks.current.get(id) !== pick) return;
    setSources((current) => ({ ...current, [id]: answer }));
  }

  /**
   * What the sources that read hold together.
   *
   * **Memoised on `sources`, and it is not a micro optimisation.**
   * `importable` is counted by building a `BookCreate` per book, so on a device
   * holding nine hundred of them this is nine hundred objects. Recomputed every
   * render it would run again on each of the progress updates the write loop
   * makes, which is where a member is least able to afford it.
   */
  const preview = useMemo(() => storePreviewOf(sources), [sources]);

  /** Write them, through the loop every import on this page shares. */
  async function confirm() {
    if (isImporting) return;
    stopped.current = false;
    setIsImporting(true);
    setResult(null);

    const bodies = storeBooksOf(sources)
      .map(({ book, ownershipStated }) =>
        storeToBookCreate(book, ownershipStated),
      )
      .filter((body): body is NonNullable<typeof body> => body !== null);

    const outcome = await writeBooks(bodies, {
      post: (body) => scanAdd.mutateAsync({ data: body }),
      onProgress: setProgress,
      stopped: () => stopped.current,
    });

    // Once for the batch rather than once a book.
    invalidate.catalogue();
    setProgress(null);
    setIsImporting(false);
    setResult(outcome);
    // **The sources are kept when the member stopped, and pressing Import again
    // starts over rather than carrying on.** Every book is sent a second time.
    // One the server recognises, by its ISBN, its ASIN or its Google volume id,
    // answers 409 and the result names it as a duplicate; one carrying none of
    // them, a Moon+ Reader entry, is added again. Resuming where it stopped is a
    // different ticket. They are kept so that
    // pressing again does not mean picking the file a second time.
    if (!outcome.stopped) {
      abandonReads();
      setSources({});
    }
  }

  return {
    sources,
    preview,
    progress,
    result,
    isReading: STORE_IDS.some((id) => sources[id]?.status === "reading"),
    isImporting,
    choose: (id: StoreId, file: File) => void read(id, file),
    confirm: () => void confirm(),
    stop: () => {
      stopped.current = true;
    },
    reset: () => {
      stopped.current = false;
      abandonReads();
      setSources({});
      setResult(null);
      setProgress(null);
    },
  };
}

/** What became of one picked sidecar. */
export type SidecarOutcome =
  | {
      readonly kind: "imported";
      readonly created: number;
      readonly updated: number;
      readonly unchanged: number;
      /** Marks the member deleted on the book page, which stay deleted. */
      readonly left_deleted: number;
      /** Marks left out as past what the server stores. */
      readonly oversized: number;
    }
  | {
      readonly kind:
        | "unmatched"
        | "ambiguous"
        | "unreadable"
        | "too-large"
        | "no-fingerprint"
        | "empty"
        | "failed";
    };

export interface SidecarRow {
  /**
   * Which file of the pick this row is, fixed when the pick is read. Not the
   * name: every KOReader sidecar is called `metadata.<ext>.lua`. Not the
   * digest: two sidecars of one file share it, and an unreadable one has none.
   */
  readonly key: string;
  readonly name: string;
  /** The book's title as the sidecar records it, to name the row. */
  readonly title: string | null;
  readonly outcome: SidecarOutcome;
}

export interface UseKoreaderHighlightImportResult {
  /** One row per picked file, in the order picked; null before a pick. */
  rows: readonly SidecarRow[] | null;
  isRunning: boolean;
  choose: (files: readonly File[]) => void;
}

/** `MAX_HIGHLIGHTS_PER_IMPORT` on the server: how many marks one request carries. */
export const HIGHLIGHTS_PER_REQUEST = 5000;

/**
 * Which visible Books hold each digest, or undefined for a digest whose
 * lookup failed. Chunked by `lib/fileLanding.lookUpHolders`, as every holder
 * lookup is, never one request per file.
 */
async function holdersOf(
  digests: readonly string[],
): Promise<Map<string, ReadonlySet<number> | undefined>> {
  const answers = await lookUpHolders(
    digests,
    (digest) => ({ partial_md5: digest }),
    (files) => findFileHolders({ files }),
  );
  return new Map(
    digests.map((digest, at) => {
      const answer = answers[at];
      return [
        digest,
        answer === undefined
          ? undefined
          : new Set(answer.holders.map((holder) => holder.book_id)),
      ];
    }),
  );
}

/**
 * The most bytes one request's marks may encode to: under the server's 5 MiB
 * body cap with room for the envelope, so a heavily marked book is split
 * rather than refused whole.
 */
export const BYTES_PER_REQUEST = 4 * 1024 * 1024;

const ENCODER = new TextEncoder();

function asRequested(mark: SidecarHighlight): KoreaderHighlightIn {
  return {
    pos0: mark.pos0,
    pos1: mark.pos1,
    text: mark.text,
    note: mark.note,
    chapter: mark.chapter,
    page: mark.page,
    highlighted_at: mark.highlightedAt,
  };
}

/**
 * The marks as request bodies, grouped by the second they were made in, in the
 * order each second first appears. A mark with no time is a group of its own.
 */
function bySecond(
  highlights: readonly SidecarHighlight[],
): Iterable<KoreaderHighlightIn[]> {
  const groups = new Map<string, KoreaderHighlightIn[]>();
  highlights.forEach((mark, index) => {
    const second = mark.highlightedAt ?? `no time ${index}`;
    const group = groups.get(second) ?? [];
    group.push(asRequested(mark));
    groups.set(second, group);
  });
  return groups.values();
}

/**
 * One sidecar's marks as request bodies, each under both bounds: the count
 * the server takes and `BYTES_PER_REQUEST`. A single mark is always far under
 * the byte bound, since every field of it is bounded.
 *
 * **Marks made in the same second travel together.** The server tells a pair
 * apart only when both are in one request (`koreader_highlights.keyed`); split, each
 * would be keyed on the time alone and one would overwrite the other. A
 * second's marks are a handful, far under either bound, so a group is only
 * ever moved whole to the next request, never split.
 */
export function requestChunks(
  highlights: readonly SidecarHighlight[],
): KoreaderHighlightIn[][] {
  const chunks: KoreaderHighlightIn[][] = [];
  let current: KoreaderHighlightIn[] = [];
  let bytes = 0;
  for (const group of bySecond(highlights)) {
    const size = group.reduce(
      (total, wire) => total + ENCODER.encode(JSON.stringify(wire)).length + 1,
      0,
    );
    if (
      current.length > 0 &&
      (current.length + group.length > HIGHLIGHTS_PER_REQUEST ||
        bytes + size > BYTES_PER_REQUEST)
    ) {
      chunks.push(current);
      current = [];
      bytes = 0;
    }
    current.push(...group);
    bytes += size;
  }
  if (current.length > 0) chunks.push(current);
  return chunks;
}

/**
 * One sidecar's marks onto one Book, in as many requests as it takes, at
 * once: the server answers a race on one key by updating, so neither the
 * chunks nor two sidecars of one file need to wait for each other.
 */
async function sendTo(
  bookId: number,
  partialMd5: string,
  highlights: readonly SidecarHighlight[],
): Promise<HighlightImportOut> {
  const answers = await Promise.all(
    requestChunks(highlights).map((chunk) =>
      importKoreaderHighlights(bookId, {
        partial_md5: partialMd5,
        highlights: chunk,
      }),
    ),
  );
  return answers.reduce(
    (total, counts) => ({
      created: total.created + counts.created,
      updated: total.updated + counts.updated,
      unchanged: total.unchanged + counts.unchanged,
      left_deleted: total.left_deleted + counts.left_deleted,
    }),
    { created: 0, updated: 0, unchanged: 0, left_deleted: 0 },
  );
}

/**
 * One picked file read as a sidecar, keyed by its place in the pick. A file
 * past the parser's bound is refused unread.
 */
async function readPickedSidecar(file: File, picked: number) {
  return {
    key: `${picked}:${file.name}`,
    name: file.name,
    reading:
      file.size > MAX_SOURCE_LENGTH
        ? ({ ok: false, reason: "too-large" } as const)
        : await file.text().then(readSidecar, () => ({
            ok: false as const,
            reason: "unreadable" as const,
          })),
  };
}

/**
 * Send one read sidecar's marks to the one Book holding its fingerprint, or
 * say why not. `imported` is called with the Book once its marks are written.
 */
async function importSidecar(
  reading: SidecarReading & { ok: true },
  holders: ReadonlyMap<string, ReadonlySet<number> | undefined>,
  imported: (bookId: number) => void,
): Promise<SidecarOutcome> {
  if (reading.highlights.length === 0) return { kind: "empty" };
  const books = holders.get(reading.partialMd5);
  if (books === undefined) return { kind: "failed" };
  if (books.size === 0) return { kind: "unmatched" };
  if (books.size > 1) return { kind: "ambiguous" };
  const [bookId] = [...books] as [number];
  try {
    const counts = await sendTo(bookId, reading.partialMd5, reading.highlights);
    imported(bookId);
    return { kind: "imported", ...counts, oversized: reading.oversized };
  } catch {
    return { kind: "failed" };
  }
}

/**
 * Import the highlights in KOReader sidecars the member picked.
 *
 * **Matched by fingerprint and nothing else.** Each sidecar's
 * `partial_md5_checksum` is looked up among the file references on Books the
 * member can see; exactly one Book holding it is where its marks go. None,
 * or more than one, is reported and nothing is written: a title is never
 * used to guess. The server refuses a Book not holding the digest as well.
 *
 * **Repeatable**: the server keys every mark, so a second run of the same
 * files reports them unchanged.
 *
 * Only the sidecar's highlights leave the browser, never the book file.
 */
export function useKoreaderHighlightImport(): UseKoreaderHighlightImportResult {
  const queryClient = useQueryClient();
  const [rows, setRows] = useState<readonly SidecarRow[] | null>(null);
  const [isRunning, setRunning] = useState(false);

  async function run(files: readonly File[]): Promise<void> {
    const read = await Promise.all(
      files.map((file, picked) => readPickedSidecar(file, picked)),
    );
    const digests = [
      ...new Set(
        read.flatMap(({ reading }) =>
          reading.ok && reading.highlights.length > 0
            ? [reading.partialMd5]
            : [],
        ),
      ),
    ];
    const holders = await holdersOf(digests);

    const outcomeOf = (reading: SidecarReading & { ok: true }) =>
      importSidecar(reading, holders, (bookId) => {
        void queryClient.invalidateQueries({
          queryKey: getGetHighlightsQueryKey(bookId),
        });
      });
    const done: SidecarRow[] = await Promise.all(
      read.map(async ({ key, name, reading }) =>
        reading.ok
          ? {
              key,
              name,
              title: reading.title,
              outcome: await outcomeOf(reading),
            }
          : { key, name, title: null, outcome: { kind: reading.reason } },
      ),
    );
    setRows(done);
  }

  return {
    rows,
    isRunning,
    choose: (files) => {
      if (files.length === 0) return;
      setRunning(true);
      setRows(null);
      void run(files).finally(() => setRunning(false));
    },
  };
}

export interface UseClassificationSchemesResult {
  schemes: ClassificationSchemeOut[];
  /** `onDone` runs only on success, so the form survives a refused code. */
  define: (scheme: ClassificationSchemeCreate, onDone: () => void) => void;
  rename: (scheme: string, name: string, callbacks: RenameCallbacks) => void;
  remove: (scheme: string) => void;
  isBusy: boolean;
  /**
   * A refused define or delete. A delete's carries how many books the admin
   * can see still quote the scheme, which the section words in the reader's
   * language. A rename's is the row's own.
   */
  error: unknown;
}

/**
 * The schemes a heading may quote, and the admin's three writes.
 *
 * Only `enabled` for an admin: nobody else may write one, and the list itself
 * says nothing a member needs on this page.
 *
 * **A write drops the list and nothing else.** A heading carries the code, which
 * no write here changes, and a chip draws a library's own scheme by its code,
 * so no book's cached record names a scheme's name.
 */
export function useClassificationSchemes(
  enabled: boolean,
): UseClassificationSchemesResult {
  const queryClient = useQueryClient();
  const list = useListClassificationSchemes({ query: { enabled } });
  const mutation = {
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: getListClassificationSchemesQueryKey(),
      });
    },
  };
  const define = useDefineClassificationScheme({ mutation });
  const rename = useRenameClassificationScheme({ mutation });
  const remove = useDeleteClassificationScheme({ mutation });

  return {
    schemes: list.data ?? [],
    define: (scheme, onDone) =>
      define.mutate({ data: scheme }, { onSuccess: () => onDone() }),
    rename: (scheme, name, callbacks) =>
      rename.mutate(
        { scheme, data: { name } },
        { onSuccess: () => callbacks.onSuccess(), onError: callbacks.onError },
      ),
    remove: (scheme) => remove.mutate({ scheme }),
    isBusy: define.isPending || rename.isPending || remove.isPending,
    error: list.error ?? define.error ?? remove.error,
  };
}

/**
 * How often the list is asked again while a vocabulary loads. A load runs for
 * minutes, so a reader waiting on it sees the bar move without the page
 * hammering the server.
 */
const VOCABULARY_POLL_MS = 2000;

export interface UseVocabulariesResult {
  vocabularies: VocabularyOut[];
  /** Start, or repeat, the download of one vocabulary's local copy. */
  download: (scheme: string) => void;
  isStarting: boolean;
  /** A list that would not load, or a refused start: the 409 says why. */
  error: unknown;
}

/**
 * Each subject vocabulary, what is loaded of it, and the admin's download.
 *
 * Only `enabled` for an admin, as `useClassificationSchemes`: both routes are
 * admin only.
 *
 * **The list is polled while any load is under way, and only then.** The load
 * runs on the server in the background and its progress lives nowhere but that
 * list, so without the poll the bar would stand still until the page was left.
 * A failed load is not under way: polling on it would never stop.
 */
export function useVocabularies(enabled: boolean): UseVocabulariesResult {
  const queryClient = useQueryClient();
  const list = useListVocabularies({
    query: {
      enabled,
      refetchInterval: (query) =>
        (query.state.data ?? []).some(isLoading) ? VOCABULARY_POLL_MS : false,
    },
  });
  const start = useDownloadVocabulary({
    mutation: {
      // Returned rather than voided, so the start stays pending until the list
      // answers with the load queued. Voided, the button came back for one
      // round trip over the old list, and a second click there drew the
      // server's 409. Settled rather than succeeded, so a refused start reads
      // the list again too and shows the load the 409 is about.
      onSettled: () =>
        queryClient.invalidateQueries({
          queryKey: getListVocabulariesQueryKey(),
        }),
    },
  });
  const vocabularies = list.data ?? [];

  return {
    vocabularies,
    download: (scheme) => start.mutate({ scheme }),
    isStarting: start.isPending,
    error: list.error ?? standingRefusal(start, vocabularies),
  };
}

/**
 * A refused start, unless the list now shows that vocabulary loading. The
 * refusal then says only what the bar already shows, and an alert standing
 * above a load that runs fine reads as a load that failed.
 */
function standingRefusal(
  start: { error: unknown; variables?: { scheme: string } },
  vocabularies: VocabularyOut[],
): unknown {
  const scheme = start.variables?.scheme;
  const running = vocabularies.some(
    (vocabulary) => vocabulary.scheme === scheme && isLoading(vocabulary),
  );
  return running ? null : start.error;
}

function isLoading(vocabulary: VocabularyOut): boolean {
  return vocabulary.progress != null && vocabulary.progress.phase !== "failed";
}

export interface UseLibraryProfileResult {
  /**
   * The stored name, hours and zone, and the closed days ahead a loan out is still
   * due on; `undefined` until they load.
   */
  profile: LibraryEditorOut | undefined;
  /** Replace the name, the hours and the zone; `onDone` once the server took them. */
  save: (profile: LibraryProfileIn, onDone?: () => void) => void;
  isSaving: boolean;
  /** A profile that would not load, or a refused save. */
  error: unknown;
  /**
   * The save was a 422: a table the server refused. Its `detail` is the
   * server's English, so the section shows its own sentence instead.
   */
  refused: boolean;
  /**
   * Move the loans out that fall due on these closed days to the next open
   * day; `onDone` with how many moved. The profile reads again after it, so
   * the days whose loans moved drop out of `closed_days_due`.
   */
  moveLoans: (days: string[], onDone: (moved: number) => void) => void;
  isMoving: boolean;
}

/**
 * The library's name and opening hours, and the admin's one write. Only
 * `enabled` for an admin in library mode: the read is admin only, and nothing
 * else here shows them.
 */
export function useLibraryProfile(enabled: boolean): UseLibraryProfileResult {
  const queryClient = useQueryClient();
  const profile = useGetLibraryProfile({ query: { enabled } });
  const invalidate = useInvalidate();
  const move = useMoveOffClosedDays({
    mutation: {
      onSuccess: () => {
        invalidate.loans();
        void queryClient.invalidateQueries({
          queryKey: getGetLibraryProfileQueryKey(),
        });
      },
    },
  });
  const write = useSetLibraryProfile({
    mutation: {
      onSuccess: (answer) => {
        queryClient.setQueryData(getGetLibraryProfileQueryKey(), answer);
        void queryClient.invalidateQueries({
          queryKey: getGetPublicLibraryProfileQueryKey(),
        });
        // Every card prints the name, and a plan cached without one is a 409.
        void queryClient.invalidateQueries({ queryKey: EVERY_CARD_PLAN });
      },
    },
  });
  return {
    profile: profile.data,
    save: (data, onDone) =>
      write.mutate({ data }, { onSuccess: () => onDone?.() }),
    isSaving: write.isPending,
    error: profile.error ?? write.error ?? move.error,
    refused: write.error instanceof ApiError && write.error.status === 422,
    moveLoans: (days, onDone) =>
      move.mutate(
        { data: { days } },
        { onSuccess: (answer) => onDone(answer.moved) },
      ),
    isMoving: move.isPending,
  };
}

export interface UseLegalPagesResult {
  /** The stored pages and address; `undefined` until they load. */
  pages: LegalPages | undefined;
  /** Replace them whole. */
  save: (pages: LegalPages) => void;
  isSaving: boolean;
  /** Pages that would not load, or a refused save. */
  error: unknown;
  /** The save was a 422, a link that is not http(s): the section says so in its own words. */
  refused: boolean;
}

/**
 * The library's legal pages and address, and the admin's one write (ticket
 * 872). Only `enabled` for an admin in library mode: the read is admin only.
 */
export function useLegalPages(enabled: boolean): UseLegalPagesResult {
  const queryClient = useQueryClient();
  const pages = useGetLegalPages({ query: { enabled } });
  const write = useSetLegalPages({
    mutation: {
      onSuccess: (answer) => {
        queryClient.setQueryData(getGetLegalPagesQueryKey(), answer);
        void queryClient.invalidateQueries({
          queryKey: getGetPublicLegalPagesQueryKey(),
        });
      },
    },
  });
  return {
    pages: pages.data,
    save: (data) => write.mutate({ data }),
    isSaving: write.isPending,
    error: pages.error ?? write.error,
    refused: write.error instanceof ApiError && write.error.status === 422,
  };
}

export interface UseLabelSetupResult {
  /** Every sheet a print job may name, the built in ones first. */
  stocks: LabelStockOut[];
  profiles: PrinterProfileOut[];
  /** Replace the library's own sheets; `onDone` once the server took them. */
  saveStocks: (stocks: LabelStockIn[], onDone?: () => void) => void;
  /** Replace the printer profiles; `onDone` once the server took them. */
  saveProfiles: (profiles: PrinterProfileIn[], onDone?: () => void) => void;
  isSaving: boolean;
  /** A list that would not load, or a refused save: the 400 names what was wrong. */
  error: unknown;
  /** One sheet of outlines on `stock`, as `profile` prints it, saved as a download. */
  calibrate: (stock: string, profile: string | null) => void;
  isCalibrating: boolean;
  calibrationError: unknown;
}

/**
 * The library's own label sheets and printer profiles, the admin's two
 * writes, and the calibration page.
 *
 * Only `enabled` for an admin, as `useClassificationSchemes`: the writes are
 * admin only, and nothing else on this page reads the lists.
 *
 * **A save writes its answer into the list's key**, since each answers the
 * whole list, and the print dialog reads the same two keys. A sheet saved
 * also drops the cached label and card plans, which placed it as it was; a profile does not,
 * since a plan carries no coordinate.
 */
export function useLabelSetup(enabled: boolean): UseLabelSetupResult {
  const queryClient = useQueryClient();
  const stocks = useListLabelStocks({ query: { enabled } });
  const profiles = useListPrinterProfiles({ query: { enabled } });
  const setStocks = useSetLabelStocks({
    mutation: {
      onSuccess: (answer) => {
        queryClient.setQueryData(getListLabelStocksQueryKey(), answer);
        // A plan cached for a sheet changed here placed it as it was.
        void queryClient.invalidateQueries({
          queryKey: getPlanLabelsQueryKey().slice(0, 2),
        });
        void queryClient.invalidateQueries({ queryKey: EVERY_CARD_PLAN });
      },
    },
  });
  const setProfiles = useSetPrinterProfiles({
    mutation: {
      onSuccess: (answer) =>
        queryClient.setQueryData(getListPrinterProfilesQueryKey(), answer),
    },
  });
  const [isCalibrating, setIsCalibrating] = useState(false);
  const [calibrationError, setCalibrationError] = useState<unknown>(null);

  return {
    stocks: stocks.data ?? [],
    profiles: profiles.data ?? [],
    saveStocks: (data, onDone) =>
      setStocks.mutate({ data }, { onSuccess: () => onDone?.() }),
    saveProfiles: (data, onDone) =>
      setProfiles.mutate({ data }, { onSuccess: () => onDone?.() }),
    isSaving: setStocks.isPending || setProfiles.isPending,
    error:
      stocks.error ?? profiles.error ?? setStocks.error ?? setProfiles.error,
    calibrate: (stock, profile) => {
      setIsCalibrating(true);
      setCalibrationError(null);
      downloadFile(getCalibrationPdfUrl(), "endpaper-calibration.pdf", {
        stock,
        profile,
      })
        .catch(setCalibrationError)
        .finally(() => setIsCalibrating(false));
    },
    isCalibrating,
    calibrationError,
  };
}

/** What a row's own write reports back, so a refusal is shown at that row. */
export interface RowCallbacks {
  onSuccess: () => void;
  onError: (error: unknown) => void;
}

export interface UseFeesResult {
  /** The switch, the currency, the zone and the limit; `undefined` until loaded. */
  settings: FeeSettingsOut | undefined;
  /** Every category, retired ones included, for the history's names. */
  categories: PatronCategoryOut[];
  /** Every overdue rule, those in force first, then the history. */
  rules: FeeRuleOut[];
  /** The collections the admin may be told about: the grid's columns. */
  collections: CollectionOut[];
  saveSettings: (settings: FeeSettingsIn, callbacks: RowCallbacks) => void;
  addCategory: (name: string, callbacks: RowCallbacks) => void;
  renameCategory: (id: number, name: string, callbacks: RowCallbacks) => void;
  retireCategory: (id: number, callbacks: RowCallbacks) => void;
  setRule: (key: RuleKey, terms: FeeTermsIn, callbacks: RowCallbacks) => void;
  removeRule: (key: RuleKey, callbacks: RowCallbacks) => void;
  isBusy: boolean;
  /** A read that failed; a refused write goes to its own row's callbacks. */
  error: unknown;
}

/** A rule's key as the two path segments its write and removal name. */
function pathSides(key: RuleKey): { category: string; collection: string } {
  return {
    category: pathSide(key.category),
    collection: pathSide(key.collection),
  };
}

/**
 * The fees screen's reads and the admin's writes. Only `enabled` for an admin
 * in library mode: every fee route is admin only, and 404 in a household.
 *
 * **A category write drops the rules too**, because retiring one supersedes
 * its rules on the server in the same transaction, and the categories list
 * the patron form reads shares this key, so a new category is offered there
 * at once.
 */
export function useFees(enabled: boolean): UseFeesResult {
  const queryClient = useQueryClient();
  const settings = useGetFeeSettings({ query: { enabled } });
  const categories = useListCategories({ query: { enabled } });
  const rules = useListRules({ query: { enabled } });
  const collections = useListCollections({ query: { enabled } });
  const dropRules = () =>
    void queryClient.invalidateQueries({ queryKey: getListRulesQueryKey() });
  const dropCategories = () => {
    void queryClient.invalidateQueries({
      queryKey: getListCategoriesQueryKey(),
    });
    dropRules();
  };
  const writeSettings = useSetFeeSettings({
    mutation: {
      onSuccess: (answer) =>
        queryClient.setQueryData(getGetFeeSettingsQueryKey(), answer),
    },
  });
  const create = useCreateCategory({ mutation: { onSuccess: dropCategories } });
  const rename = useRenameCategory({ mutation: { onSuccess: dropCategories } });
  const retire = useRetireCategory({ mutation: { onSuccess: dropCategories } });
  const put = useSetRule({ mutation: { onSuccess: dropRules } });
  const remove = useRemoveRule({ mutation: { onSuccess: dropRules } });

  return {
    settings: settings.data,
    categories: categories.data ?? [],
    rules: rules.data ?? [],
    collections: collections.data ?? [],
    saveSettings: (data, callbacks) =>
      writeSettings.mutate({ data }, callbacks),
    addCategory: (name, callbacks) =>
      create.mutate({ data: { name } }, callbacks),
    renameCategory: (categoryId, name, callbacks) =>
      rename.mutate({ categoryId, data: { name } }, callbacks),
    retireCategory: (categoryId, callbacks) =>
      retire.mutate({ categoryId }, callbacks),
    setRule: (key, data, callbacks) =>
      put.mutate({ ...pathSides(key), data }, callbacks),
    removeRule: (key, callbacks) => remove.mutate(pathSides(key), callbacks),
    isBusy: [writeSettings, create, rename, retire, put, remove].some(
      (write) => write.isPending,
    ),
    error:
      settings.error ?? categories.error ?? rules.error ?? collections.error,
  };
}

export interface UseImportBatchUndoResult {
  /** The latest CSV and MARC imports that added books, newest first. */
  batches: ImportBatchOut[];
  /** Move every book of one import the caller can see to the trash. */
  trash: (batchId: number) => void;
  isTrashing: boolean;
  /** A list that would not load, or a refused trash. */
  error: unknown;
}

/**
 * The admin's undo of an import (ticket 868): the batches, and trashing one.
 *
 * Only `enabled` for an admin, as `useClassificationSchemes`: both routes are
 * admin only. A trash moves books, so the catalogue is dropped, and the batch
 * list with it: it is a catalogue query because each row counts what of the
 * batch is still on the shelf (`api/invalidate.ts`).
 */
export function useImportBatchUndo(enabled: boolean): UseImportBatchUndoResult {
  const invalidate = useInvalidate();
  const toast = useToast();
  const { t } = useTranslation();
  const list = useImportBatches({ query: { enabled } });
  const trash = useTrashImportBatch({
    mutation: {
      onSuccess: (result) => {
        invalidate.catalogue();
        // A copy that is out stays, as with the bulk delete, and the toast
        // says so: silent, the row keeps its button and a second press moves 0.
        toast.show({
          message:
            result.unchanged > 0
              ? t("importBatches.trashedSomeOut", {
                  updated: result.updated,
                  unchanged: result.unchanged,
                })
              : t("importBatches.trashed", { count: result.updated }),
        });
      },
    },
  });

  return {
    batches: list.data ?? [],
    trash: (batchId) => trash.mutate({ batchId }),
    isTrashing: trash.isPending,
    error: list.error ?? trash.error,
  };
}
