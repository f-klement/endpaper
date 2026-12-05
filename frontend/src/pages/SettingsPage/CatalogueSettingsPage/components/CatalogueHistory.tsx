import { useMemo } from "react";

import {
  CatalogueSource,
  type CatalogueRosterEventOut,
  RegisteredCatalogue,
  type RosterAction,
  type SettingsOut,
} from "../../../../api/generated/model";
import { ErrorState } from "../../../../components";
import { type Translate, useTranslation } from "../../../../i18n";
import type { MessageKey } from "../../../../i18n/en";
import { catalogueName } from "../../../../lib/catalogueName";
import { clockTime, shortMonthDate } from "../../../../lib/date";
import { useCatalogueHistory } from "../hooks";

/** One sentence per action, typed so a new action cannot go undescribed. */
const ACTION_TEXT: Record<RosterAction, MessageKey> = {
  forked: "providers.history.forked",
  fork_edited: "providers.history.fork_edited",
  fork_reverted: "providers.history.fork_reverted",
  list_reset: "providers.history.list_reset",
  plan_changed: "providers.history.plan_changed",
  picked: "providers.history.picked",
  dropped: "providers.history.dropped",
  added: "providers.history.added",
  removed: "providers.history.removed",
  enabled: "providers.history.enabled",
  disabled: "providers.history.disabled",
  restored: "providers.history.restored",
};

/** Every key the catalogue names, seeded or from the registry. */
const NAMED = new Set<string>([
  ...Object.values(CatalogueSource),
  ...Object.values(RegisteredCatalogue),
]);

/**
 * Who changed this library's catalogue configuration, what and when.
 *
 * **Library mode only**, as the route is: outside it nothing is asked and
 * nothing is drawn. An institution has to justify its sources to somebody
 * else (owner, Q215), so every change is listed, newest first, with who made
 * it.
 */
export default function CatalogueHistory({
  settings,
}: {
  settings: SettingsOut;
}) {
  const { t } = useTranslation();
  const library = settings.library_mode ?? false;
  const history = useCatalogueHistory(library, settings);
  if (!library) return null;
  return (
    <section aria-labelledby="catalogue-history-title" className="space-y-2">
      <h3
        id="catalogue-history-title"
        className="text-sm font-medium text-paper-800 dark:text-paper-200"
      >
        {t("providers.history.title")}
      </h3>
      {history.error != null && (
        <ErrorState
          error={history.error}
          fallback={t("providers.history.failed")}
        />
      )}
      {history.events?.length === 0 && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("providers.history.empty")}
        </p>
      )}
      {history.events !== undefined && history.events.length > 0 && (
        <ol className="space-y-1">
          {history.events.map((event) => (
            <HistoryEntry key={event.id} event={event} />
          ))}
        </ol>
      )}
    </section>
  );
}

function HistoryEntry({ event }: { event: CatalogueRosterEventOut }) {
  const { t, locale } = useTranslation();
  const seconds = useMemo(
    () => new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }),
    [locale],
  );
  const timeout = (side: CatalogueRosterEventOut["before"]) => {
    const value = side?.timeout_seconds;
    return typeof value === "number" ? seconds.format(value) : "";
  };
  const key =
    event.action === null
      ? "providers.history.unknown"
      : ACTION_TEXT[event.action];
  return (
    <li className="text-xs text-paper-600 dark:text-paper-400">
      <time dateTime={event.changed_at} className="tabular-nums">
        {shortMonthDate(event.changed_at, locale)}{" "}
        {clockTime(event.changed_at, locale)}
      </time>
      {": "}
      {t(key, {
        actor: event.actor_name,
        name: subjectName(event, t),
        before: timeout(event.before),
        after: timeout(event.after),
      })}
    </li>
  );
}

/**
 * What a row is about, in words: the catalogue's own name where the message
 * catalogue holds one, so the German screen names it in German; otherwise the
 * name the row recorded, which a registry entry from a newer build carries;
 * otherwise the key itself.
 */
function subjectName(event: CatalogueRosterEventOut, t: Translate): string {
  const subject = event.subject;
  if (subject === null) return "";
  if (NAMED.has(subject)) {
    return t(catalogueName(subject as CatalogueSource | RegisteredCatalogue));
  }
  const recorded = event.after?.name ?? event.before?.name;
  return typeof recorded === "string" ? recorded : subject;
}
