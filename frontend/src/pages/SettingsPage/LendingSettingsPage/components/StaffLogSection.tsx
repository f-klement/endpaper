import type {
  Locale,
  StaffAction,
  StaffActionOut,
} from "../../../../api/generated/model";
import { Button, errorText } from "../../../../components";
import {
  useTranslation,
  type MessageKey,
  type Translate,
} from "../../../../i18n";
import { clockTime, numericDate } from "../../../../lib/date";
import { SettingsSection } from "../../../components";
import type { UseStaffLogResult } from "../hooks";

/**
 * The label of each field the server logs, read off the patron form's own
 * labels so the log names a field as the form does. A field this build does
 * not know is shown by its server name rather than dropped.
 */
const FIELD_LABELS: Readonly<Record<string, MessageKey>> = {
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
  category_id: "patrons.category",
  fee_exempt: "patrons.feeExempt",
  forgets_returned_loans: "patrons.forgetsReturnedLoans",
  wants_pickup_mail: "patrons.mails.pickup",
  wants_due_soon_mail: "patrons.mails.dueSoon",
  wants_expiry_mail: "patrons.mails.expiry",
  guarantor_id: "patronGuarantor.title",
  extra_fields: "patrons.extraFields",
  due_at: "loans.dueDate",
};

/** A date the server wrote, alone or with its time. */
const ISO_DATE = /^\d{4}-\d{2}-\d{2}/;

/** A setting logged by the request that changed it: its method, then its path. */
const REQUEST = /^(PUT|POST|PATCH|DELETE) \//;

/** The setting a retention period is logged under, null meaning for ever. */
const RETENTION = "loan_retention_days";

/**
 * The sentence of each action that names no field: who, then the patron or
 * the loan, and a due date's move. An action this build does not know reads
 * as `staffLog.unknown`.
 */
const PLAIN: Readonly<Partial<Record<StaffAction, MessageKey>>> = {
  due_date_edited: "staffLog.dueDateEdited",
  loan_renewed: "staffLog.loanRenewed",
  loan_returned: "staffLog.loanReturned",
  patron_created: "staffLog.patronCreated",
  account_closed: "staffLog.accountClosed",
  patron_erased: "staffLog.patronErased",
};

/**
 * Who changed a patron's record, a loan or a setting, and when, newest first,
 * kept twelve months (ticket 890). A patron and a loan are named by number
 * alone, and a name or a contact detail by the field, never its value.
 */
export default function StaffLogSection({ log }: { log: UseStaffLogResult }) {
  const { t, locale } = useTranslation();
  return (
    <SettingsSection title={t("staffLog.title")} icon="handshake">
      <p className="text-sm">{t("staffLog.intro")}</p>
      {log.error ? (
        <p role="alert" className="text-sm text-red-600">
          {errorText(log.error, t("staffLog.failed"), t)}
        </p>
      ) : null}
      {log.entries.length === 0 && !log.error ? (
        <p className="text-sm">{t("staffLog.empty")}</p>
      ) : (
        <ul className="space-y-1 text-sm">
          {log.entries.map((entry) => (
            <li key={entry.id}>
              <time dateTime={entry.at} className="mr-2 text-gray-600">
                {numericDate(entry.at, locale)} {clockTime(entry.at, locale)}
              </time>
              {sentence(entry, t, locale)}
            </li>
          ))}
        </ul>
      )}
      <Pages log={log} t={t} />
    </SettingsSection>
  );
}

function Pages({ log, t }: { log: UseStaffLogResult; t: Translate }) {
  if (log.page === 1 && !log.hasOlder) return null;
  return (
    <div className="flex gap-2">
      <Button
        variant="secondary"
        disabled={log.page === 1}
        onClick={() => log.showPage(log.page - 1)}
      >
        {t("staffLog.newer")}
      </Button>
      <Button
        variant="secondary"
        disabled={!log.hasOlder}
        onClick={() => log.showPage(log.page + 1)}
      >
        {t("staffLog.older")}
      </Button>
    </div>
  );
}

/** One entry as a sentence: who did what to which patron, loan or setting. */
function sentence(entry: StaffActionOut, t: Translate, locale: Locale): string {
  const by = entry.by ?? t("staffLog.removedAccount");
  const patron = String(entry.patron_id ?? "");
  const before = shown(entry.before, t, locale);
  const after = shown(entry.after, t, locale);
  if (entry.action === "patron_edited") {
    return edited(entry, by, patron, t, locale);
  }
  if (entry.action === "setting_changed") {
    return setting(entry, by, before, after, t);
  }
  const key = entry.action ? PLAIN[entry.action] : undefined;
  if (!key) return t("staffLog.unknown", { by });
  const loan = String(entry.loan_id ?? "");
  return t(key, { by, patron, loan, before, after });
}

/**
 * A setting changed: with its values where the server kept them, by its name
 * where it kept none, and by the request where the route named no setting
 * (`staff_log.settings_route`), which the field then holds as its method and
 * path. A retention period of null is kept for ever, not nothing.
 */
function setting(
  entry: StaffActionOut,
  by: string,
  before: string,
  after: string,
  t: Translate,
): string {
  const field = entry.field ?? "";
  if (REQUEST.test(field)) return t("staffLog.settingsRequest", { by, field });
  if (entry.before === null && entry.after === null) {
    return t("staffLog.settingNamed", { by, field });
  }
  if (field !== RETENTION) {
    return t("staffLog.settingChanged", { by, field, before, after });
  }
  const forEver = t("staffLog.forEver");
  return t("staffLog.settingChanged", {
    by,
    field,
    before: entry.before === null ? forEver : before,
    after: entry.after === null ? forEver : after,
  });
}

function edited(
  entry: StaffActionOut,
  by: string,
  patron: string,
  t: Translate,
  locale: Locale,
): string {
  const key = FIELD_LABELS[entry.field ?? ""];
  const field = key ? t(key) : (entry.field ?? "");
  if (entry.withheld) {
    return t("staffLog.patronEditedWithheld", { by, field, patron });
  }
  return t("staffLog.patronEdited", {
    by,
    field,
    patron,
    before: shown(entry.before, t, locale),
    after: shown(entry.after, t, locale),
  });
}

/** One side of a change as a reader would say it. */
function shown(value: string | null, t: Translate, locale: Locale): string {
  if (value === null) return t("staffLog.nothing");
  if (value === "true") return t("staffLog.on");
  if (value === "false") return t("staffLog.off");
  return ISO_DATE.test(value) ? numericDate(value, locale) : value;
}
