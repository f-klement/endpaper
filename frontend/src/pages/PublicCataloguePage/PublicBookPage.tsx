import { useId, useState, type FormEvent, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import {
  TagCategory,
  type PublicAvailability,
  type LibraryBookOut,
  type PublicClassificationOut,
} from "../../api/generated/model";
import { Button, EmptyState, ErrorState, Spinner } from "../../components";
import {
  KIND_LABEL,
  classLine,
  copyCallNumbers,
  headingKind,
} from "../../lib/classificationLabels";
import { safeHref } from "../../lib/safeHref";
import {
  tagName,
  useTranslation,
  type MessageKey,
  type Translate,
} from "../../i18n";
import { Page } from "../components";
import CoverImage from "../components/CoverImage";
import { FORMAT_LABELS, TAG_PILL_CLASSES, originLabel } from "../types";
import PublicShell from "./components/PublicShell";
import { catalogueLink } from "./PublicCataloguePage";
import {
  useAskForIt,
  useCountTheVisit,
  useKeepOnList,
  usePublicAvailability,
  usePublicBook,
  useReportAProblem,
  type ListRefusal,
  type RequestRefusal,
  type UseAskForItResult,
  type UseKeepOnListResult,
  type UsePublicBookResult,
  type Withdrew,
} from "./hooks";

/**
 * The bibliographic facts a record carries, as label and value pairs in the
 * order the page lists them. A fact the record does not carry is left out
 * rather than shown empty, except the record's source, which is unknown
 * rather than absent. So is a year of zero: the schema's MIN_YEAR is 1,
 * so a 0 is not a year.
 *
 * Exported so its own test can state the rule without rendering a page. The
 * series carries a third element, where it links: the catalogue narrowed to it.
 */
export function publicFacts(book: LibraryBookOut, t: Translate): Fact[] {
  const candidates: [MessageKey, string | null | undefined, Linked?][] = [
    ["public.fact.isbn", book.isbn],
    ["public.fact.publisher", book.publisher],
    ["public.fact.year", book.year ? String(book.year) : null],
    ["public.fact.language", book.language],
    ["public.fact.pages", pagesFact(book.page_count)],
    ["public.fact.format", book.format ? t(FORMAT_LABELS[book.format]) : null],
    ["public.fact.series", seriesFact(book), seriesLink(book)],
    // Library mode only: a household response has no such key. Every place
    // a held copy of the title stands, so one line however many copies.
    ["public.fact.location", book.locations?.join(", ")],
    // Library mode only, as the location is: each held copy's shelf prefix and
    // own number, else the class numbers, as the station draws it, so a reader
    // can find a copy shelved apart (owner, Q356).
    [
      "public.fact.callNumber",
      copyCallNumbers(
        book.call_numbers,
        classLine(book.classifications, t),
      ).join(", "),
    ],
    // Always present: a row older than the column reads as unknown, which is
    // a fact about the record rather than an absent one.
    ["origin.label", t(originLabel(book.record_origin))],
  ];
  const facts: Fact[] = [];
  for (const [key, value, link] of candidates) {
    if (value) facts.push(factOf(t(key), value, link));
  }
  return facts;
}

/** The page count as text, a zero included, or `null` when there is none. */
function pagesFact(count: number | null | undefined): string | null {
  return count === null || count === undefined ? null : String(count);
}

/** The series name, followed by its number when the record carries one. */
function seriesFact(book: LibraryBookOut): string | null {
  if (!book.series_name) return null;
  return book.series_index === null || book.series_index === undefined
    ? book.series_name
    : `${book.series_name} ${book.series_index}`;
}

/** Where a heading links, as `catalogueLink` gives it. */
type Linked = ReturnType<typeof catalogueLink>;

/** A label, its value, and where the value links when it is a heading. */
export type Fact = [string, string] | [string, string, Linked];

function factOf(label: string, value: string, link: Linked | undefined): Fact {
  return link === undefined ? [label, value] : [label, value, link];
}

/** The series by its name alone, the number left off: the whole series is the list. */
function seriesLink(book: LibraryBookOut): Linked | undefined {
  return book.series_name
    ? catalogueLink({ series: book.series_name })
    : undefined;
}

/**
 * One published record, read by somebody with no account.
 *
 * **Every field on screen comes off `LibraryBookOut`, and the one thing
 * fetched beside it is whether the title is on the shelf or on loan**, which
 * the server answers only when the library has switched it on. A signed in
 * patron also gets a button asking for the title at the desk, whose
 * answer carries only when it was asked. There is no
 * due date, no borrower, no reading status, no note and no member, because no
 * payload carries any of those: the column boundary is on the server, and
 * this page could not draw them if it tried.
 *
 * A book that is not published, does not exist, or is in the trash is the same
 * "not found", which is what the server answers and what this must not
 * undo: telling the three apart is exactly what a stranger counting through ids
 * would use to learn how many private books a library holds.
 *
 * The bibliographic facts are a `<dl>` rather than rows of styled `<div>`s: a
 * screen reader then reads "ISBN, 978..." as a pair instead of two unrelated
 * strings, which is the difference between a catalogue record and a wall of
 * text.
 */
export default function PublicBookPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const bookId = Number(id);
  const { book, isLoading, error, isMissing } = usePublicBook(bookId);
  useCountTheVisit();

  if (isLoading) {
    return (
      <PublicShell>
        <Spinner label={t("common.loading")} />
      </PublicShell>
    );
  }

  if (isMissing || !book) {
    return <MissingRecord error={error} isMissing={isMissing} />;
  }

  return (
    <PublicShell>
      <Page width="narrow">
        <Link
          to="/catalogue"
          className="inline-block mb-4 text-sm font-medium text-accent-700 dark:text-accent-300"
        >
          {t("public.backToCatalogue")}
        </Link>
        <RecordHeading book={book} />
        {book.online_only ? (
          <OnlineAccess book={book} />
        ) : (
          <>
            <Availability bookId={bookId} />
            <AskForIt key={bookId} bookId={bookId} />
          </>
        )}
        <KeepOnList key={`list-${bookId}`} bookId={bookId} />
        <ReportAProblem key={`report-${bookId}`} bookId={bookId} />
        <FactList facts={publicFacts(book, t)} />
        <ClassificationList classifications={book.classifications} />
        <TagList tags={book.tags} />
        <Note heading={t("book.description")} text={book.description} />
        <Note heading={t("book.contentsNote")} text={book.contents_note} />
      </Page>
    </PublicShell>
  );
}

