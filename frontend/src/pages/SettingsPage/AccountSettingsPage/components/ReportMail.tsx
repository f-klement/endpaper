import type { ReportSwitchesOut } from "../../../../api/generated/model";
import { ErrorState, Spinner } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import ToggleField from "../../components/ToggleField";
import type { UseReportMailResult } from "../hooks";

const KINDS = ["monthly", "weekly", "yearly"] as const;

/**
 * The scheduled report mails an admin opts in to, one switch each, sent to the
 * admin's own address above. Drawn for an admin alone: a member has no report.
 */
export default function ReportMail({ state }: { state: UseReportMailResult }) {
  const { t } = useTranslation();
  if (!state.isOffered) return null;

  return (
    <SettingsSection title={t("account.reports.title")} icon="user">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("account.reports.hint")}
      </p>
      {state.isLoading && <Spinner label={t("common.loading")} />}
      {state.error != null && (
        <ErrorState error={state.error} fallback={t("settings.couldNotLoad")} />
      )}
      {state.switches && <Switches state={state} switches={state.switches} />}
      {state.saveError != null && (
        <ErrorState
          error={state.saveError}
          fallback={t("account.reports.couldNotSave")}
        />
      )}
    </SettingsSection>
  );
}

function Switches({
  state,
  switches,
}: {
  state: UseReportMailResult;
  switches: ReportSwitchesOut;
}) {
  const { t } = useTranslation();

  return (
    <>
      {KINDS.map((kind) => (
        <ToggleField
          key={kind}
          label={t(`account.reports.${kind}`)}
          hint={t(`account.reports.${kind}Hint`)}
          checked={switches[kind]}
          disabled={state.isSaving}
          onChange={(checked) => state.save({ ...switches, [kind]: checked })}
        />
      ))}
    </>
  );
}
