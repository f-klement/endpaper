import { useState } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";

import {
  BookCondition,
  OwnershipStatus,
  ReadStatus,
  type BookOut,
  type UserOut,
} from "../../api/generated/model";
import { CollapsibleSection, ErrorState, Spinner } from "../../components";
import { useGoodreadsLookup, useLibraryMode } from "../../app/hooks";
import { useTranslation } from "../../i18n";
import { fileableCollections } from "../../lib/fileableCollections";
import GoogleBooksHelp from "../components/GoogleBooksHelp";
import BookHeader from "./components/BookHeader";
import DiscussToggle from "./components/DiscussToggle";
import EnrichPanel from "./components/EnrichPanel";
import HighlightList from "./components/HighlightList";
import ReadingPanel from "./components/ReadingPanel";
import LoanBadge from "./components/LoanBadge";
import AccessPanel from "./components/AccessPanel";
import AccessionNumber from "./components/AccessionNumber";
import LoanPanel from "./components/LoanPanel";
import HoldQueuePanel from "./components/HoldQueuePanel";
import type { PatronDoors } from "./components/PatronPicker";
import LoanRequestPanel from "./components/LoanRequestPanel";
import MaintenancePanel from "./components/MaintenancePanel";
import NoteList from "./components/NoteList";
import OwnershipPicker from "./components/OwnershipPicker";
import CopyLossPanel from "./components/CopyLossPanel";
import { useCopyLoss, type UseCopyLossResult } from "../hooks";
import KosyncDocuments from "./components/KosyncDocuments";
import ProgressPanel from "./components/ProgressPanel";
import QuoteList from "./components/QuoteList";
import CollectionPicker from "./components/CollectionPicker";
import CopiesPanel from "./components/CopiesPanel";
import CopyPanel from "./components/CopyPanel";
import ClassificationPanel from "./components/ClassificationPanel";
import HeadingField from "./components/HeadingField";
import PendingHeadingsPanel from "./components/PendingHeadingsPanel";
import CustomFieldsPanel from "./components/CustomFieldsPanel";
import CoverImagesPanel from "./components/CoverImagesPanel";
import DigitalReferencesPanel from "./components/DigitalReferencesPanel";
import OnlineLinksPanel from "./components/OnlineLinksPanel";
import OpenAccessPanel from "./components/OpenAccessPanel";
import EnrichPicker from "./components/EnrichPicker";
import ShelfPanel from "./components/ShelfPanel";
import StatusPicker from "./components/StatusPicker";
import TagEditor from "./components/TagEditor";
import VendorRecordNotice, {
  isVendorRecord,
} from "./components/VendorRecordNotice";
import { Icon } from "../../components";
import { useGoBack } from "../hooks";
import {
  hasAbout,
  sectionDefaults,
  useBook,
  useBookAccess,
  useBookActions,
  useBookCopies,
  useBookCoverImages,
  useBookCustomFields,
  useBookEnrichment,
  useBookFiles,
  useBookHighlights,
  useBookKosync,
  useBookLoan,
  useBookLoanRequests,
  useBookNotes,
  useBookOpenAccess,
  useLibraryLink,
  useBookPendingHeadings,
  useBookHeadingField,
  useBookProgress,
  useBookQuotes,
  useBookQueue,
  useBookSections,
  type UseBookAccessResult,
  type UseBookActionsResult,
  type UseBookPendingHeadingsResult,
  type UseBookHeadingFieldResult,
  type UseBookCustomFieldsResult,
  type UseBookEnrichmentResult,
  type UseBookKosyncResult,
  type UseBookLoanResult,
  type UseBookLoanRequestsResult,
  type UseBookProgressResult,
  type UseBookQueueResult,
  type UseBookResult,
  type UseBookSectionsResult,
} from "./hooks";

interface BookDetailProps {
  currentUser: UserOut;
}

