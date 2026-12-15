import { useState } from "react";

import {
  BookCondition,
  BookFormat,
  BulkAction,
  LendingWillingness,
  OwnershipStatus,
  ReadStatus,
  type BulkResult,
  type CollectionOut,
  type ScannedListOut,
  type TagOut,
} from "../../../api/generated/model";
import { errorText } from "../../../components/ErrorState";
import { tagName, useTranslation, type MessageKey } from "../../../i18n";
import { Icon } from "../../../components";
import { TAG_CATEGORY_ORDER, groupTagsByCategory } from "../../types";

/** The most codes one list resolves: the server's `SELECTION_MAX`. */
const LIST_MAX = 500;

/** The option a detail picker clears with. A space no enum value carries, so
 * a member named `none` added to an enum later stays selectable. */
const CLEARS = " clear";

export interface ListSelection {
  /** What the last list named, null until one answers. */
  listed: ScannedListOut | null;
  isListing: boolean;
  error: unknown;
  onSelect: (codes: string[]) => void;
}

interface SelectionBarProps {
  selectedCount: number;
  isApplying: boolean;
  result: BulkResult | null;
  /** The verb `result` answers. */
  resultOf: BulkAction | null;
  error: unknown;
  tags: TagOut[];
  collections: CollectionOut[];
  onSelectAll: () => void;
  onClear: () => void;
  onApply: (ownership: OwnershipStatus) => void;
  onRun: (action: BulkAction, value?: string | number) => void;
  /** Open the print dialog on the selected copies. */
  onPrintLabels: () => void;
  onDone: () => void;
  /** Selecting from a scanned or pasted list of codes. */
  listing: ListSelection;
}

/**
 * The bulk-action bar, shown while selecting.
 *
 * Sticky at the bottom rather than the top: on a phone the grid is scrolled
 * with a thumb, and the action belongs where the thumb already is.
 */
export default function SelectionBar({
  selectedCount,
  isApplying,
  result,
  resultOf,
  error,
  tags,
  collections,
  onSelectAll,
  onClear,
  onApply,
  onRun,
  onPrintLabels,
  onDone,
  listing,
}: SelectionBarProps) {
  const { t } = useTranslation();
  const [showList, setShowList] = useState(false);
  // The extra verbs are behind a disclosure. Marking a shelf is the common
  // case and deserves the primary buttons; deleting forty books is not, and
  // should not sit one mis-tap away from them.
  const [showMore, setShowMore] = useState(false);
  // Every action on the selection is off while there is nothing to act on or
  // a request is already in flight.
  const cannotAct = selectedCount === 0 || isApplying;

  return (
    <div className="sticky bottom-0 z-40 -mx-4 px-4 py-3 bg-paper-0/95 backdrop-blur-sm border-t border-paper-200 dark:bg-paper-900/95 dark:border-paper-700">
      <div className="max-w-6xl mx-auto space-y-2">
        <div className="flex items-center justify-between gap-3">
          <span className="text-sm font-medium text-paper-700 dark:text-paper-200">
            {t("common.selectedCount", { count: selectedCount })}
          </span>
          <div className="flex gap-3 text-xs">
            <button
              type="button"
              onClick={onSelectAll}
              className="text-accent-700 hover:underline dark:text-accent-400"
            >
              {t("common.selectAll")}
            </button>
            <button
              type="button"
              onClick={() => setShowList((open) => !open)}
              aria-expanded={showList}
              className="text-accent-700 hover:underline dark:text-accent-400"
            >
              {t("bulk.fromList")}
            </button>
            <button
              type="button"
              onClick={onClear}
              disabled={selectedCount === 0}
              className="text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400"
            >
              {t("common.clearSelection")}
            </button>
            <button
              type="button"
              onClick={onDone}
              className="text-paper-600 hover:underline dark:text-paper-400"
            >
              {t("common.done")}
            </button>
          </div>
        </div>

        {showList && <ListForm listing={listing} />}

        <div className="flex gap-2">
          <button
            type="button"
            disabled={cannotAct}
            onClick={() => onApply(OwnershipStatus.owned)}
            className="flex-1 py-2.5 rounded-xl bg-accent-fill text-on-accent text-sm font-medium hover:bg-accent-fill-hover disabled:opacity-40 transition-colors"
          >
            {isApplying ? t("common.saving") : t("ownership.confirmSelected")}
          </button>
          <button
            type="button"
            disabled={cannotAct}
            onClick={() => onApply(OwnershipStatus.not_owned)}
            className="px-4 py-2.5 rounded-xl border border-paper-200 text-sm font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 transition-colors dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
          >
            {t("ownership.markNotOwned")}
          </button>
        </div>

        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => setShowMore((open) => !open)}
            aria-expanded={showMore}
            className="inline-flex items-center gap-1.5 text-xs text-paper-600 hover:text-paper-800 dark:text-paper-400 dark:hover:text-paper-100"
          >
            {t("bulk.more")}
            <Icon
              name="chevron"
              className={`w-3 h-3 opacity-70 transition-transform duration-150 ${
                showMore ? "-rotate-90" : "rotate-90"
              }`}
            />
          </button>
        </div>

        {showMore && (
          <MoreActions
            selectedCount={selectedCount}
            cannotAct={cannotAct}
            tags={tags}
            collections={collections}
            onRun={onRun}
            onPrintLabels={onPrintLabels}
          />
        )}

        {error != null && (
          <p
            role="alert"
            className="text-xs text-danger-600 dark:text-danger-300"
          >
            {errorText(error, t("common.somethingWentWrong"), t)}
          </p>
        )}

        {result && (
          <p
            role="status"
            className="text-xs text-paper-600 dark:text-paper-400"
          >
            {t(resultLine(resultOf), {
              updated: result.updated,
              unchanged: result.unchanged,
              skipped: result.skipped,
            })}
          </p>
        )}
      </div>
    </div>
  );
}

