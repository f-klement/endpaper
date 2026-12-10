import type { UserOut } from "../../../api/generated/model";
import { ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { SettingsSection } from "../../components";
import SettingsSubPage from "../components/SettingsSubPage";
import AddressField from "./components/AddressField";
import KosyncAccount from "./components/KosyncAccount";
import LcpPassphrase from "./components/LcpPassphrase";
import MemberAddresses from "./components/MemberAddresses";
import ReadwiseAccount from "./components/ReadwiseAccount";
import ReportMail from "./components/ReportMail";
import SecurityRecord from "./components/SecurityRecord";
import {
  useKosyncAccount,
  useLcpPassphrase,
  useMemberEmails,
  useMyEmail,
  useMySecurity,
  useReadwiseAccount,
  useReportMail,
  type UseMyEmailResult,
} from "./hooks";

interface AccountSettingsPageProps {
  /**
   * The session's account, never the cached one.
   *
   * The same prop and the same reason as `SettingsPage`: under proxy auth
   * `localStorage["user"]` is written only by a switch into a test account, so
   * it is null for a proxy admin always. Here it decides whether the admin list
   * is **requested**, not whether it is allowed: `require_admin` decides that.
   */
  currentUser: UserOut;
}

/**
 * The member's own account: their address, its history, the password their
 * KOReader signs in with, the passphrase their LCP licences open with, and the
 * Readwise token their highlights are pulled with.
 *
 * A route of its own rather than a section on an existing screen, because none
 * of the six fits: Appearance is what the app looks like, and Data and accounts
 * is admin only, so a member would not reach their own address there. The issue
 * this ships called it "the account page" for the same reason.
 *
 * **The overdue reminder does not send to this address.** It still goes to the
 * household mailbox, so the hint says what the field is for rather than
 * implying a reminder will arrive. An admin's report mail, the section below
 * it, does send here.
 */
export default function AccountSettingsPage({
  currentUser,
}: AccountSettingsPageProps) {
  const { t } = useTranslation();
  const mine = useMyEmail();
  const members = useMemberEmails(currentUser.is_admin);
  const security = useMySecurity();
  const kosync = useKosyncAccount();
  const lcp = useLcpPassphrase();
  const readwise = useReadwiseAccount();
  const reportMail = useReportMail(currentUser.is_admin);

  return (
    <SettingsSubPage icon="user" title={t("settings.account.title")}>
      <SettingsSection title={t("account.email.title")} icon="user">
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("account.email.hint")}
        </p>

        {mine.isLoading && <Spinner label={t("common.loading")} />}
        {mine.error != null && (
          <ErrorState
            error={mine.error}
            fallback={t("settings.couldNotLoad")}
          />
        )}
        {mine.mine && (
          <AddressField
            member={mine.mine}
            label={t("account.email.yours")}
            disabled={mine.isSaving}
            onSave={mine.save}
          />
        )}

        <SaveOutcome mine={mine} />
      </SettingsSection>

      <ReportMail state={reportMail} />

      <SettingsSection title={t("account.security.title")} icon="user">
        <SecurityRecord
          security={security.security}
          isLoading={security.isLoading}
          error={security.error}
        />
      </SettingsSection>

      <SettingsSection title={t("kosync.title")} icon="user">
        <KosyncAccount state={kosync} />
      </SettingsSection>

      <LcpPassphrase state={lcp} />

      <SettingsSection title={t("readwise.title")} icon="user">
        <ReadwiseAccount state={readwise} />
      </SettingsSection>

      <MemberAddresses state={members} />
    </SettingsSubPage>
  );
}

/**
 * What saving the member's own address came to. A fragment, so its lines sit
 * in the section's own spacing.
 */
function SaveOutcome({ mine }: { mine: UseMyEmailResult }) {
  const { t } = useTranslation();

  return (
    <>
      {/* The 409 is explained rather than reported: nothing the member did is
          wrong, and the remedy is in the directory. */}
      {mine.isDirectoryOwned && (
        <p role="status" className="text-sm text-paper-700 dark:text-paper-300">
          {t("account.email.directoryRefused")}
        </p>
      )}
      {mine.saveError != null && !mine.isDirectoryOwned && (
        <ErrorState
          error={mine.saveError}
          fallback={t("account.email.couldNotSave")}
        />
      )}
      {mine.hasSaved && mine.saveError == null && (
        <p role="status" className="text-sm text-green-800 dark:text-green-400">
          {t("settings.saved")}
        </p>
      )}
    </>
  );
}
