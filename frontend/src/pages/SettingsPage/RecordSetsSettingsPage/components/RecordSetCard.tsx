import { useState } from "react";
import { Link } from "react-router-dom";

import type { RecordSetOut } from "../../../../api/generated/model";
import { Button, ConfirmDialog } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import { ImportError } from "../../LibrarySettingsPage/components/ImportChrome";
import { useRecordSet, type UseRecordSetResult } from "../hooks";
import RecordSetLoad from "./RecordSetLoad";
import RecordSetSettings from "./RecordSetSettings";

interface RecordSetCardProps {
  recordSet: RecordSetOut;
  folderFiles: string[];
}

/**
 * One set: what it holds, its switches and note, its loads, and the way out.
 *
 * **The way out is three steps, offered one at a time**: withdraw while Books
 * are on the shelf, purge once they are only in the trash, delete once none
 * is left. The server refuses a delete while any Book of the set remains, so a
 * button offered before then could only be refused.
 */
export default function RecordSetCard({
  recordSet,
  folderFiles,
}: RecordSetCardProps) {
  const { t } = useTranslation();
  const set = useRecordSet(recordSet);

  return (
    <SettingsSection title={recordSet.name} icon="library">
      <div className="text-sm text-paper-600 dark:text-paper-400">
        {recordSet.vendor && <p>{recordSet.vendor}</p>}
        <p>
          {t("recordSets.counts", {
            books: recordSet.books,
            withdrawn: recordSet.withdrawn_books,
          })}
        </p>
        {/* Home leaves set Books out unless an admin says otherwise (Q383);
            the licensed filter always shows them. */}
        {recordSet.books > 0 && (
          <Link
            to="/?ownership=licensed"
            className="text-sm font-medium text-accent-700 dark:text-accent-300"
          >
            {t("recordSets.showBooks")}
          </Link>
        )}
      </div>

      <RecordSetSettings recordSet={recordSet} set={set} />
      <RecordSetLoad set={set} folderFiles={folderFiles} />
      <WayOut recordSet={recordSet} set={set} />
      <ImportError error={set.error} />
    </SettingsSection>
  );
}

/** Which of the three steps out a confirmation is open for. */
type Step = "withdraw" | "purge" | "remove";

const STEP_KEYS: Record<Step, { label: MessageKey; confirm: MessageKey }> = {
  withdraw: {
    label: "recordSets.withdraw",
    confirm: "recordSets.withdrawConfirm",
  },
  purge: { label: "recordSets.purge", confirm: "recordSets.purgeConfirm" },
  remove: { label: "recordSets.delete", confirm: "recordSets.deleteConfirm" },
};

/** The step a set is ready for: the first of the three it has work for. */
function nextStep(recordSet: RecordSetOut): Step {
  if (recordSet.books > 0) return "withdraw";
  if (recordSet.withdrawn_books > 0) return "purge";
  return "remove";
}

function WayOut({
  recordSet,
  set,
}: {
  recordSet: RecordSetOut;
  set: UseRecordSetResult;
}) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const step = nextStep(recordSet);
  const keys = STEP_KEYS[step];
  const busy =
    set.isWithdrawing || set.isPurging || set.isRemoving || set.isLoading;

  return (
    <div className="space-y-2">
      {set.withdrawn !== null && (
        <p role="status" className="text-sm text-paper-700 dark:text-paper-200">
          {t("recordSets.withdrawn", { count: set.withdrawn })}
        </p>
      )}
      {set.purged !== null && (
        <p role="status" className="text-sm text-paper-700 dark:text-paper-200">
          {t("recordSets.purged", { count: set.purged })}
        </p>
      )}
      <Button
        variant="danger"
        size="sm"
        isLoading={busy}
        onClick={() => setConfirming(true)}
      >
        {t(keys.label)}
      </Button>
      {confirming && (
        <ConfirmDialog
          title={t(keys.label)}
          confirmLabel={t(keys.label)}
          onConfirm={() => set[step]()}
          onClose={() => setConfirming(false)}
        >
          <p className="text-sm text-paper-700 dark:text-paper-200">
            {t(keys.confirm, { name: recordSet.name })}
          </p>
        </ConfirmDialog>
      )}
    </div>
  );
}