/**
 * No record to draw: the server's "not found", or a failure that is not one.
 * The three kinds of "not found" stay one, as the page's docstring says.
 */
function MissingRecord({
  error,
  isMissing,
}: Pick<UsePublicBookResult, "error" | "isMissing">) {
  const { t } = useTranslation();
  return (
    <PublicShell>
      <Page width="narrow">
        {error && !isMissing ? (
          <ErrorState error={error} />
        ) : (
          <EmptyState
            icon="book"
            title={t("book.notFound")}
            hint={
              <Link
                to="/catalogue"
                className="text-accent-700 dark:text-accent-300"
              >
                {t("public.backToCatalogue")}
              </Link>
            }
          />
        )}
      </Page>
    </PublicShell>
  );
}

/** The cover, the title, the subtitle and the credit line. */
function RecordHeading({ book }: { book: LibraryBookOut }) {
  // `?? []` here, as `BookCard` does for `book.tags`, and `?.length` on the
  // other collections, because the generated types make a field with a server
  // side default optional.
  const authors = book.authors ?? [];
  return (
    <div className="flex gap-4 mb-6">
      <CoverImage
        src={book.cover_url}
        alt=""
        className="w-28 shrink-0 aspect-[2/3] rounded-xl bg-paper-100 dark:bg-paper-800 object-cover"
      />
      <div className="min-w-0">
        <h1 className="text-xl font-semibold text-paper-900 dark:text-paper-100">
          {book.title}
        </h1>
        {book.subtitle && (
          <p className="text-paper-700 dark:text-paper-300">{book.subtitle}</p>
        )}
        {authors.length > 0 && <CreditLine authors={authors} />}
      </div>
    </div>
  );
}

/** Stands in for the names while the whole phrase is translated, then split on. */
const CREDIT_SLOT = "";

/**
 * "by A, B", each name a link to the catalogue searched for it. The phrase is
 * translated whole with a placeholder in the names' place and split there, so
 * a language that puts the names first keeps its own order.
 */
function CreditLine({ authors }: { authors: string[] }) {
  const { t } = useTranslation();
  const [before, after = ""] = t("book.by", { author: CREDIT_SLOT }).split(
    CREDIT_SLOT,
  );
  return (
    <p className="mt-1 text-sm text-paper-600 dark:text-paper-400">
      {before}
      {keyedNames(authors).map(({ name, key }, index) => (
        <span key={key}>
          {index > 0 && ", "}
          <HeadingLink link={catalogueLink({ author: name })}>
            {name}
          </HeadingLink>
        </span>
      ))}
      {after}
    </p>
  );
}

