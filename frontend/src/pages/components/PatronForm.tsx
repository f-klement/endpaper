import { useState, type FormEvent } from "react";

import type {
  PatronCategoryOut,
  PatronFieldOut,
  PatronCreate,
  PatronNotices,
} from "../../api/generated/model";
import { ApiError } from "../../api/mutator";
import { Button, ErrorState, Modal } from "../../components";
import { useTranslation, type MessageKey, type Translate } from "../../i18n";
import { isSendable, patronBody, type PatronDraft } from "../types";

interface PatronFormProps {
  title: string;
  /** What the form opens holding: blank for a new patron, the record for an edit. */
  initial: PatronDraft;
  /**
   * Whether an empty card number is sent for the server to issue one: on
   * registering. An edit keeps the number the patron carries.
   */
  issuesCard?: boolean;
  submitLabel: string;
  busyLabel: string;
  isSaving: boolean;
  error: unknown;
  /**
   * The record's "forgets returned loans", for an edit; absent, the form
   * offers no such box. Sent only when changed, so a form opened before the
   * patron turned it on from their own card never turns it off again.
   */
  initialForgets?: boolean;
  /**
   * The record's courtesy mails, for an edit; absent, the form offers none.
   * Each is sent only when changed, as the forgetting box is, for its reason.
   */
  initialMails?: PatronNotices;
  onSubmit: (body: PatronCreate) => void;
  onClose: () => void;
  /**
   * The categories a patron may be put in, or `undefined` to draw no fee
   * terms at all: in a household, and wherever the list did not arrive.
   */
  categories?: PatronCategoryOut[];
  /**
   * The fields an admin defined for every patron, drawn as a box each, or
   * `undefined` to draw none: wherever the reader is no admin, and wherever
   * the list did not arrive.
   */
  fields?: PatronFieldOut[];
}

/** The draft keys a text box writes: every one but the fee terms and the extra fields. */
type BoxKey = Exclude<
  keyof PatronDraft,
  "fee_exempt" | "category_id" | "extra"
>;

/** One field: which draft key it writes, its label, and its input type. */
interface Field {
  key: BoxKey;
  label: MessageKey;
  type: "text" | "email" | "tel" | "date";
  autoComplete?: string;
  required?: boolean;
  maxLength?: number;
  hint?: MessageKey;
}

// The two limits the generated model carries. The optional fields' limits are
// lost on a nullable string by the generator, and the server's 422 states
// them instead, but for the given names, which share the surname's width.
const NAME_MAX = 120;
const CARD_NUMBER_MAX = 32;

/** Names, card and expiry. The card number is optional where one is issued. */
function identity(issuesCard: boolean): Field[] {
  return [
    {
      key: "surname",
      label: "patrons.surname",
      type: "text",
      autoComplete: "off",
      required: true,
      maxLength: NAME_MAX,
    },
    {
      key: "given_names",
      label: "patrons.givenNames",
      type: "text",
      autoComplete: "off",
      maxLength: NAME_MAX,
    },
    {
      key: "preferred_name",
      label: "patrons.preferredName",
      type: "text",
      autoComplete: "off",
      maxLength: NAME_MAX,
      hint: "patrons.preferredNameHint",
    },
    {
      key: "card_number",
      label: "patrons.cardNumber",
      type: "text",
      autoComplete: "off",
      required: !issuesCard,
      maxLength: CARD_NUMBER_MAX,
      hint: issuesCard
        ? "patrons.cardNumberIssuedHint"
        : "patrons.cardNumberHint",
    },
    { key: "expires_on", label: "patrons.expiresOn", type: "date" },
  ];
}

const CONTACT: Field[] = [
  { key: "email", label: "patrons.email", type: "email", autoComplete: "off" },
  { key: "phone", label: "patrons.phone", type: "tel", autoComplete: "off" },
];

const ADDRESS: Field[] = [
  { key: "street", label: "patrons.street", type: "text", autoComplete: "off" },
  {
    key: "house_number",
    label: "patrons.houseNumber",
    type: "text",
    autoComplete: "off",
  },
  {
    key: "postcode",
    label: "patrons.postcode",
    type: "text",
    autoComplete: "off",
  },
  { key: "city", label: "patrons.city", type: "text", autoComplete: "off" },
];

/** The refusals this form words itself, by the `code` the server sent. */
const REFUSALS: Partial<Record<string, MessageKey>> = {
  card_copy_shaped: "patrons.refused.cardCopyShaped",
  category_unavailable: "patrons.refused.categoryUnavailable",
  field_unavailable: "patrons.refused.fieldUnavailable",
  possible_duplicate: "patrons.refused.possibleDuplicate",
};

/** A refusal this form words in the reader's language, or the error as thrown. */
function worded(error: unknown, t: Translate): unknown {
  const key =
    error instanceof ApiError && error.code !== undefined
      ? REFUSALS[error.code]
      : undefined;
  return key === undefined ? error : t(key);
}

