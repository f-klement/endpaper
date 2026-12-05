import { useRef, type ChangeEvent } from "react";
import { Link } from "react-router-dom";

import type { BookIdentifierOut, BookOut } from "../../../api/generated/model";
import { errorText } from "../../../components/ErrorState";
import { useTranslation, type Translate } from "../../../i18n";
import { searchUrl } from "../../../lib/goodreads";
import { CoverImage } from "../../components";
import { memberOriginText } from "../../types";
import IdentifierChips from "./IdentifierChips";
import { Button, Icon } from "../../../components";

interface BookHeaderProps {
  book: BookOut;
  isRefreshing: boolean;
  refreshError: unknown;
  /** Rendered only when an admin has switched the Goodreads links on. */
  showGoodreadsLink: boolean;
  /** The library's OpenURL for this book, or null while no resolver is set. */
  libraryLink: string | null;
  onBack: () => void;
  onUploadCover: (file: File) => void;
  onRefreshMetadata: () => void;
  /** Take one store identifier off the book. Asked about first, by the caller. */
  onRemoveIdentifier: (identifier: BookIdentifierOut) => void;
}

const CHIP =
  "text-xs text-paper-600 bg-paper-100 px-2 py-0.5 rounded dark:text-paper-400 dark:bg-paper-800";

/** One chip under the title. */
interface FactChip {
  key: string;
  text: string;
  className: string;
}

/**
 * The chips under the title, one per fact the book carries, in the order they
 * are drawn.
 *
 * A page count of zero is a count and gets a chip; the text facts and the
 * year are shown only when set. A list rather than one `&&` per chip, because
 * React prints a falsy number behind `&&`: a year of zero would leave a bare
 * "0" in the row.
 */
function factChips(book: BookOut, t: Translate): FactChip[] {
  const chips: FactChip[] = [];
  if (book.publisher)
    chips.push({ key: "publisher", text: book.publisher, className: CHIP });
  if (book.year)
    chips.push({ key: "year", text: String(book.year), className: CHIP });
  if (book.page_count != null)
    chips.push({
      key: "pages",
      text: t("book.pages", { count: book.page_count }),
      className: CHIP,
    });
  if (book.language)
    chips.push({
      key: "language",
      text: book.language,
      className:
        "text-xs text-paper-600 bg-paper-100 px-2 py-0.5 rounded uppercase dark:text-paper-400 dark:bg-paper-800",
    });
  if (book.location)
    chips.push({
      key: "location",
      text: book.location,
      className:
        "text-xs text-amber-700 bg-amber-50 px-2 py-0.5 rounded dark:text-amber-300 dark:bg-amber-950",
    });
  if (book.isbn)
    chips.push({
      key: "isbn",
      text: t("book.isbn", { isbn: book.isbn }),
      className: CHIP,
    });
  return chips;
}

/**
 * "by {author}" with each name a link, or nothing when nobody is credited.
 *
 * The phrase is not broken into fragments a translator would have to
 * reassemble. German does not keep English word order, so the catalogue holds
 * the whole sentence and the placeholder is located by rendering it with a
 * sentinel and splitting there: whatever sits on either side of the name stays
 * where the translation put it. A catalogue that lost the placeholder degrades
 * to the phrase followed by the names rather than to an exception.
 */
function AuthorCredit({ book }: { book: BookOut }) {
  const { t } = useTranslation();
  if (!book.author) return null;
  const [byPrefix, bySuffix = ""] = t("book.by", { author: "\u0000" }).split(
    "\u0000",
  );
  return (
    <p className="text-paper-600 text-sm mt-1 dark:text-paper-400">
      {/* The credit line as printed, with each name inside it a link. The
          split comes from the payload (`authors`) rather than from a comma in
          here: the separator rule belongs to the server, which is also where
          `categories` proves how easy it is to get wrong. A book whose credit
          line is one name still renders the line, so the text on screen is
          what the cover says either way. */}
      {byPrefix}
      {(book.authors ?? [book.author]).map((name, index) => (
        <span key={name}>
          {index > 0 && ", "}
          <Link
            to={`/?author=${encodeURIComponent(name)}`}
            className="hover:text-accent-700 hover:underline dark:hover:text-accent-400"
          >
            {name}
          </Link>
        </span>
      ))}
      {bySuffix}
    </p>
  );
}

