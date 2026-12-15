import { useState } from "react";

import { Button, ErrorState, Modal, Spinner } from "../../../components";
import { useLibraryMode } from "../../../app/hooks";
import { useTranslation, type MessageKey } from "../../../i18n";
import { numericDate } from "../../../lib/date";
import { PatronForm, SearchBar } from "../../components";
import {
  useDeskPatronSearch,
  usePatronCategories,
  usePatronSearch,
  useRegisterPatron,
} from "../../hooks";
import {
  BLANK_DRAFT,
  calendarToday,
  hasExpired,
  patronFullName,
  type DeskPatron,
} from "../../types";

/**
 * A patron the desk picked, with the day it was picked on.
 *
 * The day travels with the patron so the expiry line is judged against a date
 * fixed when the answer arrived, never a clock read during render.
 */
export interface PickedPatron {
  patron: DeskPatron;
  /** `YYYY-MM-DD`, the reader's own calendar day. */
  today: string;
}

/**
 * Which doors find and register the patron: an admin's register, or a
 * member's desk in library mode (Q231), which finds by name or card tail and
 * registers without fee terms.
 */
export type PatronDoors = "register" | "desk";

interface PatronPickerProps {
  doors: PatronDoors;
  picked: PickedPatron | null;
  onPick: (picked: PickedPatron | null) => void;
}

type Dialog = "closed" | "find" | "register";

/**
 * Who takes the book, when it is a patron: somebody already registered, or
 * somebody registered here and now. Used only by `LoanPanel`, for an admin,
 * and for a member in library mode through the desk's narrower doors.
 *
 * **Registering hands back the stored record**, which becomes the pick, so
 * the loan that follows names that patron by id and a second loan to the same
 * person finds them rather than registering them again. A loan that fails
 * after the registration keeps the pick, so trying again registers nobody.
 */
