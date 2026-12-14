import { useState } from "react";

import {
  CollectionAccess,
  type CollectionOut,
} from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";

/** The bounds `MOVES_AFTER_DAYS_MAX` in `backend/models.py` holds. */
const MOST_DAYS = 3650;

const ACTION =
  "text-paper-600 hover:underline disabled:opacity-40 dark:text-paper-400";

const FIELD =
  "px-2 py-1 rounded-lg border border-paper-200 text-xs dark:border-paper-700";

export interface MoveRuleProps {
  collection: CollectionOut;
  /** Every collection the admin was told about, for the destination picker. */
  collections: readonly CollectionOut[];
  isBusy: boolean;
  onSetMoves: (
    collection: CollectionOut,
    move: { days: number; destinationId: number } | null,
  ) => void;
}

/**
 * Where a copy filed here moves by itself, and after how many days since it
 * was added: a New shelf that empties itself. An admin's alone, since the
 * server serves the rule to nobody else.
 *
 * The picker leaves out this collection and every admins only one, and an
 * admins only collection is offered no rule at all: the server refuses a
 * restricted collection at either end: the destination by the owner, Q350,
 * the source by the same reasoning. A rule already on one
 * can still be stopped.
 */
export default function MoveRule({
  collection,
  collections,
  isBusy,
  onSetMoves,
}: MoveRuleProps) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const destinations = collections.filter(
    (other) =>
      other.id !== collection.id &&
      other.access !== CollectionAccess.restricted,
  );
  const current = collections.find(
    (other) => other.id === collection.moves_to_collection_id,
  );

  if (editing) {
    return (
      <MoveForm
        collection={collection}
        destinations={destinations}
        isBusy={isBusy}
        onSave={(move) => {
          onSetMoves(collection, move);
          setEditing(false);
        }}
        onCancel={() => setEditing(false)}
      />
    );
  }
  return (
    <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
      {collection.moves_after_days != null && (
        <span className="text-paper-600 dark:text-paper-400">
          {t("collections.movesTo", {
            name: current?.name ?? t("collections.movesToHidden"),
            count: collection.moves_after_days,
          })}
        </span>
      )}
      {collection.access !== CollectionAccess.restricted && (
        <button
          type="button"
          disabled={isBusy || destinations.length === 0}
          onClick={() => setEditing(true)}
          className={ACTION}
        >
          {t("collections.setMoves")}
        </button>
      )}
      {collection.moves_after_days != null && (
        <button
          type="button"
          disabled={isBusy}
          onClick={() => onSetMoves(collection, null)}
          className={ACTION}
        >
          {t("collections.stopMoves")}
        </button>
      )}
    </div>
  );
}

/** The destination the picker opens on: the rule's own while the picker offers
 * it, else the first offered. A rule's destination hidden from this admin, or
 * restricted since, would leave the select showing one shelf while Save sent
 * another, and the server would answer 404 for a shelf the admin picked. */
function firstDestination(
  collection: CollectionOut,
  destinations: readonly CollectionOut[],
): string {
  const named = destinations.find(
    (other) => other.id === collection.moves_to_collection_id,
  );
  return String((named ?? destinations[0])?.id ?? "");
}

/** The rule the form would save, or null while the days or the destination
 * would be refused. */
function validMove(
  days: string,
  destinationId: string,
): { days: number; destinationId: number } | null {
  const parsed = Number(days);
  const valid =
    Number.isInteger(parsed) &&
    parsed >= 1 &&
    parsed <= MOST_DAYS &&
    destinationId !== "";
  return valid ? { days: parsed, destinationId: Number(destinationId) } : null;
}

/** The days and the destination, saved together. */
function MoveForm({
  collection,
  destinations,
  isBusy,
  onSave,
  onCancel,
}: {
  collection: CollectionOut;
  destinations: readonly CollectionOut[];
  isBusy: boolean;
  onSave: (move: { days: number; destinationId: number }) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [days, setDays] = useState(String(collection.moves_after_days ?? 30));
  const [destinationId, setDestinationId] = useState(() =>
    firstDestination(collection, destinations),
  );
  const move = validMove(days, destinationId);

  return (
    <form
      className="mt-2 flex flex-wrap items-center gap-2 text-xs"
      onSubmit={(event) => {
        event.preventDefault();
        if (move) {
          onSave(move);
        }
      }}
    >
      <label className="flex items-center gap-1">
        {t("collections.movesAfterDays")}
        <input
          type="number"
          min={1}
          max={MOST_DAYS}
          value={days}
          onChange={(event) => setDays(event.target.value)}
          className={`${FIELD} w-20`}
        />
      </label>
      <label className="flex items-center gap-1">
        {t("collections.movesToCollection")}
        <select
          value={destinationId}
          onChange={(event) => setDestinationId(event.target.value)}
          className={FIELD}
        >
          {destinations.map((other) => (
            <option key={other.id} value={other.id}>
              {other.name}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={isBusy || !move} className={ACTION}>
        {t("common.save")}
      </button>
      <button type="button" onClick={onCancel} className={ACTION}>
        {t("common.cancel")}
      </button>
    </form>
  );
}
