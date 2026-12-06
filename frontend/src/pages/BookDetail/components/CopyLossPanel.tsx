import { useState } from "react";

import { OwnershipStatus, type BookOut } from "../../../api/generated/model";
import { Button, ConfirmDialog, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import type { UseCopyLossResult } from "../../hooks";

interface CopyLossPanelProps {
  book: BookOut;
  loss: UseCopyLossResult;
}

/**
 * Mark lost and Found, which the ownership picker cannot set (ticket 844).
 *
 * **Mark lost is offered only on an owned copy with no loan**: a copy out is
 * lost by declaring its loan lost, which closes the loan with it, and the
 * server refuses the mark with `copy_on_loan`. Found is offered on a lost
 * copy and puts it back on the shelf; a loan declared lost stays lost. The
 * caller draws this only for a reader the server lets mark a copy.
 */
export default function CopyLossPanel({ book, loss }: CopyLossPanelProps) {
  const { t } = useTranslation();
  const isBusy = loss.busyIds.has(book.id);
  return (
    <div className="mt-2 space-y-1.5">
      {book.ownership === OwnershipStatus.lost ? (
        <Found book={book} loss={loss} isBusy={isBusy} />
      ) : (
        <MarkLost book={book} loss={loss} isBusy={isBusy} />
      )}
      {loss.error != null && (
        <ErrorState error={loss.error} fallback={t("copyLoss.failed")} />
      )}
    </div>
  );
}

/**
 * Found on a lost copy, behind a question. **Found cannot be taken back**: it
 * cancels the unpaid part of a replacement charge and turns the paid part into
 * a refund due, and marking the copy lost again charges nobody, so a misclick
 * would strand the charge. Mark lost asks nothing, since it moves no money and
 * Found undoes it.
 */
function Found({
  book,
  loss,
  isBusy,
}: CopyLossPanelProps & { isBusy: boolean }) {
  const { t } = useTranslation();
  const [asking, setAsking] = useState(false);
  return (
    <>
      <p className="text-xs text-danger-700 dark:text-danger-300">
        {t("copyLoss.isLost")}
      </p>
      <Button
        size="sm"
        variant="secondary"
        disabled={isBusy}
        onClick={() => setAsking(true)}
      >
        {t("copyLoss.found")}
      </Button>
      {asking && (
        <ConfirmDialog
          title={t("copyLoss.foundTitle")}
          confirmLabel={t("copyLoss.found")}
          onConfirm={() => loss.markFound(book.id)}
          onClose={() => setAsking(false)}
        >
          <p>{t("copyLoss.foundExplain")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}

/** Mark lost on an owned copy on the shelf, with what it is for; nothing otherwise. */
function MarkLost({
  book,
  loss,
  isBusy,
}: CopyLossPanelProps & { isBusy: boolean }) {
  const { t } = useTranslation();
  if (!onTheShelf(book)) return null;
  return (
    <>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("copyLoss.markLostExplain")}
      </p>
      <Button
        size="sm"
        variant="secondary"
        disabled={isBusy}
        onClick={() => loss.markLost(book.id)}
      >
        {t("copyLoss.markLost")}
      </Button>
    </>
  );
}

/** Owned, or with no ownership recorded, which reads as owned, and not out. */
function onTheShelf(book: BookOut): boolean {
  const owned =
    (book.ownership ?? OwnershipStatus.owned) === OwnershipStatus.owned;
  return owned && book.active_loan == null;
}