/**
 * Each name with a key unique among them, a repeated name numbered: a credit
 * naming one person twice would otherwise give two siblings one key, and React
 * may drop one of the links.
 */
function keyedNames(names: readonly string[]): { name: string; key: string }[] {
  const seen = new Map<string, number>();
  return names.map((name) => {
    const count = (seen.get(name) ?? 0) + 1;
    seen.set(name, count);
    return { name, key: `${name}#${count}` };
  });
}

/**
 * A vendor's licensed ebook (ticket 896), in place of availability and the
 * ask: it stands on no shelf and is never put aside, so the server answers
 * its availability 404 and a request would only be refused. What a reader
 * needs instead is the way in, the record's own links, and the set's note,
 * which says how to sign in at the vendor.
 */
function OnlineAccess({ book }: { book: LibraryBookOut }) {
  const { t } = useTranslation();
  // Through `safeHref`, as the book page's links are: the URL is the
  // vendor's, and a scheme it refuses is no way in, so the link is left out.
  const links = (book.online_links ?? []).flatMap((link) => {
    const href = safeHref(link.url);
    return href ? [{ href, label: link.label }] : [];
  });
  return (
    <div className="mb-6 space-y-2">
      <span className="inline-block rounded-full bg-accent-100 px-2.5 py-0.5 text-xs font-medium text-accent-800 dark:bg-accent-900 dark:text-accent-200">
        {t("public.online.badge")}
      </span>
      {links.length > 0 && (
        <ul className="space-y-1 text-sm">
          {links.map((link) => (
            <li key={link.href}>
              <a
                href={link.href}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-accent-700 underline dark:text-accent-300"
              >
                {link.label || t("public.online.read")}
              </a>
            </li>
          ))}
        </ul>
      )}
      {book.online_note && (
        <p className="text-sm text-paper-700 dark:text-paper-300">
          {book.online_note}
        </p>
      )}
    </div>
  );
}

const AVAILABILITY_LABEL: Record<PublicAvailability, MessageKey> = {
  on_shelf: "public.availability.on_shelf",
  on_loan: "public.availability.on_loan",
  not_for_loan: "public.availability.not_for_loan",
};

/** On the shelf, on loan or not for loan, or nothing while the library does not show it. */
function Availability({ bookId }: { bookId: number }) {
  const { t } = useTranslation();
  const status = usePublicAvailability(bookId);
  if (!status) return null;
  return (
    <p className="mb-6 text-sm font-medium text-paper-900 dark:text-paper-100">
      {t(AVAILABILITY_LABEL[status])}
    </p>
  );
}

const REFUSAL_LABEL: Record<RequestRefusal, MessageKey> = {
  card_expired: "public.request.refused.card_expired",
  patron_blocked: "public.request.refused.patron_blocked",
  fee_blocked: "public.request.refused.fee_blocked",
  request_limit: "public.request.refused.request_limit",
  already_requested: "public.request.refused.already_requested",
  already_has_it: "public.request.refused.already_has_it",
  not_holdable: "public.request.refused.not_holdable",
  no_copy_in: "public.request.refused.no_copy_in",
  other: "public.request.refused.other",
};

/**
 * The signed in patron's button asking for this title to be put aside at the
 * desk, or withdrawing that once asked, and what came of it. Nothing for
 * anybody else: a stranger or a member has no patron token, and the route
 * answers only to one. Keyed by the record, so an answer never carries over
 * to the next one.
 */
function AskForIt({ bookId }: { bookId: number }) {
  const { t } = useTranslation();
  const request = useAskForIt(bookId);
  const availability = usePublicAvailability(bookId);
  if (!request.signedIn) return null;
  const said = requestOutcome(request, t);
  return (
    <div className="mb-6 space-y-2">
      {isSettled(request) ? (
        <Button
          variant="secondary"
          size="sm"
          onClick={request.withdraw}
          isLoading={request.isWithdrawing}
        >
          {t("public.request.withdraw")}
        </Button>
      ) : (
        <Button
          variant="secondary"
          size="sm"
          onClick={request.ask}
          isLoading={request.isAsking}
        >
          {t(askLabel(availability))}
        </Button>
      )}
      {said && (
        <p role="status" className="text-sm text-paper-700 dark:text-paper-300">
          {said}
        </p>
      )}
    </div>
  );
}

/**
 * "Join the queue" where the library shows every copy out, since the ask then
 * takes a place in line rather than a copy (ticket 843). Anywhere else, or
 * while the library does not show availability, the plain ask, which the
 * server answers with a place in line all the same when every copy is out.
 */
