/** Tests for src/lib/station.ts: the station marker, the enrolment address, and what a station reports. */

import { describe, expect, it } from "vitest";

import {
  browserBrand,
  enrolmentAddress,
  enrolmentSecret,
  keyRun,
  NO_KEYS,
  stationPreference,
  type KeyRun,
  usbPrinters,
} from "../../src/lib/station";
import { usbDevice } from "../doubles/webUsb";

describe("the enrolment address", () => {
  it("carries the secret in the fragment, which a browser never sends", () => {
    const address = new URL(enrolmentAddress("https://lib.example", "s3cret"));
    expect(address.pathname).toBe("/enrol");
    expect(address.hash).toBe("#s3cret");
    expect(address.search).toBe("");
  });

  it("reads the secret back out of the fragment", () => {
    expect(enrolmentSecret("#s3cret")).toBe("s3cret");
  });

  it("reads an empty fragment as no code", () => {
    expect(enrolmentSecret("")).toBeNull();
    expect(enrolmentSecret("#")).toBeNull();
  });
});

describe("the station marker", () => {
  it("is absent on a browser that never joined", () => {
    expect(stationPreference.read()).toBeNull();
  });

  it("keeps the station's name until it is cleared", () => {
    stationPreference.write("Shelf phone");
    expect(stationPreference.read()).toBe("Shelf phone");
    stationPreference.write(null);
    expect(stationPreference.read()).toBeNull();
  });
});

describe("the browser a station reports", () => {
  it("names the product rather than its engine or the decoy brand", () => {
    expect(
      browserBrand([
        { brand: "Not)A;Brand", version: "99" },
        { brand: "Chromium", version: "142" },
        { brand: "Google Chrome", version: "142" },
      ]),
    ).toBe("Google Chrome 142");
  });

  it("names Chromium where it is the only brand", () => {
    expect(browserBrand([{ brand: "Chromium", version: "142" }])).toBe(
      "Chromium 142",
    );
  });

  it("names nothing where the browser offers no brands", () => {
    expect(browserBrand(undefined)).toBeNull();
  });
});

/** The run after each key in `keys`, typed `gap` milliseconds apart. */
function typed(keys: string[], gap: number): KeyRun {
  return keys.reduce(
    (run, key, index) => keyRun(run, key, 1000 + index * gap),
    NO_KEYS,
  );
}

describe("wedge input", () => {
  const CODE = ["9", "7", "8", "3", "1", "Enter"];

  it("is seen when a code arrives faster than a hand types it, ended by Enter", () => {
    expect(typed(CODE, 10).wedge).toBe(true);
  });

  it("is not seen when the same code is typed at a hand's pace", () => {
    expect(typed(CODE, 150).wedge).toBe(false);
  });

  it("is not seen for Enter after too few keys", () => {
    expect(typed(["1", "2", "Enter"], 10).wedge).toBe(false);
  });

  it("lets Shift pass without breaking the run", () => {
    expect(typed(["A", "Shift", "B", "C", "D", "Enter"], 10).wedge).toBe(true);
  });
});

describe("the USB printers a station reports", () => {
  it("reports a device whose interface is of the printer class", () => {
    expect(usbPrinters([usbDevice(0x07, "TM-T88V")])).toEqual([
      { vendor_id: 0x04b8, product_id: 0x0202, name: "TM-T88V" },
    ]);
  });

  it("reports a device of the printer class on the device itself", () => {
    const printer = usbDevice(0xff, "ZD421", { deviceClass: 0x07 });
    expect(usbPrinters([printer])).toHaveLength(1);
  });

  it("does not report a device of another class", () => {
    expect(usbPrinters([usbDevice(0x03, "Keyboard")])).toEqual([]);
  });

  it("reports a printer that carries no name as having none", () => {
    expect(usbPrinters([usbDevice(0x07)])[0]?.name).toBeNull();
  });

  it("reports no more printers than the server keeps", () => {
    const printers = Array.from({ length: 9 }, (_, n) =>
      usbDevice(0x07, "P", { productId: n }),
    );
    expect(usbPrinters(printers).map((p) => p.product_id)).toEqual([
      0, 1, 2, 3, 4, 5, 6, 7,
    ]);
  });

  it("replaces a lone surrogate in a name, which the server could not store", () => {
    expect(usbPrinters([usbDevice(0x07, "\uD800x")])[0]?.name).toBe("�x");
  });

  it("cuts a long name to the server's bound without splitting a character", () => {
    // Two printer glyphs, each two UTF-16 units: one fits, and whole.
    const name = `${"x".repeat(79)}\u{1F5A8}\u{1F5A8}`;
    expect(usbPrinters([usbDevice(0x07, name)])[0]?.name).toBe(
      `${"x".repeat(79)}\u{1F5A8}`,
    );
  });
});
