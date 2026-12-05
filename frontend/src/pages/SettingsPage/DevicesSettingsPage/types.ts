/** Pure helpers the Devices route's components share. */

import type { PrinterOut, StationOut } from "../../../api/generated/model";

/**
 * What a declared printer is loaded with, as a chip names it: a paper size,
 * which reads the same in every language, or a label stock by its own name.
 * The server holds exactly one of the two.
 */
export function printerLoad(printer: PrinterOut): string {
  return printer.paper?.toUpperCase() ?? printer.stock ?? "";
}

/**
 * The instant a device's times are read against: the server's clock as it
 * judged the row. So "last seen" moves on with every answer of the list, and
 * neither when the page first drew nor this computer's clock decides it.
 */
export function judgedAt(station: StationOut): number {
  return new Date(station.judged_at).getTime();
}
