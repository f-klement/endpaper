/**
 * A waiting hold's two dates as the patron changes them (ticket 843): paused
 * until a day, its place in line kept, and the last day the title is still
 * wanted. Closed until asked for, so the Waiting list stays a list.
 */

import { useState, type FormEvent } from "react";

import type { PatronHoldOut } from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation, type MessageKey } from "../../../i18n";
import { localDay } from "../../../lib/openingHours";
import type { DatesRefusal, UsePatronWaitingResult } from "../hooks";

const REFUSED_TEXT: Record<DatesRefusal, MessageKey> = {
  datePast: "patron.waiting.datePast",
  pauseAfterEnd: "patron.waiting.pauseAfterEnd",
  pauseTooLong: "patron.waiting.pauseTooLong",
  other: "patron.waiting.couldNotSave",
};

interface HoldDatesProps {
  waiting: UsePatronWaitingResult;
  hold: PatronHoldOut;
}

export default function HoldDates({ waiting, hold }: HoldDatesProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const refused =
    waiting.datesRefused?.holdId === hold.id
      ? waiting.datesRefused.refusal
      : null;
  return (
    <div className="space-y-2">
      {open ? (
        <DatesForm
          waiting={waiting}
          hold={hold}
          onDone={() => setOpen(false)}
        />
      ) : (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setOpen(true)}
          isLoading={waiting.settingId === hold.id}
          aria-label={t("patron.waiting.changeDatesFor", { title: hold.title })}
        >
          {t("patron.waiting.changeDates")}
        </Button>
      )}
      {refused && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t(REFUSED_TEXT[refused])}
        </p>
      )}
    </div>
  );
}

/**
 * Both dates sent as they stand, an empty one as none, since the server
 * writes what it is sent. The earliest day offered is today where this
 * browser is: a not wanted after date already past would end the hold.
 * **A pause already over starts empty**: seeded with its past day, the
 * input's own min would refuse every save until the patron cleared it.
 */
function DatesForm({
  waiting,
  hold,
  onDone,
}: HoldDatesProps & { onDone: () => void }) {
  const { t } = useTranslation();
  const [today] = useState(() => localDay(new Date()));
  const [paused, setPaused] = useState(() =>
    pauseRunning(hold.suspended_until, today),
  );
  const [wanted, setWanted] = useState(hold.not_wanted_after ?? "");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    waiting.setDates(hold.id, {
      suspended_until: paused || null,
      not_wanted_after: wanted || null,
    });
    onDone();
  };
  return (
    <form
      onSubmit={submit}
      aria-label={t("patron.waiting.datesFor", { title: hold.title })}
      className="space-y-2"
    >
      <DateField
        label={t("patron.waiting.pauseUntil")}
        value={paused}
        min={today}
        onChange={setPaused}
      />
      <DateField
        label={t("patron.waiting.wantedUntil")}
        value={wanted}
        min={today}
        onChange={setWanted}
      />
      <p className="text-sm text-paper-600 dark:text-paper-400">
        {t("patron.waiting.datesHint")}
      </p>
      <div className="flex gap-2">
        <Button type="submit" size="sm">
          {t("common.save")}
        </Button>
        <Button variant="secondary" size="sm" onClick={onDone}>
          {t("common.cancel")}
        </Button>
      </div>
    </form>
  );
}

/** The pause day while it still runs, today included, else empty. */
function pauseRunning(until: string | null | undefined, today: string) {
  return until && until >= today ? until : "";
}

function DateField({
  label,
  value,
  min,
  onChange,
}: {
  label: string;
  value: string;
  min: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex flex-wrap items-center gap-2 text-sm text-paper-700 dark:text-paper-300">
      {label}
      <input
        type="date"
        className="field w-auto"
        value={value}
        min={min}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}
