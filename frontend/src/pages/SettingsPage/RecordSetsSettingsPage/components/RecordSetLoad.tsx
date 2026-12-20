import { useState } from "react";

import {
  RecordSetLoadKind,
  type RecordSetLoadOut,
  type RecordSetPreviewOut,
} from "../../../../api/generated/model";
import { Button, MeterBar } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import {
  ConfirmRow,
  FilePicker,
} from "../../LibrarySettingsPage/components/ImportChrome";
import type { UseRecordSetResult } from "../hooks";
import type { LoadProgress, LoadSource } from "../types";

/** What the system picker offers: MARCXML or ISO 2709, as the MARC import. */
const ACCEPT =
  ".xml,.marcxml,.mrc,application/marcxml+xml,text/xml,application/xml,application/marc";

const KIND_KEYS: Record<RecordSetLoadKind, MessageKey> = {
  full: "recordSets.kind.full",
  delta: "recordSets.kind.delta",
  deletes: "recordSets.kind.deletes",
};

interface RecordSetLoadProps {
  set: UseRecordSetResult;
  folderFiles: string[];
}

/**
 * Loading a vendor's file into the set: choose what the file holds, read a
 * preview, confirm, and watch it apply.
 *
 * **The preview comes first and the load rereads the file**, because the
 * server keeps nothing from a preview; the source chosen is held here until
 * the confirm. The load then runs in steps until the server says it is done
 * (`useRecordSet`), and a load cut short, by a closed page or a failed step,
 * is offered again to carry on from where it stopped.
 */
export default function RecordSetLoad({
  set,
  folderFiles,
}: RecordSetLoadProps) {
  const { t } = useTranslation();
  const [kind, setKind] = useState<RecordSetLoadKind>(RecordSetLoadKind.full);
  const [source, setSource] = useState<LoadSource | null>(null);
  const last = set.loads[0];
  const idle = !set.isLoading && !stoppedShort(last);

  const choose = (chosen: LoadSource) => {
    setSource(chosen);
    set.preview(kind, chosen);
  };
  const cancel = () => {
    setSource(null);
    set.clearPreview();
  };

  return (
    <div className="space-y-3 border-t border-paper-200 pt-3 dark:border-paper-700">
      <p className="text-sm font-medium text-paper-900 dark:text-paper-100">
        {t("recordSets.loadTitle")}
      </p>
      <LoadState set={set} last={last} />
      {idle && (
        <SourcePicker
          kind={kind}
          onKind={(chosen) => {
            setKind(chosen);
            cancel();
          }}
          folderFiles={folderFiles}
          busy={set.isPreviewing}
          onChoose={choose}
        />
      )}
      {set.previewed !== null && source !== null && !set.isLoading && (
        <Preview
          preview={set.previewed}
          onConfirm={() => set.load(kind, source)}
          onCancel={cancel}
        />
      )}
    </div>
  );
}

/** Whether the last load stopped before its end. */
function stoppedShort(
  load: RecordSetLoadOut | undefined,
): load is RecordSetLoadOut {
  return load !== undefined && load.finished_at === null;
}

/**
 * Where loading stands: a load running, one cut short to carry on, or what
 * the last finished one did. Nothing before the first load.
 */
function LoadState({
  set,
  last,
}: {
  set: UseRecordSetResult;
  last: RecordSetLoadOut | undefined;
}) {
  if (set.isLoading) return <Progress progress={set.progress} />;
  if (stoppedShort(last)) {
    return <Unfinished load={last} onResume={() => set.resume(last.id)} />;
  }
  if (last === undefined) return null;
  return <LastLoad load={last} />;
}

