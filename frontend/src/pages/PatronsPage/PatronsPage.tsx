import { useState } from "react";

import {
  ContactNotice,
  type PatronBatchOut,
  type PatronOut,
  type PatronRegisteredOut,
  type PatronUpdatedOut,
} from "../../api/generated/model";
import { Button, EmptyState, ErrorState, Spinner } from "../../components";
import { useTranslation, type MessageKey } from "../../i18n";
import { Page, PageHeader, PatronForm, SearchBar } from "../components";
import { useLibraryMode } from "../../app/hooks";
import {
  usePatronCategories,
  usePatronFields,
  usePatronSearch,
  useRegisterPatron,
  type UsePatronSearchResult,
} from "../hooks";
import { BLANK_DRAFT, draftOf, patronFullName, patronListName } from "../types";
import BatchEditDialog from "./components/BatchEditDialog";
import CardDialog from "./components/CardDialog";
import DeskSearch from "./components/DeskSearch";
import ImportPatronsDialog from "./components/ImportPatronsDialog";
import InviteSlip from "./components/InviteSlip";
import PatronRecord from "./components/PatronRecord";
import PatronRow from "./components/PatronRow";
import {
  usePatronAccount,
  usePatronWrites,
  type UsePatronAccountResult,
  type UsePatronWritesResult,
} from "./hooks";

/** Which form is open: none, a new patron, or one patron's record. */
type Editing =
  | { kind: "closed" }
  | { kind: "new" }
  | { kind: "edit"; patron: PatronOut };

/** A card just issued, by registering or by replacing a lost one, to offer for print. */
interface Issued {
  kind: "registered" | "replaced";
  patron: PatronRegisteredOut;
}

/** The patrons ticked for a card, by id, kept across searches. */
type Selection = ReadonlySet<number>;

/**
 * The patron register, for staff. An admin finds a patron, registers one,
 * corrects one, erases one, prints or replaces a card, and invites one to an
 * account of their own, and opens their staff record; a member, in library
 * mode only, finds one at the desk (Q138), registers one (Q231) and opens the
 * record there.
 *
 * **One page, two searches.** `routes.tsx` mounts it for an admin, and for a
 * member only in library mode; in a household a member meets the 404 page.
 * A member gets `Desk`, the narrower doors; the API refuses a member every
 * other route of the admin's register whatever this page does.
 *
 * **A search, never a list.** The register is the most sensitive data the
 * application holds, and the endpoint answers only a term, capped at a page.
 * The term travels in a request body, so no request log records it. So the
 * patrons ticked for cards are kept across searches, and a sheet of cards
 * for several is gathered one search at a time.
 */
export default function PatronsPage({ isAdmin }: { isAdmin: boolean }) {
  if (!isAdmin) return <Desk />;
  return <Register />;
}

/**
 * A member's desk: finding the patron in front of them (Q138) and registering
 * one (Q231). The form sets no fee terms, which are an admin's judgement, and
 * the new card's number is said with no offer to print: cards are an admin's.
 */
function Desk() {
  const { t } = useTranslation();
  const [registering, setRegistering] = useState(false);
  const [issued, setIssued] = useState<Issued | null>(null);
  const registration = useRegisterPatron(false);
  const open = () => {
    registration.reset();
    setRegistering(true);
  };
  const close = () => setRegistering(false);
  return (
    <Page width="narrow">
      <PageHeader
        icon="user"
        title={t("patrons.title")}
        actions={
          <Button size="sm" onClick={open}>
            {t("patrons.new")}
          </Button>
        }
      />
      <IssuedOffer
        issued={issued}
        onPrint={null}
        onDismiss={() => setIssued(null)}
      />
      <DeskSearch />
      {registering && (
        <PatronForm
          title={t("patrons.newTitle")}
          initial={BLANK_DRAFT}
          issuesCard
          submitLabel={t("patrons.register")}
          busyLabel={t("patrons.registering")}
          isSaving={registration.isRegistering}
          error={registration.error}
          onSubmit={(body) =>
            registration.register(body, (patron) => {
              close();
              setIssued({ kind: "registered", patron });
            })
          }
          onClose={close}
        />
      )}
    </Page>
  );
}

