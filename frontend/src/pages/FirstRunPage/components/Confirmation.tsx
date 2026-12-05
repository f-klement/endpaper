import { Button, Modal } from "../../../components";
import { useTranslation } from "../../../i18n";
import type { FirstRunConfirming } from "../types";

interface ConfirmationProps {
  confirming: Exclude<FirstRunConfirming, null>;
  onConfirm: () => void;
  onClose: () => void;
}

const TEXT = {
  publish: {
    title: "firstRun.publishTitle",
    body: "firstRun.publishBody",
    confirm: "firstRun.publishConfirm",
  },
  household: {
    title: "firstRun.householdTitle",
    body: "firstRun.householdBody",
    confirm: "firstRun.householdConfirm",
  },
} as const;

/**
 * The second deliberate act before a write that cannot be quietly undone:
 * putting the catalogue online, which Settings, Public catalogue confirms
 * too, and a library becoming a household, which stops what it served.
 */
export default function Confirmation({
  confirming,
  onConfirm,
  onClose,
}: ConfirmationProps) {
  const { t } = useTranslation();
  const text = TEXT[confirming];

  return (
    <Modal title={t(text.title)} onClose={onClose}>
      <p className="text-sm text-paper-700 dark:text-paper-200">
        {t(text.body)}
      </p>
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="secondary" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button onClick={onConfirm}>{t(text.confirm)}</Button>
      </div>
    </Modal>
  );
}
