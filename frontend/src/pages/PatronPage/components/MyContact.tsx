/**
 * The patron's own contact details at home (ticket 825, phase 26): phone and
 * postal address, changed here, and the email address, changed only by a code
 * mailed to the new one. **Never drawn at a Lectern**, which stands in a
 * public room; the server refuses it there too.
 */

import { useState, type FormEvent } from "react";

import type { PatronContactOut } from "../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import {
  usePatronMyContact,
  type EmailRefusal,
  type UsePatronMyContactResult,
} from "../hooks";

const EMAIL_REFUSED_TEXT: Record<EmailRefusal, MessageKey> = {
  noMail: "patron.contact.emailAtDesk",
  wrongPassword: "patron.contact.wrongPassword",
  addressRefused: "patron.contact.addressRefused",
  wrongCode: "patron.contact.wrongCode",
  tooMany: "patron.contact.tooMany",
  other: "patron.contact.couldNotSave",
};

/** The five fields a patron sets, in the order the form shows them. */
const OWN_FIELDS = [
  ["phone", "patron.contact.phone"],
  ["street", "patron.contact.street"],
  ["house_number", "patron.contact.houseNumber"],
  ["postcode", "patron.contact.postcode"],
  ["city", "patron.contact.city"],
] as const satisfies readonly (readonly [string, MessageKey])[];

type OwnField = (typeof OWN_FIELDS)[number][0];
type OwnValues = Record<OwnField, string>;

export default function MyContact({ signedIn }: { signedIn: boolean }) {
  const { t } = useTranslation();
  const mine = usePatronMyContact(signedIn);
  return (
    <section aria-labelledby="my-contact" className="space-y-3">
      <h3
        id="my-contact"
        className="text-base font-semibold text-paper-900 dark:text-paper-100"
      >
        {t("patron.contact.title")}
      </h3>
      <ContactBody mine={mine} />
    </section>
  );
}

function ContactBody({ mine }: { mine: UsePatronMyContactResult }) {
  const { t } = useTranslation();
  if (mine.contact === undefined) {
    return mine.error != null ? (
      <ErrorState
        error={mine.error}
        fallback={t("patron.contact.couldNotLoad")}
      />
    ) : (
      <Spinner label={t("common.loading")} />
    );
  }
  return (
    <>
      <EmailPart mine={mine} contact={mine.contact} />
      <OwnPart mine={mine} contact={mine.contact} />
    </>
  );
}

interface PartProps {
  mine: UsePatronMyContactResult;
  contact: PatronContactOut;
}

/** The address, the one waiting for its code, and the steps that change it. */
function EmailPart({ mine, contact }: PartProps) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2 text-sm text-paper-700 dark:text-paper-300">
      <p>
        {t("patron.contact.email", {
          email: contact.email ?? t("patron.contact.none"),
        })}
      </p>
      {contact.email_by_code ? (
        <EmailChange mine={mine} pending={contact.pending_email ?? null} />
      ) : (
        <p>{t("patron.contact.emailAtDesk")}</p>
      )}
    </div>
  );
}

function EmailChange({
  mine,
  pending,
}: {
  mine: UsePatronMyContactResult;
  pending: string | null;
}) {
  const { t } = useTranslation();
  return (
    <>
      <AskForm mine={mine} />
      <Refused refusal={mine.askRefusal} />
      {pending !== null && (
        <>
          <p>{t("patron.contact.waiting", { email: pending })}</p>
          <CodeForm mine={mine} />
          <Refused refusal={mine.confirmRefusal} />
        </>
      )}
    </>
  );
}

function Refused({ refusal }: { refusal: EmailRefusal | null }) {
  const { t } = useTranslation();
  if (refusal === null) return null;
  return (
    <p role="alert" className="text-sm text-red-700 dark:text-red-400">
      {t(EMAIL_REFUSED_TEXT[refusal])}
    </p>
  );
}

