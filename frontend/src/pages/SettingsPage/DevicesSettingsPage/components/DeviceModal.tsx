import { useState, type FormEvent } from "react";

import {
  PaperSize,
  StationKind,
  type LabelStockOut,
  type PrinterIn,
  type StationOut,
  type UsbPrinter,
} from "../../../../api/generated/model";
import { Button, ErrorState, Modal } from "../../../../components";
import { useTranslation, type Translate } from "../../../../i18n";
import { timeAgo } from "../../../../lib/date";
import type { UseDeviceRegisterResult } from "../hooks";
import { judgedAt, printerLoad } from "../types";

interface DeviceModalProps {
  station: StationOut;
  register: UseDeviceRegisterResult;
  onRevoke: (stationId: number) => void;
  onClose: () => void;
}

/**
 * One joined device: its name, what it reports of itself, the printers an
 * admin declared on it, and ending it.
 *
 * **What it reports is the device's own word**, shown as evidence and read by
 * no rule. A Lectern prints nothing, so it is offered no printer.
 */
export default function DeviceModal({
  station,
  register,
  onRevoke,
  onClose,
}: DeviceModalProps) {
  const { t } = useTranslation();
  return (
    <Modal title={station.label} onClose={onClose}>
      <div className="space-y-4">
        {register.error != null && (
          <ErrorState
            error={register.error}
            fallback={t("settings.devicesWriteFailed")}
          />
        )}
        <RenameForm
          // A rename answered with a new label starts the field from it.
          key={station.label}
          label={station.label}
          onRename={(label) => register.rename(station.id, label)}
          isWorking={register.isWorking}
        />
        <Reported station={station} />
        {station.kind === StationKind.station && (
          <Printers station={station} register={register} />
        )}
        <Button
          size="sm"
          variant="danger"
          onClick={() => {
            onRevoke(station.id);
            onClose();
          }}
        >
          {t("settings.stationsRevoke")}
        </Button>
      </div>
    </Modal>
  );
}

/** The device's name, as the admin types a new one. */
function RenameForm({
  label,
  onRename,
  isWorking,
}: {
  label: string;
  onRename: (label: string) => void;
  isWorking: boolean;
}) {
  const { t } = useTranslation();
  const [typed, setTyped] = useState(label);
  const name = typed.trim();
  const rename = (event: FormEvent) => {
    event.preventDefault();
    if (name !== "" && name !== label) onRename(name);
  };
  return (
    <form onSubmit={rename} className="flex flex-wrap gap-2">
      <label htmlFor="device-name" className="sr-only">
        {t("settings.devicesName")}
      </label>
      <input
        id="device-name"
        type="text"
        className="field flex-1"
        autoComplete="off"
        // `StationRename`'s cap, restated so the browser stops the typing.
        maxLength={60}
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
      />
      <Button
        type="submit"
        size="sm"
        disabled={name === "" || name === label || isWorking}
      >
        {t("settings.devicesRename")}
      </Button>
    </form>
  );
}

/** What the device last said of itself, or that it has said nothing yet. */
function Reported({ station }: { station: StationOut }) {
  const { t, locale } = useTranslation();
  const ago = (iso: string) => timeAgo(iso, judgedAt(station), locale);
  return (
    <section className="space-y-1">
      <h3 className="text-sm font-medium text-paper-900 dark:text-paper-100">
        {t("settings.devicesReported")}
      </h3>
      {station.reported_at === null ? (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("settings.devicesReportedNever")}
        </p>
      ) : (
        <ul className="text-xs text-paper-600 dark:text-paper-400">
          <li>
            {t("settings.devicesReportedAt", { ago: ago(station.reported_at) })}
          </li>
          <li>{browserLine(station.reported_browser, t)}</li>
          <li>{camerasLine(station.reported_cameras, t)}</li>
          <li>{usbLine(station.reported_usb_printers, t)}</li>
          <li>
            {station.wedge_seen_at === null
              ? t("settings.devicesWedgeNever")
              : t("settings.devicesWedge", { ago: ago(station.wedge_seen_at) })}
          </li>
        </ul>
      )}
    </section>
  );
}

function browserLine(browser: string | null, t: Translate): string {
  return browser === null
    ? t("settings.devicesBrowserUnknown")
    : t("settings.devicesBrowser", { browser });
}

/** Null is a browser that would not say, which is not a device without a camera. */
function camerasLine(cameras: number | null, t: Translate): string {
  return cameras === null
    ? t("settings.devicesCamerasUnknown")
    : t("settings.devicesCameras", { count: String(cameras) });
}