/**
 * The sentence for a bulk result. A delete's `unchanged` is a copy out on
 * loan, which the server leaves where it is, so its line says so rather than
 * "already set".
 */
function resultLine(resultOf: BulkAction | null): MessageKey {
  return resultOf === BulkAction.delete
    ? "bulk.deleteResult"
    : "ownership.bulkResult";
}

/**
 * The verbs behind the disclosure: status, tag, collection, the copy details,
 * location, delete, accession numbers and labels.
 *
 * Mounted only while the disclosure is open, so the tag order below is worked
 * out only then.
 */
function MoreActions({
  selectedCount,
  cannotAct,
  tags,
  collections,
  onRun,
  onPrintLabels,
}: {
  selectedCount: number;
  cannotAct: boolean;
  tags: TagOut[];
  collections: CollectionOut[];
  onRun: SelectionBarProps["onRun"];
  onPrintLabels: () => void;
}) {
  const { t, locale } = useTranslation();
  // Grouped and then flattened, which is the order the endpoint already sends
  // (category, then name) with one difference that matters here: inside a
  // category the sort is on the name being **printed**. On the stored names,
  // Anthology, Comics and Fiction would list as Anthologie, Comics,
  // Belletristik: alphabetical in a language the reader is not looking at.
  const byCategory = groupTagsByCategory(tags, locale);
  const orderedTags = TAG_CATEGORY_ORDER.flatMap(
    (category) => byCategory[category],
  );

  return (
    <div className="space-y-2 border-t border-paper-100 pt-2 dark:border-paper-800">
      <div className="flex flex-wrap gap-2">
        <select
          aria-label={t("bulk.setStatus")}
          defaultValue=""
          disabled={cannotAct}
          onChange={(event) => {
            if (event.target.value) {
              onRun(BulkAction.set_status, event.target.value);
              event.target.value = "";
            }
          }}
          className="flex-1 min-w-32 px-2 py-1.5 rounded-lg border border-paper-200 text-xs bg-paper-0 disabled:opacity-40 dark:border-paper-700 dark:bg-paper-900"
        >
          <option value="">{t("bulk.setStatus")}</option>
          {Object.values(ReadStatus).map((value) => (
            <option key={value} value={value}>
              {t(`status.${value}`)}
            </option>
          ))}
        </select>

        <select
          aria-label={t("bulk.addTag")}
          defaultValue=""
          disabled={cannotAct}
          onChange={(event) => {
            if (event.target.value) {
              onRun(BulkAction.add_tag, Number(event.target.value));
              event.target.value = "";
            }
          }}
          className="flex-1 min-w-32 px-2 py-1.5 rounded-lg border border-paper-200 text-xs bg-paper-0 disabled:opacity-40 dark:border-paper-700 dark:bg-paper-900"
        >
          <option value="">{t("bulk.addTag")}</option>
          {orderedTags.map((tag) => (
            <option key={tag.id} value={tag.id}>
              {tagName(tag, locale)}
            </option>
          ))}
        </select>
      </div>

      <CollectionSelect
        cannotAct={cannotAct}
        collections={collections}
        onRun={onRun}
      />

      <CopyDetailActions cannotAct={cannotAct} onRun={onRun} />

      <div className="flex gap-2">
        <button
          type="button"
          disabled={cannotAct}
          onClick={() => {
            const place = prompt(t("bulk.locationPrompt"));
            // null is cancel; an empty string is a deliberate clear, and
            // the two must not be conflated.
            if (place !== null) onRun(BulkAction.set_location, place);
          }}
          className="flex-1 py-1.5 rounded-lg border border-paper-200 text-xs font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
        >
          {t("bulk.setLocation")}
        </button>
        <button
          type="button"
          disabled={cannotAct}
          onClick={() => {
            if (confirm(t("bulk.deleteConfirm", { count: selectedCount }))) {
              onRun(BulkAction.delete);
            }
          }}
          className="flex-1 py-1.5 rounded-lg border border-danger-300 text-xs font-medium text-danger-600 hover:bg-danger-100 disabled:opacity-40 dark:border-danger-700 dark:text-danger-300"
        >
          {t("bulk.delete")}
        </button>
      </div>

      {/* No confirm: assigning is idempotent, the number being the row's own,
          and the server numbers only owned copies, counting the rest
          unchanged. */}
      <div className="flex gap-2">
        <button
          type="button"
          disabled={cannotAct}
          onClick={() => onRun(BulkAction.assign_accession)}
          className="flex-1 py-1.5 rounded-lg border border-paper-200 text-xs font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
        >
          {t("accession.assign")}
        </button>
        <button
          type="button"
          disabled={cannotAct}
          onClick={onPrintLabels}
          className="flex-1 py-1.5 rounded-lg border border-paper-200 text-xs font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
        >
          {t("labels.print")}
        </button>
      </div>
    </div>
  );
}

