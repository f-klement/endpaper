import { Link } from "react-router-dom";

import {
  useLibraryMode,
  usePatronAccountsOffered,
  usePreference,
} from "../../../app/hooks";
import type { PatronLoanOut, PatronOut } from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { stationPreference } from "../../../lib/station";
import { hasExpired, patronFullName, patronListName } from "../../types";
import type { UsePatronAccountResult } from "../hooks";
import AccountBox from "./AccountBox";
import FeesBox from "./FeesBox";
import GuarantorBox from "./GuarantorBox";
import LifecycleLine from "./LifecycleLine";

interface PatronRowProps {
  patron: PatronOut;
  /** Today where the reader is, `YYYY-MM-DD`, which decides "expired". */
  today: string;
  isBusy: boolean;
  account: UsePatronAccountResult;
  /** Whether cards print here: library mode, where the library has a name to print. */
  printsCards: boolean;
  /** Ticked for the next sheet of cards. */
  isSelected: boolean;
  onSelect: (on: boolean) => void;
  onPrintCard: (patron: PatronOut) => void;
  /** Called once the row has asked; it issues a new number at once. */
  onReplaceCard: (patron: PatronOut) => void;
  onEdit: (patron: PatronOut) => void;
  /** Open the staff record: history and notes, which this row does not carry. */
  onOpenRecord: (patron: PatronOut) => void;
  onDelete: (patron: PatronOut) => void;
}

/**
 * One patron: who, which card, how to reach them, and whether the
 * registration still holds.
 *
 * **A lapsed registration says so in words**, not by colour alone, so the
 * state survives a reader who cannot tell the two hues apart.
 *
 * **"Card fee due" is the desk's prompt to ask for the yearly fee**: the
 * server decides it (`fees.card_fees_due`) and sends null in a household,
 * where no fee exists, so the line shows only on true.
 *
 * **The books the patron has out are listed** (owner, 2026-11-20), so the
 * desk can see what to chase. The server sends them on the admin's record
 * alone, through the admin's own view of the shelf.
 *
 * Replacing a lost card asks first, because it cannot be undone: the old
 * number is withdrawn for good and answers "replaced" at the desk.
 *
 * The delete confirmation says what the erasure does to the loan history,
 * because "delete this person" reads as though their loans go too, and what
 * actually happens is the opposite trade: the person goes, the dates stay.
 */
export default function PatronRow({
  patron,
  today,
  isBusy,
  account,
  printsCards,
  isSelected,
  onSelect,
  onPrintCard,
  onReplaceCard,
  onEdit,
  onOpenRecord,
  onDelete,
}: PatronRowProps) {
  const { t } = useTranslation();
  // Off, the server answers 404 to an invite, so the box would only offer a refusal.
  const accountsOffered = usePatronAccountsOffered();
  // Fees are library mode alone; outside it the server answers 404.
  const libraryMode = useLibraryMode();
  // A joined station takes money but never forgives it (`FeesBox`).
  const atStation = usePreference(stationPreference).value !== null;
  const contact = contactLines(patron);

  return (
    <li className="bg-paper-0 border border-paper-200 rounded-2xl p-4 dark:bg-paper-900 dark:border-paper-700">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-center gap-2">
          {printsCards && (
            <input
              type="checkbox"
              checked={isSelected}
              onChange={(event) => onSelect(event.target.checked)}
              aria-label={t("cards.select", { name: patronFullName(patron) })}
            />
          )}
          <h2 className="font-semibold text-paper-900 dark:text-paper-100">
            {patronListName(patron)}
          </h2>
        </div>
        <span className="text-xs font-mono text-paper-600 dark:text-paper-400">
          {t("patrons.card", { number: patron.card_number })}
        </span>
      </div>

      {contact.map((line) => (
        <p
          key={line}
          className="text-sm text-paper-700 mt-0.5 break-words dark:text-paper-300"
        >
          {line}
        </p>
      ))}
      {(patron.extra_fields ?? []).map((row) => (
        <p
          key={row.field_id}
          className="text-sm text-paper-700 mt-0.5 break-words dark:text-paper-300"
        >
          {t("patrons.extraFieldValue", { name: row.name, value: row.value })}
        </p>
      ))}

      <ExpiryLine patron={patron} today={today} />
      <LifecycleLine patron={patron} />

      {patron.card_fee_due === true && (
        <p className="text-xs font-medium text-paper-900 mt-0.5 dark:text-paper-100">
          {t("patrons.cardFeeDue")}
        </p>
      )}

      <OpenLoans loans={patron.open_loans ?? []} />

      {accountsOffered && <AccountBox patron={patron} account={account} />}

      {libraryMode && <FeesBox patron={patron} mayJudge={!atStation} />}

      <GuarantorBox patron={patron} />

      <RowActions
        patron={patron}
        isBusy={isBusy}
        printsCards={printsCards}
        onPrintCard={onPrintCard}
        onReplaceCard={onReplaceCard}
        onEdit={onEdit}
        onOpenRecord={onOpenRecord}
        onDelete={onDelete}
      />
    </li>
  );
}

