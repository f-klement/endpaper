/**
 * Tests for DevicesSettingsPage/components/PrintRolesSection.tsx: what each
 * print role prints on, the printers offered to hold it, letting one go, and
 * how many jobs wait.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  PrintRole,
  type LabelStockOut,
  type PrinterOut,
  type PrintRoleOut,
  type StationOut,
} from "../../../../../src/api/generated/model";
import type { UsePrintRolesResult } from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/hooks";
import PrintRolesSection from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/components/PrintRolesSection";
import { ApiError } from "../../../../../src/api/mutator";
import { renderLocalised } from "../../../../utils";

const L7651: LabelStockOut = {
  name: "L7651",
  per_sheet: 65,
  label_width_mm: 38.1,
  label_height_mm: 21.2,
  built_in: true,
  columns: 5,
  rows: 13,
  page_width_mm: 210,
  page_height_mm: 297,
  left_mm: 4.7,
  top_mm: 10.9,
  pitch_across_mm: 40.6,
  pitch_down_mm: 21.2,
  symbology: "code128",
};

function printer(overrides: Partial<PrinterOut>): PrinterOut {
  return {
    id: 9,
    name: "Desk laser",
    paper: "a4",
    stock: null,
    created_at: "2026-11-20T10:00:00Z",
    ...overrides,
  };
}

function station(overrides: Partial<StationOut>): StationOut {
  return {
    id: 3,
    kind: "station",
    label: "Entry desk",
    state: "enrolled",
    member: "kim",
    enrolled_by: "admin",
    created_at: "2026-11-20T10:00:00Z",
    enrolled_at: "2026-11-20T10:01:00Z",
    expires_at: null,
    pass_ends_at: "2026-12-20T10:01:00Z",
    last_seen_at: null,
    online: true,
    judged_at: "2026-11-20T12:00:00Z",
    printers: [],
    reported_at: null,
    reported_browser: null,
    reported_cameras: null,
    reported_usb_printers: null,
    wedge_seen_at: null,
    ...overrides,
  };
}

function role(overrides: Partial<PrintRoleOut>): PrintRoleOut {
  return {
    role: PrintRole.pickup_slip,
    paper: null,
    stock: null,
    holders: [],
    waiting: 0,
    online: 0,
    ...overrides,
  };
}

function draw(
  roles: PrintRoleOut[],
  stations: StationOut[] = [],
  locale: Locale = Locale.en,
  actionError: unknown = null,
) {
  const result: UsePrintRolesResult = {
    roles,
    isLoading: false,
    error: null,
    setLayout: vi.fn<UsePrintRolesResult["setLayout"]>(),
    hold: vi.fn<UsePrintRolesResult["hold"]>(),
    letGo: vi.fn<UsePrintRolesResult["letGo"]>(),
    isWorking: false,
    actionError,
  };
  renderLocalised(
    <PrintRolesSection roles={result} stations={stations} stocks={[L7651]} />,
    { locale },
  );
  return result;
}

/** The option labels of a select, the disabled placeholder left out. */
function offered(select: HTMLElement): string[] {
  return within(select)
    .getAllByRole("option")
    .filter((option) => !(option as HTMLOptionElement).disabled)
    .map((option) => option.textContent ?? "");
}

