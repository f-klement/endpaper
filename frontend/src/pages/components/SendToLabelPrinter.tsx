import type { PrintSendIn } from "../../api/generated/model";
import { Button } from "../../components";
import { useTranslation } from "../../i18n";
import { useSendToLabelPrinter } from "../hooks";
import { printErrorText } from "./SheetPickers";

interface SendToLabelPrinterProps {
  /** What the plan shown places, as one job; null while nothing is to print. */
  job: PrintSendIn | null;
}

/**
 * *Send to the label printer* beside *Download* (Q128), and what became of
 * the last send. Drawn inside the dialog's row of actions: its line takes a
 * row of its own.
 *
 * Imported by its module, never from `index.ts`, for `LabelDialog`'s reason:
 * the station's screen imports that file, and a station may not call the
 * print queue's doors.
 */
export default function SendToLabelPrinter({ job }: SendToLabelPrinterProps) {
  // The last send's line and refusal speak for the selection it sent: a
  // changed kind or selection mounts a fresh sender that forgets them, or a
  // count would be read as this selection's. Keyed by content, since the
  // plan builds a new object on every answer.
  return (
    <LabelSender key={job === null ? "" : JSON.stringify(job)} job={job} />
  );
}

function LabelSender({ job }: SendToLabelPrinterProps) {
  const { t } = useTranslation();
  const sending = useSendToLabelPrinter();
  return (
    <>
      <Button
        variant="secondary"
        disabled={job === null || sending.isSending}
        isLoading={sending.isSending}
        onClick={() => job !== null && sending.send(job)}
      >
        {t("labels.sendToPrinter")}
      </Button>
      <p role="status" className="basis-full text-xs">
        {sending.queued !== null &&
          !sending.isSending &&
          t("labels.sentToPrinter", { count: sending.queued })}
      </p>
      {sending.error != null && (
        <p
          role="alert"
          className="basis-full text-xs text-danger-600 dark:text-danger-300"
        >
          {printErrorText(sending.error, t("labels.sendFailed"), t)}
        </p>
      )}
    </>
  );
}