/** The admin's register: the search, the forms, the account box. */
function Register() {
  const { t } = useTranslation();
  const [term, setTerm] = useState("");
  const [editing, setEditing] = useState<Editing>({ kind: "closed" });
  const [selected, setSelected] = useState<Selection>(new Set());
  const [printing, setPrinting] = useState<readonly number[] | null>(null);
  const [issued, setIssued] = useState<Issued | null>(null);
  const [record, setRecord] = useState<PatronOut | null>(null);
  const [saved, setSaved] = useState<PatronUpdatedOut | null>(null);
  const [batching, setBatching] = useState(false);
  const [batched, setBatched] = useState<PatronBatchOut | null>(null);
  const [importing, setImporting] = useState(false);
  const search = usePatronSearch(term);
  const writes = usePatronWrites();
  const account = usePatronAccount();
  // Cards print in library mode alone: the library's name, which every card
  // carries, is set only there (`LibraryProfileSection`).
  const printsCards = useLibraryMode();

  const open = (next: Editing) => {
    writes.resetSaveErrors();
    setEditing(next);
  };
  const close = () => open({ kind: "closed" });
  const cards: CardActions = {
    printsCards,
    selected,
    select: (patron, on) =>
      setSelected((current) => toggled(current, patron.id, on)),
    print: (patron) => setPrinting([patron.id]),
    replace: (patron) =>
      writes.replaceCard(patron, (renewed) =>
        setIssued({ kind: "replaced", patron: renewed }),
      ),
  };

  return (
    <Page width="narrow">
      <PageHeader
        icon="user"
        title={t("patrons.title")}
        actions={
          <>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setImporting(true)}
            >
              {t("patrons.import.open")}
            </Button>
            <Button size="sm" onClick={() => open({ kind: "new" })}>
              {t("patrons.new")}
            </Button>
          </>
        }
      />

      <p className="text-sm text-paper-600 mb-4 dark:text-paper-400">
        {t("patrons.explain")}
      </p>

      <div className="mb-4">
        <SearchBar
          onSearch={setTerm}
          label={t("patrons.search")}
          placeholder={t("patrons.searchPlaceholder")}
        />
      </div>

      <IssuedOffer
        issued={issued}
        onPrint={printsCards ? (patron) => setPrinting([patron.id]) : null}
        onDismiss={() => setIssued(null)}
      />

      <ContactNoticeLine saved={saved} onDismiss={() => setSaved(null)} />

      <BatchDoneLine done={batched} onDismiss={() => setBatched(null)} />

      <SelectionBar
        count={selected.size}
        onPrint={() => setPrinting([...selected])}
        onEdit={() => setBatching(true)}
        onClear={() => setSelected(new Set())}
      />

      <WriteErrors writes={writes} />

      <PatronList
        search={search}
        writes={writes}
        account={account}
        cards={cards}
        onEdit={open}
        onOpenRecord={setRecord}
      />

      <OpenForm
        editing={editing}
        writes={writes}
        onClose={close}
        onRegistered={(patron) => setIssued({ kind: "registered", patron })}
        onSaved={setSaved}
      />

      {record !== null && (
        <PatronRecord
          patronId={record.id}
          name={patronListName(record)}
          isAdmin
          onClose={() => setRecord(null)}
        />
      )}

      {printing !== null && (
        <CardDialog patronIds={printing} onClose={() => setPrinting(null)} />
      )}

      {batching && (
        <BatchEditDialog
          patronIds={[...selected]}
          onDone={(done) => {
            setBatching(false);
            setBatched(done);
          }}
          onClose={() => setBatching(false)}
        />
      )}

      {account.slip !== null && (
        <InviteSlip slip={account.slip} onClose={account.dropSlip} />
      )}

      {importing && <ImportPatronsDialog onClose={() => setImporting(false)} />}
    </Page>
  );
}

/** What a row does to a patron's card, and whether it is ticked for printing. */
interface CardActions {
  printsCards: boolean;
  selected: Selection;
  select: (patron: PatronOut, on: boolean) => void;
  print: (patron: PatronOut) => void;
  /** Already confirmed by the row: this issues the new number. */
  replace: (patron: PatronOut) => void;
}

/** `current` with `id` ticked or unticked. */
function toggled(current: Selection, id: number, on: boolean): Selection {
  const next = new Set(current);
  if (on) next.add(id);
  else next.delete(id);
  return next;
}

