import { Link } from "react-router-dom";

import {
  CollectionAccess,
  type CollectionOut,
} from "../../../api/generated/model";
import { useTranslation, type MessageKey } from "../../../i18n";
import MoveRule, { type MoveRuleProps } from "./MoveRule";

interface CollectionCardProps {
  collection: CollectionOut;
  isBusy: boolean;
  onRename: (collection: CollectionOut, name: string) => void;
  onSetPrefix: (collection: CollectionOut, prefix: string | null) => void;
  onDelete: (collection: CollectionOut) => void;
  /** Absent for a member, who may not mark a shelf. */
  onSetAccess?: (collection: CollectionOut, access: CollectionAccess) => void;
  /** Absent for a member, who may not name where its copies move. */
  onSetMoves?: MoveRuleProps["onSetMoves"];
  /** Every collection listed, for the move rule's destination picker. */
  collections?: readonly CollectionOut[];
}

/** The default of `collections`, one reference across renders. */
const NO_COLLECTIONS: readonly CollectionOut[] = [];

const ACTION =
  "text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400";

/** The line each mark shows under the count; an open shelf shows none. */
const ACCESS_MARK: Record<CollectionAccess, MessageKey | null> = {
  [CollectionAccess.open]: null,
  [CollectionAccess.reserved]: "collections.reserved",
  [CollectionAccess.restricted]: "collections.restricted",
  [CollectionAccess.approval]: "collections.approval",
  [CollectionAccess.reading_room]: "collections.readingRoom",
};

/**
 * One collection, how much of it this reader can see, whether the library lends
 * what is filed there, lends it with an admin's approval or shows it to admins
 * only, and what can be done to it.
 *
 * The count is what the caller may see rather than what the shelf holds, which
 * is the same rule every other count in this app follows. The delete
 * confirmation says the number out loud, because "delete Ebooks" and "unfile
 * 214 books" are the same press and only one of them is obvious.
 */
export default function CollectionCard({
  collection,
  isBusy,
  onRename,
  onSetPrefix,
  onDelete,
  onSetAccess,
  onSetMoves,
  collections = NO_COLLECTIONS,
}: CollectionCardProps) {
  const { t } = useTranslation();

  return (
    <div className="bg-paper-0 border border-paper-200 rounded-2xl p-4 dark:bg-paper-900 dark:border-paper-700">
      <h2 className="font-semibold text-paper-900 dark:text-paper-100">
        {collection.name}
      </h2>
      <p className="text-xs text-paper-600 mt-0.5 dark:text-paper-400">
        {t("collections.bookCount", { count: collection.book_count ?? 0 })}
      </p>
      <AccessMark access={collection.access} />
      {collection.call_number_prefix && (
        <p className="text-xs text-paper-600 mt-1 dark:text-paper-400">
          {t("collections.prefixShown", {
            prefix: collection.call_number_prefix,
          })}
        </p>
      )}

      <div className="flex flex-wrap gap-3 mt-3 text-xs">
        <Link
          to={`/?collection=${collection.id}`}
          className="text-accent-700 hover:underline dark:text-accent-400"
        >
          {t("collections.browse")}
        </Link>
        <RenameButton
          collection={collection}
          isBusy={isBusy}
          onRename={onRename}
        />
        <PrefixButton
          collection={collection}
          isBusy={isBusy}
          onSetPrefix={onSetPrefix}
        />
        {onSetAccess && (
          <AccessButtons
            collection={collection}
            isBusy={isBusy}
            onSetAccess={onSetAccess}
          />
        )}
        <DeleteButton
          collection={collection}
          isBusy={isBusy}
          onDelete={onDelete}
        />
      </div>
      {onSetMoves && (
        <MoveRule
          collection={collection}
          collections={collections}
          isBusy={isBusy}
          onSetMoves={onSetMoves}
        />
      )}
    </div>
  );
}

/** The line saying how the shelf is marked, from `ACCESS_MARK`. */
function AccessMark({ access }: { access: CollectionAccess }) {
  const { t } = useTranslation();
  const key = ACCESS_MARK[access];
  if (!key) return null;
  return (
    <p className="text-xs font-medium text-amber-700 mt-1 dark:text-amber-300">
      {t(key)}
    </p>
  );
}

/** The buttons that mark a shelf; an admin's alone. */
function AccessButtons({
  collection,
  isBusy,
  onSetAccess,
}: Pick<CollectionCardProps, "collection" | "isBusy"> & {
  onSetAccess: NonNullable<CollectionCardProps["onSetAccess"]>;
}) {
  const restricted = collection.access === CollectionAccess.restricted;
  return (
    <>
      {/* Hidden on an admins only shelf: `TOGGLED_MARKS` says why. */}
      {!restricted &&
        TOGGLED_MARKS.map(([mark, label]) => (
          <MarkToggle
            key={mark}
            collection={collection}
            isBusy={isBusy}
            mark={mark}
            label={label}
            onSetAccess={onSetAccess}
          />
        ))}
      <RestrictButton
        collection={collection}
        isBusy={isBusy}
        restricted={restricted}
        onSetAccess={onSetAccess}
      />
    </>
  );
}