function askLabel(availability: PublicAvailability | undefined): MessageKey {
  return availability === "on_loan"
    ? "public.request.joinQueue"
    : "public.request.ask";
}

/**
 * Asked, here or before: a second press would only be refused again, so the
 * button withdraws instead. A limit or no copy in stays askable, since a
 * return or a reshelving can change it.
 */
function isSettled(request: UseAskForItResult): boolean {
  return request.asked || request.refusal === "already_requested";
}

/** The words for what came of asking, or `null` before anything did. */
function requestOutcome(
  request: UseAskForItResult,
  t: Translate,
): string | null {
  if (request.withdrawFailed) return t("public.request.refused.other");
  if (request.withdrawn) return t(withdrawnText(request));
  if (request.asked) return askedText(request, t);
  return request.refusal ? t(REFUSAL_LABEL[request.refusal]) : null;
}

/**
 * Withdrawn: a place in the queue left, a copy given back for others, or a
 * request the page never learned the kind of, which claims neither.
 */
const WITHDRAWN_TEXT: Record<Withdrew, MessageKey> = {
  place: "public.request.leftQueue",
  copy: "public.request.withdrawn",
};

function withdrawnText(request: UseAskForItResult): MessageKey {
  return request.withdrew === null
    ? "public.request.withdrawnUnknown"
    : WITHDRAWN_TEXT[request.withdrew];
}

/**
 * Asked for: queued with the patron's own place where every copy was out, and
 * to read in the reading room where the copy put aside is on its shelf.
 */
function askedText(request: UseAskForItResult, t: Translate): string {
  if (request.position !== null)
    return t("public.request.queued", { position: request.position });
  return t(
    request.readInTheRoom
      ? "public.request.askedReadingRoom"
      : "public.request.asked",
  );
}

/**
 * The signed in patron's button keeping this record's title on their private
 * list (ticket 886), or taking it off once kept, and what came of it. Nothing
 * for anybody else, as with asking for it. Keyed by the record, so an answer
 * never carries over to the next one.
 */
function KeepOnList({ bookId }: { bookId: number }) {
  const { t } = useTranslation();
  const list = useKeepOnList(bookId);
  if (!list.signedIn) return null;
  const said = keptOutcome(list);
  return (
    <div className="mb-6 space-y-2">
      {list.kept ? (
        <Button
          variant="secondary"
          size="sm"
          onClick={list.remove}
          isLoading={list.isRemoving}
        >
          {t("public.list.remove")}
        </Button>
      ) : (
        <Button
          variant="secondary"
          size="sm"
          onClick={list.keep}
          isLoading={list.isKeeping}
        >
          {t("public.list.add")}
        </Button>
      )}
      {said && (
        <p role="status" className="text-sm text-paper-700 dark:text-paper-300">
          {t(said)}
        </p>
      )}
    </div>
  );
}

const LIST_REFUSAL_LABEL: Record<ListRefusal, MessageKey> = {
  list_full: "public.list.refused.list_full",
  other: "public.list.refused.other",
};

/** The words for what came of keeping or removing, or `null` before anything did. */
function keptOutcome(list: UseKeepOnListResult): MessageKey | null {
  if (list.refusal) return LIST_REFUSAL_LABEL[list.refusal];
  if (list.removed) return "public.list.removed";
  return list.kept ? "public.list.added" : null;
}

/** The most a report may say, as the server's `RecordReportIn` allows. */
const REPORT_MAX = 1000;

/**
 * The signed in patron's way to tell the library that something on this record
 * is wrong (ticket 887): a button opening a field, then Send. Once sent the
 * patron is told only that the library has been told (Q359), and the field
 * goes, since a second report on the same breath is a second row staff clear.
 * Nothing for anybody else, as `AskForIt` says. Keyed by the record, so a
 * thank you never carries over to the next one.
 */