/**
 * The patron record as a form, for registering and for editing alike. Two
 * pages hold it: the patron register, and the loan form, which registers the
 * person taking the book without leaving the loan.
 *
 * `autoComplete="off"` on every box: the staff member typing is not the
 * person being registered, and a browser offering the admin's own address
 * into a stranger's record is the wrong person's data one tap away.
 *
 * The submit is held until a surname, and a card number unless one is issued,
 * have more than spaces in them; what the server refuses beyond that (a card
 * number another patron carries, a malformed one) comes back through `error`.
 */
export default function PatronForm({
  title,
  initial,
  issuesCard = false,
  submitLabel,
  busyLabel,
  isSaving,
  error,
  initialForgets,
  initialMails,
  onSubmit,
  onClose,
  categories,
  fields: extraFields,
}: PatronFormProps) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(initial);
  const [forgets, setForgets] = useState(initialForgets ?? false);
  const [mails, setMails] = useState(initialMails);
  // The body last sent, so that a duplicate warning is known to be about it.
  const [sent, setSent] = useState<PatronCreate | null>(null);
  const held = !isSendable(draft, issuesCard) || isSaving;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (held) return;
    const body = withMails(
      withForgetting(patronBody(draft), forgets, initialForgets),
      mails,
      initialMails,
    );
    setSent(body);
    onSubmit(registrationBody(body, issuesCard, error, sent));
  }

  const fields = (group: Field[]) =>
    group.map((field) => (
      <FieldBox
        key={field.key}
        field={field}
        value={draft[field.key]}
        onChange={(value) => setDraft({ ...draft, [field.key]: value })}
      />
    ));

  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <div className="space-y-3">{fields(identity(issuesCard))}</div>
        <fieldset className="space-y-3">
          <legend className="text-xs font-semibold uppercase tracking-wide text-paper-600 mb-2 dark:text-paper-400">
            {t("patrons.contact")}
          </legend>
          {fields(CONTACT)}
        </fieldset>
        <fieldset className="space-y-3">
          <legend className="text-xs font-semibold uppercase tracking-wide text-paper-600 mb-2 dark:text-paper-400">
            {t("patrons.address")}
          </legend>
          {fields(ADDRESS)}
        </fieldset>
        <FeeTerms categories={categories} draft={draft} onChange={setDraft} />
        <ExtraFields fields={extraFields} draft={draft} onChange={setDraft} />
        <ForgetsBox
          offered={initialForgets !== undefined}
          checked={forgets}
          onChange={setForgets}
        />

        <Mails mails={mails} onChange={setMails} />

        <SaveError error={error} />

        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" disabled={held}>
            {isSaving ? busyLabel : submitLabel}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** One text box of the record, with its hint where it has one. */
