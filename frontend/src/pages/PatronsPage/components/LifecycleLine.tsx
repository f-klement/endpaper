import type { PatronOut } from "../../../api/generated/model";
import { ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { useUnlock } from "../hooks";

const STAMP = "text-xs font-medium text-danger-600 mt-2 dark:text-danger-300";

/**
 * Where the patron lifecycle has taken this patron (ticket 875, owner Q400):
 * anonymised, waiting for deletion, or locked, with the admin's way to lift
 * the lock. Nothing for a patron it has not reached.
 */
export default function LifecycleLine({ patron }: { patron: PatronOut }) {
  const { t, locale } = useTranslation();
  const unlocking = useUnlock();
  if (patron.anonymised_at != null) {
    return (
      <p className={STAMP}>
        {t("patronLifecycle.anonymisedOn", {
          date: numericDate(patron.anonymised_at, locale),
        })}
      </p>
    );
  }
  if (patron.locked_at == null) return null;
  return (
    <div>
      <p className={STAMP}>
        {t("patronLifecycle.lockedOn", {
          date: numericDate(patron.locked_at, locale),
        })}{" "}
        <button
          type="button"
          disabled={unlocking.isBusy}
          onClick={() => unlocking.unlock(patron)}
          className="text-xs text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400"
        >
          {t("patronLifecycle.unlock")}
        </button>
      </p>
      {unlocking.error != null && (
        <ErrorState
          error={unlocking.error}
          fallback={t("patronLifecycle.couldNotUnlock")}
        />
      )}
    </div>
  );
}