function ReportAProblem({ bookId }: { bookId: number }) {
  const { t } = useTranslation();
  const report = useReportAProblem(bookId);
  const fieldId = useId();
  const [open, setOpen] = useState(false);
  const [body, setBody] = useState("");
  if (!report.signedIn) return null;
  if (report.sent)
    return (
      <p
        role="status"
        className="mb-6 text-sm text-paper-700 dark:text-paper-300"
      >
        {t("public.report.thanks")}
      </p>
    );
  if (!open)
    return (
      <div className="mb-6">
        <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
          {t("public.report.open")}
        </Button>
      </div>
    );

  function send(event: FormEvent) {
    event.preventDefault();
    if (body.trim() !== "") report.report(body);
  }

  return (
    <form onSubmit={send} className="mb-6 space-y-2">
      <label htmlFor={fieldId} className="block text-sm font-medium">
        {t("public.report.label")}
      </label>
      <textarea
        id={fieldId}
        value={body}
        maxLength={REPORT_MAX}
        rows={3}
        onChange={(event) => setBody(event.target.value)}
        className="w-full rounded-lg border border-paper-300 bg-paper-0 px-2 py-1 text-sm dark:border-paper-600 dark:bg-paper-900"
      />
      <div className="flex gap-2">
        <Button
          size="sm"
          type="submit"
          disabled={body.trim() === ""}
          isLoading={report.isSending}
        >
          {t("public.report.send")}
        </Button>
        <Button size="sm" variant="secondary" onClick={() => setOpen(false)}>
          {t("common.cancel")}
        </Button>
      </div>
      {report.failed && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {t("public.report.failed")}
        </p>
      )}
    </form>
  );
}

function FactList({ facts }: { facts: Fact[] }) {
  if (facts.length === 0) return null;
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm mb-6">
      {facts.map(([label, value, link]) => (
        <div key={label} className="contents">
          <dt className="text-paper-600 dark:text-paper-400">{label}</dt>
          <dd className="text-paper-900 dark:text-paper-100">
            {link ? <HeadingLink link={link}>{value}</HeadingLink> : value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** A heading drawn as a link to the catalogue narrowed to it. */
function HeadingLink({
  link,
  children,
}: {
  link: Linked;
  children: ReactNode;
}) {
  return (
    <Link
      to={link.to}
      state={link.state}
      className="text-accent-700 underline dark:text-accent-300"
    >
      {children}
    </Link>
  );
}

/**
 * The call number and the Classification, which are what library mode is for
 * and the one addition the public record makes over a plain bibliographic one.
 */
function ClassificationList({
  classifications,
}: {
  classifications: LibraryBookOut["classifications"];
}) {
  const { t } = useTranslation();
  if (!classifications?.length) return null;
  return (
    <section className="mb-6">
      <h2 className="text-sm font-semibold text-paper-900 dark:text-paper-100 mb-2">
        {t("public.classifications")}
      </h2>
      {/* `role="list"` beside `list-none`: Safari and VoiceOver drop
          list semantics from a `ul` whose `list-style` is none. */}
      <ul role="list" className="space-y-1 text-sm list-none p-0">
        {classifications.map((entry) => (
          <ClassificationEntry
            key={`${entry.scheme}-${entry.number}`}
            entry={entry}
          />
        ))}
      </ul>
    </section>
  );
}

function ClassificationEntry({ entry }: { entry: PublicClassificationOut }) {
  const { t } = useTranslation();
  // A carrier and a content type arrive in the same MARC field as a subject
  // and are not one. Unmarked, a public record says this book is about CD-ROM.
  const kind = KIND_LABEL[headingKind(entry.kind)];
  return (
    <li className="text-paper-700 dark:text-paper-300">
      <span className="font-medium uppercase text-xs text-paper-600 dark:text-paper-400 mr-2">
        {entry.scheme}
      </span>
      <span className="tabular-nums">{entry.number}</span>
      {entry.label && <span className="ml-2">{entry.label}</span>}
      {kind && (
        <span className="ml-2 text-xs text-paper-600 dark:text-paper-400">
          {t(kind)}
        </span>
      )}
    </li>
  );
}

function TagList({ tags }: { tags: LibraryBookOut["tags"] }) {
  const { t, locale } = useTranslation();
  if (!tags?.length) return null;
  return (
    <section className="mb-6">
      <h2 className="text-sm font-semibold text-paper-900 dark:text-paper-100 mb-2">
        {t("library.tags")}
      </h2>
      <ul role="list" className="flex flex-wrap gap-1.5 list-none p-0">
        {tags.map((tag) => {
          const link = catalogueLink({ tag });
          return (
            <li key={tag.id}>
              <Link
                to={link.to}
                state={link.state}
                className={`inline-block text-xs px-2 py-0.5 rounded-full ${TAG_PILL_CLASSES[tag.category ?? TagCategory.custom]}`}
              >
                {tagName(tag, locale)}
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** A free text note of the record under its heading, or nothing where it is blank. */
function Note({
  heading,
  text,
}: {
  heading: string;
  text: string | null | undefined;
}) {
  if (!text) return null;
  return (
    <section>
      <h2 className="text-sm font-semibold text-paper-900 dark:text-paper-100 mb-2">
        {heading}
      </h2>
      <p className="text-sm text-paper-700 whitespace-pre-line dark:text-paper-300">
        {text}
      </p>
    </section>
  );
}
