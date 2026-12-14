import { useId, useState, type FormEvent } from "react";

import type {
  Closure,
  DatedHours,
  LibraryEditorOut,
  OpeningSpan,
  OpeningHours,
} from "../../../../api/generated/model";
import { Button, ErrorState, Icon } from "../../../../components";
import { type Translate, useTranslation } from "../../../../i18n";
import { weekdayName } from "../../../../lib/date";
import {
  closureFault,
  refusesTable,
  repeatedDays,
  spanFault,
  todayLine,
  WEEKDAYS,
} from "../../../../lib/openingHours";
import { SettingsSection } from "../../../components";
import ToggleField from "../../components/ToggleField";
import type { UseLibraryProfileResult } from "../hooks";

/** The schema's ceilings in the backend's schemas/library.py. Courtesies, not checks. */
const NAME_MAX = 80;
const ZONE_NAME_MAX = 64;
const SPANS_A_DAY_MAX = 2;
const EXCEPTIONS_MAX = 120;
const CLOSURES_MAX = 60;

/** An empty day's first span: a morning, so a second one fits after it. */
const FIRST_SPAN: OpeningSpan = { opens: "09:00", closes: "13:00" };
/** The earliest a second span closes, and the latest any span may. */
const EVENING = "18:00";
const LAST_MINUTE = "23:59";

const FAULT_TEXT = {
  closesFirst: "libraryProfile.faultClosesFirst",
  overlap: "libraryProfile.faultOverlap",
} as const;
const CLOSURE_FAULT_TEXT = {
  endsFirst: "libraryProfile.faultClosureEndsFirst",
  tooLong: "libraryProfile.faultClosureTooLong",
} as const;
const FAULT = "text-xs text-danger-600 dark:text-danger-300";

const INPUT =
  "px-3 py-2 rounded-lg border border-paper-200 text-sm dark:border-paper-700";
const CAPTION = "text-xs text-paper-600 dark:text-paper-400";

interface LibraryProfileSectionProps {
  /** Loaded: the section is drawn only once the profile has arrived. */
  profile: LibraryEditorOut;
  setup: UseLibraryProfileResult;
}

/**
 * The library's name, its opening hours (owner, Q54) and the time zone they
 * are read in (owner, Q239 of ticket 848): a weekly table of up to two spans a
 * day, dated exceptions that replace their weekday, and closures over a run
 * of days, once or every year.
 *
 * **Edited as a draft and saved whole**, because the server replaces them at
 * once, and a save always carries a zone: the server's own where none is
 * stored. The line under the table is today's, as a Lectern would show it.
 *
 * Where the server names closed dates ahead that a loan out is still due on,
 * it offers to move those loans to the next open day: a separate write, so
 * declining it leaves every due date as it was.
 */
export default function LibraryProfileSection({
  profile,
  setup,
}: LibraryProfileSectionProps) {
  const { t, locale } = useTranslation();
  const [name, setName] = useState(profile.name ?? "");
  const nameHintId = useId();
  const [zone, setZone] = useState(profile.time_zone);
  const [showHours, setShowHours] = useState(profile.opening_hours != null);
  // Kept while the switch is off, so turning it back on loses no edit.
  const [table, setTable] = useState(() => tableOf(profile));
  const hours = showHours ? table : null;
  // Read once, when the editor opens: a clock read during render is impure,
  // and a preview needs no midnight rollover.
  const [today] = useState(() => new Date());
  const line = todayLine(hours, today, locale, t);
  const refused = refusesTable(hours);
  const [moved, setMoved] = useState<number | null>(null);
  // The server's list, empty with no time zone chosen and once every loan due
  // on a day has moved; hidden from a move's answer until the next save.
  const offered = moved === null ? (profile.closed_days_due ?? []) : [];

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setup.save({ name, opening_hours: hours, time_zone: zone.trim() }, () =>
      setMoved(null),
    );
  };

  return (
    <SettingsSection title={t("libraryProfile.title")} icon="library">
      <form className="space-y-3" onSubmit={submit}>
        <p className={CAPTION}>{t("libraryProfile.explain")}</p>
        <SaveError setup={setup} />
        <div className="space-y-1">
          <label className="block space-y-1 text-sm">
            <span>{t("libraryProfile.name")}</span>
            <input
              className={`w-full ${INPUT}`}
              value={name}
              maxLength={NAME_MAX}
              onChange={(event) => setName(event.target.value)}
              aria-describedby={nameHintId}
            />
          </label>
          <p id={nameHintId} className={CAPTION}>
            {t("libraryProfile.nameHint")}
          </p>
        </div>
        <ZoneBox value={zone} onChange={setZone} />
        <ToggleField
          label={t("libraryProfile.showHours")}
          hint={t("libraryProfile.showHoursHint")}
          checked={showHours}
          onChange={setShowHours}
        />
        {hours && <HoursTable hours={hours} onChange={setTable} />}
        <HoursFeedback line={line} refused={refused} />
        <Button type="submit" disabled={setup.isSaving || refused}>
          {t("libraryProfile.save")}
        </Button>
        <MoveOffer offered={offered} setup={setup} onMoved={setMoved} />
        <MovedLine moved={moved} />
      </form>
    </SettingsSection>
  );
}

