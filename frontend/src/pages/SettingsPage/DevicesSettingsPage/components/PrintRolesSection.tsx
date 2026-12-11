import { useState } from "react";

import {
  PaperSize,
  PrintRole,
  StationKind,
  StationOutState,
  type LabelStockOut,
  type PrintLayoutIn,
  type PrintRoleOut,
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
      <LayoutPicker
        role={role}
        name={name}
        stocks={stocks}
        disabled={roles.isWorking}
        onChoose={(layout) => roles.setLayout(role.role, layout)}
      />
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

/**
 * What the role prints on: a paper size for the pickup slip, a label stock for
 * every other role, as the server lays them out. Choosing one sends it.
 */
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
  const onPaper = role.role === PrintRole.pickup_slip;
  const id = `print-layout-${role.role}`;
  const current = (onPaper ? role.paper : role.stock) ?? "";
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label htmlFor={id} className="text-sm">
        {t("print.roles.layout", { role: name })}
      </label>
      <select
        id={id}
        className="field flex-1"
        value={current}
        disabled={disabled}
        onChange={(event) => {
          const value = event.target.value;
          if (value === "") return;
          onChoose(onPaper ? { paper: value as PaperSize } : { stock: value });
        }}
      >
        <option value="" disabled>
          {t("print.roles.layoutNone")}
        </option>
        {onPaper
          ? Object.values(PaperSize).map((size) => (
              <option key={size} value={size}>
                {t("settings.devicesPaper", { size: size.toUpperCase() })}
              </option>
            ))
          : stocks.map((stock) => (
              <option key={stock.name} value={stock.name}>
                {stock.name}
              </option>
            ))}
      </select>
    </div>
  );
}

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
