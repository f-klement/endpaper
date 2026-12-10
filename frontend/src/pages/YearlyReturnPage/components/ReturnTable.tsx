import { Fragment, useState } from "react";

import {
  ReturnMark,
  ReturnSheet,
  ReturnUnit,
  type StatisticsReturnLineOut,
} from "../../../api/generated/model";
import { Button } from "../../../components";
import { useTranslation } from "../../../i18n";
import {
  lineName,
  markText,
  sectionName,
  shownValue,
  typedValue,
} from "../types";

interface Writes {
  enter: (key: string, value: number) => void;
  remove: (key: string) => void;
  isSaving: boolean;
}

/**
 * One sheet of the return in its form's order, a heading over each section
 * of the DBS form, and beside each line a box to type its value in.
 */
export default function ReturnTable({
  title,
  lines,
  currency,
  ...writes
}: {
  title: string;
  lines: StatisticsReturnLineOut[];
  currency: string | null;
} & Writes) {
  const { t } = useTranslation();
  return (
    <section className="flex flex-col gap-1 text-sm">
      <h2 className="font-medium">{title}</h2>
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr>
              <th className="px-2">{t("yearlyReturn.position")}</th>
              <th className="px-2">{t("yearlyReturn.line")}</th>
              <th className="px-2 text-right">{t("yearlyReturn.value")}</th>
              <th className="px-2">{t("yearlyReturn.mark")}</th>
              <th className="px-2 print:hidden">{t("yearlyReturn.entry")}</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line, index) => (
              <Fragment key={line.key}>
                {line.section && line.section !== lines[index - 1]?.section && (
                  <tr>
                    <th colSpan={5} className="px-2 pt-3 font-medium">
                      {sectionName(line.section, t)}
                    </th>
                  </tr>
                )}
                <LineRow line={line} currency={currency} {...writes} />
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function LineRow({
  line,
  currency,
  ...writes
}: { line: StatisticsReturnLineOut; currency: string | null } & Writes) {
  const { t, locale } = useTranslation();
  const shown = (value: number) =>
    shownValue(value, line.unit, locale, currency, t);
  return (
    <tr>
      <td className="px-2 tabular-nums">
        {line.sheet === ReturnSheet.dbs ? line.key : ""}
      </td>
      <td className="px-2">{lineName(line.label, t)}</td>
      <td className="px-2 text-right tabular-nums">
        {line.value === null ? "" : shown(line.value)}
      </td>
      <td className="px-2 text-paper-600 dark:text-paper-400">
        {markText(line, t)}
        {line.mark === ReturnMark.entered && line.computed !== null && (
          <>
            {", "}
            {t("yearlyReturn.computedWas", { value: shown(line.computed) })}
          </>
        )}
      </td>
      <td className="px-2 print:hidden">
        {line.enterable ? (
          <LineEntry line={line} {...writes} />
        ) : (
          <span className="text-paper-600 dark:text-paper-400">
            {t("yearlyReturn.repeats")}
          </span>
        )}
      </td>
    </tr>
  );
}

/** The box a line's value is typed into, its save, and the clear of a value typed. */
function LineEntry({
  line,
  enter,
  remove,
  isSaving,
}: { line: StatisticsReturnLineOut } & Writes) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState("");
  const typed = typedValue(draft, line.unit);
  const name = lineName(line.label, t);
  const save = () => {
    if (typed === null) return;
    enter(line.key, typed);
    setDraft("");
  };
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      {line.unit === ReturnUnit.yes_no ? (
        <select
          className="field w-auto"
          aria-label={t("yearlyReturn.enterFor", { line: name })}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        >
          <option value="" />
          <option value="1">{t("yearlyReturn.yes")}</option>
          <option value="0">{t("yearlyReturn.no")}</option>
        </select>
      ) : (
        <input
          className="field w-28"
          inputMode={line.unit === ReturnUnit.fte ? "decimal" : "numeric"}
          aria-label={t("yearlyReturn.enterFor", { line: name })}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
      )}
      <Button
        size="sm"
        variant="secondary"
        type="submit"
        disabled={typed === null || isSaving}
      >
        {t("yearlyReturn.save")}
      </Button>
      {line.entered !== null && (
        <Button
          size="sm"
          variant="ghost"
          disabled={isSaving}
          onClick={() => remove(line.key)}
          aria-label={t("yearlyReturn.clearFor", { line: name })}
        >
          {t("yearlyReturn.clear")}
        </Button>
      )}
    </form>
  );
}
