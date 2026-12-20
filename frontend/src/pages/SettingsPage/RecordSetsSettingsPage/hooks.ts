/**
 * The record sets page's whole contact with the API (ticket 896).
 *
 * **A load, a withdraw and a purge each run in steps**, because a vendor set
 * can hold 250,000 records and one request would outlast a proxy (owner Q382):
 * the server answers `truncated` while work is left, and this asks again until
 * it is not. Each step waits on the one before, since it starts where the last
 * stopped, so each walk is a recursion rather than an await in a loop.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  purgeWithdrawnOfRecordSet,
  withdrawRecordSet,
} from "../../../api/generated/endpoints/books/books";
import {
  continueRecordSetLoad,
  createRecordSet,
  deleteRecordSet,
  getListRecordSetLoadsQueryKey,
  getListRecordSetsQueryKey,
  previewRecordSetLoad,
  startRecordSetLoad,
  updateRecordSet,
  useListRecordSetLoads,
  useListRecordSets,
  useRecordSetFolder,
} from "../../../api/generated/endpoints/record-sets/record-sets";
import type {
  RecordSetCreate,
  RecordSetLoadKind,
  RecordSetLoadOut,
  RecordSetOut,
  RecordSetPreviewOut,
  RecordSetStepOut,
  RecordSetUpdate,
} from "../../../api/generated/model";
import { useInvalidate } from "../../../api/invalidate";
import type { LoadProgress, LoadSource } from "./types";

export interface UseRecordSetsResult {
  sets: RecordSetOut[];
  isLoading: boolean;
  error: unknown;
  /** The files in `RECORD_SET_DIR`; empty where no folder is mounted. */
  folderFiles: string[];
  /** `onDone` runs once the set is made, such as to clear the form. */
  create: (body: RecordSetCreate, onDone?: () => void) => void;
  isCreating: boolean;
  createError: unknown;
}

export function useRecordSets(): UseRecordSetsResult {
  const queryClient = useQueryClient();
  const list = useListRecordSets({ query: { retry: false } });
  const folder = useRecordSetFolder({ query: { retry: false } });
  const create = useMutation({
    mutationFn: (body: RecordSetCreate) => createRecordSet(body),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: getListRecordSetsQueryKey() }),
  });
  return {
    sets: list.data ?? [],
    isLoading: list.isPending,
    error: list.error,
    folderFiles: folder.data?.files ?? [],
    create: (body, onDone) => create.mutate(body, { onSuccess: onDone }),
    isCreating: create.isPending,
    createError: create.error,
  };
}

/**
 * Run a load's steps until the server says it is done, reporting each. A
 * truncated step that moved no record stops the walk rather than asking
 * forever, should the server ever answer one.
 */
async function loadInSteps(
  recordSetId: number,
  step: RecordSetStepOut,
  onStep: (step: RecordSetStepOut) => void,
): Promise<RecordSetStepOut> {
  onStep(step);
  if (!step.truncated) return step;
  const next = await continueRecordSetLoad(recordSetId, step.load.id);
  return next.load.position > step.load.position
    ? loadInSteps(recordSetId, next, onStep)
    : next;
}

/**
 * Withdraw a set a step at a time; the count of Books it trashed. Only a step
 * that trashed something continues: each request starts again at the lowest
 * id, so a step that only met Books it leaves would meet them again forever.
 */
async function withdrawInSteps(
  recordSetId: number,
  before = 0,
): Promise<number> {
  const step = await withdrawRecordSet(recordSetId);
  return step.truncated && step.updated > 0
    ? withdrawInSteps(recordSetId, before + step.updated)
    : before + step.updated;
}

/** Purge a set's withdrawn Books a step at a time; the count purged. */
async function purgeInSteps(recordSetId: number, before = 0): Promise<number> {
  const step = await purgeWithdrawnOfRecordSet(recordSetId);
  return step.truncated && step.purged > 0
    ? purgeInSteps(recordSetId, before + step.purged)
    : before + step.purged;
}

function bodyOf(source: LoadSource): { file?: File } {
  return "file" in source ? { file: source.file } : {};
}

function folderOf(source: LoadSource): string | undefined {
  return "folderFile" in source ? source.folderFile : undefined;
}

export interface UseRecordSetResult {
  /** Newest first; the first is the one a continue carries on, when unfinished. */
  loads: RecordSetLoadOut[];
  update: (changes: RecordSetUpdate) => void;
  isUpdating: boolean;

  preview: (kind: RecordSetLoadKind, source: LoadSource) => void;
  isPreviewing: boolean;
  previewed: RecordSetPreviewOut | null;
  clearPreview: () => void;
  /** Start the load the preview read, and step it to its end. */
  load: (kind: RecordSetLoadKind, source: LoadSource) => void;
  /** Carry on a load cut short, by a closed page or a failed step. */
  resume: (loadId: number) => void;
  isLoading: boolean;
  progress: LoadProgress | null;

