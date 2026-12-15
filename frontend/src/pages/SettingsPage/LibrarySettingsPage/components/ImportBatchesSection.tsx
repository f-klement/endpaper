import { useState } from "react";

import type { ImportBatchOut } from "../../../../api/generated/model";
import { Button, ConfirmDialog, ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { numericDate } from "../../../../lib/date";
import { SettingsSection } from "../../../components";
import { originLabel } from "../../../types";

interface ImportBatchesSectionProps {
  batches: ImportBatchOut[];
  isTrashing: boolean;
  error: unknown;
  onTrash: (batchId: number) => void;
}

/**
 * The undo of an import: each CSV and MARC import that added books, and a
 * button that moves what it added to the trash.
 *
 * **Confirmed first**, since one press moves up to a whole catalogue. Nothing
 * is lost by it: each book comes back from the trash. A batch with nothing
 * left on the shelf offers no button, since trashing it would do nothing.
 */
export default function ImportBatchesSection({
  batches,
  isTrashing,
  error,
  onTrash,
}: ImportBatchesSectionProps) {
  const { t } = useTranslation();
  const [asking, setAsking] = useState<ImportBatchOut | null>(null);

  return (
    <SettingsSection title={t("importBatches.title")} icon="book">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("importBatches.explain")}
      </p>
      {error != null && <ErrorState error={error} />}
      {batches.length === 0 ? (
        <p className="text-sm text-paper-600 dark:text-paper-400">
          {t("importBatches.none")}
        </p>
      ) : (
        <ul className="space-y-1.5">
          {batches.map((batch) => (
            <BatchRow
              key={batch.id}
              batch={batch}
              isTrashing={isTrashing}
              onTrash={() => setAsking(batch)}
            />
          ))}
        </ul>
      )}
      {asking !== null && (
        <ConfirmDialog
          title={t("importBatches.confirmTitle")}
          confirmLabel={t("importBatches.trash")}
          onConfirm={() => onTrash(asking.id)}
          onClose={() => setAsking(null)}
        >
          <p className="text-sm">
            {t("importBatches.confirmBody", { count: asking.books_on_shelf })}
          </p>
        </ConfirmDialog>
      )}
    </SettingsSection>
  );
}

function BatchRow({
  batch,
  isTrashing,
  onTrash,
}: {
  batch: ImportBatchOut;
  isTrashing: boolean;
  onTrash: () => void;
}) {
  const { t, locale } = useTranslation();
  const counts = {
    origin: t(originLabel(batch.origin)),
    date: numericDate(batch.started_at, locale),
    onShelf: batch.books_on_shelf,
    added: batch.books_added,
  };
  return (
    <li className="flex items-center gap-3 text-sm">
      <span className="min-w-0 flex-1">
        {batch.run_by === null
          ? t("importBatches.rowNobody", counts)
          : t("importBatches.row", { ...counts, who: batch.run_by })}
      </span>
      {batch.books_on_shelf > 0 && (
        <Button
          variant="secondary"
          size="sm"
          disabled={isTrashing}
          onClick={onTrash}
        >
          {t("importBatches.trash")}
        </Button>
      )}
    </li>
  );
}