/**
 * One book, in six collapsible groups under an identity block that never folds.
 *
 * The page was seventeen panels in one column, three of them free text forms,
 * which on a phone is a form rather than a page. Grouping alone would not have
 * fixed that: the length is the problem, so the groups collapse, and which
 * ones arrive open depends on the book (`sectionDefaults`) until a reader says
 * otherwise (`useBookSections`).
 *
 * What is deliberately outside every section: the cover, title and author; the
 * loan badge, which is the one thing a member scans for; the privacy
 * control, because a control over who can see a book must not be something you
 * have to go looking for; the delete button, because a destructive action
 * hidden in a fold is a worse surprise than a long page; and the enrichment
 * button, for the reason recorded where it is rendered.
 *
 * Five of the six groups are always drawn, empty or not, because an empty one
 * still offers its act (lending a book nobody has borrowed). `about` is the
 * exception and is drawn only when there is something in it.
 */
export default function BookDetail({ currentUser }: BookDetailProps) {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  // Not navigate(-1): on a deep link, a reload or a PWA cold start there is no
  // prior entry and that does nothing at all. See useGoBack.
  const goBack = useGoBack();
  const { t } = useTranslation();
  const bookId = Number(id);
  // Opened by a maintenance scan: the copy's section opens, and a link leads
  // back to the scan field for the next copy.
  const maintaining = useSearchParams()[0].get("maintain") === "1";

  const {
    book,
    tags,
    users,
    locations,
    collections,
    collectionsLoaded,
    isReserved,
    needsApproval,
    isReadingRoom,
    isLoading,
    error,
    refetch,
  } = useBook(bookId);
  const actions = useBookActions(bookId, () => navigate("/"));
  const notes = useBookNotes(bookId);
  const quotes = useBookQuotes(bookId);
  const highlights = useBookHighlights(bookId);
  const loan = useBookLoan(bookId);
  const loanRequests = useBookLoanRequests(bookId, needsApproval);
  const access = useBookAccess(bookId, book?.format);
  const progress = useBookProgress(bookId);
  const kosync = useBookKosync(bookId);
  const enrichment = useBookEnrichment(bookId);
  // Without the copy's own collection, which `FilingSection` adds: a new copy
  // is filed only where this member may file one.
  const fileable = fileableCollections(collections, currentUser.is_admin);
  const copies = useBookCopies(bookId, currentUser.id, {
    collections: fileable,
    loaded: collectionsLoaded,
  });
  const files = useBookFiles(bookId);
  const coverImages = useBookCoverImages(bookId);
  const customFields = useBookCustomFields(bookId);
  const pendingHeadings = useBookPendingHeadings(bookId, currentUser.is_admin);
  const headingField = useBookHeadingField(bookId);
  const showGoodreadsLink = useGoodreadsLookup();
  const libraryLink = useLibraryLink(bookId);
  const libraryMode = useLibraryMode();
  const queue = useBookQueue(bookId, libraryMode);
  const copyLoss = useCopyLoss();
  // Above the early returns, because hooks are. Null until the book lands, and
  // the page shows a spinner until then, so no section is ever drawn against a
  // default computed from a book that was not there.
  const sections = useBookSections(
    bookId,
    book ? sectionDefaults(book, maintaining) : null,
    maintaining,
  );

  if (isLoading) return <Spinner label={t("common.loading")} />;

  if (error || !book) {
    return (
      <div className="max-w-lg mx-auto px-4 pt-5">
        <ErrorState
          error={error}
          fallback={t("book.notFound")}
          onRetry={refetch}
        />
      </div>
    );
  }

  return (
    <div className="max-w-lg mx-auto">
      <BookHeader
        book={book}
        isRefreshing={actions.isRefreshing}
        refreshError={actions.refreshError}
        showGoodreadsLink={showGoodreadsLink}
        libraryLink={libraryLink}
        onBack={goBack}
        onUploadCover={actions.uploadCover}
        onRefreshMetadata={actions.refreshMetadata}
        onRemoveIdentifier={actions.removeIdentifier}
      />

      <div className="px-4 py-5 space-y-4">
        <LargeAccessionNumber book={book} libraryMode={libraryMode} />
        <VendorRecordNotice book={book} />
        <Maintenance book={book} actions={actions} maintaining={maintaining} />

        <PageError
          errors={[
            actions.error,
            notes.error,
            quotes.error,
            highlights.error,
            loan.error,
            access.error,
            loanRequests.error,
            progress.error,
            pendingHeadings.error,
          ]}
        />

        <PrivacyControl
          book={book}
          currentUserId={currentUser.id}
          onChange={actions.setPrivacy}
        />

        {book.active_loan && <LoanBadge loan={book.active_loan} />}

        <div>
          <ReadingSection
            book={book}
            currentUserId={currentUser.id}
            actions={actions}
            progress={progress}
            kosync={kosync}
            sections={sections}
          />

          <FilingSection
            book={book}
            tags={tags}
            locations={locations}
            collections={fileableCollections(
              collections,
              currentUser.is_admin,
              book.collection_id,
            )}
            isReserved={isReserved}
            needsApproval={needsApproval}
            actions={actions}
            customFields={customFields}
            sections={sections}
            canDeleteTags={currentUser.is_admin}
            pendingHeadings={pendingHeadings}
            headingField={headingField}
            copyLoss={copyLossFor(copyLoss, book, currentUser, libraryMode)}
          />

          <CollapsibleSection
            id="copies"
            title={t("section.copies")}
            isOpen={sections.isOpen("copies")}
            onToggle={() => sections.toggle("copies")}
          >
            <CopyPanel
              book={book}
              isSaving={actions.isSavingDetails}
              onSave={actions.updateDetails}
            />

            {/* Neither for a vendor's ebook: the server refuses it a copy
                (409 `record_set_book`), and it is read through its links,
                never from a file held here. */}
            {!isVendorRecord(book) && (
              <>
                {/* After the details of this copy, because it only means
                    anything once the reader has seen that those details are
                    per object. */}
                <CopiesPanel
                  book={book}
                  copies={copies.copies}
                  isAdding={copies.isAdding}
                  error={copies.error}
                  listError={copies.listError}
                  onAdd={copies.add}
                  canAdd={copies.canAdd}
                  preset={copies.preset}
                  isPresetSet={copies.isPresetSet}
                  collections={fileable}
                  onSetPreset={copies.setPreset}
                />

                {/* In this group because a file location is a fact about
                    this row, the object, which is what `books.format` beside
                    it says: an ebook copy's files are not its hardcover
                    sibling's. */}
                <DigitalReferencesPanel
                  references={files.references}
                  forgetting={files.forgetting}
                  listError={files.listError}
                  error={files.error}
                  onForget={files.forget}
                />
              </>
            )}

            {/* Here for the files' reason: an image of the back or the jacket
                is evidence of which object this row is. */}
            <CoverImagesPanel
              title={book.title}
              images={coverImages.images}
              isUploading={coverImages.isUploading}
              busy={coverImages.busy}
              listError={coverImages.listError}
              error={coverImages.error}
              onUpload={coverImages.upload}
              onRemove={coverImages.remove}
              onShelve={coverImages.shelve}
            />
          </CollapsibleSection>

          <LendingSection
            book={book}
            currentUserId={currentUser.id}
            isAdmin={currentUser.is_admin}
            isReserved={isReserved}
            needsApproval={needsApproval}
            isReadingRoom={isReadingRoom}
            loanRequests={loanRequests}
            queue={queue}
            users={users}
            access={access}
            loan={loan}
            actions={actions}
            sections={sections}
          />

          <CollapsibleSection
            id="writing"
            title={t("section.writing")}
            isOpen={sections.isOpen("writing")}
            onToggle={() => sections.toggle("writing")}
          >
            <NoteList
              notes={notes.notes}
              currentUser={currentUser}
              isAdding={notes.isAdding}
              onAdd={notes.add}
              onEdit={notes.edit}
              onRemove={notes.remove}
            />

            {/* Below the notes, deliberately. A note is written about the book
                and is the thing a reader reaches for first; a quote is copied
                out of it and is longer, so putting it above would push the
                shorter, commoner control off the first screen on a phone. */}
            <QuoteList
              quotes={quotes.quotes}
              currentUser={currentUser}
              isAdding={quotes.isAdding}
              onAdd={quotes.add}
              onEdit={quotes.edit}
              onRemove={quotes.remove}
            />

            {/* Below the quotes it resembles: a highlight is marked on a
                device rather than typed here, so it offers no form and is
                drawn only when there is one. */}
            <HighlightList
              highlights={highlights.highlights}
              currentUser={currentUser}
              pendingIds={highlights.pendingIds}
              onSetShared={highlights.setShared}
              onDelete={highlights.remove}
            />
          </CollapsibleSection>

          <AboutSection book={book} sections={sections} />
        </div>

        {/* Outside every section, with the two dialogues it raises.
            Deliberately not inside "About this book": that section is drawn
            only when the catalogue already knows something, which is exactly
            the book that needs no enrichment. It used to hide itself without
            an API key, and that left a library unable to fill in exactly the
            books the national catalogues cover best. Folding it away on a bare
            book is the same fault by a different route. */}
        <Enrichment enrichment={enrichment} />

        {/* No confirmation dialog. The delete is reversible and raises a
            toast offering exactly that, so a modal here would be friction in
            front of an action that can be taken back in one tap. The
            irreversible verb lives in the trash and does ask. */}
        <button
          onClick={actions.remove}
          className="w-full py-2.5 border border-danger-300 text-danger-500 hover:bg-danger-100 rounded-lg text-sm font-medium transition-colors mt-2 dark:border-danger-700 dark:text-danger-300"
        >
          {t("book.remove")}
        </button>
      </div>
    </div>
  );
}

