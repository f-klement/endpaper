import { useState, type FormEvent, type InputHTMLAttributes } from "react";

import {
  AddedCatalogueInTransport,
  QueryLanguage,
  RecordCharset,
  Reader,
  type AddedCatalogueIn,
} from "../../../../../api/generated/model";
import { Button, ErrorState } from "../../../../../components";
import { useTranslation } from "../../../../../i18n";
import type { MessageKey } from "../../../../../i18n/en";
import ToggleField from "../../../components/ToggleField";
import { useCatalogueAdding } from "./hooks";
import { inReadersWords } from "./refusal";

/**
 * The bounds `AddedCatalogueIn` declares, held here so a value past one keeps
 * the form from sending rather than drawing a 422 in the server's English. The
 * form test reads each from the committed schema off the rendered field.
 */
const LABEL_MAX = 80;
const ADDRESS_MAX = 255;
const INDEX_MAX = 64;
const SRU_VERSION_MAX = 8;
const SCHEMA_MAX = 32;
const SCHEMA_PATTERN = String.raw`[A-Za-z0-9._\-]*`;
const TIMEOUT_MIN = 0.1;
const TIMEOUT_MAX = 10;
const RECORDS_MIN = 1;
const RECORDS_MAX = 5;

/**
 * The readers a typed ISBN lookup can parse, which is fewer than `Reader`: the
 * server refuses any other with the `row` code, so the form never offers one.
 */
const READERS: readonly [Reader, MessageKey][] = [
  [Reader.marc_plain, "catalogues.added.reader.marc_plain"],
  [Reader.marc_gnd, "catalogues.added.reader.marc_gnd"],
  [Reader.dublin_core_bare, "catalogues.added.reader.dublin_core_bare"],
  [Reader.unimarc, "catalogues.added.reader.unimarc"],
];

/**
 * Protocol and character set names, which no language translates.
 *
 * **SRU alone while a typed Z39.50 catalogue waits on its measured probe**
 * (owner, Q217): the server refuses every one as `z3950_unmeasured`, so
 * offering it would draw a form no admin can send. The Z39.50 fields stay for
 * the day `z3950.TYPED_LITERALS_MEASURED` turns on and the entry returns here,
 * with a test sending a Z39.50 body: its character set, and no SRU field.
 */
const PROTOCOLS: readonly [AddedCatalogueInTransport, string][] = [
  [AddedCatalogueInTransport.sru, "SRU"],
];
const LANGUAGES: readonly [QueryLanguage, string][] = [
  [QueryLanguage.cql, "CQL"],
  [QueryLanguage.pqf, "PQF"],
];
const CHARSETS: readonly [RecordCharset, string][] = [
  [RecordCharset.utf8, "UTF-8"],
  [RecordCharset.marc8, "MARC-8"],
  [RecordCharset.iso5426, "ISO 5426"],
];

/** What is typed, numbers kept as text so a half typed one is not rewritten. */
interface Draft {
  label: string;
  base_url: string;
  transport: AddedCatalogueInTransport;
  reader: Reader;
  isbn_index: string;
  timeout_seconds: string;
  lookup_records: string;
  retries_as_isbn10: boolean;
  sru_version: string;
  query_language: QueryLanguage;
  record_schema: string;
  record_charset: RecordCharset;
}

const BLANK: Draft = {
  label: "",
  base_url: "",
  transport: AddedCatalogueInTransport.sru,
  reader: Reader.marc_plain,
  isbn_index: "",
  timeout_seconds: "5",
  lookup_records: "1",
  retries_as_isbn10: false,
  sru_version: "1.1",
  query_language: QueryLanguage.cql,
  record_schema: "marcxml",
  record_charset: RecordCharset.utf8,
};

type SetField = <K extends keyof Draft>(field: K, value: Draft[K]) => void;

/**
 * Adding a catalogue by its address, with every field the server lets an admin
 * choose. The fields of the protocol not chosen are not sent.
 *
 * **Cleared only once the server took it.** Adding resolves the host, and a
 * refusal names what was wrong, so the typed fields stay to be corrected.
 */