function RenameButton({
  collection,
  isBusy,
  onRename,
}: Pick<CollectionCardProps, "collection" | "isBusy" | "onRename">) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      disabled={isBusy}
      onClick={() => {
        const name = prompt(t("collections.renamePrompt"), collection.name);
        // null is cancel and an empty string is nothing to rename to, and
        // neither is a request worth sending.
        if (name !== null && name.trim() !== "") {
          onRename(collection, name.trim());
        }
      }}
      className={ACTION}
    >
      {t("collections.rename")}
    </button>
  );
}

/**
 * Sets the call number prefix every copy filed here prints before its call
 * number. Unlike a rename, a blank answer is sent: it clears the prefix.
 */
function PrefixButton({
  collection,
  isBusy,
  onSetPrefix,
}: Pick<CollectionCardProps, "collection" | "isBusy" | "onSetPrefix">) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      disabled={isBusy}
      onClick={() => {
        const prefix = prompt(
          t("collections.prefixPrompt"),
          collection.call_number_prefix ?? "",
        );
        // null is cancel, which changes nothing.
        if (prefix !== null) {
          onSetPrefix(collection, prefix.trim() || null);
        }
      }}
      className={ACTION}
    >
      {t("collections.prefix")}
    </button>
  );
}

/**
 * The marks a press sets and a second press takes back to open, each with the
 * label that sets it. Hidden on an admins only shelf: marking one there
 * replaces the admins only mark and shows every copy to every member, under a
 * label that says nothing about who can see it.
 */
const TOGGLED_MARKS: readonly (readonly [CollectionAccess, MessageKey])[] = [
  [CollectionAccess.reserved, "collections.markReserved"],
  [CollectionAccess.approval, "collections.markApproval"],
  [CollectionAccess.reading_room, "collections.markReadingRoom"],
];

/** Flips the shelf between open and one mark; an admin's alone. */
function MarkToggle({
  collection,
  isBusy,
  mark,
  label,
  onSetAccess,
}: Pick<CollectionCardProps, "collection" | "isBusy"> & {
  mark: CollectionAccess;
  label: MessageKey;
  onSetAccess: NonNullable<CollectionCardProps["onSetAccess"]>;
}) {
  const { t } = useTranslation();
  const marked = collection.access === mark;
  return (
    <button
      type="button"
      disabled={isBusy}
      onClick={() =>
        onSetAccess(collection, marked ? CollectionAccess.open : mark)
      }
      className={ACTION}
    >
      {marked ? t("collections.markOpen") : t(label)}
    </button>
  );
}

/**
 * Flips the shelf between open and admins only; an admin's alone. Marking it
 * takes every copy filed there out of every member's sight, so the server
 * refuses while one is out on loan. Opening it again shows those copies to
 * every member at once, so that press asks first.
 */
function RestrictButton({
  collection,
  isBusy,
  restricted,
  onSetAccess,
}: Pick<CollectionCardProps, "collection" | "isBusy"> & {
  restricted: boolean;
  onSetAccess: NonNullable<CollectionCardProps["onSetAccess"]>;
}) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      disabled={isBusy}
      onClick={() => {
        if (!restricted) {
          onSetAccess(collection, CollectionAccess.restricted);
        } else if (
          confirm(t("collections.unrestrictConfirm", { name: collection.name }))
        ) {
          onSetAccess(collection, CollectionAccess.open);
        }
      }}
      className={ACTION}
    >
      {restricted
        ? t("collections.markUnrestricted")
        : t("collections.markRestricted")}
    </button>
  );
}

function DeleteButton({
  collection,
  isBusy,
  onDelete,
}: Pick<CollectionCardProps, "collection" | "isBusy" | "onDelete">) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      disabled={isBusy}
      onClick={() => {
        // Deleting an admins only shelf unfiles its copies into every
        // member's sight, so the confirmation says that too.
        const key =
          collection.access === CollectionAccess.restricted
            ? "collections.deleteRestrictedConfirm"
            : "collections.deleteConfirm";
        if (
          confirm(
            t(key, {
              name: collection.name,
              count: collection.book_count ?? 0,
            }),
          )
        ) {
          onDelete(collection);
        }
      }}
      className="text-danger-600 hover:underline disabled:opacity-40 dark:text-danger-300"
    >
      {t("collections.delete")}
    </button>
  );
}
