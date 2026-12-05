import { useState } from "react";

import type {
  CirculationOut,
  RetentionOut,
} from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button, errorText } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import type { UseCirculationResult } from "../hooks";
import RuleFields, { asCount, asText, NumberField } from "./RuleFields";

/**
 * The desk's loan rule and how long returned loans are kept.
 *
 * **A period that deletes history sooner is said before it is done**: the
 * server refuses one shorter than the period in force with the count it would
 * delete, and the card shows that count and a button that sends it back
 * (ticket 25). A period that deletes nothing applies at once. Rendered once
 * the policy has loaded.
 */
export default function CirculationSection({
  circulation,
  policy,
}: {
  circulation: UseCirculationResult;
  policy: CirculationOut;
}) {
  const { t } = useTranslation();
  return (
    <SettingsSection title={t("settings.circulation.title")} icon="handshake">
      <RuleFields
        rule={policy.rule}
        isSaving={circulation.isSaving}
        saveLabel={t("settings.circulation.saveRule")}
        onSave={circulation.saveRule}
      />
      <RetentionFields circulation={circulation} retention={policy.retention} />
    </SettingsSection>
  );
}

/** "Kept for N days", with its own phrase for one and for ever. */
function keptText(days: number | null, t: Translate): string {
  if (days === null) return t("settings.circulation.keptForever");
  if (days === 1) return t("settings.circulation.keptForOne");
  return t("settings.circulation.keptFor", { days });
}

/** What the retention in force is, said in a sentence, and whether anything applies it. */
function RetentionInForce({ retention }: { retention: RetentionOut }) {
  const { t } = useTranslation();
  const kept = keptText(retention.days, t);
  return (
    <>
      <p className="text-sm">
        {kept}
        {!retention.chosen && ` ${t("settings.circulation.byDefault")}`}
      </p>
      {!retention.confirmed && retention.days !== null && (
        <p className="text-sm">{t("settings.circulation.notYetConfirmed")}</p>
      )}
      {!retention.scheduled && retention.days !== null && (
        <p className="text-sm">{t("settings.circulation.notScheduled")}</p>
      )}
    </>
  );
}

function RetentionFields({
  circulation,
  retention,
}: {
  circulation: UseCirculationResult;
  retention: RetentionOut;
}) {
  const { t } = useTranslation();
  const [keepForever, setKeepForever] = useState(retention.days === null);
  const [days, setDays] = useState(
    asText(retention.days ?? retention.library_default_days),
  );
  const chosenDays = keepForever ? null : asCount(days);

  return (
    <div className="mt-4 space-y-2">
      <RetentionInForce retention={retention} />
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={keepForever}
          onChange={(event) => setKeepForever(event.target.checked)}
        />
        {t("settings.circulation.keepForever")}
      </label>
      {!keepForever && (
        <NumberField
          label={t("settings.circulation.days")}
          value={days}
          onChange={setDays}
        />
      )}
      <Button
        disabled={circulation.isSaving}
        onClick={() => circulation.saveRetention(chosenDays)}
      >
        {t("settings.circulation.saveRetention")}
      </Button>
      <RetentionRefusal circulation={circulation} days={chosenDays} />
      <Button
        variant="secondary"
        disabled={circulation.isSaving || !retention.confirmed}
        onClick={circulation.prune}
      >
        {t("settings.circulation.pruneNow")}
      </Button>
      {circulation.pruned && (
        <p role="status">
          {t("settings.circulation.pruned", {
            count: circulation.pruned.removed,
          })}
        </p>
      )}
    </div>
  );
}

/** A period awaiting its count, with the button that confirms it, or any other failure. */
function RetentionRefusal({
  circulation,
  days,
}: {
  circulation: UseCirculationResult;
  days: number | null;
}) {
  const { t } = useTranslation();
  if (circulation.error === null) return null;
  const pending = pendingCount(circulation.error);
  if (pending === null) {
    return (
      <p role="alert">
        {errorText(circulation.error, t("settings.circulation.failed"), t)}
      </p>
    );
  }
  return (
    <div role="alert" className="space-y-2">
      <p>{t("settings.circulation.confirmCount", { count: pending })}</p>
      <Button
        variant="danger"
        onClick={() => circulation.saveRetention(days, pending)}
      >
        {t("settings.circulation.confirm")}
      </Button>
    </div>
  );
}

/** The count a retention period awaits confirmation of, or null. */
function pendingCount(error: unknown): number | null {
  if (!(error instanceof ApiError)) return null;
  if (error.code !== "retention_unconfirmed") return null;
  return error.count ?? null;
}