function FieldBox({
  field,
  value,
  onChange,
}: {
  field: Field;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <label className="block text-sm">
      <span className="block text-paper-700 mb-1 dark:text-paper-300">
        {t(field.label)}
      </span>
      <input
        type={field.type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        required={field.required}
        maxLength={field.maxLength}
        autoComplete={field.autoComplete}
        className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
      />
      {field.hint && (
        <span className="block text-xs text-paper-600 mt-1 dark:text-paper-400">
          {t(field.hint)}
        </span>
      )}
    </label>
  );
}

/** What the server matches a duplicate on: the name, and at the admin's form the email. */
const MATCHED = ["surname", "given_names", "email"] as const;

/**
 * The body a submit sends. A registration asks to be warned of a patron it
 * may repeat, unless the warning showing is about this very name and email:
 * then it registers anyway. Without the comparison, a desk that corrects the
 * surname after a warning onto another patron's registers it unchecked.
 */
function registrationBody(
  body: PatronCreate,
  issuesCard: boolean,
  error: unknown,
  warnedOf: PatronCreate | null,
): PatronCreate {
  const warned =
    error instanceof ApiError &&
    error.code === "possible_duplicate" &&
    MATCHED.every((key) => body[key] === warnedOf?.[key]);
  return issuesCard && !warned ? { ...body, warn_of_duplicates: true } : body;
}

/** The record's "forgets returned loans" box, where the form offers one. */
function ForgetsBox({
  offered,
  checked,
  onChange,
}: {
  offered: boolean;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const { t } = useTranslation();
  if (!offered) return null;
  return (
    <label className="flex items-start gap-2 text-sm text-paper-800 dark:text-paper-100">
      <input
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5"
      />
      <span>
        {t("patrons.forgetsReturnedLoans")}
        <span className="block text-xs text-paper-600 mt-1 dark:text-paper-400">
          {t("patrons.forgetsReturnedLoansHint")}
        </span>
      </span>
    </label>
  );
}

/** Why the save failed, worded where the form knows the refusal; nothing before one. */
function SaveError({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (error == null) return null;
  return (
    <ErrorState error={worded(error, t)} fallback={t("patrons.couldNotSave")} />
  );
}

/**
 * The patron's fee terms: the category picker and the no fees mark. Drawn
 * only where `categories` arrived, which is library mode for an admin: a
 * household has no fees and is never shown either.
 *
 * "No category" comes first and is what a new patron starts on, since it
 * reads the uncategorised rules, which is what the library charges anybody
 * an admin has not put anywhere else.
 */
function FeeTerms({
  categories,
  draft,
  onChange,
}: {
  categories: PatronCategoryOut[] | undefined;
  draft: PatronDraft;
  onChange: (draft: PatronDraft) => void;
}) {
  const { t } = useTranslation();
  if (categories === undefined) return null;
  return (
    <fieldset className="space-y-3">
      <legend className="text-xs font-semibold uppercase tracking-wide text-paper-600 mb-2 dark:text-paper-400">
        {t("patrons.fees")}
      </legend>
      <label className="block text-sm">
        <span className="block text-paper-700 mb-1 dark:text-paper-300">
          {t("patrons.category")}
        </span>
        <select
          value={draft.category_id}
          onChange={(event) =>
            onChange({ ...draft, category_id: event.target.value })
          }
          className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
        >
          <option value="">{t("patrons.noCategory")}</option>
          {categories.map((category) => (
            <option key={category.id} value={String(category.id)}>
              {category.name}
            </option>
          ))}
        </select>
      </label>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={draft.fee_exempt}
          onChange={(event) =>
            onChange({ ...draft, fee_exempt: event.target.checked })
          }
          className="mt-1"
        />
        <span>
          <span className="block text-paper-700 dark:text-paper-300">
            {t("patrons.feeExempt")}
          </span>
          <span className="block text-xs text-paper-600 dark:text-paper-400">
            {t("patrons.feeExemptHint")}
          </span>
        </span>
      </label>
    </fieldset>
  );
}

/** Matches the server's `PATRON_FIELD_VALUE_MAX`. */
const FIELD_VALUE_MAX = 200;

/** A box for each field an admin defined, under the field's own name. */
function ExtraFields({
  fields,
  draft,
  onChange,
}: {
  fields: PatronFieldOut[] | undefined;
  draft: PatronDraft;
  onChange: (draft: PatronDraft) => void;
}) {
  const { t } = useTranslation();
  if (fields === undefined || fields.length === 0) return null;
  return (
    <fieldset className="space-y-3">
      <legend className="text-xs font-semibold uppercase tracking-wide text-paper-600 mb-2 dark:text-paper-400">
        {t("patrons.extraFields")}
      </legend>
      {fields.map((field) => (
        <label key={field.id} className="block text-sm">
          <span className="block text-paper-700 mb-1 dark:text-paper-300">
            {field.name}
          </span>
          <input
            type="text"
            value={draft.extra[field.id] ?? ""}
            onChange={(event) =>
              onChange({
                ...draft,
                extra: { ...draft.extra, [field.id]: event.target.value },
              })
            }
            maxLength={FIELD_VALUE_MAX}
            autoComplete="off"
            className="w-full px-3 py-2 rounded-xl border border-paper-200 text-sm dark:border-paper-700"
          />
        </label>
      ))}
    </fieldset>
  );
}

/** The body with the switch added only when the desk changed it. */
function withForgetting(
  body: PatronCreate,
  forgets: boolean,
  initial: boolean | undefined,
): PatronCreate {
  return initial === undefined || forgets === initial
    ? body
    : { ...body, forgets_returned_loans: forgets };
}

/** The courtesy mails the desk may turn off for a patron (ticket 878). */
const MAILS: readonly { field: keyof PatronNotices; label: MessageKey }[] = [
  { field: "wants_pickup_mail", label: "patrons.mails.pickup" },
  { field: "wants_due_soon_mail", label: "patrons.mails.dueSoon" },
  { field: "wants_expiry_mail", label: "patrons.mails.expiry" },
  { field: "wants_auto_renewal", label: "patrons.mails.autoRenewal" },
];

/** The courtesy mail boxes, where the form offers them: on an edit. */
function Mails({
  mails,
  onChange,
}: {
  mails: PatronNotices | undefined;
  onChange: (mails: PatronNotices) => void;
}) {
  const { t } = useTranslation();
  if (mails === undefined) return null;
  return (
    <fieldset className="space-y-2">
      <legend className="text-xs font-semibold uppercase tracking-wide text-paper-600 mb-2 dark:text-paper-400">
        {t("patrons.mails.heading")}
      </legend>
      {MAILS.map(({ field, label }) => (
        <label
          key={field}
          className="flex items-start gap-2 text-sm text-paper-800 dark:text-paper-100"
        >
          <input
            type="checkbox"
            checked={mails[field]}
            onChange={(event) =>
              onChange({ ...mails, [field]: event.target.checked })
            }
            className="mt-0.5"
          />
          <span>{t(label)}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** The body with each courtesy mail the desk changed, and no other. */
function withMails(
  body: PatronCreate,
  mails: PatronNotices | undefined,
  initial: PatronNotices | undefined,
): PatronCreate {
  if (mails === undefined || initial === undefined) return body;
  const changed = MAILS.filter(({ field }) => mails[field] !== initial[field]);
  return {
    ...body,
    ...Object.fromEntries(changed.map(({ field }) => [field, mails[field]])),
  };
}
