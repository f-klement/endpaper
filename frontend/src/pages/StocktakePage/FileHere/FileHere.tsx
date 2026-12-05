import { useState, type FormEvent } from "react";

import {
  StocktakeMatch,
  type StocktakeCopyOut,
} from "../../../api/generated/model";
import { Button, ErrorState } from "../../../components";
import { useTranslation } from "../../../i18n";
import type { FileHereProps, FilingTarget } from "../types";
import { useFileHere, type UseFileHereResult } from "./hooks";

/**
 * Files the copies a walk saw here, though shelved elsewhere, on this shelf.
 *
 * **Nothing moves unseen** (owner, Q42): the button opens a list of every copy
 * that would move, and only the ticked ones do. A copy its own label named, or
 * the walker chose from a search, is ticked; one an ISBN named is not, because
 * an ISBN names a title and the copy it took may be another copy, correctly
 * shelved in another room.
 */
export default function FileHere({ copies, target, onFiled }: FileHereProps) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const filing = useFileHere(() => {
    setConfirming(false);
    onFiled();
  });
  if (!confirming)
    return (
      <Button size="sm" onClick={() => setConfirming(true)}>
        {t("stocktake.fileHere")}
      </Button>
    );
  return (
    <Confirm
      copies={copies}
      target={target}
      filing={filing}
      onCancel={() => setConfirming(false)}
    />
  );
}

/** The kinds that name exactly one copy, so the confirm offers them ticked. */
const NAMES_ONE_COPY: ReadonlySet<StocktakeCopyOut["matched_by"]> = new Set([
  StocktakeMatch.label,
  StocktakeMatch.search,
]);

function Confirm({
  copies,
  target,
  filing,
  onCancel,
}: {
  copies: StocktakeCopyOut[];
  target: FilingTarget;
  filing: UseFileHereResult;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [ticked, setTicked] = useState(
    () =>
      new Set(
        copies
          .filter((copy) => NAMES_ONE_COPY.has(copy.matched_by))
          .map((copy) => copy.book_id),
      ),
  );

  function toggle(bookId: number) {
    setTicked((before) => {
      const next = new Set(before);
      if (!next.delete(bookId)) next.add(bookId);
      return next;
    });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    filing.file(
      copies.map((copy) => copy.book_id).filter((id) => ticked.has(id)),
      target,
    );
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <fieldset className="space-y-2">
        <legend className="font-medium">
          {"location" in target
            ? t("stocktake.fileWhich", { location: target.location })
            : t("stocktake.fileWhichCollection", { name: target.collection })}
        </legend>
        {copies.map((copy) => (
          <Choice
            key={copy.book_id}
            copy={copy}
            ticked={ticked.has(copy.book_id)}
            onToggle={() => toggle(copy.book_id)}
          />
        ))}
      </fieldset>
      <div className="flex gap-2">
        <Button
          type="submit"
          size="sm"
          disabled={ticked.size === 0 || filing.isFiling}
        >
          {t("stocktake.fileTicked", { count: ticked.size })}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
      </div>
      {filing.error != null && (
        <ErrorState error={filing.error} fallback={t("stocktake.fileFailed")} />
      )}
    </form>
  );
}

function Choice({
  copy,
  ticked,
  onToggle,
}: {
  copy: StocktakeCopyOut;
  ticked: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  return (
    <label className="flex items-start gap-2">
      <input
        type="checkbox"
        checked={ticked}
        onChange={onToggle}
        className="mt-1 shrink-0"
      />
      <span>
        <span className="block">{copy.title}</span>
        <span className="block text-sm text-paper-600 dark:text-paper-400">
          {copy.location
            ? t("stocktake.shelvedAt", { location: copy.location })
            : t("stocktake.noShelf")}
        </span>
        {copy.matched_by === StocktakeMatch.isbn && (
          <span className="block text-sm">{t("stocktake.matchedByIsbn")}</span>
        )}
      </span>
    </label>
  );
}
