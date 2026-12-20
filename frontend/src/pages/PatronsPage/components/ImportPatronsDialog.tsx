import { useState, type FormEvent } from "react";

import {
  PatronImportRefusedOutReason,
  type PatronCategoryOut,
  type PatronImportOut,
  type PatronImportPreviewOut,
  type PatronImportRefusedOut,
} from "../../../api/generated/model";
import { ApiError } from "../../../api/mutator";
import { useLibraryMode } from "../../../app/hooks";
import { Button, ErrorState, Modal } from "../../../components";
import { useTranslation, type MessageKey, type Translate } from "../../../i18n";
import { usePatronCategories } from "../../hooks";
import { usePatronImport } from "../hooks";

interface ImportPatronsDialogProps {
  onClose: () => void;
}

/** How each refusal reads; `invalid` names its fields, `unmapped_category` its code. */
const REASONS: Record<PatronImportRefusedOutReason, MessageKey> = {
  [PatronImportRefusedOutReason.invalid]: "patrons.import.reason.invalid",
  [PatronImportRefusedOutReason.taken]: "patrons.import.reason.taken",
  [PatronImportRefusedOutReason.withdrawn]: "patrons.import.reason.withdrawn",
  [PatronImportRefusedOutReason.copy_shaped]:
    "patrons.import.reason.copyShaped",
  [PatronImportRefusedOutReason.repeated]: "patrons.import.reason.repeated",
  [PatronImportRefusedOutReason.unmapped_category]:
    "patrons.import.reason.unmappedCategory",
};

/** The form's own label for each field a row may be refused for. */
const FIELDS: Readonly<Partial<Record<string, MessageKey>>> = {
  card_number: "patrons.cardNumber",
  surname: "patrons.surname",
  given_names: "patrons.givenNames",
  preferred_name: "patrons.preferredName",
  email: "patrons.email",
  phone: "patrons.phone",
  street: "patrons.street",
  house_number: "patrons.houseNumber",
  postcode: "patrons.postcode",
  city: "patrons.city",
  expires_on: "patrons.expiresOn",
};

/**
 * The refusals of a whole file, worded by the `code` the server sent;
 * `counted` where the wording names the `count` sent beside the code, so a
 * refusal added here says whether it takes one.
 */
const FILE_REFUSALS: Readonly<
  Partial<Record<string, { key: MessageKey; counted: boolean }>>
> = {
  empty: { key: "patrons.import.refused.empty", counted: false },
  no_table: { key: "patrons.import.refused.noTable", counted: false },
  no_surname: { key: "patrons.import.refused.noSurname", counted: false },
  too_many_rows: { key: "patrons.import.refused.tooManyRows", counted: true },
};

/**
 * A refused file in the reader's language, or the error as thrown. A 413 is
 * worded by its status, since a proxy's own 413 carries no code; the row
 * bound arrives as the `count` of `too_many_rows`, and a body without it (an
 * older server, a rewriting proxy) keeps the server's words rather than
 * naming a bound of 0.
 */
function worded(error: unknown, t: Translate): unknown {
  if (!(error instanceof ApiError)) return error;
  if (error.status === 413) return t("patrons.import.refused.tooLarge");
  const code = error.code ?? "";
  const refusal = Object.hasOwn(FILE_REFUSALS, code)
    ? FILE_REFUSALS[code]
    : undefined;
  if (refusal === undefined) return error;
  if (error.count !== undefined) return t(refusal.key, { count: error.count });
  return refusal.counted ? error : t(refusal.key);
}

/** Each category code to the category id picked for it, as a select holds it: "" for none. */
type Choices = Record<string, string>;

/** The category whose name each code is, as the server found it; none where none is. */
function preselected(read: PatronImportPreviewOut): Choices {
  return Object.fromEntries(
    read.codes.map((each) => [
      each.category_code,
      each.named_category_id == null ? "" : String(each.named_category_id),
    ]),
  );
}