/** The zone the hours, due dates and late days are read in. */
function ZoneBox({
  value,
  onChange,
}: {
  value: string;
  onChange: (zone: string) => void;
}) {
  const { t } = useTranslation();
  const hintId = useId();
  return (
    <div className="space-y-1">
      <label className="block space-y-1 text-sm">
        <span>{t("libraryProfile.timeZone")}</span>
        <input
          className={`w-full ${INPUT}`}
          value={value}
          maxLength={ZONE_NAME_MAX}
          autoComplete="off"
          onChange={(event) => onChange(event.target.value)}
          aria-describedby={hintId}
        />
      </label>
      <p id={hintId} className={CAPTION}>
        {t("libraryProfile.timeZoneHint")}
      </p>
    </div>
  );
}

/** Today's line under the table, and the prompt to fix a marked fault. */
function HoursFeedback({
  line,
  refused,
}: {
  line: string | null;
  refused: boolean;
}) {
  const { t } = useTranslation();
  return (
    <>
      {line !== null && (
        <p className="text-sm">{t("libraryProfile.preview", { line })}</p>
      )}
      {refused && <p className={FAULT}>{t("libraryProfile.fixMarked")}</p>}
    </>
  );
}

/** The save's refusal or failure, nothing while there is none. */
function SaveError({ setup }: { setup: UseLibraryProfileResult }) {
  const { t } = useTranslation();
  if (setup.error == null) return null;
  return (
    <ErrorState
      error={setup.refused ? t("libraryProfile.refused") : setup.error}
    />
  );
}

/** The offer to move the loans still due on closed dates, hidden when none. */
function MoveOffer({
  offered,
  setup,
  onMoved,
}: {
  offered: string[];
  setup: UseLibraryProfileResult;
  onMoved: (count: number) => void;
}) {
  const { t } = useTranslation();
  if (offered.length === 0) return null;
  return (
    <div className="space-y-2" role="status">
      <p className="text-sm">
        {offered.length === 1
          ? t("libraryProfile.moveOfferOne")
          : t("libraryProfile.moveOffer", { count: offered.length })}
      </p>
      <Button
        size="sm"
        variant="secondary"
        disabled={setup.isMoving}
        onClick={() => setup.moveLoans(offered, onMoved)}
      >
        {t("libraryProfile.move")}
      </Button>
    </div>
  );
}

/** What the last move reached, nothing before one. */
function MovedLine({ moved }: { moved: number | null }) {
  const { t } = useTranslation();
  if (moved === null) return null;
  return (
    <p className="text-sm" role="status">
      {movedText(moved, t)}
    </p>
  );
}

/** How many loans the move reached, a whole phrase for none and for one. */
function movedText(count: number, t: Translate): string {
  if (count === 0) return t("libraryProfile.movedNone");
  if (count === 1) return t("libraryProfile.movedOne");
  return t("libraryProfile.moved", { count });
}

/** The table to edit: the stored one, or an empty week where none is stored. */
function tableOf(profile: LibraryEditorOut): OpeningHours {
  return profile.opening_hours ?? { week: {}, exceptions: [] };
}

/** The week, a day to a row, then the dated exceptions and the closures. */
function HoursTable({
  hours,
  onChange,
}: {
  hours: OpeningHours;
  onChange: (hours: OpeningHours) => void;
}) {
  const { locale } = useTranslation();
  return (
    <>
      <ul className="space-y-2">
        {WEEKDAYS.map((day, index) => (
          <li key={day}>
            <DaySpans
              label={weekdayName(index, locale)}
              spans={hours.week[day] ?? []}
              onChange={(spans) =>
                onChange({ ...hours, week: { ...hours.week, [day]: spans } })
              }
            />
          </li>
        ))}
      </ul>
      <ExceptionList
        exceptions={hours.exceptions ?? []}
        onChange={(exceptions) => onChange({ ...hours, exceptions })}
      />
      <ClosureList
        closures={hours.closures ?? []}
        onChange={(closures) => onChange({ ...hours, closures })}
      />
    </>
  );
}