/**
 * The new address and the current password (owner, Q298), both emptied once
 * the server took them. **The password is emptied on a refusal too**, as the
 * sign in form does, so no copy of it outlives the answer.
 */
function AskForm({ mine }: { mine: UsePatronMyContactResult }) {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const send = (event: FormEvent) => {
    event.preventDefault();
    mine.askEmail(email.trim(), password, () => setEmail(""));
    setPassword("");
  };
  return (
    <form onSubmit={send} className="flex flex-wrap items-end gap-2">
      <label className="flex flex-col gap-1">
        {t("patron.contact.newEmail")}
        <input
          type="email"
          required
          className="field w-auto"
          value={email}
          autoComplete="email"
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1">
        {t("patron.contact.password")}
        <input
          type="password"
          required
          className="field w-auto"
          value={password}
          autoComplete="current-password"
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      <Button type="submit" size="sm" isLoading={mine.isAsking}>
        {t("patron.contact.sendCode")}
      </Button>
    </form>
  );
}

/** The code typed back, emptied once the server took it. */
function CodeForm({ mine }: { mine: UsePatronMyContactResult }) {
  const { t } = useTranslation();
  const [code, setCode] = useState("");
  const send = (event: FormEvent) => {
    event.preventDefault();
    mine.confirmEmail(code.trim(), () => setCode(""));
  };
  return (
    <form onSubmit={send} className="flex flex-wrap items-end gap-2">
      <label className="flex flex-col gap-1">
        {t("patron.contact.code")}
        <input
          required
          className="field w-auto"
          value={code}
          autoComplete="one-time-code"
          onChange={(event) => setCode(event.target.value)}
        />
      </label>
      <Button type="submit" size="sm" isLoading={mine.isConfirming}>
        {t("patron.contact.confirm")}
      </Button>
    </form>
  );
}

/** Phone and postal address, shown, and a form for them once asked for. */
function OwnPart({ mine, contact }: PartProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (open) {
    return (
      <OwnForm mine={mine} contact={contact} onDone={() => setOpen(false)} />
    );
  }
  return (
    <div className="space-y-2 text-sm text-paper-700 dark:text-paper-300">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {OWN_FIELDS.map(([field, key]) => (
          <div key={field} className="contents">
            <dt>{t(key)}</dt>
            <dd>{contact[field] ?? t("patron.contact.none")}</dd>
          </div>
        ))}
      </dl>
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
        {t("patron.contact.edit")}
      </Button>
    </div>
  );
}

/**
 * Every field sent as it stands, an empty one as none, since the server
 * writes what it is sent.
 */
function OwnForm({
  mine,
  contact,
  onDone,
}: PartProps & { onDone: () => void }) {
  const { t } = useTranslation();
  const [values, setValues] = useState<OwnValues>(() => ownValues(contact));
  const save = (event: FormEvent) => {
    event.preventDefault();
    mine.edit(ownBody(values), onDone);
  };
  return (
    <form
      onSubmit={save}
      aria-label={t("patron.contact.edit")}
      className="space-y-2 text-sm text-paper-700 dark:text-paper-300"
    >
      {OWN_FIELDS.map(([field, key]) => (
        <label key={field} className="flex flex-col gap-1">
          {t(key)}
          <input
            className="field"
            value={values[field]}
            onChange={(event) =>
              setValues({ ...values, [field]: event.target.value })
            }
          />
        </label>
      ))}
      {mine.editFailed && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t("patron.contact.couldNotSave")}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" isLoading={mine.isEditing}>
          {t("common.save")}
        </Button>
        <Button variant="secondary" size="sm" onClick={onDone}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function ownValues(contact: PatronContactOut): OwnValues {
  return Object.fromEntries(
    OWN_FIELDS.map(([field]) => [field, contact[field] ?? ""]),
  ) as OwnValues;
}

function ownBody(values: OwnValues): Record<OwnField, string | null> {
  return Object.fromEntries(
    OWN_FIELDS.map(([field]) => [field, values[field].trim() || null]),
  ) as Record<OwnField, string | null>;
}
