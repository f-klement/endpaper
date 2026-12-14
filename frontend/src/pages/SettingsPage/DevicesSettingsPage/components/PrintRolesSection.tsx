import { useState } from "react";

import {
  PrintRole,
  SlipFormat,
  SlipLayout,
  StationKind,
  StationOutState,
  type LabelStockOut,
  type PrintLayoutIn,
  type PrintRoleOut,
  type PrintTiming,
  type StationOut,
} from "../../../../api/generated/model";
import { Button, ErrorState, Spinner } from "../../../../components";
import {
  useTranslation,
  type MessageKey,
  type Translate,
} from "../../../../i18n";
import { inReadersWords } from "../../../refusals";
import { PRINT_ROLE_LABELS } from "../../../types";
import type { UsePrintRolesResult } from "../hooks";
import { printerLoad } from "../types";

const QUIET = "text-paper-600 dark:text-paper-400";

/**
 * The refusals a role's layout or holder answers, by the `code` the server
 * sent (`_REFUSALS` in `backend/routers/printing.py`).
 */
const REFUSALS: Record<string, MessageKey> = {
  wrong_kind: "print.roles.refused.wrongKind",
  holders_differ: "print.roles.refused.holdersDiffer",
  layout_not_offered: "print.roles.refused.layoutNotOffered",
  no_layout: "print.roles.layOutFirst",
  stock_mismatch: "print.roles.refused.stockMismatch",
  card_needs_an_admin: "print.roles.cardHint",
};

interface PrintRolesSectionProps {
  roles: UsePrintRolesResult;
  /** The joined devices, whose declared printers may hold a role. */
  stations: StationOut[];
  /** The label stocks a label or card role may be laid out on. */
  stocks: LabelStockOut[];
}

/** A printer a role may be given to, named with the device it stands at. */
interface Candidate {
  printerId: number;
  label: string;
}

/**
 * The print roles: what each prints on, the printers sharing it, and how many
 * jobs wait for one. Several printers may hold a role, and whichever claims a
 * job first prints it.
 *
 * **Only a printer loaded as the role is laid out is offered**, so the choice
 * an admin sees is one the server takes. The server still refuses the rest,
 * the card role on a station not acting as an admin among them, and its
 * refusal is shown in the reader's words.
 */
export default function PrintRolesSection({
  roles,
  stations,
  stocks,
}: PrintRolesSectionProps) {
  const { t } = useTranslation();
  if (roles.error != null)
    return (
      <ErrorState error={roles.error} fallback={t("print.roles.loadFailed")} />
    );
  if (roles.isLoading) return <Spinner label={t("common.loading")} />;
  return (
    <div className="space-y-4">
      <p className={`text-sm ${QUIET}`}>{t("print.roles.hint")}</p>
      {roles.actionError != null && (
        <ErrorState
          error={inReadersWords(roles.actionError, t, REFUSALS)}
          fallback={t("print.roles.writeFailed")}
        />
      )}
      <ul className="space-y-3">
        {roles.roles.map((role) => (
          <RoleRow
            key={role.role}
            role={role}
            stocks={stocks}
            candidates={candidatesFor(role, stations)}
            roles={roles}
          />
        ))}
      </ul>
    </div>
  );
}

/**
 * The printers on joined stations loaded as `role` is laid out, that do not
 * hold it yet. None before the role is laid out: the server refuses a holder
 * then.
 */
function candidatesFor(
  role: PrintRoleOut,
  stations: StationOut[],
): Candidate[] {
  if (role.paper === null && role.stock === null) return [];
  const held = new Set(role.holders.map((holder) => holder.printer_id));
  return stations
    .filter(
      (station) =>
        station.kind === StationKind.station &&
        station.state === StationOutState.enrolled,
    )
    .flatMap((station) =>
      station.printers
        .filter(
          (printer) =>
            !held.has(printer.id) &&
            (role.paper !== null
              ? printer.paper === role.paper
              : printer.stock === role.stock),
        )
        .map((printer) => ({
          printerId: printer.id,
          label: `${station.label}, ${printer.name} (${printerLoad(printer)})`,
        })),
    );
}