/** The cover, with the back button and the cover upload laid over it. */
function CoverBanner({
  book,
  onBack,
  onUploadCover,
}: Pick<BookHeaderProps, "book" | "onBack" | "onUploadCover">) {
  const { t } = useTranslation();
  const coverInput = useRef<HTMLInputElement>(null);

  function handleCover(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) onUploadCover(file);
    event.target.value = "";
  }

  return (
    <div className="relative">
      {/* Never absent, whatever happens to the image. The back button below
          is positioned against this box, and when a failed cover removed
          itself from the flow the box collapsed to nothing and the button
          landed on the title. */}
      <CoverImage
        src={book.cover_url}
        alt={book.title}
        className="w-full h-56 object-cover object-top bg-gradient-to-br from-accent-100 to-accent-200"
      />

      {/* Both of these are the shared Button rather than their own classes,
          and the reason is not tidiness. They used to say `bg-paper-0/90`
          with `dark:text-paper-200`, and `paper-0` is the top surface in
          every palette in **both** modes: it is the one paper token that is
          never redefined under `.dark`, which is why every dark call site in
          this app spells `dark:bg-paper-900` instead. So the dark variant
          moved the ink and left the pill white, and the label measured
          1.26:1 against the 4.5:1 WCAG 1.4.3 asks. `secondary` carries the
          matching pair (14.25:1 light, 15.79:1 dark) because the fill and
          the foreground are stated together, which is the same rule the
          accent fill tokens exist for.

          Only position is passed through `className`. Anything that
          re-spells a utility the variant already sets (the radius, the
          shadow, the height) would be two classes for one property, and
          which of them wins is decided by Tailwind's output order rather
          than by the order they are written in here. */}
      <Button
        variant="secondary"
        size="sm"
        onClick={onBack}
        icon={<Icon name="chevron" className="h-3.5 w-3.5 rotate-180" />}
        className="absolute top-3 left-3"
      >
        {t("common.back")}
      </Button>

      <Button
        variant="secondary"
        size="sm"
        onClick={() => coverInput.current?.click()}
        icon={<Icon name="camera" className="h-3.5 w-3.5" />}
        className="absolute bottom-3 right-3"
      >
        {t("book.uploadCover")}
      </Button>
      <input
        ref={coverInput}
        type="file"
        accept="image/*"
        className="hidden"
        aria-label={t("book.uploadCover")}
        onChange={handleCover}
      />
    </div>
  );
}

/**
 * Where the record came from and whether it was changed here: the two facts
 * `models.Book` keeps apart, shown apart. A row older than both columns reads
 * unknown on each rather than leaving the line out, so a cataloguer can tell a
 * record nobody asked about from one that was asked and answered.
 */
function RecordProvenance({ book }: { book: BookOut }) {
  const { t } = useTranslation();
  const modified =
    book.record_modified_here == null
      ? t("origin.unknown")
      : t(
          book.record_modified_here
            ? "origin.modified.yes"
            : "origin.modified.no",
        );
  return (
    <p className="text-xs text-paper-600 mt-2 dark:text-paper-400">
      {t("origin.label")}:{" "}
      {memberOriginText(book.record_origin, book.record_catalogue_label, t)}.{" "}
      {t("origin.modified.label")}: {modified}.
    </p>
  );
}

/** The series the book is part of, as a link to the series sorted in order. */
function SeriesLink({ book }: { book: BookOut }) {
  const { t } = useTranslation();
  if (!book.series_name) return null;
  return (
    <Link
      to={`/?series=${encodeURIComponent(book.series_name)}&sort=series`}
      className="inline-block text-sm text-accent-700 hover:text-accent-800 mt-1 dark:text-accent-400 dark:hover:text-accent-300"
    >
      {book.series_index != null
        ? t("series.partOf", {
            name: book.series_name,
            index: book.series_index,
          })
        : t("series.partOfUnnumbered", { name: book.series_name })}
    </Link>
  );
}

/**
 * The page's actions, together and labelled, and the refresh's failure.
 *
 * The Goodreads link used to be a 14 pixel chain-link glyph at 60% opacity
 * wedged beside the title, with no text, and it could not be found: the flag
 * that gates it defaults to on, so the styling was the whole of the problem.
 * It is still visually secondary, because it leaves this app for a third
 * party, but secondary is not invisible. `paper-600` is the muted step the
 * palette contract already holds to 4.5:1 on the page, and it carries its own
 * words.
 */
