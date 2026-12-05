import type {
  PatronCodeOut,
  PatronCodePurpose,
} from "../../../api/generated/model";
import { Button, Modal } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { numericDate } from "../../../lib/date";

interface InviteSlipProps {
  slip: PatronCodeOut;
  onClose: () => void;
}

/** The three lines a reset words differently from an invite. */
const WORDING: Record<
  PatronCodePurpose,
  { title: MessageKey; heading: MessageKey; explain: MessageKey }
> = {
  invite: {
    title: "patronSlip.dialogTitle",
    heading: "patronSlip.heading",
    explain: "patronSlip.explain",
  },
  reset: {
    title: "patronSlip.resetDialogTitle",
    heading: "patronSlip.resetHeading",
    explain: "patronSlip.resetExplain",
  },
};

/**
 * The printable slip, for an invite or a reset: the code, when it runs out,
 * and where to type it. Only the title, the heading and the one line saying
 * what the code is for differ between the two.
 *
 * **Shown once.** The code exists in the response that issued it and in this
 * dialog's props, and nowhere else: the server keeps its digest alone, so
 * closing the dialog loses it for good, and the warning says so before the
 * desk does.
 *
 * **What prints is the slip and nothing else**: `data-print-alone` is what the
 * print rule in `index.css` keeps, so the patron record behind the dialog,
 * with the patron's address and loans on it, never reaches the paper the
 * patron takes home. The slip names no library, because there is no library
 * name setting yet; the link is printed only when an admin has set the
 * library's web address.
 */
export default function InviteSlip({ slip, onClose }: InviteSlipProps) {
  const { t, locale } = useTranslation();
  const words = WORDING[slip.purpose];

  return (
    <Modal title={t(words.title)} onClose={onClose}>
      <p className="text-xs font-medium text-danger-600 dark:text-danger-300">
        {t("patronSlip.showsOnce")}
      </p>
      <div
        data-print-alone
        className="rounded-xl border border-paper-300 p-4 text-paper-900 dark:border-paper-600 dark:text-paper-100"
      >
        <h3 className="text-base font-semibold">{t(words.heading)}</h3>
        <p className="mt-1">{t(words.explain)}</p>
        <p className="mt-3 text-xs">{t("patronSlip.code")}</p>
        <p className="font-mono text-2xl tracking-widest break-all">
          {slip.invite_code}
        </p>
        <p className="mt-1 text-xs">
          {t("patronSlip.validUntil", {
            date: numericDate(slip.expires_at, locale),
          })}
        </p>
        {slip.join_link ? (
          <>
            <p className="mt-3 text-xs">{t("patronSlip.goTo")}</p>
            <p className="font-mono text-xs break-all">{slip.join_link}</p>
          </>
        ) : (
          <p className="mt-3 text-xs">{t("patronSlip.askTheDesk")}</p>
        )}
      </div>
      <Button size="sm" onClick={() => window.print()}>
        {t("patronSlip.print")}
      </Button>
    </Modal>
  );
}