/** One role: its layout, its holders, how many jobs wait, and giving it a printer. */
function RoleRow({
  role,
  stocks,
  candidates,
  roles,
}: {
  role: PrintRoleOut;
  stocks: LabelStockOut[];
  candidates: Candidate[];
  roles: UsePrintRolesResult;
}) {
  const { t } = useTranslation();
  const name = t(PRINT_ROLE_LABELS[role.role]);
  const laidOut = role.paper !== null || role.stock !== null;
  return (
    <li className="space-y-2 rounded-xl border border-paper-200 p-3 dark:border-paper-800">
      <h3 className="font-medium">{name}</h3>
      <p className={`text-xs ${QUIET}`}>{waitingLine(role, t)}</p>
      {role.role === PrintRole.library_card && (
        <p className={`text-xs ${QUIET}`}>{t("print.roles.cardHint")}</p>
      )}
      {role.role === PrintRole.pickup_slip ? (
        <SlipPicker
          role={role}
          disabled={roles.isWorking}
          onChoose={(layout) => roles.setLayout(role.role, layout)}
        />
      ) : (
        <LayoutPicker
          role={role}
          name={name}
          stocks={stocks}
          disabled={roles.isWorking}
          onChoose={(layout) => roles.setLayout(role.role, layout)}
        />
      )}
      {role.per_sheet > 1 && (
        <TimingForm
          // A saved timing starts the form afresh, from what the server holds.
          key={JSON.stringify(role.timing)}
          role={role}
          name={name}
          disabled={roles.isWorking}
          onSave={(timing) => roles.setTiming(role.role, timing)}
        />
      )}
      <ul className="space-y-1">
        {role.holders.map((holder) => (
          <li
            key={holder.printer_id}
            className="flex items-center justify-between gap-2 text-sm"
          >
            <span>
              {t("print.roles.holder", {
                printer: holder.name,
                station: holder.station,
              })}
              <span className={QUIET}>
                {" · "}
                {holder.online
                  ? t("settings.devicesOnline")
                  : t("print.roles.offline")}
              </span>
            </span>
            <Button
              size="sm"
              variant="ghost"
              disabled={roles.isWorking}
              aria-label={t("print.roles.letGoFor", {
                printer: holder.name,
                role: name,
              })}
              onClick={() => roles.letGo(role.role, holder.printer_id)}
            >
              {t("settings.devicesRemove")}
            </Button>
          </li>
        ))}
      </ul>
      {laidOut ? (
        <HolderPicker
          // A holder given starts the picker afresh, from the printers left.
          key={role.holders.length}
          role={role}
          name={name}
          candidates={candidates}
          disabled={roles.isWorking}
          onHold={(printerId) => roles.hold(role.role, printerId)}
        />
      ) : (
        <p className={`text-xs ${QUIET}`}>{t("print.roles.layOutFirst")}</p>
      )}
    </li>
  );
}

/** How many jobs wait, and whether any holder is online to print them. */
function waitingLine(role: PrintRoleOut, t: Translate): string {
  if (role.waiting === 0) return t("print.roles.nothingWaiting");
  return role.online === 0
    ? t("print.roles.waitingNoneOnline", { count: role.waiting })
    : t("print.roles.waiting", { count: role.waiting });
}

/** The label stock a label or card role prints on. Choosing one sends it. */
function LayoutPicker({
  role,
  name,
  stocks,
  disabled,
  onChoose,
}: {
  role: PrintRoleOut;
  name: string;
  stocks: LabelStockOut[];
  disabled: boolean;
  onChoose: (layout: PrintLayoutIn) => void;
}) {
  const { t } = useTranslation();
  const id = `print-layout-${role.role}`;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label htmlFor={id} className="text-sm">
        {t("print.roles.layout", { role: name })}
      </label>
      <select
        id={id}
        className="field flex-1"
        value={role.stock ?? ""}
        disabled={disabled}
        onChange={(event) => {
          if (event.target.value !== "")
            onChoose({ stock: event.target.value });
        }}
      >
        <option value="" disabled>
          {t("print.roles.layoutNone")}
        </option>
        {stocks.map((stock) => (
          <option key={stock.name} value={stock.name}>
            {stock.name}
          </option>
        ))}
      </select>
    </div>
  );
}

