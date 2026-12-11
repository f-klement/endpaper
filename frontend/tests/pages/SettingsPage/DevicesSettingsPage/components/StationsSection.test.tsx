/**
 * Tests for DevicesSettingsPage/components/StationsSection.tsx.
 *
 * The first test is the one that matters: the code is a credential for whoever
 * photographs it, so nothing is asked for until the admin has read what it
 * grants and confirmed.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type StationOut,
} from "../../../../../src/api/generated/model";
import { numericDate } from "../../../../../src/lib/date";
import { ApiError } from "../../../../../src/api/mutator";
import type {
  DeviceJoining,
  FoundDevice,
  StationAsk,
  UseDeviceRegisterResult,
  UseWaitingDeviceResult,
} from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/hooks";
import StationsSection from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/components/StationsSection";
import { makeUser } from "../../../../factories";
import { renderLocalised } from "../../../../utils";

const kim = makeUser({ id: 7, username: "kim" });

const station: StationOut = {
  id: 3,
  kind: "station",
  label: "Shelf phone",
  state: "enrolled",
  member: "kim",
  enrolled_by: "admin",
  created_at: "2026-11-20T10:00:00Z",
  enrolled_at: "2026-11-20T10:01:00Z",
  expires_at: null,
  pass_ends_at: "2026-12-20T10:01:00Z",
  last_seen_at: null,
  online: false,
  judged_at: "2026-11-20T12:00:00Z",
  printers: [],
  reported_at: null,
  reported_browser: null,
  reported_cameras: null,
  reported_usb_printers: null,
  wedge_seen_at: null,
};

const lectern: StationOut = {
  ...station,
  id: 4,
  kind: "visitor",
  label: "Reading room",
  member: null,
  pass_ends_at: "2027-02-18T10:01:00Z",
};

/** The register with nothing in flight and nothing failed. */
function noRegister(): UseDeviceRegisterResult {
  return {
    stocks: [],
    rename: vi.fn<(stationId: number, label: string) => void>(),
    declarePrinter: vi.fn<UseDeviceRegisterResult["declarePrinter"]>(),
    removePrinter: vi.fn<UseDeviceRegisterResult["removePrinter"]>(),
    isWorking: false,
    error: null,
    clear: vi.fn<() => void>(),
  };
}

/** The device entry with nothing found and nothing failed. */
function noDevice(
  overrides: Partial<UseWaitingDeviceResult> = {},
): UseWaitingDeviceResult {
  return {
    found: null,
    approved: null,
    find: vi.fn<(code: string) => void>(),
    approve: vi.fn<(joining: DeviceJoining) => void>(),
    cancel: vi.fn<() => void>(),
    isWorking: false,
    error: null,
    ...overrides,
  };
}

function draw(
  overrides: Partial<React.ComponentProps<typeof StationsSection>> = {},
) {
  const props = {
    stations: [],
    members: [kim],
    isLoading: false,
    error: null,
    code: null,
    offersLecterns: false,
    onOpen: vi.fn<(asking: StationAsk) => void>(),
    onRevoke: vi.fn<(stationId: number) => void>(),
    isWorking: false,
    actionError: null,
    device: noDevice(),
    register: noRegister(),
    ...overrides,
  };
  const view = renderLocalised(<StationsSection {...props} />);
  const rerender = (next: Partial<typeof props>) =>
    view.rerender(<StationsSection {...props} {...next} />);
  return { ...props, rerender };
}

