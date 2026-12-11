/**
 * Tests for src/pages/StationPage/hooks.ts: spending the code in the address,
 * once, and what each refusal reads as; leaving; and the station reporting
 * itself.
 */

import { act, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { UserOut } from "../../../src/api/generated/model";
import {
  useJoinStation,
  useLeave,
  useStationReport,
} from "../../../src/pages/StationPage/hooks";
import { stationPreference } from "../../../src/lib/station";
import { installWebUsb, usbDevice } from "../../doubles/webUsb";
import { makeUser } from "../../factories";
import { mockApi, renderHookWithProviders, type MockApi } from "../../utils";

let api: MockApi;
const REAL_HASH = window.location.hash;

beforeEach(() => {
  api = mockApi();
  vi.spyOn(window.history, "replaceState").mockImplementation(() => {});
});

afterEach(() => {
  window.location.hash = REAL_HASH;
});

function arriveWith(hash: string) {
  window.location.hash = hash;
}

describe("joining a station", () => {
  it("spends the code once, keeps the name and signs the station in", async () => {
    const user = makeUser({ username: "kim" });
    api.on(
      "/api/stations/redeem",
      {
        body: { access_token: "t", token_type: "bearer", user, label: "Shelf" },
      },
      "POST",
    );
    arriveWith("#s3cret");
    const onSignIn = vi.fn<(user: UserOut, token: string) => void>();

    const { result } = renderHookWithProviders(() => useJoinStation(onSignIn));

    await waitFor(() => expect(result.current.state).toBe("joined"));
    expect(onSignIn).toHaveBeenCalledWith(user, "t");
    expect(stationPreference.read()).toBe("Shelf");
    const redeems = api.calls.filter((call) => call.url.includes("redeem"));
    expect(redeems.map((call) => call.body)).toEqual([{ secret: "s3cret" }]);
  });

  it("drops the secret from the address before asking", async () => {
    api.on("/api/stations/redeem", { status: 403, body: { detail: "no" } });
    arriveWith("#s3cret");

    renderHookWithProviders(() => useJoinStation(vi.fn()));

    await waitFor(() => expect(window.history.replaceState).toHaveBeenCalled());
    const address = vi.mocked(window.history.replaceState).mock.calls[0]?.[2];
    expect(String(address)).not.toContain("s3cret");
  });

  it("reads a refused code as refused, and keeps no marker", async () => {
    api.on("/api/stations/redeem", { status: 403, body: { detail: "no" } });
    arriveWith("#s3cret");

    const { result } = renderHookWithProviders(() => useJoinStation(vi.fn()));

    await waitFor(() => expect(result.current.state).toBe("refused"));
    expect(stationPreference.read()).toBeNull();
  });

  it("reads a 409 as the library not being served over HTTPS", async () => {
    api.on("/api/stations/redeem", { status: 409, body: { detail: "https" } });
    arriveWith("#s3cret");

    const { result } = renderHookWithProviders(() => useJoinStation(vi.fn()));

    await waitFor(() => expect(result.current.state).toBe("notHttps"));
  });

  it("reads a 409 naming proxy sign in as that, not as HTTPS", async () => {
    api.on("/api/stations/redeem", {
      status: 409,
      body: { detail: { message: "proxy", code: "station_under_proxy" } },
    });
    arriveWith("#s3cret");

    const { result } = renderHookWithProviders(() => useJoinStation(vi.fn()));

    await waitFor(() => expect(result.current.state).toBe("underProxy"));
  });

  it("asks nothing when the address carries no code", () => {
    arriveWith("");

    const { result } = renderHookWithProviders(() => useJoinStation(vi.fn()));

    expect(result.current.state).toBe("noCode");
    expect(api.calls).toEqual([]);
  });
});

describe("leaving a station", () => {
  it("ends the session through its owner and forgets the marker", async () => {
    api.on("/api/stations/leave", { status: 204 }, "POST");
    stationPreference.write("Shelf");
    const onLeft = vi.fn<() => void>();

    const { result } = renderHookWithProviders(() => useLeave(onLeft));
    act(() => result.current.leave());

    await waitFor(() => expect(onLeft).toHaveBeenCalledOnce());
    expect(stationPreference.read()).toBeNull();
  });

  it("keeps the session and the marker when leaving fails", async () => {
    api.on("/api/stations/leave", { status: 409, body: { detail: "no" } });
    stationPreference.write("Shelf");
    const onLeft = vi.fn<() => void>();

    const { result } = renderHookWithProviders(() => useLeave(onLeft));
    act(() => result.current.leave());

    await waitFor(() => expect(result.current.error).not.toBeNull());
    expect(onLeft).not.toHaveBeenCalled();
    expect(stationPreference.read()).toBe("Shelf");
  });
});

/** The bodies of every report sent so far. */
const reports = () =>
  api.calls
    .filter((call) => call.url.endsWith("/api/stations/report"))
    .map((call) => call.body);

/** A code typed as a wedge types it: every key at once, then Enter. */
function wedgeTypes() {
  for (const key of ["9", "7", "8", "3", "1", "Enter"])
    fireEvent.keyDown(window, { key });
}

describe("a station reporting itself", () => {
  beforeEach(() => {
    api.on("/api/stations/report", { status: 204 }, "POST");
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("reports once on load, saying no wedge input yet", async () => {
    renderHookWithProviders(() => useStationReport());
    await vi.advanceTimersByTimeAsync(0);

    expect(reports()).toEqual([
      { browser: null, cameras: null, usb_printers: null, wedge_input: false },
    ]);
  });

  it("reports wedge input no sooner than a minute after the last report", async () => {
    renderHookWithProviders(() => useStationReport());
    await vi.advanceTimersByTimeAsync(0);
    wedgeTypes();
    await vi.advanceTimersByTimeAsync(59_000);
    expect(reports()).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(1_000);
    expect(reports()[1]).toEqual(
      expect.objectContaining({ wedge_input: true }),
    );
  });

  it("sends one report for a minute of wedge input, however many codes", async () => {
    renderHookWithProviders(() => useStationReport());
    await vi.advanceTimersByTimeAsync(0);
    wedgeTypes();
    wedgeTypes();
    wedgeTypes();
    await vi.advanceTimersByTimeAsync(60_000);

    expect(reports()).toHaveLength(2);
  });

  it("does not take a person typing at a hand's pace for a wedge", async () => {
    renderHookWithProviders(() => useStationReport());
    await vi.advanceTimersByTimeAsync(0);
    // The keys only read the clock, so the synchronous advance spaces them.
    for (const key of ["9", "7", "8", "3", "1", "Enter"]) {
      fireEvent.keyDown(window, { key });
      vi.advanceTimersByTime(200);
    }
    await vi.advanceTimersByTimeAsync(60_000);

    expect(reports()).toHaveLength(1);
  });
});

describe("a station finding a USB printer", () => {
  const PRINTER = usbDevice(0x07, "TM-T88V");

  beforeEach(() => {
    api.on("/api/stations/report", { status: 204 }, "POST");
  });

  it("reports a granted printer and not a granted device of another class", async () => {
    installWebUsb([PRINTER, usbDevice(0x03, "Keyboard", { productId: 7 })]);
    renderHookWithProviders(() => useStationReport());

    await waitFor(() => expect(reports()).toHaveLength(1));
    expect(reports()[0]).toEqual(
      expect.objectContaining({
        usb_printers: [
          { vendor_id: 0x04b8, product_id: 0x0202, name: "TM-T88V" },
        ],
      }),
    );
  });

  it("asks the chooser for printers alone and reports the one picked at once", async () => {
    const chooser = installWebUsb([], PRINTER);
    const { result } = renderHookWithProviders(() => useStationReport());
    await waitFor(() => expect(reports()).toHaveLength(1));

    act(() => result.current.findUsbPrinter?.());

    expect(chooser).toHaveBeenCalledWith({ filters: [{ classCode: 0x07 }] });
    await waitFor(() => expect(reports()).toHaveLength(2));
    expect(reports()[1]).toEqual(
      expect.objectContaining({
        usb_printers: [
          { vendor_id: 0x04b8, product_id: 0x0202, name: "TM-T88V" },
        ],
      }),
    );
  });

  describe("on a fake clock", () => {
    beforeEach(() => {
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it("reports nothing more when the chooser closes with nothing picked", async () => {
      const chooser = installWebUsb([]);
      const { result } = renderHookWithProviders(() => useStationReport());
      await vi.advanceTimersByTimeAsync(0);
      expect(reports()).toHaveLength(1);

      act(() => result.current.findUsbPrinter?.());
      await vi.advanceTimersByTimeAsync(0);
      expect(chooser).toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(60_000);

      expect(reports()).toHaveLength(1);
    });

    it("does not send a second report a minute later for wedge input a pick already reported", async () => {
      installWebUsb([], PRINTER);
      const { result } = renderHookWithProviders(() => useStationReport());
      await vi.advanceTimersByTimeAsync(0);
      wedgeTypes();

      act(() => result.current.findUsbPrinter?.());
      await vi.advanceTimersByTimeAsync(0);
      expect(reports()).toHaveLength(2);
      await vi.advanceTimersByTimeAsync(60_000);

      expect(reports()).toHaveLength(2);
    });
  });

  it("offers no search where the browser has no WebUSB", () => {
    const { result } = renderHookWithProviders(() => useStationReport());

    expect(result.current.findUsbPrinter).toBeNull();
  });
});