/**
 * The card just issued, and the offer to print it. A replaced card says the
 * old one no longer lends, so the desk knows to keep it if it turns up.
 */
function IssuedOffer({
  issued,
  onPrint,
  onDismiss,
}: {
  issued: Issued | null;
  /** Null where cards do not print: the new number is said, and nothing offered. */
  onPrint: ((patron: PatronRegisteredOut) => void) | null;
  onDismiss: () => void;
}) {
  const { t } = useTranslation();
  if (issued === null) return null;
  const { patron } = issued;
  const said =
    issued.kind === "registered"
      ? t("cards.registered", {
          name: patronFullName(patron),
          number: patron.card_number,
        })
      : t("cards.replaced", {
          name: patronFullName(patron),
          number: patron.card_number,
        });
  return (
    <div
      role="status"
      className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-paper-200 p-3 text-sm dark:border-paper-700"
    >
      <p className="grow">{said}</p>
      {onPrint !== null && (
        <Button size="sm" onClick={() => onPrint(patron)}>
          {t("cards.printNow")}
        </Button>
      )}
      <Button size="sm" variant="secondary" onClick={onDismiss}>
        {t(onPrint === null ? "common.close" : "cards.notNow")}
      </Button>
    </div>
  );
}

/** What an edit to a contact detail told the patron, by `contact_notice` (Q134). */
const CONTACT_NOTICES: Record<ContactNotice, MessageKey> = {
  [ContactNotice.sent]: "patrons.contactNotice.sent",
  [ContactNotice.no_mail]: "patrons.contactNotice.noMail",
  [ContactNotice.no_address]: "patrons.contactNotice.noAddress",
};

/**
 * Whether the last edit's contact notice went, so an admin knows when the
 * patron was not told. Nothing for an edit that changed no contact detail.
 */
function ContactNoticeLine({
  saved,
  onDismiss,
}: {
  saved: PatronUpdatedOut | null;
  onDismiss: () => void;
}) {
  const { t } = useTranslation();
  const notice = saved?.contact_notice;
  if (saved == null || notice == null) return null;
  return (
    <div
      role="status"
      className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-paper-200 p-3 text-sm dark:border-paper-700"
    >
      <p className="grow">
        {t(CONTACT_NOTICES[notice], { name: patronFullName(saved) })}
      </p>
      <Button size="sm" variant="secondary" onClick={onDismiss}>
        {t("common.close")}
      </Button>
    </div>
  );
}

/**
 * What the last batch edit did, so an admin sees a patron it skipped or
 * found already so; nothing before one.
 */
function BatchDoneLine({
  done,
  onDismiss,
}: {
  done: PatronBatchOut | null;
  onDismiss: () => void;
}) {
  const { t } = useTranslation();
  if (done === null) return null;
  return (
    <div
      role="status"
      className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-paper-200 p-3 text-sm dark:border-paper-700"
    >
      <p className="grow">{t("patrons.batch.done", { ...done })}</p>
      <Button size="sm" variant="secondary" onClick={onDismiss}>
        {t("common.close")}
      </Button>
    </div>
  );
}

/**
 * How many patrons are ticked, with the sheet for them all and the batch edit
 * of their category and expiry; nothing while none is.
 */
function SelectionBar({
  count,
  onPrint,
  onEdit,
  onClear,
}: {
  count: number;
  onPrint: () => void;
  onEdit: () => void;
  onClear: () => void;
}) {
  const { t } = useTranslation();
  if (count === 0) return null;
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
      <span className="grow">{t("cards.selected", { count })}</span>
      <Button size="sm" onClick={onPrint}>
        {t("cards.printSelected")}
      </Button>
      <Button size="sm" variant="secondary" onClick={onEdit}>
        {t("patrons.batch.open")}
      </Button>
      <Button size="sm" variant="secondary" onClick={onClear}>
        {t("cards.clearSelection")}
      </Button>
    </div>
  );
}

/** The last erasure's or card replacement's refusal, if any. */
function WriteErrors({ writes }: { writes: UsePatronWritesResult }) {
  const { t } = useTranslation();
  return (
    <>
      {writes.removeError != null && (
        <div className="mb-4">
          <ErrorState
            error={writes.removeError}
            fallback={t("patrons.couldNotDelete")}
          />
        </div>
      )}
      {writes.replaceCardError != null && (
        <div className="mb-4">
          <ErrorState
            error={writes.replaceCardError}
            fallback={t("cards.couldNotReplace")}
          />
        </div>
      )}
    </>
  );
}

