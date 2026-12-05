import type { OpenAccessOfferOut } from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import { safeHref } from "../../../lib/safeHref";

interface OpenAccessPanelProps {
  offer: OpenAccessOfferOut | null;
  onAsk: () => void;
  isAsking: boolean;
  onAccept: (halves: { doi: boolean; link: boolean }) => void;
  isAccepting: boolean;
  error: unknown;
}

/**
 * A free legal online copy of this book, found by Crossref and Unpaywall.
 *
 * **Nothing is asked until the button is pressed**, since asking sends the
 * book's ISBN to both services, and nothing is kept until a member keeps it.
 * The copy's licence and version are Unpaywall's own words, shown so a member
 * can judge the copy first. The href comes from `safeHref`, as every link
 * on this page does.
 */
export default function OpenAccessPanel({
  offer,
  onAsk,
  isAsking,
  onAccept,
  isAccepting,
  error,
}: OpenAccessPanelProps) {
  const { t } = useTranslation();

  return (
    <div className="mt-4">
      <h3 className="text-sm font-medium text-paper-800 dark:text-paper-200">
        {t("openAccess.section")}
      </h3>
      {offer == null ? (
        <AskButton onAsk={onAsk} isAsking={isAsking} />
      ) : (
        <div className="mt-2 space-y-1 text-sm text-paper-700 dark:text-paper-200">
          <DoiLine offer={offer} />
          <CopyLine offer={offer} />
          <KeepButtons
            halves={newHalves(offer)}
            onAccept={onAccept}
            isAccepting={isAccepting}
          />
        </div>
      )}
      {error != null && (
        <div className="mt-2">
          <ErrorState error={error} fallback={t("openAccess.failed")} />
        </div>
      )}
    </div>
  );
}

/** The button that asks, before any offer: nothing leaves until it is pressed. */
function AskButton({
  onAsk,
  isAsking,
}: {
  onAsk: () => void;
  isAsking: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className="mt-2 space-y-1">
      <Button size="sm" disabled={isAsking} onClick={onAsk}>
        {isAsking ? t("openAccess.asking") : t("openAccess.ask")}
      </Button>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("openAccess.askHint")}
      </p>
    </div>
  );
}

/** The DOI Crossref answered, whether the book already carries it, or that there is none. */
function DoiLine({ offer }: { offer: OpenAccessOfferOut }) {
  const { t } = useTranslation();
  if (offer.doi == null) return <p>{t("openAccess.noDoi")}</p>;
  return (
    <p>
      {t(offer.doi_stored ? "openAccess.doiKept" : "openAccess.doi", {
        doi: offer.doi,
      })}
    </p>
  );
}

/** Which halves of the offer the book lacks, and so may keep. */
function newHalves(offer: OpenAccessOfferOut): { doi: boolean; link: boolean } {
  return {
    doi: offer.doi != null && !offer.doi_stored,
    link: offer.open_copy != null && !offer.link_stored,
  };
}

/** A button per half the book lacks, and one for both where it lacks both. */
function KeepButtons({
  halves,
  onAccept,
  isAccepting,
}: {
  halves: { doi: boolean; link: boolean };
  onAccept: (halves: { doi: boolean; link: boolean }) => void;
  isAccepting: boolean;
}) {
  const { t } = useTranslation();
  if (!halves.doi && !halves.link) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {halves.doi && (
        <Button
          size="sm"
          disabled={isAccepting}
          onClick={() => onAccept({ doi: true, link: false })}
        >
          {t("openAccess.keepDoi")}
        </Button>
      )}
      {halves.link && (
        <Button
          size="sm"
          disabled={isAccepting}
          onClick={() => onAccept({ doi: false, link: true })}
        >
          {t("openAccess.keepLink")}
        </Button>
      )}
      {halves.doi && halves.link && (
        <Button
          size="sm"
          disabled={isAccepting}
          onClick={() => onAccept({ doi: true, link: true })}
        >
          {t("openAccess.keepBoth")}
        </Button>
      )}
    </div>
  );
}

/**
 * What Unpaywall said of the copy, or why it was not asked. Nothing without a
 * DOI, which is all Unpaywall is asked by: the line above already says so.
 */
function CopyLine({ offer }: { offer: OpenAccessOfferOut }) {
  const { t } = useTranslation();
  const copy = offer.open_copy;
  if (offer.doi == null) return null;
  if (!offer.copy_asked) return <p>{t("openAccess.notAsked")}</p>;
  if (copy == null) return <p>{t("openAccess.noCopy")}</p>;
  const target = safeHref(copy.url);
  const words = [copy.license, copy.version].filter(Boolean).join(", ");
  return (
    <p className="break-all">
      {target ? (
        <a
          href={target}
          target="_blank"
          rel="noopener noreferrer"
          className="text-accent-600 hover:text-accent-800 underline dark:text-accent-400 dark:hover:text-accent-300"
        >
          {copy.url}
        </a>
      ) : (
        copy.url
      )}
      {words && (
        <span className="ml-2 text-xs text-paper-600 dark:text-paper-400">
          {words}
        </span>
      )}
      {offer.link_stored && (
        <span className="ml-2 text-xs text-paper-600 dark:text-paper-400">
          {t("openAccess.linkKept")}
        </span>
      )}
    </p>
  );
}