/**
 * A maintenance scan's tools: the link back to the scan field and the panel
 * marking the copy. Nothing on an ordinary visit. Its own component so that
 * this branching stays out of `BookDetail`, which is at its complexity ceiling.
 */
function Maintenance({
  book,
  actions,
  maintaining,
}: {
  book: BookOut;
  actions: UseBookActionsResult;
  maintaining: boolean;
}) {
  const { t } = useTranslation();
  if (!maintaining) return null;
  return (
    <>
      <Link to="/maintain" className="text-sm underline">
        {t("maintain.backToScanning")}
      </Link>
      <MaintenancePanel
        book={book}
        isSaving={actions.isSavingDetails || actions.isSavingOwnership}
        onMarkDamaged={() =>
          actions.updateDetails({ condition: BookCondition.damaged })
        }
        onSetOwnership={actions.setOwnership}
      />
    </>
  );
}

/**
 * The first error any of the page's own requests raised, in the order the page
 * reports them: one banner, never a stack of them.
 */
function PageError({ errors }: { errors: readonly unknown[] }) {
  const first = errors.find((error) => error != null);
  if (first == null) return null;
  return <ErrorState error={first} />;
}

interface PrivacyControlProps {
  book: BookOut;
  currentUserId: number;
  onChange: (isPrivate: boolean) => void;
}