export default function AddCatalogueForm() {
  const { t } = useTranslation();
  const { add, isAdding, error } = useCatalogueAdding();
  const [draft, setDraft] = useState<Draft>(BLANK);
  const set: SetField = (field, value) =>
    setDraft((now) => ({ ...now, [field]: value }));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    add(payloadOf(draft), () => setDraft(BLANK));
  };

  return (
    <form
      onSubmit={submit}
      aria-label={t("catalogues.added.addTitle")}
      className="mt-4 space-y-3 border-t border-paper-200 pt-4 dark:border-paper-800"
    >
      <h3 className="text-sm font-medium">{t("catalogues.added.addTitle")}</h3>
      <CommonFields draft={draft} set={set} />
      {draft.transport === AddedCatalogueInTransport.sru ? (
        <SruFields draft={draft} set={set} />
      ) : (
        <Z3950Fields draft={draft} set={set} />
      )}
      {error != null && (
        <ErrorState
          error={inReadersWords(error, t)}
          fallback={t("catalogues.added.addFailed")}
        />
      )}
      <Button type="submit" size="sm" disabled={isAdding || !sendable(draft)}>
        {t(isAdding ? "catalogues.added.adding" : "catalogues.added.add")}
      </Button>
    </form>
  );
}

/**
 * Whether an ISBN is asked by an index name. Only an SRU catalogue asked in CQL
 * is: PQF sends a use attribute, and the server refuses a Z39.50 row that
 * carries an index at all.
 */
function asksByIndex(draft: Draft): boolean {
  return (
    draft.transport === AddedCatalogueInTransport.sru &&
    draft.query_language === QueryLanguage.cql
  );
}

/**
 * A number typed as text inside `[min, max]`. A cleared field reads as 0, and
 * every caller's minimum is above 0, so the minimum is what refuses it. A
 * caller whose minimum is 0 or below must refuse blank text itself.
 */
function inRange(text: string, min: number, max: number): boolean {
  const value = Number(text);
  return value >= min && value <= max;
}

/**
 * Whether the server could take this draft. **A CQL catalogue with no ISBN
 * index is the case that matters**: it is what the blank form is, and the
 * server refuses it as `row`.
 */
function sendable(draft: Draft): boolean {
  const schemaFits =
    draft.transport !== AddedCatalogueInTransport.sru ||
    new RegExp(`^${SCHEMA_PATTERN}$`, "u").test(draft.record_schema.trim());
  return (
    draft.label.trim() !== "" &&
    draft.base_url.trim() !== "" &&
    (!asksByIndex(draft) || draft.isbn_index.trim() !== "") &&
    inRange(draft.timeout_seconds, TIMEOUT_MIN, TIMEOUT_MAX) &&
    inRange(draft.lookup_records, RECORDS_MIN, RECORDS_MAX) &&
    Number.isInteger(Number(draft.lookup_records)) &&
    schemaFits
  );
}

/** The request body: the chosen protocol's fields, and none of the other's. */
function payloadOf(draft: Draft): AddedCatalogueIn {
  const common = {
    label: draft.label.trim(),
    base_url: draft.base_url.trim(),
    transport: draft.transport,
    reader: draft.reader,
    isbn_index: asksByIndex(draft) ? draft.isbn_index.trim() : "",
    timeout_seconds: Number(draft.timeout_seconds),
    lookup_records: Number(draft.lookup_records),
    retries_as_isbn10: draft.retries_as_isbn10,
  };
  if (draft.transport === AddedCatalogueInTransport.z3950) {
    return { ...common, record_charset: draft.record_charset };
  }
  return {
    ...common,
    sru_version: draft.sru_version.trim(),
    query_language: draft.query_language,
    record_schema: draft.record_schema.trim(),
  };
}

interface FieldsProps {
  draft: Draft;
  set: SetField;
}

