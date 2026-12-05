import { useMemo, useState } from "react";

import type { CatalogueSourceOut } from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { useSourceForks } from "../hooks";

/**
 * The bounds `SourceForkIn.timeout_seconds` states, its minimum and its
 * maximum. **The server is the authority** and refuses a value outside them
 * with a 422 drawn below; these copies only keep the button from offering a
 * value that would be refused. `SourceFork.test.tsx` reads both out of the
 * committed `openapi.json` and holds the field to them, so a bound moved on
 * the server reds there rather than the screen refusing what the server takes.
 */
const TIMEOUT_FLOOR_SECONDS = 0.1;
const TIMEOUT_CEILING_SECONDS = 10;

/**
 * One seeded source's timeout, and this library's own bound on it.
 *
 * **The timeout alone** (owner, Q214): a fork keeps the source's address,
 * transport and query shape, so nothing else is offered. The bound in force is
 * shown beside the shipped one and the measured time, because the reason to
 * edit is a slow catalogue, and the measured figure is what says whether the
 * shipped bound is too tight.
 *
 * Library mode only; `ProviderSection` decides that.
 */
export default function SourceFork({
  row,
  name,
}: {
  row: CatalogueSourceOut;
  name: string;
}) {
  const { t, locale } = useTranslation();
  const forks = useSourceForks();
  const seconds = useMemo(
    () => new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }),
    [locale],
  );
  const [typed, setTyped] = useState("");
  // **The field's own number, never a parse of the shown text**: a number
  // input reports a decimal point whatever the language, so German "2,5" is
  // never read here.
  const wanted = Number(typed);
  const acceptable = isAcceptable(wanted, row.timeout);

  if (row.timeout == null) return null;

  return (
    <div className="mt-2 space-y-1 text-xs text-paper-600 dark:text-paper-400">
      <BoundFacts row={row} timeout={row.timeout} seconds={seconds} />
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (!acceptable) return;
          forks.fork(row.source, wanted, () => setTyped(""));
        }}
      >
        <input
          type="number"
          inputMode="decimal"
          min={TIMEOUT_FLOOR_SECONDS}
          max={TIMEOUT_CEILING_SECONDS}
          step="any"
          value={typed}
          placeholder={seconds.format(row.timeout)}
          aria-label={t("providers.fork.label", {
            name,
            ceiling: seconds.format(TIMEOUT_CEILING_SECONDS),
          })}
          onChange={(event) => setTyped(event.target.value)}
          className="w-24 rounded border border-paper-300 bg-white px-2 py-1 text-sm text-paper-900 dark:border-paper-700 dark:bg-paper-900 dark:text-paper-100"
        />
        <Button
          type="submit"
          variant="secondary"
          size="sm"
          disabled={!acceptable || forks.isWorking}
          aria-label={t("providers.fork.saveLabel", { name })}
        >
          {t("providers.fork.save")}
        </Button>
        {row.forked && (
          <Button
            variant="secondary"
            size="sm"
            disabled={forks.isWorking}
            aria-label={t("providers.fork.revertLabel", { name })}
            onClick={() => forks.revert(row.source)}
          >
            {t("providers.fork.revert")}
          </Button>
        )}
      </form>
      {forks.error != null && (
        <ErrorState error={forks.error} fallback={t("providers.fork.failed")} />
      )}
    </div>
  );
}

/**
 * Whether `wanted` is a bound worth sending: within what the server states and
 * not the one already in force. An empty field reads as 0, under the floor.
 */
function isAcceptable(wanted: number, current: number | null | undefined) {
  return (
    Number.isFinite(wanted) &&
    wanted >= TIMEOUT_FLOOR_SECONDS &&
    wanted <= TIMEOUT_CEILING_SECONDS &&
    wanted !== current
  );
}

/** The bound in force and whether it is edited, then the shipped and measured ones. */
function BoundFacts({
  row,
  timeout,
  seconds,
}: {
  row: CatalogueSourceOut;
  timeout: number;
  seconds: Intl.NumberFormat;
}) {
  const { t } = useTranslation();
  return (
    <>
      <p>
        {t("providers.fork.bound", { timeout: seconds.format(timeout) })}
        {row.forked && (
          <>
            {" "}
            <span className="font-medium text-amber-800 dark:text-amber-300">
              {t("providers.fork.edited")}
            </span>
          </>
        )}
      </p>
      <p>
        {row.shipped_timeout == null
          ? t("providers.fork.noShipped")
          : t("providers.fork.shipped", {
              timeout: seconds.format(row.shipped_timeout),
            })}{" "}
        {row.measured_p90 == null
          ? t("providers.fork.notMeasured")
          : t("providers.fork.measured", {
              p90: seconds.format(row.measured_p90),
            })}
      </p>
    </>
  );
}
