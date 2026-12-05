import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import type {
  CollectionOut,
  LocationOut,
  StocktakeStartedOut,
} from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation, type Translate } from "../../../i18n";
import { shortMonthDate } from "../../../lib/date";
import { shelfWalked } from "../../../lib/shelfWalked";
import { useStocktakeChoice, type ShelfChoice } from "../hooks";

/**
 * Picking the shelf to check, a location or a collection, or a walk left open
 * to carry on.
 *
 * **The shelf is chosen from the shelves in use**, never typed, because the
 * server compares a copy's shelf to it exactly: a spelling nobody's copy
 * carries would report every copy scanned as unexpected. The collections are
 * those the member may be told of, so a restricted one reaches an admin alone.
 */
export default function Choose({
  onStarted,
}: {
  onStarted: (id: number) => void;
}) {
  const { t } = useTranslation();
  const choice = useStocktakeChoice(onStarted);
  const nothing =
    choice.locations?.length === 0 && choice.collections?.length === 0;

  return (
    <div className="space-y-4">
      {nothing ? (
        <p role="status">{t("stocktake.noLocations")}</p>
      ) : (
        <ShelfForm
          locations={choice.locations ?? []}
          collections={choice.collections ?? []}
          busy={choice.isStarting}
          onStart={choice.start}
        />
      )}
      {choice.startError != null && (
        <ErrorState
          error={choice.startError}
          fallback={t("stocktake.startFailed")}
        />
      )}
      <OpenWalks walks={choice.open} />
    </div>
  );
}

/** The option values: a location by name, a collection by id, each tagged, since a name may be digits. */
const AT = "at:";
const IN = "in:";

function chosen(value: string): ShelfChoice | null {
  if (value.startsWith(AT)) return { location: value.slice(AT.length) };
  if (value.startsWith(IN))
    return { collection_id: Number(value.slice(IN.length)) };
  return null;
}

/**
 * A location as the picker offers it: marked where copies there stand on a
 * reserved or a restricted shelf. **The server counts these for an admin
 * alone** (owner, Q264 of ticket 824) and sends a member null, so no member's
 * picker can carry a mark, and nothing here asks who is reading.
 */
function marked(entry: LocationOut, t: Translate): string {
  const reserved = (entry.reserved ?? 0) > 0;
  const restricted = (entry.restricted ?? 0) > 0;
  if (reserved && restricted)
    return t("stocktake.markedBoth", { name: entry.name });
  if (reserved) return t("stocktake.markedReserved", { name: entry.name });
  if (restricted) return t("stocktake.markedRestricted", { name: entry.name });
  return entry.name;
}

function ShelfForm({
  locations,
  collections,
  busy,
  onStart,
}: {
  locations: LocationOut[];
  collections: CollectionOut[];
  busy: boolean;
  onStart: (shelf: ShelfChoice) => void;
}) {
  const { t } = useTranslation();
  const [value, setValue] = useState("");
  const shelf = chosen(value);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (shelf != null) onStart(shelf);
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <label className="block">
        <span className="text-sm">{t("stocktake.location")}</span>
        <select
          className="w-full rounded-lg border border-paper-300 p-2"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        >
          <option value="">{t("stocktake.chooseLocation")}</option>
          {locations.length > 0 && (
            <optgroup label={t("stocktake.locations")}>
              {locations.map((entry) => (
                <option key={entry.name} value={AT + entry.name}>
                  {marked(entry, t)}
                </option>
              ))}
            </optgroup>
          )}
          {collections.length > 0 && (
            <optgroup label={t("stocktake.collections")}>
              {collections.map((entry) => (
                <option key={entry.id} value={IN + String(entry.id)}>
                  {entry.name}
                </option>
              ))}
            </optgroup>
          )}
        </select>
      </label>
      <Button type="submit" disabled={shelf == null || busy}>
        {t("stocktake.start")}
      </Button>
    </form>
  );
}

function OpenWalks({ walks }: { walks: StocktakeStartedOut[] }) {
  const { t, locale } = useTranslation();
  if (walks.length === 0) return null;
  return (
    <section className="space-y-1">
      <h2 className="text-lg font-medium">{t("stocktake.carryOn")}</h2>
      <ul className="space-y-1">
        {walks.map((walk) => (
          <li key={walk.id}>
            <Link to={`/stocktake?id=${walk.id}`} className="underline">
              {t("stocktake.openEntry", {
                location: shelfWalked(walk.location, walk.collection?.name, t),
                date: shortMonthDate(walk.started_at, locale),
              })}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