/**
 * The USB printers as the browser found them: each by its product name where
 * it carries one, and always by its vendor and product ids, which tell two
 * printers of one name apart. Null is a browser without WebUSB, which is not a
 * station without a printer.
 */
function usbLine(printers: UsbPrinter[] | null, t: Translate): string {
  if (printers === null) return t("settings.devicesUsbUnknown");
  if (printers.length === 0) return t("settings.devicesUsbNone");
  const named = printers.map(({ vendor_id, product_id, name }) => {
    const ids = `${usbId(vendor_id)}:${usbId(product_id)}`;
    return name == null ? ids : `${name} (${ids})`;
  });
  return t("settings.devicesUsb", { printers: named.join(", ") });
}

/** A USB id as `lsusb` and the USB ID repository write it: four hex digits. */
function usbId(id: number): string {
  return id.toString(16).padStart(4, "0");
}

/** The printers declared on a station, removing one, and declaring another. */
function Printers({
  station,
  register,
}: {
  station: StationOut;
  register: UseDeviceRegisterResult;
}) {
  const { t } = useTranslation();
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-medium text-paper-900 dark:text-paper-100">
        {t("settings.devicesPrinters")}
      </h3>
      {station.printers.length === 0 && (
        <p className="text-xs text-paper-600 dark:text-paper-400">
          {t("settings.devicesPrintersNone")}
        </p>
      )}
      <ul className="space-y-1">
        {station.printers.map((printer) => (
          <li
            key={printer.id}
            className="flex items-center justify-between gap-2 text-sm"
          >
            <span>
              {t("settings.devicesPrinterChip", {
                name: printer.name,
                load: printerLoad(printer),
              })}
            </span>
            <Button
              size="sm"
              variant="ghost"
              disabled={register.isWorking}
              aria-label={t("settings.devicesRemoveFor", {
                name: printer.name,
              })}
              onClick={() => register.removePrinter(station.id, printer.id)}
            >
              {t("settings.devicesRemove")}
            </Button>
          </li>
        ))}
      </ul>
      <DeclareForm
        // A declared printer answered on the list starts the form afresh; a
        // refused one keeps what was typed, so it can be corrected.
        key={station.printers.length}
        stocks={register.stocks}
        onDeclare={(printer) => register.declarePrinter(station.id, printer)}
        isWorking={register.isWorking}
      />
    </section>
  );
}

/** A choice of load spelled as one option value: `paper:a4`, or `stock:` and a stock's name. */
function loaded(choice: string): Pick<PrinterIn, "paper" | "stock"> {
  const [kind, ...rest] = choice.split(":");
  const value = rest.join(":");
  return kind === "paper" ? { paper: value as PaperSize } : { stock: value };
}

/** A new printer's name and what it is loaded with: a paper size or a label stock. */
function DeclareForm({
  stocks,
  onDeclare,
  isWorking,
}: {
  stocks: LabelStockOut[];
  onDeclare: (printer: PrinterIn) => void;
  isWorking: boolean;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [load, setLoad] = useState(`paper:${PaperSize.a4}`);
  const typed = name.trim();
  const declare = (event: FormEvent) => {
    event.preventDefault();
    if (typed === "") return;
    onDeclare({ name: typed, ...loaded(load) });
  };
  return (
    <form onSubmit={declare} className="flex flex-wrap gap-2">
      <label htmlFor="printer-name" className="sr-only">
        {t("settings.devicesPrinterName")}
      </label>
      <input
        id="printer-name"
        type="text"
        className="field flex-1"
        autoComplete="off"
        // `PrinterIn`'s cap, restated so the browser stops the typing.
        maxLength={60}
        value={name}
        onChange={(event) => setName(event.target.value)}
        placeholder={t("settings.devicesPrinterName")}
      />
      <label htmlFor="printer-load" className="sr-only">
        {t("settings.devicesPrinterLoad")}
      </label>
      <select
        id="printer-load"
        className="field flex-1"
        value={load}
        onChange={(event) => setLoad(event.target.value)}
      >
        {Object.values(PaperSize).map((size) => (
          <option key={size} value={`paper:${size}`}>
            {t("settings.devicesPaper", { size: size.toUpperCase() })}
          </option>
        ))}
        {stocks.map((stock) => (
          <option key={stock.name} value={`stock:${stock.name}`}>
            {stock.name}
          </option>
        ))}
      </select>
      <Button type="submit" size="sm" disabled={typed === "" || isWorking}>
        {t("settings.devicesDeclare")}
      </Button>
    </form>
  );
}
