import { useState } from "react";

import type {
  OpenAccessRunOfferOut,
  OpenAccessRunOut,
} from "../../../../api/generated/model";
import { Button, ErrorState } from "../../../../components";
import { useTranslation } from "../../../../i18n";
import { SettingsSection } from "../../../components";
import { isGoing, type OpenAccessHalves, useOpenAccessRun } from "../hooks";

/**
 * An admin's run of open access offers over the whole library, and the review.
 *
 * The run itself is the server's: it asks one book a second and lives in the
 * server's memory, so **the hint says plainly that a restart ends it**. This
 * card starts and stops it, shows how far it is, and keeps the offers one at a
 * time or the selected ones together, with the halves chosen once above the
 * list.
 */
export default function OpenAccessRunSection() {
  const { t } = useTranslation();
  const state = useOpenAccessRun();
  const run = state.run;

  return (
    <SettingsSection title={t("settings.openAccessRun.title")} icon="book">
      <p className="text-xs text-paper-600 dark:text-paper-400">
        {t("settings.openAccessRun.hint")}
      </p>
      <RunButton
        going={isGoing(run)}
        disabled={state.isWorking || run?.state === "stopping"}
        onStart={state.start}
        onStop={state.stop}
      />
      {state.error !== null && state.error !== undefined && (
        <ErrorState
          error={state.error}
          fallback={t("settings.openAccessRun.failed")}
        />
      )}
      {run && <Progress run={run} />}
      {state.accepted && (
        <p role="status" className="text-sm">
          {t("settings.openAccessRun.accepted", {
            kept: state.accepted.kept.length,
            notKept: state.accepted.not_kept.length,
          })}
        </p>
      )}
      {run && (
        <Offers
          offers={run.offers}
          disabled={state.isWorking}
          onKeep={state.accept}
        />
      )}
    </SettingsSection>
  );
}

function RunButton({
  going,
  disabled,
  onStart,
  onStop,
}: {
  going: boolean;
  disabled: boolean;
  onStart: () => void;
  onStop: () => void;
}) {
  const { t } = useTranslation();
  if (going) {
    return (
      <Button
        size="sm"
        variant="secondary"
        disabled={disabled}
        onClick={onStop}
      >
        {t("settings.openAccessRun.stop")}
      </Button>
    );
  }
  return (
    <Button size="sm" disabled={disabled} onClick={onStart}>
      {t("settings.openAccessRun.start")}
    </Button>
  );
}

function Progress({ run }: { run: OpenAccessRunOut }) {
  const { t } = useTranslation();
  return (
    <p role="status" className="text-sm">
      <span className="font-medium">
        {t(`settings.openAccessRun.state.${run.state}`)}
      </span>{" "}
      {t("settings.openAccessRun.progress", {
        done: run.done,
        total: run.total,
        failed: run.failed,
      })}
    </p>
  );
}

function Offers({
  offers,
  disabled,
  onKeep,
}: {
  offers: OpenAccessRunOfferOut[];
  disabled: boolean;
  onKeep: (bookIds: number[], halves: OpenAccessHalves) => void;
}) {
  const { t } = useTranslation();
  const [halves, setHalves] = useState<OpenAccessHalves>({
    doi: true,
    link: true,
  });
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const chosen = offers.filter((offer) => selected.has(offer.book_id));

  if (offers.length === 0) {
    return <p className="text-sm">{t("settings.openAccessRun.none")}</p>;
  }
  const nothingToKeep = disabled || (!halves.doi && !halves.link);
  return (
    <div className="space-y-2">
      <HalvesChoice halves={halves} onChange={setHalves} />
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={chosen.length === offers.length}
          onChange={(event) =>
            setSelected(
              new Set(
                event.target.checked
                  ? offers.map((offer) => offer.book_id)
                  : [],
              ),
            )
          }
        />
        {t("settings.openAccessRun.selectAll")}
      </label>
      <ul className="space-y-1">
        {offers.map((offer) => (
          <OfferRow
            key={offer.book_id}
            offer={offer}
            selected={selected.has(offer.book_id)}
            onSelect={(on) => setSelected(toggled(selected, offer.book_id, on))}
            disabled={nothingToKeep}
            onKeep={() => onKeep([offer.book_id], halves)}
          />
        ))}
      </ul>
      <Button
        size="sm"
        disabled={nothingToKeep || chosen.length === 0}
        onClick={() =>
          onKeep(
            chosen.map((offer) => offer.book_id),
            halves,
          )
        }
      >
        {t("settings.openAccessRun.keepSelected")}
      </Button>
    </div>
  );
}

/** `selected` with `bookId` put in or taken out. */
function toggled(
  selected: ReadonlySet<number>,
  bookId: number,
  on: boolean,
): ReadonlySet<number> {
  const next = new Set(selected);
  if (on) next.add(bookId);
  else next.delete(bookId);
  return next;
}

function HalvesChoice({
  halves,
  onChange,
}: {
  halves: OpenAccessHalves;
  onChange: (halves: OpenAccessHalves) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex gap-4 text-sm">
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={halves.doi}
          onChange={(event) =>
            onChange({ ...halves, doi: event.target.checked })
          }
        />
        {t("settings.openAccessRun.keepDoi")}
      </label>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={halves.link}
          onChange={(event) =>
            onChange({ ...halves, link: event.target.checked })
          }
        />
        {t("settings.openAccessRun.keepLink")}
      </label>
    </div>
  );
}

function OfferRow({
  offer,
  selected,
  onSelect,
  disabled,
  onKeep,
}: {
  offer: OpenAccessRunOfferOut;
  selected: boolean;
  onSelect: (on: boolean) => void;
  disabled: boolean;
  onKeep: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li className="flex items-start gap-2 text-sm">
      <input
        type="checkbox"
        aria-label={t("settings.openAccessRun.select", { title: offer.title })}
        checked={selected}
        onChange={(event) => onSelect(event.target.checked)}
      />
      <div className="flex-1 min-w-0">
        <div className="font-medium">{offer.title}</div>
        <div className="text-xs text-paper-600 dark:text-paper-400 break-all">
          {offer.doi}
          {" · "}
          {offer.open_copy ? (
            <a href={offer.open_copy.url} target="_blank" rel="noreferrer">
              {offer.open_copy.url}
            </a>
          ) : (
            t("settings.openAccessRun.noCopy")
          )}
        </div>
      </div>
      <Button
        size="sm"
        variant="secondary"
        disabled={disabled}
        onClick={onKeep}
      >
        {t("settings.openAccessRun.keep")}
      </Button>
    </li>
  );
}