describe("StationsSection", () => {
  it("asks for no code until the admin confirms what it grants", async () => {
    const { onOpen } = draw();
    await userEvent.type(
      screen.getByPlaceholderText("Shelf phone"),
      "Desk two",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show a code" }));

    expect(onOpen).not.toHaveBeenCalled();
    expect(screen.getByText(/for the scan page only/)).toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", { name: "Show the code" }),
    );
    expect(onOpen).toHaveBeenCalledWith({
      kind: "station",
      userId: 7,
      label: "Desk two",
    });
  });

  it("asks for nothing when the confirmation is cancelled", async () => {
    const { onOpen } = draw();
    await userEvent.type(
      screen.getByPlaceholderText("Shelf phone"),
      "Desk two",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show a code" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onOpen).not.toHaveBeenCalled();
  });

  it("brings the form back as it was when the confirmation is cancelled", async () => {
    draw();
    await userEvent.type(
      screen.getByPlaceholderText("Shelf phone"),
      "Desk two",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show a code" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.getByPlaceholderText("Shelf phone")).toHaveValue("Desk two");
  });

  it("empties the form once a code was asked for", async () => {
    draw();
    await userEvent.type(
      screen.getByPlaceholderText("Shelf phone"),
      "Desk two",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show a code" }));
    await userEvent.click(
      screen.getByRole("button", { name: "Show the code" }),
    );

    expect(screen.getByPlaceholderText("Shelf phone")).toHaveValue("");
  });

  it("says when no station has joined yet", () => {
    draw();
    expect(screen.getByText("No stations yet.")).toBeInTheDocument();
  });

  it("names a failed write rather than the list", () => {
    draw({ actionError: new Error("boom") });
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("draws a showing code as a picture beside its expiry", () => {
    draw({
      code: {
        stationId: 3,
        kind: "station",
        address: "https://lib.example/enrol#s3cret",
        label: "Desk two",
        member: "kim",
        expiresAt: "2026-11-20T10:05:00Z",
        shownAt: 0,
      },
    });
    expect(
      screen.getByRole("img", { name: "Code that joins Desk two" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/works once and stops working at/),
    ).toBeInTheDocument();
  });

  it("revokes the station whose button was pressed", async () => {
    const { onRevoke } = draw({ stations: [station] });
    await userEvent.click(
      screen.getByRole("button", { name: "Revoke Shelf phone" }),
    );
    expect(onRevoke).toHaveBeenCalledWith(3);
  });

  it("tells an admin an ended station has to join again", () => {
    draw({ stations: [{ ...station, state: "ended" }] });
    expect(
      screen.getByText(/Ended by a restore or by time/),
    ).toBeInTheDocument();
  });
});

describe("StationsSection, a Lectern", () => {
  it("asks for a Lectern that names no member", async () => {
    const { onOpen } = draw({ offersLecterns: true });
    await userEvent.selectOptions(
      screen.getByLabelText("What the code joins"),
      "Lectern for visitors",
    );
    expect(screen.queryByLabelText("Acts as")).not.toBeInTheDocument();
    await userEvent.type(
      screen.getByPlaceholderText("Shelf phone"),
      "Reading room",
    );
    await userEvent.click(screen.getByRole("button", { name: "Show a code" }));
    expect(screen.getByText(/joins one computer as a Lectern/)).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: "Show the code" }),
    );

    expect(onOpen).toHaveBeenCalledWith({
      kind: "visitor",
      label: "Reading room",
    });
  });

  it("offers no Lectern outside library mode", () => {
    draw();
    expect(
      screen.queryByLabelText("What the code joins"),
    ).not.toBeInTheDocument();
  });

  it("writes a Lectern's address out beside its code", () => {
    draw({
      code: {
        stationId: 4,
        kind: "visitor",
        address: "https://lib.example/visit/enrol#s3cret",
        label: "Reading room",
        member: null,
        expiresAt: "2026-11-20T10:05:00Z",
        shownAt: 0,
      },
    });
    expect(
      screen.getByText("https://lib.example/visit/enrol#s3cret"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Open this address on the Lectern/)).toBeVisible();
  });

  it("says when a joined Lectern's pass ends, and names no member", () => {
    draw({ stations: [lectern] });
    const end = numericDate(lectern.pass_ends_at, Locale.en);
    const line = screen.getByText(new RegExp(`pass ends ${end}$`));
    expect(line).toBeVisible();
    // The row, not the page: the section's own blurb says a station acts as a member.
    expect(line.closest("li")).not.toHaveTextContent(/acts as/);
  });
});

describe("StationsSection, a device asking to join", () => {
  const asked: FoundDevice = {
    code: "ABCD2345",
    device: {
      label: "Reading room",
      kind: "visitor",
      address: "192.0.2.7",
      created_at: "2026-11-30T12:00:00Z",
      expires_at: "2026-11-30T12:10:00Z",
    },
  };
  const ida = makeUser({ id: 8, username: "ida" });

  it("finds the device by the code typed", async () => {
    const device = noDevice();
    draw({ device });
    await userEvent.type(
      screen.getByLabelText("The code the device shows"),
      " abcd-2345 ",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Find the device" }),
    );
    expect(device.find).toHaveBeenCalledWith("abcd-2345");
  });

  it("shows the name, the kind asked and the address before anything joins", () => {
    const device = noDevice({ found: asked });
    draw({ device, offersLecterns: true });
    expect(screen.getByText("Reading room")).toBeVisible();
    expect(
      screen.getByText(/Asks to be a Lectern, from 192\.0\.2\.7/),
    ).toBeVisible();
    expect(device.approve).not.toHaveBeenCalled();
  });

  it("starts from the kind the device asked for", async () => {
    const device = noDevice({ found: asked });
    draw({ device, offersLecterns: true });
    await userEvent.click(
      screen.getByRole("button", { name: "Join this device" }),
    );
    expect(device.approve).toHaveBeenCalledWith({ kind: "visitor" });
  });

  it("joins it as the kind and member the admin chose", async () => {
    const device = noDevice({ found: asked });
    draw({ device, offersLecterns: true, members: [kim, ida] });
    // The ask form draws its own pair of choices; these are the device's.
    const found = within(screen.getByRole("group", { name: "Reading room" }));
    await userEvent.selectOptions(
      found.getByLabelText("What the code joins"),
      "station",
    );
    await userEvent.selectOptions(found.getByLabelText("Acts as"), "8");
    await userEvent.click(
      screen.getByRole("button", { name: "Join this device" }),
    );
    expect(device.approve).toHaveBeenCalledWith({ kind: "station", userId: 8 });
  });

  it("joins a Lectern ask as a station acting as the first member where Lecterns are not offered", async () => {
    const device = noDevice({ found: asked });
    draw({ device, offersLecterns: false });
    await userEvent.click(
      screen.getByRole("button", { name: "Join this device" }),
    );
    expect(device.approve).toHaveBeenCalledWith({ kind: "station", userId: 7 });
  });

  it("says what the server said when the code names no device", () => {
    draw({
      device: noDevice({
        error: new ApiError("No device is waiting with that code.", 404),
      }),
    });
    expect(
      screen.getByText("No device is waiting with that code."),
    ).toBeVisible();
  });

  it("says which device was joined", () => {
    draw({ device: noDevice({ approved: "Reading room" }) });
    expect(screen.getByRole("status")).toHaveTextContent(
      "Reading room is joined.",
    );
  });
});

describe("StationsSection, the register", () => {
  it("says a joined device the server counts as online is online", () => {
    draw({ stations: [{ ...station, online: true }] });
    expect(screen.getByText("Online now")).toBeInTheDocument();
  });

  it("says how long ago an offline device was last seen, by the server's clock", () => {
    draw({
      stations: [{ ...station, last_seen_at: "2026-11-20T09:00:00Z" }],
    });
    expect(screen.getByText("Last seen 3 hours ago")).toBeInTheDocument();
  });

  it("moves last seen on with each answer of the list, not the first draw", () => {
    const seen = { ...station, last_seen_at: "2026-11-20T11:55:00Z" };
    const { rerender } = draw({ stations: [seen] });
    expect(screen.getByText("Last seen 5 minutes ago")).toBeInTheDocument();

    rerender({ stations: [{ ...seen, judged_at: "2026-11-20T13:00:00Z" }] });
    expect(screen.getByText("Last seen 1 hour ago")).toBeInTheDocument();
  });

  it("draws each declared printer as a chip naming what it holds", () => {
    draw({
      stations: [
        {
          ...station,
          printers: [
            {
              id: 1,
              name: "Desk laser",
              paper: "a4",
              stock: null,
              created_at: "2026-11-20T10:00:00Z",
            },
            {
              id: 2,
              name: "Spine printer",
              paper: null,
              stock: "Avery L7651",
              created_at: "2026-11-20T10:00:00Z",
            },
          ],
        },
      ],
    });
    expect(screen.getByText("Desk laser, A4")).toBeInTheDocument();
    expect(screen.getByText("Spine printer, Avery L7651")).toBeInTheDocument();
  });

  it("opens a joined device's modal from its name", async () => {
    draw({ stations: [station] });
    await userEvent.click(screen.getByRole("button", { name: "Shelf phone" }));
    expect(
      screen.getByRole("dialog", { name: "Shelf phone" }),
    ).toBeInTheDocument();
  });

  it("forgets the last device's failed write as a modal opens", async () => {
    const { register } = draw({ stations: [station] });
    await userEvent.click(screen.getByRole("button", { name: "Shelf phone" }));
    expect(register.clear).toHaveBeenCalled();
  });

  it("offers no modal for a device still waiting for its code", () => {
    draw({ stations: [{ ...station, state: "pending" }] });
    expect(
      screen.queryByRole("button", { name: "Shelf phone" }),
    ).not.toBeInTheDocument();
  });
});