/**
 * The owner's privacy switch, or for anybody else a badge on a private book.
 *
 * Privacy is the owner's decision alone: making someone else's book private
 * would hide it from everyone.
 */
/**
 * The accession number drawn large, in library mode and on a copy the library
 * owns: a withdrawn copy, or one not owned, is not pencilled. A copy with no ownership
 * reads as owned, as the ownership picker below reads it. Its own component so
 * that this branching stays out of `BookDetail`, which is at its complexity
 * ceiling.
 */
function LargeAccessionNumber({
  book,
  libraryMode,
}: {
  book: BookOut;
  libraryMode: boolean;
}) {
  const owned =
    (book.ownership ?? OwnershipStatus.owned) === OwnershipStatus.owned;
  if (!libraryMode || !owned) return null;
  return (
    <AccessionNumber
      accession={book.accession}
      existingNumber={book.existing_number}
      lastSeenAt={book.last_seen_at}
    />
  );
}

function PrivacyControl({
  book,
  currentUserId,
  onChange,
}: PrivacyControlProps) {
  const { t } = useTranslation();

  if (book.added_by?.id === currentUserId) {
    return (
      <label className="flex items-center gap-2 cursor-pointer select-none">
        <input
          type="checkbox"
          checked={book.is_private}
          onChange={(event) => onChange(event.target.checked)}
          className="w-4 h-4 rounded border-paper-300 text-accent-600"
        />
        <span className="text-sm text-paper-600 dark:text-paper-300">
          {t("book.privateToggle")}
        </span>
      </label>
    );
  }
  if (!book.is_private) return null;
  return (
    <span className="inline-flex items-center gap-1 text-xs text-paper-600 bg-paper-100 px-2 py-0.5 rounded dark:text-paper-400 dark:bg-paper-800">
      <Icon name="lock" className="w-3.5 h-3.5" /> {t("book.privateBadge")}
    </span>
  );
}