/**
 * The mapping the import is sent: each code given a category the select
 * offers, and no other. A preselected id is held before the categories have
 * loaded, while its select still shows "Not imported", so it is sent only
 * once it is offered: what is sent is what the librarian saw.
 */
function mapping(
  choices: Choices,
  offered: readonly PatronCategoryOut[] | undefined,
): Record<string, number> {
  const ids = new Set((offered ?? []).map((one) => String(one.id)));
  return Object.fromEntries(
    Object.entries(choices)
      .filter(([, id]) => ids.has(id))
      .map(([code, id]) => [code, Number(id)]),
  );
}

/**
 * Import another system's patrons from a CSV (ticket 862): the file, read
 * first so the librarian picks a category for each category code in it
 * (Q417), then the report of what it did, each refused row by its
 * spreadsheet row so the file can be corrected and those rows sent again.
 */
export default function ImportPatronsDialog({
  onClose,
}: ImportPatronsDialogProps) {
  const { t } = useTranslation();
  const [done, setDone] = useState<PatronImportOut | null>(null);
  return (
    <Modal title={t("patrons.import.title")} onClose={onClose}>
      {done === null ? (
        <ImportForm onClose={onClose} onDone={setDone} />
      ) : (
        <ImportReport done={done} onClose={onClose} />
      )}
    </Modal>
  );
}

interface ImportFormProps {
  onClose: () => void;
  onDone: (done: PatronImportOut) => void;
}

/** The file, read on choosing it, its category codes mapped, then sent. */
function ImportForm({ onClose, onDone }: ImportFormProps) {
  const { t } = useTranslation();
  const upload = usePatronImport();
  const categories = usePatronCategories(useLibraryMode());
  const [file, setFile] = useState<File | null>(null);
  const [read, setRead] = useState<PatronImportPreviewOut | null>(null);
  const [choices, setChoices] = useState<Choices>({});

  function choose(chosen: File | null) {
    setFile(chosen);
    setRead(null);
    if (chosen === null) return;
    upload.read(chosen, (found) => {
      setRead(found);
      setChoices(preselected(found));
    });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (file === null || read === null || upload.isImporting) return;
    upload.send(file, mapping(choices, categories), onDone);
  }

  const error = upload.error ?? upload.readError;
  return (
    <form onSubmit={submit} className="space-y-4">
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patrons.import.explain")}
      </p>
      <CsvField onChoose={choose} />
      <CodeMapping
        read={read}
        categories={categories}
        choices={choices}
        onChoose={(code, id) => setChoices({ ...choices, [code]: id })}
      />
      {error != null && (
        <ErrorState
          error={worded(error, t)}
          fallback={t("patrons.import.couldNot")}
        />
      )}
      <ImportActions
        ready={read !== null}
        importing={upload.isImporting}
        onClose={onClose}
      />
    </form>
  );
}

interface CsvFieldProps {
  onChoose: (chosen: File | null) => void;
}

/** The file input; choosing none is a `null`. */
function CsvField({ onChoose }: CsvFieldProps) {
  const { t } = useTranslation();
  return (
    <label className="block text-sm">
      <span className="block text-paper-700 mb-1 dark:text-paper-300">
        {t("patrons.import.file")}
      </span>
      <input
        type="file"
        accept=".csv,.tsv,.txt,text/csv"
        onChange={(event) => onChoose(event.target.files?.[0] ?? null)}
        className="w-full text-sm"
      />
    </label>
  );
}

interface ImportActionsProps {
  ready: boolean;
  importing: boolean;
  onClose: () => void;
}

/** Cancel, and the import, which waits for the file to be read. */
function ImportActions({ ready, importing, onClose }: ImportActionsProps) {
  const { t } = useTranslation();
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" variant="secondary" onClick={onClose}>
        {t("common.cancel")}
      </Button>
      <Button type="submit" disabled={!ready || importing}>
        {importing ? t("patrons.import.importing") : t("patrons.import.start")}
      </Button>
    </div>
  );
}