/** Moves the selection into one collection, or out of every one. */
function CollectionSelect({
  cannotAct,
  collections,
  onRun,
}: {
  cannotAct: boolean;
  collections: CollectionOut[];
  onRun: SelectionBarProps["onRun"];
}) {
  const { t } = useTranslation();
  // Only once a library has made one. An empty picker offering only "take
  // these out of every collection" is a control for a state that cannot exist
  // yet.
  if (collections.length === 0) return null;
  return (
    <select
      aria-label={t("bulk.setCollection")}
      defaultValue=""
      disabled={cannotAct}
      onChange={(event) => {
        if (event.target.value) {
          // The empty string is the placeholder, so clearing needs a
          // value of its own: the API reads null as "unfile these".
          onRun(
            BulkAction.set_collection,
            event.target.value === "none" ? "" : Number(event.target.value),
          );
          event.target.value = "";
        }
      }}
      className="w-full px-2 py-1.5 rounded-lg border border-paper-200 text-xs bg-paper-0 disabled:opacity-40 dark:border-paper-700 dark:bg-paper-900"
    >
      <option value="">{t("bulk.setCollection")}</option>
      {collections.map((collection) => (
        <option key={collection.id} value={collection.id}>
          {collection.name}
        </option>
      ))}
      <option value="none">{t("bulk.clearCollection")}</option>
    </select>
  );
}

/** One verb per copy detail: condition, lending, format, where and when bought. */
function CopyDetailActions({
  cannotAct,
  onRun,
}: {
  cannotAct: boolean;
  onRun: SelectionBarProps["onRun"];
}) {
  const { t } = useTranslation();
  const [boughtOn, setBoughtOn] = useState("");
  return (
    <>
      <div className="flex flex-wrap gap-2">
        <DetailSelect
          label={t("bulk.setCondition")}
          unset={t("copy.condition.unset")}
          options={Object.values(BookCondition).map((value) => ({
            value,
            label: t(`copy.condition.${value}`),
          }))}
          cannotAct={cannotAct}
          onPick={(value) => onRun(BulkAction.set_condition, value)}
        />
        <DetailSelect
          label={t("bulk.setLending")}
          unset={t("lending.unset")}
          options={Object.values(LendingWillingness).map((value) => ({
            value,
            label: t(`lending.${value}`),
          }))}
          cannotAct={cannotAct}
          onPick={(value) => onRun(BulkAction.set_lending, value)}
        />
        <DetailSelect
          label={t("bulk.setFormat")}
          unset={t("copy.format.unset")}
          options={Object.values(BookFormat).map((value) => ({
            value,
            label: t(`copy.format.${value}`),
          }))}
          cannotAct={cannotAct}
          onPick={(value) => onRun(BulkAction.set_format, value)}
        />
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={cannotAct}
          onClick={() => {
            const source = prompt(t("bulk.purchaseSourcePrompt"));
            // null is cancel; an empty string is a deliberate clear.
            if (source !== null) onRun(BulkAction.set_purchase_source, source);
          }}
          className="flex-1 py-1.5 rounded-lg border border-paper-200 text-xs font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
        >
          {t("bulk.setPurchaseSource")}
        </button>
        {/* A field and a button rather than acting on change: a date input
            changes on every keystroke of a typed date. An empty field clears. */}
        <input
          type="date"
          aria-label={t("copy.purchasedAt")}
          value={boughtOn}
          disabled={cannotAct}
          onChange={(event) => setBoughtOn(event.target.value)}
          className="px-2 py-1.5 rounded-lg border border-paper-200 text-xs bg-paper-0 disabled:opacity-40 dark:border-paper-700 dark:bg-paper-900"
        />
        <button
          type="button"
          disabled={cannotAct}
          onClick={() => onRun(BulkAction.set_purchased_at, boughtOn)}
          className="px-3 py-1.5 rounded-lg border border-paper-200 text-xs font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
        >
          {t("bulk.setPurchasedAt")}
        </button>
      </div>
    </>
  );
}

