import { useState } from "react";

import type {
  SettingsOut,
  SettingsUpdate,
} from "../../../../api/generated/model";
import { ApiError } from "../../../../api/mutator";
import { Button, ErrorState } from "../../../../components";
import { useTranslation, type MessageKey } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import ToggleField from "../../components/ToggleField";

/** The server's bounds on each stage's months: outside them it answers a 422. */
const MONTHS_MIN = 1;
const MONTHS_MAX = 240;

type Stage =
  | "patron_lock_months"
  | "patron_anonymise_months"
  | "patron_delete_months";

/** Each stage's field, in the order a lapsed patron reaches them, with the server's default. */
const STAGES: readonly { key: Stage; label: MessageKey; fallback: number }[] = [
  { key: "patron_lock_months", label: "patronLifecycle.lock", fallback: 24 },
  {
    key: "patron_anonymise_months",
    label: "patronLifecycle.anonymise",
    fallback: 30,
  },
  {
    key: "patron_delete_months",
    label: "patronLifecycle.delete",
    fallback: 36,
  },
];

type Drafts = Record<Stage, string>;

function storedDrafts(settings: SettingsOut): Drafts {
  const entries = STAGES.map(({ key, fallback }) => [
    key,
    String(settings[key] ?? fallback),
  ]);
  return Object.fromEntries(entries) as Drafts;
}

/** The three counts as the server takes them, or null while any would be refused. */
function wholeMonths(drafts: Drafts): Record<Stage, number> | null {
  const parsed: Partial<Record<Stage, number>> = {};
  for (const { key } of STAGES) {
    const months = Number(drafts[key]);
    const whole = /^\d+$/.test(drafts[key].trim());
    if (!whole || months < MONTHS_MIN || months > MONTHS_MAX) return null;
    parsed[key] = months;
  }
  return parsed as Record<Stage, number>;
}

interface PatronLifecycleSectionProps {
  settings: SettingsOut;
  isSaving: boolean;
  saveError: unknown;
  onSave: (data: SettingsUpdate) => void;
}

/**
 * The patron lifecycle (ticket 875, owner Q400): a patron with no loan and no
 * sign in for so many months is locked, then anonymised, then deleted. Off
 * until an admin switches it on, since turning it on over years of lapsed
 * patrons deletes the oldest at the next tick.
 *
 * **The months are drafts saved together**, as `DaysField`'s count is: bound
 * straight to the stored value, clearing a field to type 30 would snap back.
 */
export default function PatronLifecycleSection({
  settings,
  isSaving,
  saveError,
  onSave,
}: PatronLifecycleSectionProps) {
  const { t } = useTranslation();
  const [drafts, setDrafts] = useState<Drafts>(() => storedDrafts(settings));
  const parsed = wholeMonths(drafts);
  const stored = storedDrafts(settings);
  const dirty = STAGES.some(({ key }) => drafts[key] !== stored[key]);
  const switchedOn = settings.patron_lifecycle_enabled ?? false;
  // The write a count was asked for, exactly as it was sent. Never the drafts
  // as they are now: edited under the 409, they would carry months the count
  // was not taken for, and the server takes a matching total for them.
  const [asked, setAsked] = useState<SettingsUpdate | null>(null);
  const send = (write: SettingsUpdate) => {
    setAsked(write);
    onSave(write);
  };

  return (
    <SettingsSection title={t("patronLifecycle.title")} icon="user">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("patronLifecycle.explain")}
      </p>
      <div className="mt-4">
        <ToggleField
          label={t("patronLifecycle.enabled")}
          hint={t("patronLifecycle.enabledHint")}
          checked={switchedOn}
          disabled={isSaving}
          onChange={(checked) => send({ patron_lifecycle_enabled: checked })}
        />
      </div>
      <div className="mt-4 flex flex-wrap gap-4 items-end">
        {STAGES.map(({ key, label }) => (
          <div key={key} className="space-y-1.5">
            <label
              htmlFor={key}
              className="block text-xs font-medium text-paper-600 dark:text-paper-300"
            >
              {t(label)}
            </label>
            <input
              id={key}
              type="number"
              min={MONTHS_MIN}
              max={MONTHS_MAX}
              value={drafts[key]}
              onChange={(event) =>
                setDrafts({ ...drafts, [key]: event.target.value })
              }
              className="w-24 px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
            />
          </div>
        ))}
        {dirty && parsed !== null && (
          <button
            type="button"
            disabled={isSaving}
            onClick={() => send(parsed)}
            className="px-3 py-1.5 rounded-lg bg-accent-fill text-on-accent text-xs font-medium hover:bg-accent-fill-hover disabled:opacity-40 transition-colors"
          >
            {isSaving ? t("common.saving") : t("patronLifecycle.save")}
          </button>
        )}
      </div>
      <LifecycleRefusal
        error={saveError}
        asked={asked}
        confirmLabel={
          switchedOn
            ? t("patronLifecycle.confirmMonths")
            : t("patronLifecycle.confirm")
        }
        onSave={onSave}
      />
    </SettingsSection>
  );
}

/** What switching the lifecycle on would do now, as the server counted it. */
interface PendingReach {
  count: number;
  lock: number;
  anonymise: number;
  delete: number;
}

/**
 * A switch on, or months shortened while on, awaiting its count, with the
 * button that sends the same write again with it, as the loan retention's
 * period is confirmed; or any other failure.
 */
function LifecycleRefusal({
  error,
  asked,
  confirmLabel,
  onSave,
}: {
  error: unknown;
  asked: SettingsUpdate | null;
  confirmLabel: string;
  onSave: (data: SettingsUpdate) => void;
}) {
  const { t } = useTranslation();
  if (error == null) return null;
  const pending = pendingReach(error);
  if (pending === null || asked === null) {
    return (
      <ErrorState error={error} fallback={t("common.somethingWentWrong")} />
    );
  }
  return (
    <div role="alert" className="mt-4 space-y-2 text-sm">
      <p>
        {t("patronLifecycle.confirmCounts", {
          lock: pending.lock,
          anonymise: pending.anonymise,
          delete: pending.delete,
        })}
      </p>
      <Button
        variant="danger"
        onClick={() =>
          onSave({ ...asked, patron_lifecycle_confirm_count: pending.count })
        }
      >
        {confirmLabel}
      </Button>
    </div>
  );
}

/** The counts a lifecycle write awaits confirmation of, or null. */
function pendingReach(error: unknown): PendingReach | null {
  if (!(error instanceof ApiError)) return null;
  if (error.code !== "lifecycle_unconfirmed") return null;
  if (error.count === undefined) return null;
  const { lock = 0, anonymise = 0, delete: deleted = 0 } = error.counts ?? {};
  return { count: error.count, lock, anonymise, delete: deleted };
}