/** What every typed catalogue has, whichever protocol it speaks. */
function CommonFields({ draft, set }: FieldsProps) {
  const { t } = useTranslation();
  return (
    <>
      <InputField
        label={t("catalogues.added.label")}
        value={draft.label}
        onValue={(value) => set("label", value)}
        maxLength={LABEL_MAX}
      />
      <InputField
        label={t("catalogues.added.address")}
        value={draft.base_url}
        onValue={(value) => set("base_url", value)}
        maxLength={ADDRESS_MAX}
        inputMode="url"
        placeholder="https://catalogue.example.org/sru"
      />
      <SelectField
        label={t("catalogues.added.protocol")}
        value={draft.transport}
        options={PROTOCOLS}
        onValue={(value) => set("transport", value)}
      />
      <SelectField
        label={t("catalogues.added.reader")}
        value={draft.reader}
        options={READERS.map(([reader, key]) => [reader, t(key)] as const)}
        onValue={(value) => set("reader", value)}
      />
      <InputField
        label={t("catalogues.added.timeout")}
        value={draft.timeout_seconds}
        onValue={(value) => set("timeout_seconds", value)}
        type="number"
        min={TIMEOUT_MIN}
        max={TIMEOUT_MAX}
        // "any", since a step counted from 0.1 marks a whole number such as 5
        // as off the step by a float rounding, and the form then never submits.
        step="any"
      />
      <InputField
        label={t("catalogues.added.lookupRecords")}
        value={draft.lookup_records}
        onValue={(value) => set("lookup_records", value)}
        type="number"
        min={RECORDS_MIN}
        max={RECORDS_MAX}
        step={1}
      />
      <ToggleField
        label={t("catalogues.added.retriesAsIsbn10")}
        checked={draft.retries_as_isbn10}
        onChange={(checked) => set("retries_as_isbn10", checked)}
      />
    </>
  );
}

/**
 * An SRU catalogue's version, query language, ISBN index and record schema.
 * The index only under CQL, the one language that names it.
 */
function SruFields({ draft, set }: FieldsProps) {
  const { t } = useTranslation();
  return (
    <>
      <InputField
        label={t("catalogues.added.sruVersion")}
        value={draft.sru_version}
        onValue={(value) => set("sru_version", value)}
        maxLength={SRU_VERSION_MAX}
      />
      <SelectField
        label={t("catalogues.added.queryLanguage")}
        value={draft.query_language}
        options={LANGUAGES}
        onValue={(value) => set("query_language", value)}
      />
      {asksByIndex(draft) && (
        <InputField
          label={t("catalogues.added.isbnIndex")}
          value={draft.isbn_index}
          onValue={(value) => set("isbn_index", value)}
          maxLength={INDEX_MAX}
          required
          placeholder="bath.isbn"
        />
      )}
      <InputField
        label={t("catalogues.added.recordSchema")}
        value={draft.record_schema}
        onValue={(value) => set("record_schema", value)}
        maxLength={SCHEMA_MAX}
        pattern={SCHEMA_PATTERN}
      />
    </>
  );
}

/** A Z39.50 catalogue's character set; it is always asked in PQF. */
function Z3950Fields({ draft, set }: FieldsProps) {
  const { t } = useTranslation();
  return (
    <SelectField
      label={t("catalogues.added.recordCharset")}
      value={draft.record_charset}
      options={CHARSETS}
      onValue={(value) => set("record_charset", value)}
    />
  );
}

const FIELD =
  "w-full px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";
const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

type InputFieldProps = {
  label: string;
  value: string;
  onValue: (value: string) => void;
} & Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">;

function InputField({ label, value, onValue, ...input }: InputFieldProps) {
  return (
    <label className="block">
      <span className={CAPTION}>{label}</span>
      <input
        type="text"
        {...input}
        value={value}
        onChange={(event) => onValue(event.target.value)}
        className={FIELD}
      />
    </label>
  );
}

interface SelectFieldProps<T extends string> {
  label: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onValue: (value: T) => void;
}

function SelectField<T extends string>({
  label,
  value,
  options,
  onValue,
}: SelectFieldProps<T>) {
  return (
    <label className="block">
      <span className={CAPTION}>{label}</span>
      <select
        value={value}
        onChange={(event) => onValue(event.target.value as T)}
        className={FIELD}
      >
        {options.map(([option, text]) => (
          <option key={option} value={option}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}