/**
 * A picker that runs its verb on choosing, then resets to its placeholder.
 * The empty string is the placeholder, so "not recorded" carries a value of
 * its own and is sent as the empty value the server reads as a clear.
 */
function DetailSelect({
  label,
  unset,
  options,
  cannotAct,
  onPick,
}: {
  label: string;
  unset: string;
  options: { value: string; label: string }[];
  cannotAct: boolean;
  onPick: (value: string) => void;
}) {
  return (
    <select
      aria-label={label}
      defaultValue=""
      disabled={cannotAct}
      onChange={(event) => {
        if (event.target.value) {
          onPick(event.target.value === CLEARS ? "" : event.target.value);
          event.target.value = "";
        }
      }}
      className="flex-1 min-w-32 px-2 py-1.5 rounded-lg border border-paper-200 text-xs bg-paper-0 disabled:opacity-40 dark:border-paper-700 dark:bg-paper-900"
    >
      <option value="">{label}</option>
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
      <option value={CLEARS}>{unset}</option>
    </select>
  );
}

/** Codes split on any whitespace: a wedge ends each scan with a newline, and no code holds a space. */
function codesIn(text: string): string[] {
  return text.split(/\s+/).filter((code) => code !== "");
}

/**
 * A scanned or pasted list of codes, each adding the copies it names to the
 * selection. Codes naming nothing are listed back verbatim, so a misread
 * scan can be found on the shelf rather than lost in a count.
 */
function ListForm({ listing }: { listing: ListSelection }) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const codes = codesIn(text);
  const tooMany = codes.length > LIST_MAX;
  const { listed } = listing;
  return (
    <div className="space-y-2 border-t border-paper-100 pt-2 dark:border-paper-800">
      <label className="block text-xs text-paper-600 dark:text-paper-400">
        {t("bulk.listLabel")}
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={4}
          className="mt-1 w-full px-2 py-1.5 rounded-lg border border-paper-200 text-xs font-mono bg-paper-0 dark:border-paper-700 dark:bg-paper-900"
        />
      </label>
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {tooMany
          ? t("bulk.listTooLong", { max: LIST_MAX })
          : t("bulk.listHint")}
      </p>
      <button
        type="button"
        disabled={codes.length === 0 || tooMany || listing.isListing}
        onClick={() => listing.onSelect(codes)}
        className="w-full py-1.5 rounded-lg border border-paper-200 text-xs font-medium text-paper-600 hover:bg-paper-50 disabled:opacity-40 dark:border-paper-700 dark:text-paper-300 dark:hover:bg-paper-800"
      >
        {t("bulk.listSelect")}
      </button>
      {listing.error != null && (
        <p
          role="alert"
          className="text-xs text-danger-600 dark:text-danger-300"
        >
          {errorText(listing.error, t("common.somethingWentWrong"), t)}
        </p>
      )}
      {listed && (
        <p role="status" className="text-xs text-paper-600 dark:text-paper-400">
          {t("bulk.listResult", { count: listed.book_ids.length })}
          {listed.unknown.length > 0 &&
            ` ${t("bulk.listUnknown", { codes: listed.unknown.join(", ") })}`}
        </p>
      )}
    </div>
  );
}