  withdraw: () => void;
  isWithdrawing: boolean;
  withdrawn: number | null;
  purge: () => void;
  isPurging: boolean;
  purged: number | null;
  remove: () => void;
  isRemoving: boolean;

  /**
   * The failure of the write started last: none while it runs, and none once
   * it succeeds, whatever an earlier write left.
   */
  error: unknown;
}

export function useRecordSet(recordSet: RecordSetOut): UseRecordSetResult {
  const id = recordSet.id;
  const queryClient = useQueryClient();
  const invalidate = useInvalidate();
  const loads = useListRecordSetLoads(id, { query: { retry: false } });
  const [progress, setProgress] = useState<LoadProgress | null>(null);
  // Which write the error is read from: the one started last. An error is
  // kept by its mutation until that mutation runs again, so reading the first
  // of them would leave a failed step on screen under the resume that finished
  // the load, and show a rename's failure in place of a later withdraw's.
  const [last, setLast] = useState<Write | null>(null);

  const refreshSets = () =>
    queryClient.invalidateQueries({ queryKey: getListRecordSetsQueryKey() });
  // A load, a withdraw and a purge each move Books, so the catalogue goes,
  // which takes the set list with it; the loads list is this page's alone.
  const refreshBooks = () => {
    invalidate.catalogue();
    void queryClient.invalidateQueries({
      queryKey: getListRecordSetLoadsQueryKey(id),
    });
  };
  const onStep = (step: RecordSetStepOut) =>
    setProgress({ done: step.load.position, total: step.total_records });

  const update = useMutation({
    mutationFn: (changes: RecordSetUpdate) => updateRecordSet(id, changes),
    onSuccess: refreshSets,
  });
  const preview = useMutation({
    mutationFn: ({ kind, source }: Started) =>
      previewRecordSetLoad(
        id,
        { kind, folder_file: folderOf(source) },
        bodyOf(source),
      ),
  });
  const load = useMutation({
    mutationFn: async ({ kind, source }: Started) => {
      setProgress(null);
      const first = await startRecordSetLoad(
        id,
        { kind, folder_file: folderOf(source) },
        bodyOf(source),
      );
      return loadInSteps(id, first, onStep);
    },
    onSuccess: () => preview.reset(),
    // Settled, not succeeded: a step that fails after others committed has
    // still written what they applied, and the counts must show it.
    onSettled: refreshBooks,
  });
  const resume = useMutation({
    mutationFn: async (loadId: number) =>
      loadInSteps(id, await continueRecordSetLoad(id, loadId), onStep),
    onSettled: refreshBooks,
  });
  const withdraw = useMutation({
    mutationFn: () => withdrawInSteps(id),
    onSettled: refreshBooks,
  });
  const purge = useMutation({
    mutationFn: () => purgeInSteps(id),
    onSettled: refreshBooks,
  });
  const remove = useMutation({
    mutationFn: () => deleteRecordSet(id),
    onSuccess: refreshSets,
  });

  const writes: Record<Write, { error: unknown }> = {
    update,
    preview,
    load,
    resume,
    withdraw,
    purge,
    remove,
  };

  return {
    loads: loads.data ?? [],
    update: (changes) => {
      setLast("update");
      update.mutate(changes);
    },
    isUpdating: update.isPending,
    preview: (kind, source) => {
      setLast("preview");
      preview.mutate({ kind, source });
    },
    isPreviewing: preview.isPending,
    previewed: preview.data ?? null,
    clearPreview: () => preview.reset(),
    load: (kind, source) => {
      setLast("load");
      load.mutate({ kind, source });
    },
    resume: (loadId) => {
      setLast("resume");
      resume.mutate(loadId);
    },
    isLoading: load.isPending || resume.isPending,
    progress,
    withdraw: () => {
      setLast("withdraw");
      withdraw.mutate();
    },
    isWithdrawing: withdraw.isPending,
    withdrawn: withdraw.data ?? null,
    purge: () => {
      setLast("purge");
      purge.mutate();
    },
    isPurging: purge.isPending,
    purged: purge.data ?? null,
    remove: () => {
      setLast("remove");
      remove.mutate();
    },
    isRemoving: remove.isPending,
    error: last === null ? null : (writes[last].error ?? null),
  };
}

interface Started {
  kind: RecordSetLoadKind;
  source: LoadSource;
}

/** The page's writes, by the name its error is read under. */
type Write =
  | "update"
  | "preview"
  | "load"
  | "resume"
  | "withdraw"
  | "purge"
  | "remove";