interface CodeMappingProps {
  read: PatronImportPreviewOut | null;
  categories: PatronCategoryOut[] | undefined;
  choices: Choices;
  onChoose: (code: string, categoryId: string) => void;
}

/**
 * Each category code in the file, with its rows, and the category its rows
 * are given: a current category, or none, which refuses them (Q417). A
 * retired category is not offered, since no patron may be given it. Nothing
 * until the file is read, nor for a file with no code.
 */
function CodeMapping({
  read,
  categories,
  choices,
  onChoose,
}: CodeMappingProps) {
  const { t } = useTranslation();
  if (read === null || read.codes.length === 0) return null;
  return (
    <fieldset className="space-y-2 text-sm">
      <legend className="font-medium">{t("patrons.import.codes.title")}</legend>
      <p className="text-paper-600 dark:text-paper-400">
        {t("patrons.import.codes.explain")}
      </p>
      <table className="w-full text-left">
        <thead>
          <tr>
            <th className="pr-3">{t("patrons.import.codes.code")}</th>
            <th className="pr-3">{t("patrons.import.codes.rows")}</th>
            <th>{t("patrons.category")}</th>
          </tr>
        </thead>
        <tbody>
          {read.codes.map((each) => (
            <tr key={each.category_code}>
              <td className="pr-3">{each.category_code}</td>
              <td className="pr-3">{each.rows}</td>
              <td>
                <select
                  aria-label={t("patrons.import.codes.categoryFor", {
                    code: each.category_code,
                  })}
                  value={choices[each.category_code] ?? ""}
                  onChange={(event) =>
                    onChoose(each.category_code, event.target.value)
                  }
                  className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
                >
                  <option value="">
                    {t("patrons.import.codes.notImported")}
                  </option>
                  {(categories ?? []).map((one) => (
                    <option key={one.id} value={String(one.id)}>
                      {one.name}
                    </option>
                  ))}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </fieldset>
  );
}

interface ImportReportProps {
  done: PatronImportOut;
  onClose: () => void;
}

/**
 * What one file did: the counts, each refused row, the possible duplicates
 * and the columns not read.
 */
function ImportReport({ done, onClose }: ImportReportProps) {
  const { t } = useTranslation();
  return (
    <div className="space-y-4 text-sm">
      <p role="status">
        {t("patrons.import.done", {
          imported: done.imported,
          issued: done.cards_issued,
          refused: done.refused.length,
        })}
      </p>
      {done.refused.length > 0 && (
        <table className="w-full text-left">
          <thead>
            <tr>
              <th className="pr-3">{t("patrons.import.row")}</th>
              <th className="pr-3">{t("patrons.cardNumber")}</th>
              <th>{t("patrons.import.reason")}</th>
            </tr>
          </thead>
          <tbody>
            {done.refused.map((refused) => (
              <tr key={refused.row}>
                <td className="pr-3">{refused.row}</td>
                <td className="pr-3">{refused.card_number ?? ""}</td>
                <td>{refusalText(t, refused)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {done.possible_duplicates.length > 0 && (
        <p>
          {t("patrons.import.duplicates", {
            rows: done.possible_duplicates.join(", "),
          })}
        </p>
      )}
      {done.ignored_columns.length > 0 && (
        <p className="text-paper-600 dark:text-paper-400">
          {t("patrons.import.ignored", {
            columns: done.ignored_columns.join(", "),
          })}
        </p>
      )}
      <div className="flex justify-end">
        <Button type="button" onClick={onClose}>
          {t("common.close")}
        </Button>
      </div>
    </div>
  );
}

/** Why a row was refused, a field by the form's own label and a category code as the file spells it. */
function refusalText(t: Translate, refused: PatronImportRefusedOut): string {
  const label = (field: string) => {
    const key = FIELDS[field];
    return key === undefined ? field : t(key);
  };
  const fields = refused.fields.map(label).join(", ");
  return t(REASONS[refused.reason], {
    fields,
    code: refused.category_code ?? "",
  });
}
