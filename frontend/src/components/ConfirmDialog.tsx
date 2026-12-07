import { useRef, type ReactNode } from "react";

import { useTranslation } from "../i18n";
import Button from "./Button";
import Modal from "./Modal";

interface ConfirmDialogProps {
  title: string;
  /** What confirming does, said before it is done. */
  children: ReactNode;
  confirmLabel: string;
  /** Holds the way forward shut, such as while a box in the dialog cannot be read. */
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

/**
 * A question with one way forward and one way back.
 *
 * **Confirm acts once and closes**: a second click landing before the close
 * renders is dropped, so a write behind it is sent once. Cancel, the close
 * button and Escape send nothing.
 */
export default function ConfirmDialog({
  title,
  children,
  confirmLabel,
  confirmDisabled = false,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const { t } = useTranslation();
  const sent = useRef(false);
  const confirm = () => {
    if (sent.current) return;
    sent.current = true;
    onConfirm();
    onClose();
  };
  return (
    <Modal title={title} onClose={onClose}>
      {children}
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="sm" onClick={onClose}>
          {t("common.cancel")}
        </Button>
        <Button size="sm" disabled={confirmDisabled} onClick={confirm}>
          {confirmLabel}
        </Button>
      </div>
    </Modal>
  );
}