type RowActionsProps = Pick<
  PatronRowProps,
  | "patron"
  | "isBusy"
  | "printsCards"
  | "onPrintCard"
  | "onReplaceCard"
  | "onEdit"
  | "onOpenRecord"
  | "onDelete"
>;

/** The row's buttons. Replacing a card and deleting the patron each ask first. */
function RowActions({
  patron,
  isBusy,
  printsCards,
  onPrintCard,
  onReplaceCard,
  onEdit,
  onOpenRecord,
  onDelete,
}: RowActionsProps) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap gap-3 mt-3 text-xs">
      <button
        type="button"
        disabled={isBusy}
        onClick={() => onEdit(patron)}
        className="text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400"
      >
        {t("common.edit")}
      </button>
      <button
        type="button"
        onClick={() => onOpenRecord(patron)}
        className="text-paper-600 hover:underline dark:text-paper-400"
      >
        {t("patronRecord.open")}
      </button>
      {printsCards && (
        <button
          type="button"
          disabled={isBusy}
          onClick={() => onPrintCard(patron)}
          className="text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400"
        >
          {t("cards.print")}
        </button>
      )}
      <button
        type="button"
        disabled={isBusy}
        onClick={() => {
          if (
            confirm(
              t("cards.replaceConfirm", {
                name: patronFullName(patron),
                number: patron.card_number,
              }),
            )
          ) {
            onReplaceCard(patron);
          }
        }}
        className="text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400"
      >
        {t("cards.replace")}
      </button>
      <button
        type="button"
        disabled={isBusy}
        onClick={() => {
          if (
            confirm(
              t("patrons.deleteConfirm", { name: patronFullName(patron) }),
            )
          ) {
            onDelete(patron);
          }
        }}
        className="text-danger-600 hover:underline disabled:opacity-40 dark:text-danger-300"
      >
        {t("common.delete")}
      </button>
    </div>
  );
}

/** The books this patron has out, each linked, or nothing when there are none. */
function OpenLoans({ loans }: { loans: PatronLoanOut[] }) {
  const { t, locale } = useTranslation();
  if (loans.length === 0) return null;
  return (
    <section className="mt-2">
      <h3 className="text-xs font-medium text-paper-700 dark:text-paper-300">
        {t("patrons.openLoans")}
      </h3>
      <ul className="text-sm mt-0.5">
        {loans.map((loan) => (
          <li key={loan.id}>
            <Link
              to={`/book/${loan.book_id}`}
              className="text-paper-900 hover:underline dark:text-paper-100"
            >
              {loan.title}
            </Link>{" "}
            {/* Which volume, so Bd. 1 and Bd. 3 out together read apart (ticket 867). */}
            {loan.volume && (
              <span className="font-medium">{loan.volume} · </span>
            )}
            <span className="text-xs text-paper-600 dark:text-paper-400">
              {t("patrons.outSince", {
                date: numericDate(loan.loaned_at, locale),
              })}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The lines to reach a patron: email, phone and the postal address, those that are filled. */
function contactLines(patron: PatronOut): string[] {
  const address = [
    [patron.street, patron.house_number].filter(Boolean).join(" "),
    [patron.postcode, patron.city].filter(Boolean).join(" "),
  ]
    .filter((line) => line !== "")
    .join(", ");
  return [patron.email, patron.phone, address].filter((line): line is string =>
    Boolean(line),
  );
}

/** Whether the registration holds, in words, so a lapse does not rest on colour alone. */
function ExpiryLine({ patron, today }: { patron: PatronOut; today: string }) {
  const { t, locale } = useTranslation();
  const expired = hasExpired(patron, today);
  return (
    <p
      className={
        expired
          ? "text-xs font-medium text-danger-600 mt-2 dark:text-danger-300"
          : "text-xs text-paper-600 mt-2 dark:text-paper-400"
      }
    >
      {patron.expires_on == null
        ? t("patrons.noExpiry")
        : t(expired ? "patrons.expiredOn" : "patrons.validUntil", {
            date: numericDate(patron.expires_on, locale),
          })}
    </p>
  );
}