describe("PrintRolesSection", () => {
  it("lays a pickup slip out on a paper size and a label role on a stock", async () => {
    const roles = draw([role({}), role({ role: PrintRole.spine_label })]);
    const user = userEvent.setup();

    const slip = screen.getByLabelText("Pickup slips print on");
    expect(offered(slip)).toEqual(["A4 paper", "A5 paper"]);
    await user.selectOptions(slip, "a5");
    expect(roles.setLayout).toHaveBeenCalledWith(PrintRole.pickup_slip, {
      paper: "a5",
    });

    const spine = screen.getByLabelText("Spine labels print on");
    expect(offered(spine)).toEqual(["L7651"]);
    await user.selectOptions(spine, "L7651");
    expect(roles.setLayout).toHaveBeenCalledWith(PrintRole.spine_label, {
      stock: "L7651",
    });
  });

  it("offers only printers on joined stations loaded as the role is laid out", () => {
    draw(
      [role({ paper: "a4" })],
      [
        station({
          printers: [
            printer({ id: 9, name: "Desk laser", paper: "a4" }),
            printer({ id: 10, name: "Small laser", paper: "a5" }),
            printer({
              id: 11,
              name: "Label writer",
              paper: null,
              stock: "L7651",
            }),
          ],
        }),
        station({
          id: 4,
          label: "Old desk",
          state: "ended",
          printers: [printer({ id: 12, name: "Gone laser" })],
        }),
      ],
    );

    expect(
      offered(screen.getByLabelText("A printer for Pickup slips")),
    ).toEqual(["Entry desk, Desk laser (A4)"]);
  });

  it("offers no printer already holding the role, and gives the one chosen", async () => {
    const roles = draw(
      [
        role({
          paper: "a4",
          holders: [
            {
              printer_id: 9,
              name: "Desk laser",
              station: "Entry desk",
              station_id: 3,
              online: true,
            },
          ],
        }),
      ],
      [
        station({
          printers: [
            printer({ id: 9, name: "Desk laser" }),
            printer({ id: 13, name: "Back laser" }),
          ],
        }),
      ],
    );
    const pick = screen.getByLabelText("A printer for Pickup slips");
    expect(offered(pick)).toEqual(["Entry desk, Back laser (A4)"]);

    const user = userEvent.setup();
    await user.selectOptions(pick, "13");
    await user.click(screen.getByRole("button", { name: "Give the role" }));

    expect(roles.hold).toHaveBeenCalledWith(PrintRole.pickup_slip, 13);
  });

  it("offers no printer before the role is laid out, and says so", () => {
    draw([role({})], [station({ printers: [printer({})] })]);

    expect(screen.queryByLabelText("A printer for Pickup slips")).toBeNull();
    expect(
      screen.getByText(
        "Choose what this role prints on before giving it a printer.",
      ),
    ).toBeVisible();
  });

  it("takes the role from the holder named", async () => {
    const roles = draw([
      role({
        role: PrintRole.item_label,
        stock: "L7651",
        holders: [
          {
            printer_id: 11,
            name: "Label writer",
            station: "Entry desk",
            station_id: 3,
            online: false,
          },
        ],
      }),
    ]);

    expect(screen.getByText(/Label writer at Entry desk/)).toHaveTextContent(
      "Offline",
    );
    await userEvent.setup().click(
      screen.getByRole("button", {
        name: "Take Item labels from Label writer",
      }),
    );

    expect(roles.letGo).toHaveBeenCalledWith(PrintRole.item_label, 11);
  });

  it("says how many jobs wait when no holder is online to print them", () => {
    draw([role({ paper: "a4", waiting: 4, online: 0 })]);

    expect(screen.getByText("4 waiting, no printer online.")).toBeVisible();
  });

  it("says it in German", () => {
    draw([role({ paper: "a4", waiting: 4, online: 0 })], [], Locale.de);

    expect(screen.getByText("Wartend: 4, kein Drucker online.")).toBeVisible();
    expect(screen.getByLabelText("Abholzettel drucken auf")).toBeVisible();
  });

  it("tells a German admin in German why a role was refused", () => {
    const refused = new ApiError(
      "Library cards print only on a station acting as an admin.",
      409,
      undefined,
      "card_needs_an_admin",
    );
    draw([role({ paper: "a4" })], [], Locale.de, refused);

    expect(
      screen.getByText(
        "Bibliotheksausweise werden nur an einer Station gedruckt, die als Admin handelt.",
      ),
    ).toBeVisible();
  });
});
