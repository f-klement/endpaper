/** Pure helpers the Devices route's components share. */

import {
  PaperSize,
  type PrinterOut,
  type StationOut,
} from "../../../api/generated/model";

/** Each paper by the name it reads by in every language: a sheet size, or a roll's width. */
export const PAPER_NAMES: Record<PaperSize, string> = {
  [PaperSize.a4]: "A4",
  [PaperSize.a5]: "A5",
  [PaperSize.roll_80]: "80 mm",
  [PaperSize.roll_58]: "58 mm",
};

/**
 * What a declared printer is loaded with, as a chip names it: a paper size,
 * which reads the same in every language, or a label stock by its own name.
 * The server holds exactly one of the two.
 */
export function printerLoad(printer: PrinterOut): string {
  return printer.paper ? PAPER_NAMES[printer.paper] : (printer.stock ?? "");
}

/**
 * The instant a device's times are read against: the server's clock as it
 * judged the row. So "last seen" moves on with every answer of the list, and
 * neither when the page first drew nor this computer's clock decides it.
 */
export function judgedAt(station: StationOut): number {
  return new Date(station.judged_at).getTime();
}
