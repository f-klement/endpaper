import type { PatronOut } from "../../../api/generated/model";
import { CodeDelivery, PatronCodePurpose } from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { patronFullName } from "../../types";
import type { UsePatronAccountResult } from "../hooks";

interface AccountBoxProps {
  patron: PatronOut;
  account: UsePatronAccountResult;
}

/**
 * The patron's own account, as the desk sees it: none, an invite waiting, or
 * an account with its username and last sign in (ticket 826).
 *
 * **Never a code, never a password.** The record carries when a waiting code
 * runs out and how it went, nothing more; a slip's code comes back on the
 * invite's own response and is drawn by `InviteSlip`, once.
 *
 * Invite by mail, and a reset by mail, are offered only where the server says
 * they can work: an address on the record and mail configured
 * (`invite_by_mail`).
 */
export default function AccountBox({ patron, account }: AccountBoxProps) {
  const { t } = useTranslation();
  return (
    <section className="mt-3 border-t border-paper-200 pt-2 dark:border-paper-700">
      <h3 className="text-xs font-medium text-paper-700 dark:text-paper-300">
        {t("patronAccount.title")}
      </h3>
      <AccountState patron={patron} />
      {account.mailed?.patronId === patron.id && (
        <p role="status" className="text-xs text-paper-600 dark:text-paper-400">
          {t(
            account.mailed.purpose === PatronCodePurpose.reset
              ? "patronAccount.resetMailed"
              : "patronAccount.mailed",
          )}
        </p>
      )}
      <div className="flex flex-wrap gap-3 mt-1 text-xs">
        <InviteActions patron={patron} account={account} />
        <ResetActions patron={patron} account={account} />
        <CloseAction patron={patron} account={account} />
      </div>
      <AccountError patron={patron} account={account} />
    </section>
  );
}

/** The two ways to invite, offered only to a patron holding no account. */
function InviteActions({ patron, account }: AccountBoxProps) {
  const { t } = useTranslation();
  if (patron.account != null) return null;
  return (
    <>
      {patron.invite_by_mail === true && (
        <ActionButton
          label={t("patronAccount.inviteByMail")}
          disabled={account.isBusy}
          onClick={() => account.inviteByMail(patron)}
        />
      )}
      <ActionButton
        label={t("patronAccount.printSlip")}
        disabled={account.isBusy}
        onClick={() => account.printSlip(patron)}
      />
    </>
  );
}

/**
 * The two ways to send a reset, offered only to a patron holding an account.
 * The desk never learns the new password, and a mailed code never reaches
 * this page.
 */
function ResetActions({ patron, account }: AccountBoxProps) {
  const { t } = useTranslation();
  if (patron.account == null) return null;
  return (
    <>
      {patron.invite_by_mail === true && (
        <ActionButton
          label={t("patronAccount.resetByMail")}
          disabled={account.isBusy}
          onClick={() => account.resetByMail(patron)}
        />
      )}
      <ActionButton
        label={t("patronAccount.printResetSlip")}
        disabled={account.isBusy}
        onClick={() => account.printResetSlip(patron)}
      />
    </>
  );
}

/**
 * Closing an account, or withdrawing an invite still waiting: one write
 * either way, worded for which it is.
 */
function CloseAction({ patron, account }: AccountBoxProps) {
  const { t } = useTranslation();
  const holds = patron.account != null;
  if (!holds && patron.live_code == null) return null;
  return (
    <ActionButton
      label={t(holds ? "patronAccount.close" : "patronAccount.withdraw")}
      danger
      disabled={account.isBusy}
      onClick={() => {
        const ask = holds
          ? "patronAccount.closeConfirm"
          : "patronAccount.withdrawConfirm";
        if (confirm(t(ask, { name: patronFullName(patron) })))
          account.close(patron);
      }}
    />
  );
}

/** One line: the account, the invite waiting, or none. */
function AccountState({ patron }: { patron: PatronOut }) {
  const { t, locale } = useTranslation();
  const { account, live_code: code } = patron;
  let line: string;
  if (account != null) {
    const seen =
      account.last_sign_in_at == null
        ? t("patronAccount.neverSignedIn")
        : t("patronAccount.lastSignIn", {
            date: numericDate(account.last_sign_in_at, locale),
          });
    line = `${t("patronAccount.holds", { username: account.username })}, ${seen}`;
  } else if (code != null) {
    const key =
      code.delivery === CodeDelivery.mail
        ? "patronAccount.invitedByMail"
        : "patronAccount.invitedBySlip";
    line = t(key, { date: numericDate(code.expires_at, locale) });
  } else {
    line = t("patronAccount.none");
  }
  return (
    <p className="text-sm text-paper-700 mt-0.5 dark:text-paper-300">{line}</p>
  );
}

function ActionButton({
  label,
  danger = false,
  disabled,
  onClick,
}: {
  label: string;
  danger?: boolean;
  disabled: boolean;
  onClick: () => void;
}) {
  const colour = danger
    ? "text-danger-600 dark:text-danger-300"
    : "text-paper-600 dark:text-paper-400";
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={`${colour} hover:underline disabled:opacity-40`}
    >
      {label}
    </button>
  );
}

/** What the desk is told when a write fails with nothing better to say. */
const COULD_NOT = {
  invite: "patronAccount.couldNotInvite",
  reset: "patronAccount.couldNotReset",
  close: "patronAccount.couldNotClose",
} as const;

/**
 * The last write's refusal. A 404 on an invite or a reset is the server
 * saying patron accounts are off here (library mode, https, the app's own
 * sign in), which this page cannot tell before asking, so it is worded as that.
 */
function AccountError({
  patron,
  account,
}: {
  patron: PatronOut;
  account: UsePatronAccountResult;
}) {
  const { t } = useTranslation();
  const { error } = account;
  if (error?.patronId !== patron.id) return null;
  const off = error.cause instanceof ApiError && error.cause.status === 404;
  if (off && error.write !== "close") {
    return (
      <p
        role="alert"
        className="text-xs text-danger-600 mt-1 dark:text-danger-300"
      >
        {t("patronAccount.notOffered")}
      </p>
    );
  }
  return (
    <ErrorState error={error.cause} fallback={t(COULD_NOT[error.write])} />
  );
}
