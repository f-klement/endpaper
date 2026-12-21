import { useRef, useState } from "react";

import type { ScheduledBackupOut } from "../../../../api/generated/model";
import { Button, ErrorState, Icon } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { shortMonthDate } from "../../../../lib/date";
import { SettingsSection } from "../../../components";

interface BackupSectionProps {
  isDownloading: boolean;
  downloadError: unknown;
  onDownload: () => void;

  isRestoring: boolean;
  restoreError: unknown;
  restored: { books: number; covers: number } | null;
  onRestore: (file: File) => void;

  /** The newest archive the server took of itself; null where it is not known. */
  scheduled: ScheduledBackupOut | null;
}

/**
 * The whole library out, and back in again.
 *
 * The two halves are not laid out as a pair, deliberately. Downloading is
 * routine and restoring destroys everything, so they do not get matching
 * buttons side by side where the wrong one is a slip of the thumb.
 */
export default function BackupSection({
  isDownloading,
  downloadError,
  onDownload,
  isRestoring,
  restoreError,
  restored,
  onRestore,
  scheduled,
}: BackupSectionProps) {
  const { t } = useTranslation();

  return (
    <SettingsSection title={t("backup.title")} icon="inbox">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("backup.explain")}
      </p>
      {scheduled && <ScheduledArchive scheduled={scheduled} />}

      <Button
        variant="secondary"
        className="mt-3"
        isLoading={isDownloading}
        onClick={onDownload}
        icon={<Icon name="inbox" className="h-4 w-4" />}
      >
        {t("backup.download")}
      </Button>
      {downloadError != null && (
        <div className="mt-2">
          <ErrorState
            error={downloadError}
            fallback={t("backup.downloadFailed")}
          />
        </div>
      )}

      <hr className="my-5 border-paper-200 dark:border-paper-800" />

      <h3 className="text-sm font-semibold text-paper-800 dark:text-paper-100">
        {t("backup.restoreTitle")}
      </h3>
      <p className="mt-1 text-sm text-danger-700 dark:text-danger-300">
        {t("backup.restoreWarning")}
      </p>

      <RestorePicker isRestoring={isRestoring} onRestore={onRestore} />

      {restoreError != null && (
        <div className="mt-2">
          <ErrorState
            error={restoreError}
            fallback={t("backup.restoreFailed")}
          />
        </div>
      )}
      {restored && (
        <p
          role="status"
          className="mt-3 rounded-lg bg-green-50 px-3 py-2 text-sm text-green-800 dark:bg-green-950 dark:text-green-200"
        >
          {t("backup.restored", {
            books: restored.books,
            covers: restored.covers,
          })}
        </p>
      )}
    </SettingsSection>
  );
}

/**
 * When the server last took its own daily archive (ticket 888), and a warning
 * where the server judges it stale. Here rather than on the Statistics page,
 * which library mode alone has, since the server takes it in either mode.
 * Names no path.
 */
function ScheduledArchive({ scheduled }: { scheduled: ScheduledBackupOut }) {
  const { t, locale } = useTranslation();
  return (
    <>
      <p className="mt-2 text-sm text-paper-600 dark:text-paper-400">
        {scheduled.at
          ? t("backup.scheduled", {
              date: shortMonthDate(scheduled.at, locale),
            })
          : t("backup.scheduledNone")}
      </p>
      {scheduled.stale && (
        <p
          role="alert"
          className="mt-2 text-sm text-danger-700 dark:text-danger-300"
        >
          {t("backup.scheduledStale")}
        </p>
      )}
    </>
  );
}

/**
 * The archive to restore from, and the one button that restores it, behind a
 * confirm. A fragment, in the section's spacing.
 */
function RestorePicker({
  isRestoring,
  onRestore,
}: {
  isRestoring: boolean;
  onRestore: (file: File) => void;
}) {
  const { t } = useTranslation();
  const fileInput = useRef<HTMLInputElement>(null);
  const [pending, setPending] = useState<File | null>(null);

  return (
    <>
      <input
        ref={fileInput}
        type="file"
        accept=".zip,application/zip"
        aria-label={t("backup.chooseFile")}
        onChange={(event) => setPending(event.target.files?.[0] ?? null)}
        className="mt-3 block w-full text-sm text-paper-600 file:mr-3 file:rounded-lg file:border-0 file:bg-paper-100 file:px-3 file:py-1.5 file:text-sm file:font-medium file:text-paper-700 dark:text-paper-400 dark:file:bg-paper-800 dark:file:text-paper-200"
      />

      {pending && (
        <Button
          variant="danger"
          className="mt-3"
          isLoading={isRestoring}
          onClick={() => {
            if (confirm(t("backup.restoreConfirm"))) {
              onRestore(pending);
              setPending(null);
              if (fileInput.current) fileInput.current.value = "";
            }
          }}
        >
          {t("backup.restoreAction", { name: pending.name })}
        </Button>
      )}
    </>
  );
}