export default function PatronPicker({
  doors,
  picked,
  onPick,
}: PatronPickerProps) {
  const { t } = useTranslation();
  const [dialog, setDialog] = useState<Dialog>("closed");
  const asAdmin = doors === "register";
  const registration = useRegisterPatron(asAdmin);
  // Asked only once the register form opens: the loan form is drawn on every
  // book page an admin opens, and most loans name a patron already registered.
  // Never for a member, whose registration sets no fee terms.
  const libraryMode = useLibraryMode();
  const categories = usePatronCategories(
    asAdmin && libraryMode && dialog === "register",
  );

  const close = () => setDialog("closed");
  const pick = (next: PickedPatron) => {
    onPick(next);
    close();
  };
  const openRegister = () => {
    registration.reset();
    setDialog("register");
  };

  return (
    <div className="flex-1 min-w-0">
      {picked ? (
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <PatronSummary picked={picked} />
          <button
            type="button"
            onClick={() => onPick(null)}
            className="text-xs text-paper-600 hover:underline dark:text-paper-400"
          >
            {t("loans.patronChange")}
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            onClick={() => setDialog("find")}
          >
            {t("loans.patronExisting")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="secondary"
            onClick={openRegister}
          >
            {t("loans.patronNew")}
          </Button>
        </div>
      )}

      {dialog === "find" && (
        <Modal title={t("loans.patronFindTitle")} onClose={close}>
          {asAdmin ? (
            <FindInTheRegister onPick={pick} />
          ) : (
            <FindAtTheDesk onPick={pick} />
          )}
        </Modal>
      )}
      {dialog === "register" && (
        <PatronForm
          title={t("patrons.newTitle")}
          initial={BLANK_DRAFT}
          issuesCard
          submitLabel={t("patrons.register")}
          busyLabel={t("patrons.registering")}
          isSaving={registration.isRegistering}
          error={registration.error}
          onSubmit={(body) =>
            registration.register(body, (patron) =>
              // Today is read here, in the answer's handler, not in a render.
              pick({ patron, today: calendarToday(new Date()) }),
            )
          }
          onClose={close}
          categories={asAdmin ? categories : undefined}
        />
      )}
    </div>
  );
}

/**
 * Name, card, and the registration's expiry when it has one.
 *
 * **A lapsed registration is said in words and still lends**: refusing the
 * person at the desk over a date is a circulation policy, which this
 * application does not have, so the desk is told and decides.
 */
function PatronSummary({ picked }: { picked: PickedPatron }) {
  const { t, locale } = useTranslation();
  const { patron, today } = picked;
  const expired = hasExpired(patron, today);
  return (
    <span className="text-sm text-paper-700 dark:text-paper-200">
      <span className="font-medium">{patronFullName(patron)}</span>{" "}
      {/* The name they ask to be called by, as `patronListName` shows it:
          the desk says it, the loan and its slip keep the registered name. */}
      {patron.preferred_name && `(${patron.preferred_name}) `}
      <span className="text-xs font-mono text-paper-600 dark:text-paper-400">
        {patron.card_number === undefined
          ? t("patrons.desk.cardTail", { digits: patron.card_last_four ?? "" })
          : t("patrons.card", { number: patron.card_number })}
      </span>
      {patron.expires_on != null && (
        <span
          className={
            expired
              ? "block text-xs font-medium text-danger-600 dark:text-danger-300"
              : "block text-xs text-paper-600 dark:text-paper-400"
          }
        >
          {t(expired ? "patrons.expiredOn" : "patrons.validUntil", {
            date: numericDate(patron.expires_on, locale),
          })}
        </span>
      )}
    </span>
  );
}

/** What either search found, as `Matches` draws it. */
interface Found {
  patrons: DeskPatron[];
  hasTerm: boolean;
  isLoading: boolean;
  error: unknown;
  refetch: () => void;
  today: string;
  /** Said under the rows where the server held some back; null otherwise. */
  capped: string | null;
  /** Said before a term is typed: what this search matches on. */
  hint: MessageKey;
}

/**
 * The admin's search: one field over name, email and card number, because
 * at a counter with somebody waiting one field is the whole point.
 */
function FindInTheRegister({
  onPick,
}: {
  onPick: (picked: PickedPatron) => void;
}) {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const search = usePatronSearch(term);
  const found: Found = {
    ...search,
    capped: search.isCapped
      ? t("patrons.capped", { count: search.patrons.length })
      : null,
    hint: "patrons.searchHint",
  };
  return (
    <>
      <SearchBar
        onSearch={setTerm}
        label={t("patrons.search")}
        placeholder={t("patrons.searchPlaceholder")}
      />
      <div className="mt-3">
        <Matches found={found} onPick={onPick} />
      </div>
    </>
  );
}

/**
 * A member's search (Q138): the name, or the whole card or its last four,
 * and a row carries the card's tail alone.
 */
function FindAtTheDesk({ onPick }: { onPick: (picked: PickedPatron) => void }) {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const search = useDeskPatronSearch(term);
  const found: Found = {
    ...search,
    capped: search.more ? t("patrons.desk.more") : null,
    hint: "patrons.desk.searchHint",
  };
  return (
    <>
      <SearchBar
        onSearch={setTerm}
        label={t("patrons.search")}
        placeholder={t("patrons.desk.searchPlaceholder")}
      />
      <div className="mt-3">
        <Matches found={found} onPick={onPick} />
      </div>
    </>
  );
}

/** The hint before a search, the load error, no match, or a row per patron. */
function Matches({
  found,
  onPick,
}: {
  found: Found;
  onPick: (picked: PickedPatron) => void;
}) {
  const { t } = useTranslation();
  if (!found.hasTerm) {
    return <Note text={t(found.hint)} />;
  }
  if (found.isLoading) return <Spinner label={t("common.loading")} />;
  if (found.error != null) {
    return (
      <ErrorState
        error={found.error}
        fallback={t("patrons.couldNotLoad")}
        onRetry={found.refetch}
      />
    );
  }
  if (found.patrons.length === 0) return <Note text={t("patrons.noMatch")} />;
  return (
    <>
      <ul className="grid gap-2">
        {found.patrons.map((patron) => (
          <li key={patron.id}>
            <button
              type="button"
              onClick={() => onPick({ patron, today: found.today })}
              className="w-full text-left rounded-xl border border-paper-200 px-3 py-2 hover:bg-paper-100 dark:border-paper-700 dark:hover:bg-paper-800"
            >
              <PatronSummary picked={{ patron, today: found.today }} />
            </button>
          </li>
        ))}
      </ul>
      {found.capped !== null && <Note text={found.capped} />}
    </>
  );
}

function Note({ text }: { text: string }) {
  return (
    <p className="text-sm text-paper-600 mt-2 dark:text-paper-400">{text}</p>
  );
}
