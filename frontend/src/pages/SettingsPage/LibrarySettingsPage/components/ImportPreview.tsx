import type {
  ImportPreviewOut,
  ImportPreviewRow,
} from "../../../../api/generated/model";
import { useTranslation, type MessageKey } from "../../../../i18n";

interface ImportPreviewProps {
  preview: ImportPreviewOut;
}

/**
 * The fields worth showing, in the order somebody checks them.
 *
 * `keys` is a list because one field can be filled from either of two
 * columns. A file carrying only an ISBN-10 column was reported as having no
 * ISBN at all, which is the opposite of reassuring.
 */
const FIELDS: { keys: string[]; label: MessageKey }[] = [
  { keys: ["title"], label: "import.fieldTitle" },
  { keys: ["author"], label: "import.fieldAuthor" },
  { keys: ["isbn13", "isbn"], label: "import.fieldIsbn" },
  { keys: ["status"], label: "import.fieldStatus" },
  { keys: ["rating"], label: "import.fieldRating" },
  { keys: ["date_read"], label: "import.fieldDateRead" },
  { keys: ["publisher"], label: "import.fieldPublisher" },
  { keys: ["year"], label: "import.fieldYear" },
  { keys: ["pages"], label: "import.fieldPages" },
  { keys: ["format"], label: "import.fieldFormat" },
  { keys: ["tags"], label: "import.fieldTags" },
  { keys: ["barcode"], label: "import.fieldBarcode" },
  { keys: ["location"], label: "import.fieldLocation" },
];

/**
 * What each reader is called on screen.
 *
 * Proper nouns, so they are not in the catalogue: `LibraryThing` is
 * `LibraryThing` in every language. A reader with no entry falls back to the
 * name the server sent, which is what stops a reader added on the server from
 * showing nothing at all here. The generic reader is not a service and is not
 * here: it gets a sentence of its own, in the catalogue.
 */
const SERVICE_NAMES: Record<string, string> = {
  librarything: "LibraryThing",
  openreads: "Openreads",
};

/**
 * The name to show for a reader, its own token where this build has none.
 *
 * `Object.hasOwn` rather than `??` alone, because the token is a server string
 * and `toString` reads the prototype's function, which `??` keeps.
 */
function serviceName(reader: string): string {
  const name = Object.hasOwn(SERVICE_NAMES, reader)
    ? SERVICE_NAMES[reader]
    : undefined;
  return name ?? reader;
}

/** The header that filled a field, from whichever of its keys matched. */
function columnFor(
  mapping: Record<string, string | null>,
  keys: string[],
): string | null {
  for (const key of keys) {
    if (mapping[key]) return mapping[key];
  }
  return null;
}

/**
 * What the file turned out to be, before anything is written.
 *
 * Two halves, because two different things go wrong. The mapping catches a
 * column read as the wrong field, which is silent and ruins the whole import.
 * The sample rows catch a file read with the wrong delimiter or encoding,
 * which is loud and obvious the moment anybody looks at one row.
 */
export default function ImportPreview({ preview }: ImportPreviewProps) {
  const { t } = useTranslation();
  const unmatched = FIELDS.filter(
    ({ keys }) => !columnFor(preview.mapping, keys),
  );
  // The schema defaults it to an empty list, but the generated type keeps it
  // optional, so the page does not have to care which.
  const rows = preview.rows ?? [];

  return (
    <div className="rounded-xl border border-paper-200 bg-paper-50 p-3 text-sm dark:border-paper-700 dark:bg-paper-900">
      <p className="font-medium text-paper-800 dark:text-paper-100">
        {t("import.previewTitle", { count: preview.total_rows })}
      </p>

      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        {FIELDS.map(({ keys, label }) => (
          <MatchedField
            key={label}
            label={label}
            column={columnFor(preview.mapping, keys)}
          />
        ))}
      </dl>

      <ReaderLine reader={preview.reader} />

      {unmatched.length > 0 && (
        <p className="mt-2 text-xs text-paper-600 dark:text-paper-400">
          {t("import.notFound", {
            fields: unmatched.map(({ label }) => t(label)).join(", "),
          })}
        </p>
      )}

      {rows.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-paper-200 pt-2 text-xs dark:border-paper-700">
          {rows.map((row, index) => (
            // The index keys these: two rows of one export can be the same
            // book on two shelves, and a title is not a key.
            <SampleRow key={index} row={row} />
          ))}
        </ul>
      )}

      {preview.skipped > 0 && (
        <p className="mt-2 text-xs text-paper-600 dark:text-paper-400">
          {t("import.skipped", { count: preview.skipped })}
        </p>
      )}

      <ExclusionLine
        excluded={preview.excluded}
        column={preview.exclusion_column}
      />
    </div>
  );
}

/** One field's row of the mapping, or nothing where no column filled it. */
function MatchedField({
  label,
  column,
}: {
  label: MessageKey;
  column: string | null;
}) {
  const { t } = useTranslation();
  return column ? (
    <div className="contents">
      <dt className="text-paper-600 dark:text-paper-400">{t(label)}</dt>
      <dd className="truncate font-medium text-paper-700 dark:text-paper-200">
        {column}
      </dd>
    </div>
  ) : null;
}

/** Which reader took the file. */
function ReaderLine({ reader }: { reader: ImportPreviewOut["reader"] }) {
  const { t } = useTranslation();
  // Named on every preview, the ordinary answer included: a reader named only
  // when it was not the ordinary one made a wrong reading look exactly like the
  // common case, so the screen went quiet on the one occasion it was needed.
  const service = reader && reader !== "generic" ? reader : null;
  return (
    <p className="mt-2 text-xs text-paper-600 dark:text-paper-400">
      {service
        ? t("import.readAs", { service: serviceName(service) })
        : t("import.readAsGeneric")}
    </p>
  );
}

/** One sample row: the title, then what a wrong column would show up in. */
function SampleRow({ row }: { row: ImportPreviewRow }) {
  const { t } = useTranslation();
  return (
    <li className="truncate text-paper-600 dark:text-paper-300">
      {row.title}
      {row.author && (
        <span className="text-paper-600 dark:text-paper-400">
          {" "}
          {t("book.by", { author: row.author })}
        </span>
      )}
      {/* The status and the ISBN are here because they are what a
          wrong column looks like. A title list looks correct whether
          the status came from the shelf or from the tag column. */}
      {row.status && (
        <span className="ml-1 text-accent-700 dark:text-accent-300">
          {row.status}
        </span>
      )}
      {row.isbn && (
        <span className="ml-1 text-paper-600 dark:text-paper-400">
          {row.isbn}
        </span>
      )}
    </li>
  );
}

/**
 * How many rows the file itself marks as not to be imported.
 *
 * Said before the write, because it is the one number on this screen about
 * books that will not arrive, and said at zero: a count shown only when it is
 * above zero cannot be told apart from a file nothing read. A member who
 * exported 400 titles and imported 380 is owed the other twenty.
 */
function ExclusionLine({
  excluded,
  column,
}: {
  excluded: ImportPreviewOut["excluded"];
  column: ImportPreviewOut["exclusion_column"];
}) {
  const { t } = useTranslation();
  // Null where the file has no such column, which is a different answer from
  // that column with no row saying yes. The count alone cannot separate them.
  return (
    <p className="mt-2 text-xs text-paper-600 dark:text-paper-400">
      {column
        ? t("import.excluded", { count: excluded ?? 0, column })
        : t("import.excludedNoColumn")}
    </p>
  );
}