/** The hint before a search, the load error, no match, or a row per patron. */
function PatronList({
  search,
  writes,
  account,
  cards,
  onEdit,
  onOpenRecord,
}: {
  search: UsePatronSearchResult;
  writes: UsePatronWritesResult;
  account: UsePatronAccountResult;
  cards: CardActions;
  onEdit: (editing: Editing) => void;
  onOpenRecord: (patron: PatronOut) => void;
}) {
  const { t } = useTranslation();
  if (!search.hasTerm) {
    return <EmptyState icon="search" title={t("patrons.searchHint")} />;
  }
  if (search.isLoading) return <Spinner label={t("common.loading")} />;
  if (search.error != null) {
    return (
      <ErrorState
        error={search.error}
        fallback={t("patrons.couldNotLoad")}
        onRetry={search.refetch}
      />
    );
  }
  if (search.patrons.length === 0) {
    return <EmptyState icon="search" title={t("patrons.noMatch")} />;
  }
  return (
    <>
      <ul className="grid gap-3">
        {search.patrons.map((patron) => (
          <PatronRow
            key={patron.id}
            patron={patron}
            today={search.today}
            isBusy={writes.isRemoving || writes.isReplacingCard}
            account={account}
            printsCards={cards.printsCards}
            isSelected={cards.selected.has(patron.id)}
            onSelect={(on) => cards.select(patron, on)}
            onPrintCard={cards.print}
            onReplaceCard={cards.replace}
            onEdit={(chosen) => onEdit({ kind: "edit", patron: chosen })}
            onOpenRecord={onOpenRecord}
            onDelete={writes.remove}
          />
        ))}
      </ul>
      {search.isCapped && (
        <p className="text-xs text-paper-600 mt-3 dark:text-paper-400">
          {t("patrons.capped", { count: search.patrons.length })}
        </p>
      )}
    </>
  );
}

/** The register form or the edit form, whichever is open. */
function OpenForm({
  editing,
  writes,
  onClose,
  onRegistered,
  onSaved,
}: {
  editing: Editing;
  writes: UsePatronWritesResult;
  onClose: () => void;
  onRegistered: (patron: PatronRegisteredOut) => void;
  onSaved: (saved: PatronUpdatedOut) => void;
}) {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();
  const categories = usePatronCategories(
    libraryMode && editing.kind !== "closed",
  );
  const fields = usePatronFields(editing.kind !== "closed");
  if (editing.kind === "closed") return null;
  if (editing.kind === "new") {
    return (
      <PatronForm
        title={t("patrons.newTitle")}
        initial={BLANK_DRAFT}
        issuesCard
        submitLabel={t("patrons.register")}
        busyLabel={t("patrons.registering")}
        isSaving={writes.isCreating}
        error={writes.createError}
        onSubmit={(body) =>
          writes.create(body, (patron) => {
            onClose();
            onRegistered(patron);
          })
        }
        onClose={onClose}
        categories={categories}
        fields={fields}
      />
    );
  }
  const { patron } = editing;
  return (
    <PatronForm
      // Keyed on the record, so opening a second patron's form starts from
      // that patron rather than from the draft the first one left behind.
      key={patron.id}
      title={t("patrons.editTitle", { name: patronFullName(patron) })}
      initial={draftOf(patron)}
      submitLabel={t("common.save")}
      busyLabel={t("common.saving")}
      isSaving={writes.isUpdating}
      error={writes.updateError}
      initialForgets={patron.forgets_returned_loans ?? false}
      initialMails={{
        wants_pickup_mail: patron.wants_pickup_mail ?? true,
        wants_due_soon_mail: patron.wants_due_soon_mail ?? true,
        wants_expiry_mail: patron.wants_expiry_mail ?? true,
        wants_auto_renewal: patron.wants_auto_renewal ?? true,
      }}
      onSubmit={(body) =>
        writes.update(patron, body, (saved) => {
          onClose();
          onSaved(saved);
        })
      }
      onClose={onClose}
      categories={categories}
      fields={fields}
    />
  );
}