/**
 * How the pickup slip is cut and arranged, and its switch. A new format takes
 * its default layout on the server (Tail on a strip, Card on a wider slip),
 * and the layouts offered are the ones the server says the format takes
 * (`slip_layouts`), so this page holds no copy of that rule.
 */
function SlipPicker({
  role,
  disabled,
  onChoose,
}: {
  role: PrintRoleOut;
  disabled: boolean;
  onChoose: (layout: PrintLayoutIn) => void;
}) {
  const { t } = useTranslation();
  const format = role.slip_format;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="print-slip-format" className="text-sm">
          {t("print.slip.format")}
        </label>
        <select
          id="print-slip-format"
          className="field flex-1"
          value={format ?? ""}
          disabled={disabled}
          onChange={(event) => {
            const value = event.target.value as SlipFormat | "";
            if (value !== "")
              onChoose({ slip_format: value, automatic: role.automatic });
          }}
        >
          <option value="" disabled>
            {t("print.roles.layoutNone")}
          </option>
          {Object.values(SlipFormat).map((each) => (
            <option key={each} value={each}>
              {t(SLIP_FORMAT_LABELS[each])}
            </option>
          ))}
        </select>
      </div>
      {format !== null && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="print-slip-layout" className="text-sm">
              {t("print.slip.layout")}
            </label>
            <select
              id="print-slip-layout"
              className="field flex-1"
              value={role.slip_layout ?? ""}
              disabled={disabled}
              onChange={(event) =>
                onChoose({
                  slip_format: format,
                  slip_layout: event.target.value as SlipLayout,
                  automatic: role.automatic,
                })
              }
            >
              {role.slip_layouts.map((each) => (
                <option key={each} value={each}>
                  {t(SLIP_LAYOUT_LABELS[each])}
                </option>
              ))}
            </select>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={role.automatic}
              disabled={disabled}
              onChange={(event) =>
                onChoose({
                  slip_format: format,
                  slip_layout: role.slip_layout,
                  automatic: event.target.checked,
                })
              }
            />
            {t("print.slip.automatic")}
          </label>
        </>
      )}
    </div>
  );
}

const SLIP_FORMAT_LABELS: Record<SlipFormat, MessageKey> = {
  [SlipFormat.a4_one]: "print.slip.format.a4One",
  [SlipFormat.a4_two_across]: "print.slip.format.a4TwoAcross",
  [SlipFormat.a4_two_strips]: "print.slip.format.a4TwoStrips",
  [SlipFormat.a4_four_strips]: "print.slip.format.a4FourStrips",
  [SlipFormat.a4_four]: "print.slip.format.a4Four",
  [SlipFormat.a4_eight]: "print.slip.format.a4Eight",
  [SlipFormat.a5_two_strips]: "print.slip.format.a5TwoStrips",
  [SlipFormat.a5_four]: "print.slip.format.a5Four",
  [SlipFormat.roll_80]: "print.slip.format.roll80",
  [SlipFormat.roll_58]: "print.slip.format.roll58",
};

const SLIP_LAYOUT_LABELS: Record<SlipLayout, MessageKey> = {
  [SlipLayout.tail]: "print.slip.layout.tail",
  [SlipLayout.flag]: "print.slip.layout.flag",
  [SlipLayout.both_ends]: "print.slip.layout.bothEnds",
  [SlipLayout.card]: "print.slip.layout.card",
};

/** Giving the role to one more printer, from those loaded as it is laid out. */
function HolderPicker({
  role,
  name,
  candidates,
  disabled,
  onHold,
}: {
  role: PrintRoleOut;
  name: string;
  candidates: Candidate[];
  disabled: boolean;
  onHold: (printerId: number) => void;
}) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState("");
  if (candidates.length === 0)
    return <p className={`text-xs ${QUIET}`}>{t("print.roles.noPrinter")}</p>;
  const id = `print-holder-${role.role}`;
  return (
    <div className="flex flex-wrap gap-2">
      <label htmlFor={id} className="sr-only">
        {t("print.roles.holderPick", { role: name })}
      </label>
      <select
        id={id}
        className="field flex-1"
        value={chosen}
        onChange={(event) => setChosen(event.target.value)}
      >
        <option value="" disabled>
          {t("print.roles.holderPick", { role: name })}
        </option>
        {candidates.map((candidate) => (
          <option key={candidate.printerId} value={candidate.printerId}>
            {candidate.label}
          </option>
        ))}
      </select>
      <Button
        size="sm"
        disabled={chosen === "" || disabled}
        onClick={() => onHold(Number(chosen))}
      >
        {t("print.roles.give")}
      </Button>
    </div>
  );
}

