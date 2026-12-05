import { Link } from "react-router-dom";

import type { Conformance, LegalPages } from "../../api/generated/model";
import { useLibraryMode } from "../../app/hooks";
import { useTranslation, type MessageKey } from "../../i18n";
import {
  LEGAL_KINDS,
  legalPathOf,
  legalTargetOf,
  type LegalKind,
  type LegalTarget,
} from "../../lib/legalText";
import { usePublicLegalPages } from "../hooks";
import LegalText from "./LegalText";

const LINK = "font-medium text-accent-700 dark:text-accent-300";

/** Each page's name, as a link and as its page's heading. */
export const LEGAL_TITLE: Record<LegalKind, MessageKey> = {
  imprint: "legal.imprint",
  privacy: "legal.privacy",
  accessibility: "legal.accessibility",
};

const CONFORMANCE: Record<Conformance, MessageKey> = {
  full: "legal.conformanceFull",
  partial: "legal.conformancePartial",
  none: "legal.conformanceNone",
};

/**
 * The address and legal links under a page open to the internet on a library:
 * the public catalogue, `/login`, the device doors, a patron's sign in, join
 * and reset, and the landing of a library that publishes no catalogue (owner
 * Q232: a privacy notice belongs where data is collected). One component, so
 * the rationed read and its gate on library mode are written once; a
 * household asks nothing and draws nothing.
 */
export function LegalFooter({ className }: { className?: string }) {
  const libraryMode = useLibraryMode();
  const { pages } = usePublicLegalPages(libraryMode);
  return <LegalLinks pages={pages} className={className} />;
}

interface LegalLinksProps {
  /** The public read's answer; undefined draws nothing. */
  pages: LegalPages | undefined;
  className?: string;
  /**
   * Open a page in place rather than follow a link: a Lectern leaves its own
   * screen for no address, so every page there opens as a dialog.
   */
  onOpen?: (kind: LegalKind) => void;
}

/**
 * The library's address and links to its imprint, privacy notice and
 * accessibility statement (ticket 872, owner Q232), from the public read:
 * `LegalFooter` draws them under each public page, and the Lectern its own
 * way. A page with neither a text nor a link is left out; with nothing to
 * show at all, nothing is drawn.
 */
export default function LegalLinks({
  pages,
  onOpen,
  className = "",
}: LegalLinksProps) {
  const { t } = useTranslation();
  if (pages === undefined) return null;
  const shown = shownPages(pages);
  if (shown.length === 0 && !pages.address) return null;
  return (
    <nav
      aria-label={t("legal.links")}
      className={`space-y-2 text-sm text-paper-600 dark:text-paper-400 ${className}`}
    >
      {pages.address && (
        <address
          aria-label={t("legal.address")}
          className="not-italic whitespace-pre-line"
        >
          {pages.address}
        </address>
      )}
      {shown.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {shown.map(({ kind, target }) => (
            <li key={kind}>
              <LegalLink kind={kind} target={target} onOpen={onOpen} />
            </li>
          ))}
        </ul>
      )}
    </nav>
  );
}

function shownPages(
  pages: LegalPages,
): { kind: LegalKind; target: NonNullable<LegalTarget> }[] {
  return LEGAL_KINDS.flatMap((kind) => {
    const target = legalTargetOf(pages[kind]);
    return target === null ? [] : [{ kind, target }];
  });
}

function LegalLink({
  kind,
  target,
  onOpen,
}: {
  kind: LegalKind;
  target: NonNullable<LegalTarget>;
  onOpen?: (kind: LegalKind) => void;
}) {
  const { t } = useTranslation();
  const label = t(LEGAL_TITLE[kind]);
  if (onOpen) {
    return (
      <button type="button" className={LINK} onClick={() => onOpen(kind)}>
        {label}
      </button>
    );
  }
  if ("external" in target) {
    return (
      <a href={target.external} className={LINK} rel="noopener noreferrer">
        {label}
      </a>
    );
  }
  return (
    <Link to={legalPathOf(kind)} className={LINK}>
      {label}
    </Link>
  );
}

/** Stands for the address in the sentence that names it, so a link can go there. */
const ADDRESS_MARK = "\u0001";

/**
 * One page's body: the accessibility statement's conformance status first,
 * then the text, or the sentence naming where the library publishes it. With
 * `followable` false, as on a Lectern, that address is printed and not linked.
 */
export function LegalPageBody({
  kind,
  pages,
  followable,
}: {
  kind: LegalKind;
  pages: LegalPages;
  followable: boolean;
}) {
  const { t } = useTranslation();
  const conformance = conformanceOf(kind, pages);
  return (
    <div className="space-y-3">
      {conformance && (
        <p className="text-sm font-medium">{t(CONFORMANCE[conformance])}</p>
      )}
      <PageWords page={pages[kind]} followable={followable} />
    </div>
  );
}

/** Only the accessibility statement carries a conformance status. */
function conformanceOf(kind: LegalKind, pages: LegalPages) {
  return kind === "accessibility" ? pages.accessibility?.conformance : null;
}

/** The text written here, the sentence naming where it lives, or neither. */
function PageWords({
  page,
  followable,
}: {
  page: LegalPages[LegalKind];
  followable: boolean;
}) {
  const { t } = useTranslation();
  const target = legalTargetOf(page);
  if (target === null) return <p className="text-sm">{t("legal.unwritten")}</p>;
  if ("external" in target)
    return <Elsewhere link={target.external} followable={followable} />;
  return <LegalText text={page?.text ?? ""} followable={followable} />;
}

function Elsewhere({
  link,
  followable,
}: {
  link: string;
  followable: boolean;
}) {
  const { t } = useTranslation();
  if (!followable)
    return <p className="text-sm">{t("legal.elsewhere", { link })}</p>;
  const [before, after] = t("legal.elsewhere", { link: ADDRESS_MARK }).split(
    ADDRESS_MARK,
  );
  return (
    <p className="text-sm">
      {before}
      <a href={link} className={LINK} rel="noopener noreferrer">
        {link}
      </a>
      {after}
    </p>
  );
}
