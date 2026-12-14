/**
 * Tests for src/pages/SettingsPage/DevicesSettingsPage/hooks.ts: when a
 * station's code leaves the screen; a device that asked for an admin, found
 * and approved by its code; the register's writes over a joined device; and
 * the print roles, asked again whenever a printer under them changes.
 *
 * The code is hidden by a rule of this module's own, so it is pinned here;
 * the page test drives the rest through the screen.
 */

import { act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getListStationsQueryKey } from "../../../../src/api/generated/endpoints/stations/stations";
import { ApiError } from "../../../../src/api/mutator";
import {
  useDeviceRegister,
  usePrintRoles,
  useStations,
  useWaitingDevice,
} from "../../../../src/pages/SettingsPage/DevicesSettingsPage/hooks";
import { mockApi, renderHookWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

beforeEach(() => {
  api = mockApi();
  // Only the clock the code's expiry is judged by; promises and timers stay real.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-09T12:00:00Z"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("showing a station's code", () => {
  const pending = {
    id: 3,
    kind: "station",
    label: "Desk two",
    state: "pending",
    member: "kim",
    enrolled_by: "admin",
    created_at: "2026-10-09T12:00:00Z",
    enrolled_at: null,
    expires_at: "2026-10-09T12:05:00Z",
    pass_ends_at: null,
  };
  const lectern = { ...pending, id: 4, kind: "visitor", member: null };

  function opened(row: typeof pending | typeof lectern = pending) {
    api.on("/api/users", { body: [] });
    api.on("/api/stations", { body: [] }, "GET");
    api.on(
      "/api/stations",
      { status: 201, body: { station: row, secret: "s3cret" } },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useStations(true));
    return result;
  }

  it("shows the code with its secret in the fragment of the address", async () => {
    const result = opened();
    act(() =>
      result.current.open({ kind: "station", userId: 7, label: "Desk two" }),
    );
    api.on("/api/stations", { body: [pending] }, "GET");

    await waitFor(() => expect(result.current.code).not.toBeNull());
    expect(result.current.code?.address).toMatch(/\/enrol#s3cret$/);
  });

  it("drops the code once the list says the station joined", async () => {
    // The poll's interval is faked as well, and moved on by hand, so the
    // list is asked again without waiting out a real poll. `vi.waitFor` keeps
    // real timers of its own, where testing library's would poll on the fake.
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-10-09T12:00:00Z"));
    const result = opened();
    act(() =>
      result.current.open({ kind: "station", userId: 7, label: "Desk two" }),
    );
    api.on("/api/stations", { body: [pending] }, "GET");
    await vi.waitFor(() => expect(result.current.code).not.toBeNull());

    api.on(
      "/api/stations",
      { body: [{ ...pending, state: "enrolled", expires_at: null }] },
      "GET",
    );
    // Past the two second poll a showing code asks at, well short of the
    // minute's slow one: a code that waited out the slow poll would sit on
    // screen a minute after its station joined.
    await act(() => vi.advanceTimersByTimeAsync(2_500));

    await vi.waitFor(() => expect(result.current.code).toBeNull());
  });

  it("points a Lectern's code at its own screen and names no member", async () => {
    const result = opened(lectern);
    act(() => result.current.open({ kind: "visitor", label: "Desk two" }));
    api.on("/api/stations", { body: [lectern] }, "GET");

    await waitFor(() => expect(result.current.code).not.toBeNull());
    expect(result.current.code?.address).toMatch(/\/visit\/enrol#s3cret$/);
    expect(api.lastCall("/api/stations", "POST")?.body).toEqual({
      kind: "visitor",
      label: "Desk two",
    });
  });
});

async function found() {
  const rendered = renderHookWithProviders(() => useWaitingDevice());
  act(() => rendered.result.current.find("abcd-2345"));
  await waitFor(() => expect(rendered.result.current.found).not.toBeNull());
  return rendered;
}

describe("the register left open", () => {
  it("asks the list again each minute with no code showing", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-10-09T12:00:00Z"));
    api.on("/api/users", { body: [] });
    api.on("/api/stations", { body: [] }, "GET");
    const listed = () =>
      api.calls.filter((call) => call.url.endsWith("/api/stations")).length;
    renderHookWithProviders(() => useStations(true));
    await waitFor(() => expect(listed()).toBe(1));

    act(() => void vi.advanceTimersByTime(60_000));

    await waitFor(() => expect(listed()).toBe(2));
  });
});

describe("a device that asked for an admin", () => {
  const WAITING = {
    label: "Reading room",
    kind: "visitor",
    address: "192.0.2.7",
    created_at: "2026-10-09T12:00:00Z",
    expires_at: "2026-10-09T12:10:00Z",
  };
  const JOINED = {
    id: 9,
    kind: "station",
    label: "Reading room",
    state: "pending",
    member: "kim",
    enrolled_by: "admin",
    created_at: "2026-10-09T12:01:00Z",
    enrolled_at: null,
    expires_at: "2026-10-09T12:10:00Z",
    pass_ends_at: null,
  };

  beforeEach(() => {
    api.on("/api/devices/waiting", { body: WAITING }, "POST");
    api.on("/api/devices/approve", { body: JOINED }, "POST");
  });

  it("shows the device the code names, as the admin typed the code", async () => {
    const { result } = await found();
    expect(api.lastCall("/api/devices/waiting", "POST")?.body).toEqual({
      code: "abcd-2345",
    });
    expect(result.current.found).toEqual({
      code: "abcd-2345",
      device: WAITING,
    });
  });

  it("approves by the code found, with the admin's kind and member", async () => {
    const { result } = await found();
    act(() => result.current.approve({ kind: "station", userId: 7 }));
    await waitFor(() => expect(result.current.approved).toBe("Reading room"));
    expect(api.lastCall("/api/devices/approve", "POST")?.body).toEqual({
      code: "abcd-2345",
      kind: "station",
      user_id: 7,
    });
    expect(result.current.found).toBeNull();
  });

  it("names no member when the admin joins it as a Lectern", async () => {
    const { result } = await found();
    act(() => result.current.approve({ kind: "visitor" }));
    await waitFor(() => expect(result.current.approved).not.toBeNull());
    expect(api.lastCall("/api/devices/approve", "POST")?.body).toEqual({
      code: "abcd-2345",
      kind: "visitor",
    });
  });

  it("asks the station list again once a device is joined", async () => {
    const { result, queryClient } = await found();
    const invalidated = vi.spyOn(queryClient, "invalidateQueries");
    act(() => result.current.approve({ kind: "visitor" }));
    await waitFor(() =>
      expect(invalidated).toHaveBeenCalledWith({
        queryKey: getListStationsQueryKey(),
      }),
    );
  });

  it("finds nothing for a wrong code, and carries the server's refusal", async () => {
    api.on(
      "/api/devices/waiting",
      { status: 404, body: { detail: "No device is waiting with that code." } },
      "POST",
    );
    const { result } = renderHookWithProviders(() => useWaitingDevice());
    act(() => result.current.find("WRONG000"));
    await waitFor(() => expect(result.current.error).toBeInstanceOf(ApiError));
    expect((result.current.error as ApiError).status).toBe(404);
    expect(result.current.found).toBeNull();
  });

  it("approves nothing before a device is found", async () => {
    const { result } = renderHookWithProviders(() => useWaitingDevice());
    act(() => result.current.approve({ kind: "visitor" }));
    expect(api.lastCall("/api/devices/approve")).toBeUndefined();
  });

  it("puts a found device down without approving it", async () => {
    const { result } = await found();
    act(() => result.current.cancel());
    expect(result.current.found).toBeNull();
    expect(api.lastCall("/api/devices/approve")).toBeUndefined();
  });
});

function registering() {
  api.on("/api/labels/stocks", { body: [] });
  api.on("/api/stations", { body: [] }, "GET");
  return renderHookWithProviders(() => ({
    register: useDeviceRegister(true),
    stations: useStations(true),
  }));
}

function refusedRename() {
  api.on(
    "/api/stations/3",
    { status: 409, body: { detail: "Refused." } },
    "PATCH",
  );
  const rendered = registering();
  act(() => rendered.result.current.register.rename(3, "Back office"));
  return rendered;
}

describe("the register's writes", () => {
  beforeEach(() => {
    api.on("/api/users", { body: [] });
  });

  it("renames a device and asks the list again", async () => {
    api.on("/api/stations/3", { body: {} }, "PATCH");
    const { result } = registering();
    const listed = () =>
      api.calls.filter(
        (call) => call.method === "GET" && call.url.endsWith("/api/stations"),
      ).length;
    await waitFor(() => expect(listed()).toBe(1));

    act(() => result.current.register.rename(3, "Back office"));

    await waitFor(() => expect(listed()).toBe(2));
    expect(api.lastCall("/api/stations/3", "PATCH")?.body).toEqual({
      label: "Back office",
    });
  });

  it("declares a printer on the station named", async () => {
    api.on("/api/stations/3/printers", { status: 201, body: {} }, "POST");
    const { result } = registering();

    act(() =>
      result.current.register.declarePrinter(3, {
        name: "Desk laser",
        paper: "a4",
      }),
    );

    await waitFor(() =>
      expect(api.lastCall("/api/stations/3/printers", "POST")?.body).toEqual({
        name: "Desk laser",
        paper: "a4",
      }),
    );
  });

  it("removes the printer named from its station", async () => {
    api.on("/api/stations/3/printers/9", { status: 204 }, "DELETE");
    const { result } = registering();

    act(() => result.current.register.removePrinter(3, 9));

    await waitFor(() =>
      expect(
        api.lastCall("/api/stations/3/printers/9", "DELETE"),
      ).toBeDefined(),
    );
  });

  it("says a refused write as the server said it", async () => {
    api.on(
      "/api/stations/3/printers",
      { status: 409, body: { detail: "A Lectern prints nothing." } },
      "POST",
    );
    const { result } = registering();

    act(() =>
      result.current.register.declarePrinter(3, { name: "x", paper: "a4" }),
    );

    await waitFor(() =>
      expect(result.current.register.error).toBeInstanceOf(ApiError),
    );
    expect((result.current.register.error as ApiError).status).toBe(409);
  });

  it("forgets a failed write once another write starts", async () => {
    api.on("/api/stations/3/printers", { status: 201, body: {} }, "POST");
    const { result } = refusedRename();
    await waitFor(() => expect(result.current.register.error).not.toBeNull());

    act(() =>
      result.current.register.declarePrinter(3, { name: "x", paper: "a4" }),
    );

    await waitFor(() =>
      expect(api.lastCall("/api/stations/3/printers", "POST")).toBeDefined(),
    );
    expect(result.current.register.error).toBeNull();
  });

  it("forgets a failed write when cleared, as another device's modal opens", async () => {
    const { result } = refusedRename();
    await waitFor(() => expect(result.current.register.error).not.toBeNull());

    act(() => result.current.register.clear());

    await waitFor(() => expect(result.current.register.error).toBeNull());
  });
});

describe("the print roles", () => {
  const ROLES = "/api/print/roles";
  const rolesAsked = () =>
    api.calls.filter(
      (call) => call.method === "GET" && call.url.endsWith(ROLES),
    ).length;

  function holding() {
    api.on("/api/users", { body: [] });
    api.on("/api/labels/stocks", { body: [] });
    api.on("/api/stations", { body: [] }, "GET");
    api.on(ROLES, { body: [] }, "GET");
    return renderHookWithProviders(() => ({
      register: useDeviceRegister(true),
      roles: usePrintRoles(true),
    }));
  }

  it("asks the roles again once a printer is removed, since it may have held one", async () => {
    api.on("/api/stations/3/printers/9", { status: 204 }, "DELETE");
    const { result } = holding();
    await waitFor(() => expect(rolesAsked()).toBe(1));

    act(() => result.current.register.removePrinter(3, 9));

    await waitFor(() => expect(rolesAsked()).toBe(2));
  });

  it("gives a role to a printer and asks the roles again", async () => {
    api.on(`${ROLES}/spine_label/holders/9`, { body: [] }, "PUT");
    const { result } = holding();
    await waitFor(() => expect(rolesAsked()).toBe(1));

    act(() => result.current.roles.hold("spine_label", 9));

    await waitFor(() => expect(rolesAsked()).toBe(2));
    expect(api.lastCall(`${ROLES}/spine_label/holders/9`, "PUT")).toBeDefined();
  });

  it("sends a role's timing and asks the roles again", async () => {
    api.on(`${ROLES}/spine_label/timing`, { body: [] }, "PUT");
    const { result } = holding();
    await waitFor(() => expect(rolesAsked()).toBe(1));

    act(() =>
      result.current.roles.setTiming("spine_label", {
        batched: true,
        sheets: 2,
      }),
    );

    await waitFor(() => expect(rolesAsked()).toBe(2));
    const sent = api.lastCall(`${ROLES}/spine_label/timing`, "PUT");
    expect(sent?.body).toEqual({ batched: true, sheets: 2 });
  });

  it("says a refused holder as the server said it", async () => {
    api.on(
      `${ROLES}/library_card/holders/9`,
      {
        status: 409,
        body: {
          detail: "Library cards print only on a station acting as an admin.",
        },
      },
      "PUT",
    );
    const { result } = holding();

    act(() => result.current.roles.hold("library_card", 9));

    await waitFor(() =>
      expect(result.current.roles.actionError).toBeInstanceOf(ApiError),
    );
    expect((result.current.roles.actionError as ApiError).message).toBe(
      "Library cards print only on a station acting as an admin.",
    );
  });
});
