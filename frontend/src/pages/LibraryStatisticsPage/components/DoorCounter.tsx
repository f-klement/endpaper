import { useState } from "react";
import { ApiError } from "../../../api/mutator";
import { Button, ErrorState, Spinner, errorText } from "../../../components";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { useDoorCounter } from "../hooks";

/** The server's code for a token asked for under proxy auth, where it is refused. */
const UNDER_PROXY = "counter_under_proxy";

/**
 * The hours tab's door counter, an admin's alone: the token a counter posts
 * its file with. **Closing the panel unmounts it**, and with it the one copy of
 * a token just issued, which the server cannot give back.
 */
export default function DoorCounter() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <section className="flex flex-col gap-3 text-sm">
      <h2 className="font-medium">{t("libraryStats.counter.title")}</h2>
      <div>
        <Button
          variant="secondary"
          size="sm"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open
            ? t("libraryStats.counter.close")
            : t("libraryStats.counter.open")}
        </Button>
      </div>
      {open && <CounterPanel />}
    </section>
  );
}

type Counter = ReturnType<typeof useDoorCounter>;

function CounterPanel() {
  const { t } = useTranslation();
  const counter = useDoorCounter();
  if (counter.isLoading) return <Spinner label={t("libraryStats.loading")} />;
  if (counter.error || !counter.counter) {
    return (
      <ErrorState
        error={counter.error}
        fallback={t("libraryStats.couldNotLoad")}
      />
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("libraryStats.counter.hint")}
      </p>
      <Credentials counter={counter} />
      <Status counter={counter} />
      <Buttons counter={counter} />
      <Refusal counter={counter} />
    </div>
  );
}

/** The address the counter posts to, and the token while it is on screen. */
function Credentials({ counter }: { counter: Counter }) {
  const { t } = useTranslation();
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
      <dt className="text-paper-600 dark:text-paper-400">
        {t("libraryStats.counter.address")}
      </dt>
      <dd className="font-mono break-all">{counter.address}</dd>
      {counter.token !== null && (
        <>
          <dt className="text-paper-600 dark:text-paper-400">
            {t("libraryStats.counter.token")}
          </dt>
          <dd className="font-mono break-all">{counter.token}</dd>
        </>
      )}
    </dl>
  );
}

/** One sentence on the token: just issued, none in force, or its dates. */
function Status({ counter }: { counter: Counter }) {
  const { t, locale } = useTranslation();
  const held = counter.counter;
  let text = t("libraryStats.counter.none");
  if (counter.token !== null) text = t("libraryStats.counter.shownOnce");
  else if (held?.issued) {
    text = t("libraryStats.counter.inForce", {
      issued: numericDate(held.issued_at, locale),
      ends: numericDate(held.ends_at, locale),
    });
  }
  return <p role="status">{text}</p>;
}

function Buttons({ counter }: { counter: Counter }) {
  const { t } = useTranslation();
  const issued = counter.counter?.issued === true;
  return (
    <div className="flex flex-wrap gap-2">
      <Button
        size="sm"
        onClick={counter.issue}
        isLoading={counter.isSaving}
        disabled={counter.isSaving}
      >
        {issued
          ? t("libraryStats.counter.reissue")
          : t("libraryStats.counter.issue")}
      </Button>
      {issued && (
        <Button
          size="sm"
          variant="secondary"
          onClick={counter.revoke}
          disabled={counter.isSaving}
        >
          {t("libraryStats.counter.revoke")}
        </Button>
      )}
    </div>
  );
}

/** Why the last write was refused: a proxy by its code, else as the server says. */
function Refusal({ counter }: { counter: Counter }) {
  const { t } = useTranslation();
  if (!counter.refused) return null;
  const underProxy =
    counter.refused instanceof ApiError && counter.refused.code === UNDER_PROXY;
  return (
    <p role="alert" className="text-danger-700 dark:text-danger-300">
      {underProxy
        ? t("libraryStats.counter.underProxy")
        : errorText(counter.refused, t("libraryStats.counter.couldNotSave"), t)}
    </p>
  );
}
