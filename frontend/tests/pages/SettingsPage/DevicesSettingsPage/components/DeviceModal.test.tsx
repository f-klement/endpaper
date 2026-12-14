/**
 * Tests for DevicesSettingsPage/components/DeviceModal.tsx: renaming a joined
 * device, what it reports of itself, and the printers declared on it.
 */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type StationOut,
} from "../../../../../src/api/generated/model";
import type { UseDeviceRegisterResult } from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/hooks";
import DeviceModal from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/components/DeviceModal";
import { renderLocalised } from "../../../../utils";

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

const desk = {
  id: 9,
  name: "Desk laser",
  paper: "a4" as const,
  stock: null,
  created_at: "2026-11-20T10:00:00Z",
};

function draw(
  shown: StationOut = station,
  overrides: Partial<UseDeviceRegisterResult> = {},
  locale: Locale = Locale.en,
) {
  const register: UseDeviceRegisterResult = {
    stocks: [],
    rename: vi.fn<UseDeviceRegisterResult["rename"]>(),
    declarePrinter: vi.fn<UseDeviceRegisterResult["declarePrinter"]>(),
    removePrinter: vi.fn<UseDeviceRegisterResult["removePrinter"]>(),
    isWorking: false,
    error: null,
    clear: vi.fn<() => void>(),
    ...overrides,
  };
  const onRevoke = vi.fn<(stationId: number) => void>();
  const onClose = vi.fn<() => void>();
  const modal = (drawn: StationOut) => (
    <DeviceModal
      station={drawn}
      register={register}
      onRevoke={onRevoke}
      onClose={onClose}
    />
  );
  const view = renderLocalised(modal(shown), { locale });
  const redraw = (drawn: StationOut) => view.rerender(modal(drawn));
  return { register, onRevoke, onClose, redraw };
}

describe("DeviceModal", () => {
  it("renames the device to the name typed, trimmed", async () => {
    const { register } = draw();
    const field = screen.getByLabelText("Name");
    await userEvent.clear(field);
    await userEvent.type(field, "  Back office  ");
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));

    expect(register.rename).toHaveBeenCalledWith(3, "Back office");
  });

  it("offers no rename while the name is unchanged", () => {
    draw();
    expect(screen.getByRole("button", { name: "Rename" })).toBeDisabled();
  });

  it("says a device that never reported has said nothing yet", () => {
    draw();
    expect(
      screen.getByText("It has not reported itself yet."),
    ).toBeInTheDocument();
  });

  it("shows what a device reported of itself", () => {
    draw({
      ...station,
      reported_at: new Date().toISOString(),
      reported_browser: "Google Chrome 142",
      reported_cameras: 2,
    });
    expect(screen.getByText("Browser: Google Chrome 142")).toBeInTheDocument();
    expect(screen.getByText("Cameras: 2")).toBeInTheDocument();
    expect(screen.getByText("No scanner input seen")).toBeInTheDocument();
  });

  it("says a camera count the browser would not give is not said, not none", () => {
    draw({ ...station, reported_at: "2026-11-20T11:00:00Z" });
    expect(screen.getByText("Cameras: not said")).toBeInTheDocument();
  });

  it("names each USB printer the browser found, with its ids", () => {
    draw({
      ...station,
      reported_at: "2026-11-20T11:00:00Z",
      reported_usb_printers: [
        { vendor_id: 0x04b8, product_id: 0x0202, name: "TM-T88V" },
        { vendor_id: 0x0a5f, product_id: 0x0166, name: null },
      ],
    });
    expect(
      screen.getByText("USB printers: TM-T88V (04b8:0202), 0a5f:0166"),
    ).toBeInTheDocument();
  });

  it("tells a browser without WebUSB from one that found no printer", () => {
    const { redraw } = draw({
      ...station,
      reported_at: "2026-11-20T11:00:00Z",
    });
    expect(screen.getByText("USB printers: not said")).toBeInTheDocument();
    redraw({
      ...station,
      reported_at: "2026-11-20T11:00:00Z",
      reported_usb_printers: [],
    });
    expect(screen.getByText("USB printers: none found")).toBeInTheDocument();
  });

  it("declares a printer loaded with the paper picked", async () => {
    const { register } = draw();
    await userEvent.type(screen.getByLabelText("Printer name"), "Desk laser");
    await userEvent.selectOptions(
      screen.getByLabelText("Loaded with"),
      "paper:a5",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Declare a printer" }),
    );

    expect(register.declarePrinter).toHaveBeenCalledWith(3, {
      name: "Desk laser",
      paper: "a5",
    });
  });

  it("keeps a printer's name until the list shows it declared", async () => {
    const { redraw } = draw();
    await userEvent.type(screen.getByLabelText("Printer name"), "Desk laser");
    await userEvent.click(
      screen.getByRole("button", { name: "Declare a printer" }),
    );
    expect(screen.getByLabelText("Printer name")).toHaveValue("Desk laser");

    redraw({ ...station, printers: [desk] });
    expect(screen.getByLabelText("Printer name")).toHaveValue("");
  });

  it("declares a printer loaded with a label stock, by its name", async () => {
    const { register } = draw(station, {
      stocks: [
        { name: "Avery L7651" } as UseDeviceRegisterResult["stocks"][number],
      ],
    });
    await userEvent.type(screen.getByLabelText("Printer name"), "Spines");
    await userEvent.selectOptions(
      screen.getByLabelText("Loaded with"),
      "stock:Avery L7651",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Declare a printer" }),
    );

    expect(register.declarePrinter).toHaveBeenCalledWith(3, {
      name: "Spines",
      stock: "Avery L7651",
    });
  });

  it("declares no printer whose name is blank, by the button or by Enter", async () => {
    const { register } = draw();
    await userEvent.type(screen.getByLabelText("Printer name"), "   {Enter}");
    await userEvent.click(
      screen.getByRole("button", { name: "Declare a printer" }),
    );

    expect(register.declarePrinter).not.toHaveBeenCalled();
  });

  it("removes the printer whose button was pressed", async () => {
    const { register } = draw({ ...station, printers: [desk] });
    await userEvent.click(
      screen.getByRole("button", { name: "Remove Desk laser" }),
    );
    expect(register.removePrinter).toHaveBeenCalledWith(3, 9);
  });

  it("offers a Lectern no printer", () => {
    draw({ ...station, kind: "visitor", member: null });
    expect(screen.queryByLabelText("Printer name")).not.toBeInTheDocument();
  });

  it("ends the device and closes", async () => {
    const { onRevoke, onClose } = draw();
    await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
    expect(onRevoke).toHaveBeenCalledWith(3);
    expect(onClose).toHaveBeenCalled();
  });

  it("says a failed write in words", () => {
    draw(station, { error: new Error("boom") });
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("speaks German to a German reader", () => {
    draw(station, {}, Locale.de);
    expect(
      screen.getByRole("button", { name: "Drucker angeben" }),
    ).toBeInTheDocument();
  });
});