interface ReadingSectionProps {
  book: BookOut;
  currentUserId: number;
  actions: UseBookActionsResult;
  progress: UseBookProgressResult;
  kosync: UseBookKosyncResult;
  sections: UseBookSectionsResult;
}

/** What this reader has to say about the book: status, rating, progress. */
function ReadingSection({
  book,
  currentUserId,
  actions,
  progress,
  kosync,
  sections,
}: ReadingSectionProps) {
  const { t } = useTranslation();

  return (
    <CollapsibleSection
      id="reading"
      title={t("section.reading")}
      isOpen={sections.isOpen("reading")}
      onToggle={() => sections.toggle("reading")}
    >
      <StatusPicker
        current={book.my_status ?? ReadStatus.unread}
        onChange={actions.setStatus}
      />

      <ReadingPanel book={book} onRate={actions.setRating} />

      {/* Under the status and the rating, because it is the third thing
          this reader has to say about this book, and the only one
          anybody else gets to see. Not in the lending group: it is a
          fact about a reader, not about where the object is. */}
      <DiscussToggle
        book={book}
        currentUserId={currentUserId}
        onChange={actions.setDiscuss}
      />

      {/* Below the status buttons, because the first entry promotes an
          unstarted book to reading: the control that asserts that sits
          next to the one that says so. */}
      <ProgressPanel
        book={book}
        entries={progress.entries}
        isRecording={progress.isRecording}
        onRecord={progress.record}
        onRemove={progress.remove}
      />

      {/* Under the log it writes to: a linked device adds a row there. */}
      <KosyncDocuments
        linked={kosync.linked}
        waiting={kosync.waiting}
        onLink={kosync.link}
        onUnlink={kosync.unlink}
        isSaving={kosync.isSaving}
        error={kosync.error}
      />
    </CollapsibleSection>
  );
}

interface FilingSectionProps {
  book: BookOut;
  tags: UseBookResult["tags"];
  locations: UseBookResult["locations"];
  collections: UseBookResult["collections"];
  isReserved: UseBookResult["isReserved"];
  needsApproval: UseBookResult["needsApproval"];
  actions: UseBookActionsResult;
  customFields: UseBookCustomFieldsResult;
  sections: UseBookSectionsResult;
  /** Deleting a tag is admin only on the server; anybody else gets a 403. */
  canDeleteTags: boolean;
  /** A harvest's suggestions, which only an admin is ever handed. */
  pendingHeadings: UseBookPendingHeadingsResult;
  /** Headings offered from a local vocabulary copy, in library mode. */
  headingField: UseBookHeadingFieldResult;
  /** Mark lost and Found, for a reader who may; null for anybody else. */
  copyLoss: UseCopyLossResult | null;
}