/** What a role never timed reads as (`schemas.printing.PrintTiming`). */
const TIMING_DEFAULTS: Required<PrintTiming> = {
  batched: false,
  sheets: 1,
  wait_open_minutes: 15,
  wait_closed_hours: 12,
};

/** The two answers to when, at once or in batches. */
const WHEN: { choice: boolean; label: MessageKey }[] = [
  { choice: false, label: "print.roles.timing.atOnce" },
  { choice: true, label: "print.roles.timing.batched" },
];

/** The three numbers of a timing, as the fields hold them while typed. */
type TimingNumbers = "sheets" | "wait_open_minutes" | "wait_closed_hours";

const TIMING_FIELDS: { field: TimingNumbers; label: MessageKey }[] = [
  { field: "sheets", label: "print.roles.timing.sheets" },
  { field: "wait_open_minutes", label: "print.roles.timing.waitOpen" },
  { field: "wait_closed_hours", label: "print.roles.timing.waitClosed" },
];

/**
 * When a role's jobs reach a printer: at once, or in batches of so many sheets
 * that also go once the oldest has waited the open or the closed wait (second
 * design section 4). Drawn only for a layout with more than one per sheet,
 * since a one per page layout always prints at once.
 *
 * **At once on such a layout prints a sheet holding one thing** (Q127): the
 * form says so and still allows it. The server judges the numbers; its
 * refusal is shown with the role's other refusals.
 */
function TimingForm({
  role,
  name,
  disabled,
  onSave,
}: {
  role: PrintRoleOut;
  name: string;
  disabled: boolean;
  onSave: (timing: PrintTiming) => void;
}) {
  const { t } = useTranslation();
  const saved = { ...TIMING_DEFAULTS, ...role.timing };
  const [batched, setBatched] = useState(saved.batched);
  const [numbers, setNumbers] = useState<Record<TimingNumbers, string>>({
    sheets: String(saved.sheets),
    wait_open_minutes: String(saved.wait_open_minutes),
    wait_closed_hours: String(saved.wait_closed_hours),
  });
  const typed = TIMING_FIELDS.every(({ field }) => numbers[field] !== "");
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm">
        {t("print.roles.timing.when", { role: name })}
      </legend>
      <div className="flex flex-wrap gap-3">
        {WHEN.map(({ choice, label }) => (
          <label key={label} className="flex items-center gap-1.5 text-sm">
            <input
              type="radio"
              name={`print-timing-${role.role}`}
              checked={batched === choice}
              onChange={() => setBatched(choice)}
            />
            {t(label)}
          </label>
        ))}
      </div>
      {batched ? (
        <div className="flex flex-wrap gap-3">
          {TIMING_FIELDS.map(({ field, label }) => (
            <label key={field} className="flex items-center gap-1.5 text-sm">
              {t(label)}
              <input
                type="number"
                inputMode="numeric"
                min={1}
                className="field w-20"
                value={numbers[field]}
                onChange={(event) =>
                  setNumbers({ ...numbers, [field]: event.target.value })
                }
              />
            </label>
          ))}
        </div>
      ) : (
        <p className="text-xs text-amber-800 dark:text-amber-300">
          {t("print.roles.timing.atOnceWastes", { count: role.per_sheet })}
        </p>
      )}
      <Button
        size="sm"
        variant="secondary"
        aria-label={t("print.roles.timing.save", { role: name })}
        disabled={disabled || !typed}
        onClick={() =>
          onSave({
            batched,
            sheets: Number(numbers.sheets),
            wait_open_minutes: Number(numbers.wait_open_minutes),
            wait_closed_hours: Number(numbers.wait_closed_hours),
          })
        }
      >
        {t("common.save")}
      </Button>
    </fieldset>
  );
}