/** What the file holds, and the file: chosen from disk or from the folder. */
function SourcePicker({
  kind,
  onKind,
  folderFiles,
  busy,
  onChoose,
}: {
  kind: RecordSetLoadKind;
  onKind: (chosen: RecordSetLoadKind) => void;
  folderFiles: string[];
  busy: boolean;
  onChoose: (source: LoadSource) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <label className="block text-sm text-paper-700 dark:text-paper-200">
        {t("recordSets.kind")}
        <select
          value={kind}
          onChange={(event) => onKind(event.target.value as RecordSetLoadKind)}
          className="w-full mt-1 px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
        >
          {Object.values(RecordSetLoadKind).map((value) => (
            <option key={value} value={value}>
              {t(KIND_KEYS[value])}
            </option>
          ))}
        </select>
      </label>
      <FilePicker
        accept={ACCEPT}
        label={t("recordSets.pickFile")}
        busy={busy}
        busyLabel={t("recordSets.reading")}
        onFile={(file) => onChoose({ file })}
      />
      <FolderPicker
        files={folderFiles}
        busy={busy}
        onPick={(folderFile) => onChoose({ folderFile })}
      />
    </>
  );
}

/** A file in the record set folder. Nothing where no folder is mounted. */
function FolderPicker({
  files,
  busy,
  onPick,
}: {
  files: string[];
  busy: boolean;
  onPick: (file: string) => void;
}) {
  const { t } = useTranslation();
  if (files.length === 0) return null;
  return (
    <label className="block text-sm text-paper-700 dark:text-paper-200">
      {t("recordSets.folderFile")}
      <select
        value=""
        disabled={busy}
        onChange={(event) => {
          if (event.target.value) onPick(event.target.value);
        }}
        className="w-full mt-1 px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700"
      >
        <option value="">{t("recordSets.folderNone")}</option>
        {files.map((file) => (
          <option key={file} value={file}>
            {file}
          </option>
        ))}
      </select>
    </label>
  );
}

/** What the file would do, a few records as read, and the confirm. */
function Preview({
  preview,
  onConfirm,
  onCancel,
}: {
  preview: RecordSetPreviewOut;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2">
      <p className="text-sm text-paper-700 dark:text-paper-200">
        {t("recordSets.preview", {
          total: preview.total_records,
          add: preview.would_add,
          update: preview.would_update,
          withdraw: preview.would_withdraw,
          refused: preview.refused,
        })}
      </p>
      {preview.rows.length > 0 && (
        <ul className="text-xs text-paper-600 space-y-0.5 dark:text-paper-400">
          {preview.rows.map((row) => (
            <li key={row.key}>
              {row.title}
              {row.author ? ` · ${row.author}` : ""}
            </li>
          ))}
        </ul>
      )}
      <ConfirmRow
        isImporting={false}
        withheld={preview.total_records === 0}
        confirmLabel={t("recordSets.load")}
        importingLabel={t("recordSets.loading")}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    </div>
  );
}

/** How far a running load has come. */
function Progress({ progress }: { progress: LoadProgress | null }) {
  const { t } = useTranslation();
  const done = progress?.done ?? 0;
  const total = progress?.total ?? null;
  return (
    <div role="status" className="space-y-1.5">
      <p className="text-sm text-paper-700 dark:text-paper-200">
        {total === null
          ? t("recordSets.progressUncounted", { done })
          : t("recordSets.progress", { done, total })}
      </p>
      <MeterBar value={done} max={total ?? 0} />
    </div>
  );
}

/** A load that stopped before its end, and the way to carry it on. */
function Unfinished({
  load,
  onResume,
}: {
  load: RecordSetLoadOut;
  onResume: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2">
      <p className="text-sm text-paper-700 dark:text-paper-200">
        {t("recordSets.unfinished", {
          file: load.file_name,
          position: load.position,
        })}
      </p>
      <Button size="sm" onClick={onResume}>
        {t("recordSets.resume")}
      </Button>
    </div>
  );
}

/** What the last finished load did. */
function LastLoad({ load }: { load: RecordSetLoadOut }) {
  const { t } = useTranslation();
  return (
    <p className="text-sm text-paper-600 dark:text-paper-400">
      {t("recordSets.lastLoad", {
        file: load.file_name,
        added: load.added,
        updated: load.updated,
        withdrawn: load.withdrawn,
        refused: load.refused,
      })}
    </p>
  );
}
