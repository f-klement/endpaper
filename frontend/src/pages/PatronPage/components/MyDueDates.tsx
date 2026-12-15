/**
 * The patron's due dates feed (ticket 881): a secret address a calendar app
 * subscribes to. Off, it explains and offers one; just made, it shows the
 * address once, with a warning that it names the patron's loans; on, it
 * offers a new address, which ends the old one, and Stop. **Never drawn at a
 * Lectern**, which stands in a public room; the server refuses it there too.
 */

import { useState } from "react";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation } from "../../../i18n";
import { usePatronOwnDueFeed, type UsePatronDueFeedResult } from "../hooks";

export default function MyDueDates({ signedIn }: { signedIn: boolean }) {
  const { t } = useTranslation();
  const feed = usePatronOwnDueFeed(signedIn);
  return (
    <section
      aria-labelledby="my-due-dates"
      className="space-y-2 text-sm text-paper-700 dark:text-paper-300"
    >
      <h3
        id="my-due-dates"
        className="text-base font-semibold text-paper-900 dark:text-paper-100"
      >
        {t("patron.dueFeed.title")}
      </h3>
      <FeedBody feed={feed} />
      {feed.failed && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t("patron.dueFeed.couldNotChange")}
        </p>
      )}
    </section>
  );
}

function FeedBody({ feed }: { feed: UsePatronDueFeedResult }) {
  const { t } = useTranslation();
  if (feed.on === undefined) {
    return feed.error != null ? (
      <ErrorState
        error={feed.error}
        fallback={t("patron.dueFeed.couldNotLoad")}
      />
    ) : (
      <Spinner label={t("common.loading")} />
    );
  }
  if (!feed.on) {
    return (
      <>
        <p>{t("patron.dueFeed.explain")}</p>
        <Button size="sm" onClick={feed.open} isLoading={feed.isOpening}>
          {t("patron.dueFeed.make")}
        </Button>
      </>
    );
  }
  return (
    <>
      {/* Keyed by path: a new address starts fresh, or "Copied." would stand beside one never copied. */}
      {feed.path !== null ? (
        <Address key={feed.path} path={feed.path} />
      ) : (
        <p>{t("patron.dueFeed.on")}</p>
      )}
      <p>{t("patron.dueFeed.renewHint")}</p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          size="sm"
          onClick={feed.open}
          isLoading={feed.isOpening}
        >
          {t("patron.dueFeed.renew")}
        </Button>
        <Button
          variant="secondary"
          size="sm"
          onClick={feed.close}
          isLoading={feed.isClosing}
        >
          {t("patron.dueFeed.stop")}
        </Button>
      </div>
    </>
  );
}

/**
 * The address just made, after the origin this page was loaded from, since
 * the server answers a path and never a host a caller could choose.
 *
 * **The https address is the one to paste, and copying it is the main
 * action**: some calendar apps fetch a `webcal:` address over plain http
 * first, so the secret would cross the network in clear before the server
 * could refuse it. The `webcal:` link stays, second, for a phone that hands
 * it to its calendar app.
 */
function Address({ path }: { path: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const address = `${window.location.origin}${path}`;
  const webcal = `webcal://${window.location.host}${path}`;
  const copy = () => {
    // A refused copy leaves the field, which selects itself on focus.
    navigator.clipboard.writeText(address).then(
      () => setCopied(true),
      () => setCopied(false),
    );
  };
  return (
    <div className="space-y-2">
      <label className="flex flex-col gap-1">
        {t("patron.dueFeed.address")}
        <input
          readOnly
          className="field font-mono"
          value={address}
          onFocus={(event) => event.target.select()}
        />
      </label>
      <p>{t("patron.dueFeed.paste")}</p>
      <p>{t("patron.dueFeed.private")}</p>
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" onClick={copy}>
          {t("patron.dueFeed.copy")}
        </Button>
        {copied && <span role="status">{t("patron.dueFeed.copied")}</span>}
        <a href={webcal} className="underline">
          {t("patron.dueFeed.subscribe")}
        </a>
      </div>
    </div>
  );
}
