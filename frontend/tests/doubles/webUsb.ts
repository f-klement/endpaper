/**
 * A stand-in for WebUSB, which only Chromium offers and no test environment has.
 *
 * Installed on `navigator.usb` with `Object.defineProperty`, which no vitest
 * restore undoes, so `tests/setup.ts` takes it off after every test, as it
 * does the camera (`camera.ts` has why a file must not leave one behind).
 */
import { vi } from "vitest";

import type { UsbDeviceLike } from "../../src/lib/station";

/**
 * A USB device with one interface of `interfaceClass`, its device class 0 as
 * most printers' is, unless `deviceClass` says otherwise.
 */
export function usbDevice(
  interfaceClass: number,
  productName?: string,
  { vendorId = 0x04b8, productId = 0x0202, deviceClass = 0 } = {},
): UsbDeviceLike {
  return {
    vendorId,
    productId,
    productName,
    deviceClass,
    configurations: [{ interfaces: [{ alternates: [{ interfaceClass }] }] }],
  };
}

/**
 * Install WebUSB holding `granted`. Its chooser grants `picked`, or refuses
 * as closing it with nothing picked does. Returns the chooser's spy.
 */
export function installWebUsb(
  granted: UsbDeviceLike[],
  picked?: UsbDeviceLike,
) {
  const requestDevice = vi.fn<() => Promise<UsbDeviceLike>>(async () => {
    if (picked === undefined)
      throw new DOMException("No device selected.", "NotFoundError");
    granted.push(picked);
    return picked;
  });
  Object.defineProperty(navigator, "usb", {
    configurable: true,
    value: { getDevices: async () => [...granted], requestDevice },
  });
  return requestDevice;
}