/** One day's spans, up to two, with "Closed" where there are none. */
function DaySpans({
  label,
  spans,
  onChange,
}: {
  label: string;
  spans: readonly OpeningSpan[];
  onChange: (spans: OpeningSpan[]) => void;
}) {
  const { t } = useTranslation();
  const fault = spanFault(spans);
  const rows = useRowKeys(spans.length);
  return (
    <fieldset
      className="flex flex-wrap items-center gap-2 text-sm"
      aria-invalid={fault !== null}
    >
      <legend className="w-28 font-medium">{label}</legend>
      {spans.length === 0 && (
        <span className={CAPTION}>{t("libraryProfile.closed")}</span>
      )}
      {spans.map((span, index) => (
        <SpanFields
          key={rows.keys[index]}
          span={span}
          onChange={(changed) =>
            onChange(spans.map((one, at) => (at === index ? changed : one)))
          }
          onRemove={() => {
            rows.remove(index);
            onChange(spans.filter((_, at) => at !== index));
          }}
        />
      ))}
      {spans.length < SPANS_A_DAY_MAX && (
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            rows.add();
            onChange([...spans, nextSpan(spans)]);
          }}
        >
          {t("libraryProfile.addSpan")}
        </Button>
      )}
      {fault !== null && (
        <span role="alert" className={FAULT}>
          {t(FAULT_TEXT[fault])}
        </span>
      )}
    </fieldset>
  );
}

/**
 * What a new span starts as, so an admin edits rather than types twice: a
 * morning on an empty day, and after a span, from its close to 18:00 or an
 * hour later. Two identical spans would overlap, and the server refuses that.
 */
function nextSpan(spans: readonly OpeningSpan[]): OpeningSpan {
  const last = spans.at(-1);
  if (!last) return FIRST_SPAN;
  const later = hourAfter(last.closes);
  return { opens: last.closes, closes: later > EVENING ? later : EVENING };
}

/** `HH:MM` an hour on, kept on the same day. */
function hourAfter(time: string): string {
  const hour = Number(time.slice(0, 2)) + 1;
  if (hour > 23) return LAST_MINUTE;
  return `${String(hour).padStart(2, "0")}${time.slice(2)}`;
}

/** One span's two times. A time input's value is always `HH:MM`, as the API writes one. */
function SpanFields({
  span,
  onChange,
  onRemove,
}: {
  span: OpeningSpan;
  onChange: (span: OpeningSpan) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  return (
    <span className="flex items-center gap-1">
      <input
        type="time"
        required
        aria-label={t("libraryProfile.opens")}
        className={INPUT}
        value={span.opens}
        onChange={(event) => onChange({ ...span, opens: event.target.value })}
      />
      <input
        type="time"
        required
        aria-label={t("libraryProfile.closes")}
        className={INPUT}
        value={span.closes}
        onChange={(event) => onChange({ ...span, closes: event.target.value })}
      />
      <Button
        size="sm"
        variant="secondary"
        aria-label={t("libraryProfile.removeSpan")}
        onClick={onRemove}
      >
        <Icon name="close" className="h-3 w-3" />
      </Button>
    </span>
  );
}

/** The dated exceptions: a day each, closed or with its own spans. */
function ExceptionList({
  exceptions,
  onChange,
}: {
  exceptions: readonly DatedHours[];
  onChange: (exceptions: DatedHours[]) => void;
}) {
  const { t } = useTranslation();
  const repeated = repeatedDays(exceptions);
  const rows = useRowKeys(exceptions.length);
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">
        {t("libraryProfile.exceptionsTitle")}
      </h3>
      <p className={CAPTION}>{t("libraryProfile.exceptionsExplain")}</p>
      <ul className="space-y-2">
        {exceptions.map((exception, index) => (
          <ExceptionRow
            key={rows.keys[index]}
            exception={exception}
            repeated={repeated.has(exception.on)}
            onChange={(next) =>
              onChange(exceptions.map((one, at) => (at === index ? next : one)))
            }
            onRemove={() => {
              rows.remove(index);
              onChange(exceptions.filter((_, at) => at !== index));
            }}
          />
        ))}
      </ul>
      {exceptions.length < EXCEPTIONS_MAX && (
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            rows.add();
            onChange([...exceptions, { on: "", spans: [] }]);
          }}
        >
          {t("libraryProfile.addException")}
        </Button>
      )}
    </div>
  );
}