/** Where the book sits in this library: its tags, shelf and collection. */
function FilingSection({
  book,
  tags,
  locations,
  collections,
  isReserved,
  needsApproval,
  actions,
  customFields,
  sections,
  canDeleteTags,
  pendingHeadings,
  headingField,
  copyLoss,
}: FilingSectionProps) {
  const { t } = useTranslation();

  return (
    <CollapsibleSection
      id="filing"
      title={t("section.filing")}
      isOpen={sections.isOpen("filing")}
      onToggle={() => sections.toggle("filing")}
    >
      <TagEditor
        bookTags={book.tags ?? []}
        allTags={tags}
        onAdd={actions.addTag}
        onRemove={actions.removeTag}
        onCreate={actions.createTag}
        isCreating={actions.isCreatingTag}
        onDelete={canDeleteTags ? actions.deleteTag : undefined}
      />

      {/* Not for a vendor's ebook: `licensed` comes with its set, and an
          edit to or from it is refused. */}
      {!isVendorRecord(book) && (
        <OwnershipPicker
          value={book.ownership ?? OwnershipStatus.owned}
          onChange={actions.setOwnership}
        />
      )}
      {copyLoss && <CopyLossPanel book={book} loss={copyLoss} />}

      <ShelfPanel
        book={book}
        knownLocations={locations}
        isSaving={actions.isSavingDetails}
        onSave={actions.updateDetails}
      />

      {/* Between the tags and the shelf, because it answers the same
          question they do and answers it with somebody else's authority.
          Its own heading rather than more chips in the tag row: a
          published scheme and a household word are different kinds of
          claim, and the whole reason this is stored as a scheme, a number
          and a caption is that flattening them loses which is which. */}
      <ClassificationPanel classifications={book.classifications ?? []} />

      {/* Under the headings it adds to, so a cataloguer sees what the book
          carries before choosing another. */}
      <HeadingField
        vocabularies={headingField.vocabularies}
        scheme={headingField.scheme}
        onChooseScheme={headingField.chooseScheme}
        typed={headingField.typed}
        onType={headingField.type}
        suggestions={headingField.suggestions}
        onPick={headingField.pick}
        isPicking={headingField.isPicking}
        error={headingField.error}
      />

      {/* Straight under the headings it would add to, so an admin reads
          what the book carries before what a harvest suggests. */}
      <PendingHeadingsPanel
        headings={pendingHeadings.headings}
        isBusy={pendingHeadings.isBusy}
        onConfirm={pendingHeadings.confirm}
        onDiscard={pendingHeadings.discard}
      />

      {/* Beside the classification: both are a catalogue's statements
          about the book, kept apart from the household's own. */}
      <OnlineLinksPanel
        links={book.online_links ?? []}
        onRemove={actions.removeOnlineLink}
      />

      {/* Under the links it would add to. Only for a book with an ISBN or a
          DOI, since a lookup for any other asks nobody. */}
      <OpenAccess book={book} />

      {/* Under the shelf, because both answer "where does this one
          live": one physically, one in this library's own filing. */}
      <CollectionPicker
        book={book}
        collections={collections}
        isReserved={isReserved}
        needsApproval={needsApproval}
        isSaving={actions.isFiling}
        onChange={actions.setCollection}
        onCreate={actions.createCollection}
      />

      {/* Last in the group, and in this group rather than a sixth
          section, because a custom field is this library's own filing of
          a fact about the book, beside its tags, its shelf and its
          collection. It draws nothing at all until somebody defines a
          field in Settings, so a household that never uses the feature
          never sees a handle for it. */}
      <CustomFieldsPanel
        definitions={customFields.definitions}
        values={customFields.values}
        isSaving={customFields.isSaving}
        error={customFields.error}
        onSave={customFields.save}
      />
    </CollapsibleSection>
  );
}