function HeaderActions({
  book,
  isRefreshing,
  refreshError,
  showGoodreadsLink,
  libraryLink,
  onRefreshMetadata,
}: Pick<
  BookHeaderProps,
  | "book"
  | "isRefreshing"
  | "refreshError"
  | "showGoodreadsLink"
  | "libraryLink"
  | "onRefreshMetadata"
>) {
  const { t } = useTranslation();
  return (
    <>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        {/* Refreshing needs an ISBN to look anything up. Searching Goodreads
            does not, so the two are gated separately. */}
        {book.isbn && (
          <button
            onClick={onRefreshMetadata}
            disabled={isRefreshing}
            className="text-xs text-accent-600 hover:text-accent-800 disabled:text-accent-300 transition-colors dark:text-accent-400 dark:hover:text-accent-300 dark:disabled:text-accent-600"
          >
            {isRefreshing ? t("book.refreshing") : t("book.refreshMetadata")}
          </button>
        )}

        {showGoodreadsLink && (
          <a
            href={searchUrl(book.title, book.isbn)}
            target="_blank"
            // noreferrer as well as noopener: the target is a third party and
            // has no business knowing which page linked to it.
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs text-paper-600 underline-offset-2 transition-colors hover:text-paper-900 hover:underline dark:text-paper-400 dark:hover:text-paper-100"
          >
            <Icon name="link" aria-hidden="true" className="h-3.5 w-3.5" />
            {t("goodreads.lookup")}
          </a>
        )}

        <LibraryLink url={libraryLink} />
      </div>

      {refreshError != null && (
        <p className="text-xs text-danger-500 mt-1 dark:text-danger-300">
          {errorText(refreshError, t("common.somethingWentWrong"), t)}
        </p>
      )}
    </>
  );
}

/**
 * "Find it at my library": the book's OpenURL to the library's link resolver.
 *
 * Nothing while no resolver is set. **Drawn only for an http or https
 * address**, though the server refuses any other at the setting's write and
 * again where it reads it: a `javascript:` target here runs in the member's
 * session, so the page does not take the server's word alone.
 */
function LibraryLink({ url }: { url: string | null }) {
  const { t } = useTranslation();
  if (!url || !/^https?:\/\//i.test(url)) return null;
  return (
    <a
      href={url}
      target="_blank"
      // As the Goodreads link: the resolver has no business knowing which page
      // linked to it.
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-xs text-paper-600 underline-offset-2 transition-colors hover:text-paper-900 hover:underline dark:text-paper-400 dark:hover:text-paper-100"
    >
      <Icon name="link" aria-hidden="true" className="h-3.5 w-3.5" />
      {t("book.libraryLink")}
    </a>
  );
}

/** Cover, title, metadata chips and the refresh control. */
export default function BookHeader({
  book,
  isRefreshing,
  refreshError,
  showGoodreadsLink,
  libraryLink,
  onBack,
  onUploadCover,
  onRefreshMetadata,
  onRemoveIdentifier,
}: BookHeaderProps) {
  const { t } = useTranslation();

  return (
    <>
      <CoverBanner book={book} onBack={onBack} onUploadCover={onUploadCover} />

      <div>
        <h1 className="text-xl font-bold leading-tight">{book.title}</h1>
        {book.subtitle && (
          <p className="text-paper-600 mt-0.5 dark:text-paper-300">
            {book.subtitle}
          </p>
        )}
        <SeriesLink book={book} />
        <AuthorCredit book={book} />

        <div className="flex flex-wrap gap-2 mt-2">
          {factChips(book, t).map((chip) => (
            <span key={chip.key} className={chip.className}>
              {chip.text}
            </span>
          ))}
          {/* After the ISBN and never before it. The ISBN is the edition's own
              number and everything here is a store's number for it, so a row
              that led with a vendor would put the borrowed name first. Absent
              on the great majority of books, which is why the ISBN keeps the
              position a reader looks in. */}
          <IdentifierChips
            identifiers={book.identifiers ?? []}
            onRemove={onRemoveIdentifier}
          />
        </div>
        <RecordProvenance book={book} />

        <HeaderActions
          book={book}
          isRefreshing={isRefreshing}
          refreshError={refreshError}
          showGoodreadsLink={showGoodreadsLink}
          libraryLink={libraryLink}
          onRefreshMetadata={onRefreshMetadata}
        />
      </div>
    </>
  );
}