/** One dated exception: its day, its spans, and a fault when the day repeats. */
function ExceptionRow({
  exception,
  repeated,
  onChange,
  onRemove,
}: {
  exception: DatedHours;
  repeated: boolean;
  onChange: (next: DatedHours) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li className="flex flex-wrap items-start gap-2">
      <input
        type="date"
        required
        aria-label={t("libraryProfile.exceptionDate")}
        aria-invalid={repeated}
        className={INPUT}
        value={exception.on}
        onChange={(event) => onChange({ ...exception, on: event.target.value })}
      />
      <DaySpans
        label=""
        spans={exception.spans ?? []}
        onChange={(spans) => onChange({ ...exception, spans })}
      />
      <Button size="sm" variant="danger" onClick={onRemove}>
        {t("libraryProfile.removeException")}
      </Button>
      {repeated && (
        <span role="alert" className={FAULT}>
          {t("libraryProfile.faultRepeatedDay")}
        </span>
      )}
    </li>
  );
}

/** The closures: a run of days each, once or every year (ticket 889). */
function ClosureList({
  closures,
  onChange,
}: {
  closures: readonly Closure[];
  onChange: (closures: Closure[]) => void;
}) {
  const { t } = useTranslation();
  const rows = useRowKeys(closures.length);
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">
        {t("libraryProfile.closuresTitle")}
      </h3>
      <p className={CAPTION}>{t("libraryProfile.closuresExplain")}</p>
      <ul className="space-y-2">
        {closures.map((closure, index) => (
          <ClosureRow
            key={rows.keys[index]}
            closure={closure}
            onChange={(next) =>
              onChange(closures.map((one, at) => (at === index ? next : one)))
            }
            onRemove={() => {
              rows.remove(index);
              onChange(closures.filter((_, at) => at !== index));
            }}
          />
        ))}
      </ul>
      {closures.length < CLOSURES_MAX && (
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            rows.add();
            onChange([...closures, { first: "", last: null, yearly: false }]);
          }}
        >
          {t("libraryProfile.addClosure")}
        </Button>
      )}
    </div>
  );
}

/** One closure: its first and last day, whether it repeats, and its fault. */
function ClosureRow({
  closure,
  onChange,
  onRemove,
}: {
  closure: Closure;
  onChange: (next: Closure) => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  const fault = closureFault(closure);
  return (
    <li className="flex flex-wrap items-center gap-2 text-sm">
      <input
        type="date"
        required
        aria-label={t("libraryProfile.closureFirst")}
        aria-invalid={fault !== null}
        className={INPUT}
        value={closure.first}
        onChange={(event) =>
          onChange({ ...closure, first: event.target.value })
        }
      />
      <input
        type="date"
        aria-label={t("libraryProfile.closureLast")}
        aria-invalid={fault !== null}
        className={INPUT}
        value={closure.last ?? ""}
        onChange={(event) =>
          onChange({ ...closure, last: event.target.value || null })
        }
      />
      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={closure.yearly ?? false}
          onChange={(event) =>
            onChange({ ...closure, yearly: event.target.checked })
          }
        />
        {t("libraryProfile.closureYearly")}
      </label>
      <Button size="sm" variant="danger" onClick={onRemove}>
        {t("libraryProfile.removeClosure")}
      </Button>
      {fault !== null && (
        <span role="alert" className={FAULT}>
          {t(CLOSURE_FAULT_TEXT[fault])}
        </span>
      )}
    </li>
  );
}

/**
 * A key for each row of a list that only this component adds to and removes
 * from, so a row's inputs leave with it. **Not the index**: keyed by index,
 * removing the first of two rows keeps the first row's inputs and hands them
 * the second row's values, so the field a reader was in now holds another
 * row. A new row takes one more than the last key, so no two rows share one.
 */
function useRowKeys(count: number) {
  const [keys, setKeys] = useState(() =>
    Array.from({ length: count }, (_, at) => at),
  );
  return {
    keys,
    add: () => setKeys((now) => [...now, (now.at(-1) ?? -1) + 1]),
    remove: (index: number) =>
      setKeys((now) => now.filter((_, at) => at !== index)),
  };
}