interface LendingSectionProps {
  book: BookOut;
  currentUserId: number;
  /**
   * Answering a request is an admin's alone, and so is lending to a patron
   * outside library mode: `LoanPanel` and `LoanRequestRow` say why.
   */
  isAdmin: boolean;
  isReserved: UseBookResult["isReserved"];
  needsApproval: UseBookResult["needsApproval"];
  isReadingRoom: UseBookResult["isReadingRoom"];
  users: UserOut[];
  access: UseBookAccessResult;
  loan: UseBookLoanResult;
  loanRequests: UseBookLoanRequestsResult;
  /** The title's queue, empty outside library mode. */
  queue: UseBookQueueResult;
  actions: UseBookActionsResult;
  sections: UseBookSectionsResult;
}

/**
 * Which doors lend to a patron: an admin's register in any mode, a member's
 * desk in library mode (Q231), and none for a household member.
 */
function patronDoorsFor(
  isAdmin: boolean,
  libraryMode: boolean,
): PatronDoors | null {
  if (isAdmin) return "register";
  return libraryMode ? "desk" : null;
}

/** Who has the book, or who asked for the digital copy. */
function LendingSection({
  book,
  currentUserId,
  isAdmin,
  isReserved,
  needsApproval,
  isReadingRoom,
  users,
  access,
  loan,
  loanRequests,
  queue,
  actions,
  sections,
}: LendingSectionProps) {
  const { t } = useTranslation();
  const libraryMode = useLibraryMode();

  // No section for a vendor's ebook: every lending door answers it 409
  // `licensed`, so a control here could only be refused.
  if (isVendorRecord(book)) return null;

  return (
    <CollapsibleSection
      id="lending"
      title={t("section.lending")}
      isOpen={sections.isOpen("lending")}
      onToggle={() => sections.toggle("lending")}
    >
      {/* A digital copy is requested rather than lent. One already out
          on a loan from before that rule keeps the return button. */}
      {access.isRequested && !book.active_loan ? (
        <AccessPanel
          book={book}
          currentUserId={currentUserId}
          requests={access.requests}
          isBusy={access.isBusy}
          onRequest={access.request}
          onDecide={access.decide}
        />
      ) : (
        <>
          <HoldQueuePanel queue={queue} />
          <LoanRequestPanel
            requests={loanRequests.requests}
            viewerId={currentUserId}
            isAdmin={isAdmin}
            busyIds={loanRequests.busyIds}
            onApprove={loanRequests.approve}
            onDecline={loanRequests.decline}
            onCancel={loanRequests.cancel}
          />
          <LoanPanel
            book={book}
            members={users.filter((member) => member.id !== currentUserId)}
            patronDoors={patronDoorsFor(isAdmin, libraryMode)}
            isReserved={isReserved}
            // An admin lends an approval copy outright; only a member asks.
            asksApproval={needsApproval && !isAdmin}
            isReadingRoom={isReadingRoom}
            isBusy={loan.isBusy}
            isSavingDetails={actions.isSavingDetails}
            onSaveLending={actions.updateDetails}
            onLend={loan.lend}
            onMarkReturned={loan.markReturned}
          />
        </>
      )}
    </CollapsibleSection>
  );
}

interface AboutSectionProps {
  book: BookOut;
  sections: UseBookSectionsResult;
}

/**
 * The catalogue's blurb, contents note and categories.
 *
 * Drawn only when the catalogue knows something. Unlike the other five
 * sections it offers no action of its own, so with none of the three
 * its handle would open onto nothing.
 */
/**
 * One free text note of the record under its heading, or nothing where it is
 * blank. `whitespace-pre-line`, as the public record page's `Note` has, so a
 * member and a visitor see the line breaks of one note alike.
 */
function AboutNote({
  heading,
  text,
}: {
  heading: string;
  text: string | null | undefined;
}) {
  if (!text) return null;
  return (
    <div>
      <p className="text-sm font-semibold text-paper-700 mb-1 dark:text-paper-200">
        {heading}
      </p>
      <p className="text-sm text-paper-600 leading-relaxed whitespace-pre-line dark:text-paper-300">
        {text}
      </p>
    </div>
  );
}

function AboutSection({ book, sections }: AboutSectionProps) {
  const { t } = useTranslation();

  if (!hasAbout(book)) return null;
  return (
    <CollapsibleSection
      id="about"
      title={t("section.about")}
      isOpen={sections.isOpen("about")}
      onToggle={() => sections.toggle("about")}
    >
      <AboutNote heading={t("book.description")} text={book.description} />
      <AboutNote heading={t("book.contentsNote")} text={book.contents_note} />

      {book.categories && book.categories.length > 0 && (
        <div>
          <p className="text-sm font-semibold text-paper-700 mb-1.5 dark:text-paper-200">
            {t("book.categories")}
          </p>
          <div className="flex flex-wrap gap-1.5">
            {/* Once each: a catalogue can send a category twice,
                and the name is the chip's identity. */}
            {[...new Set(book.categories)].map((category) => (
              <span
                key={category}
                className="text-xs text-paper-600 bg-paper-100 px-2 py-0.5 rounded dark:text-paper-400 dark:bg-paper-800"
              >
                {category}
              </span>
            ))}
          </div>
        </div>
      )}
    </CollapsibleSection>
  );
}

/**
 * The enrichment button with the two dialogues it raises: the edition picker
 * and the help on a Google Books key. Whether the help is open is this
 * group's own state, since nothing else on the page reads it.
 */
function Enrichment({ enrichment }: { enrichment: UseBookEnrichmentResult }) {
  const [showHelp, setShowHelp] = useState(false);

  return (
    <>
      {enrichment.isEnabled && (
        <EnrichPanel
          isConfigured={enrichment.isConfigured}
          onOpenHelp={() => setShowHelp(true)}
          isWorking={enrichment.isWorking}
          result={enrichment.result}
          error={enrichment.error}
          onBrowse={enrichment.browse}
          onDismiss={enrichment.dismiss}
        />
      )}

      {/* A dialogue is not part of any group, and one opened from a section
          that is then collapsed would go with it. */}
      {enrichment.isPickerOpen && (
        <EnrichPicker
          candidates={enrichment.candidates}
          isSearching={enrichment.isSearching}
          isWorking={enrichment.isWorking}
          isConfigured={enrichment.isConfigured}
          error={enrichment.error}
          onChoose={enrichment.choose}
          onClose={enrichment.close}
        />
      )}

      {showHelp && (
        <GoogleBooksHelp
          isUnconfigured={!enrichment.isConfigured}
          onClose={() => setShowHelp(false)}
        />
      )}
    </>
  );
}

/**
 * The open access offer, for a book with an ISBN or a DOI: a lookup for any
 * other asks nobody, so it offers nothing to press. Its own component so the
 * hook lives beside the one panel that reads it.
 */
function OpenAccess({ book }: { book: BookOut }) {
  const openAccess = useBookOpenAccess(book.id);
  const hasDoi = (book.identifiers ?? []).some((row) => row.scheme === "doi");
  if (!book.isbn && !hasDoi) return null;

  return (
    <OpenAccessPanel
      offer={openAccess.offer}
      onAsk={openAccess.ask}
      isAsking={openAccess.isAsking}
      onAccept={openAccess.accept}
      isAccepting={openAccess.isAccepting}
      error={openAccess.error}
    />
  );
}

/**
 * Mark lost and Found, where this reader may use them, as `book_to_lose` in
 * `backend/dependencies.py` allows: an admin, or in a household the member
 * who added the copy (owner, Q191 of ticket 844). Null for anybody else.
 */
function copyLossFor(
  loss: UseCopyLossResult,
  book: BookOut,
  viewer: UserOut,
  libraryMode: boolean,
): UseCopyLossResult | null {
  if (viewer.is_admin) return loss;
  return !libraryMode && book.added_by?.id === viewer.id ? loss : null;
}
