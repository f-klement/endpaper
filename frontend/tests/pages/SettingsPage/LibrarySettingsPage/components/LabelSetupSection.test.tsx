/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/LabelSetupSection.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type LabelStockOut,
} from "../../../../../src/api/generated/model";
import LabelSetupSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/LabelSetupSection";
import type { UseLabelSetupResult } from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/hooks";
import { renderLocalised } from "../../../../utils";

const GEOMETRY = {
  page_width_mm: 210,
  page_height_mm: 297,
  columns: 5,
  rows: 13,
  label_width_mm: 38.1,
  label_height_mm: 21.2,
  left_mm: 4.7,
  top_mm: 10.9,
  pitch_across_mm: 40.6,
  pitch_down_mm: 21.2,
  corner_radius_mm: 1.5,
  symbology: "code128",
};
const BUILT_IN: LabelStockOut = {
  ...GEOMETRY,
  name: "Avery L7651",
  per_sheet: 65,
  built_in: true,
};
const OWN: LabelStockOut = {
  ...GEOMETRY,
  name: "Our sheet",
  per_sheet: 65,
  built_in: false,
};

function setup(overrides: Partial<UseLabelSetupResult> = {}) {
  const value: UseLabelSetupResult = {
    stocks: [BUILT_IN, OWN],
    profiles: [{ name: "Hall printer", right_mm: 1.5, down_mm: -0.5 }],
    saveStocks: vi.fn<UseLabelSetupResult["saveStocks"]>(),
    saveProfiles: vi.fn<UseLabelSetupResult["saveProfiles"]>(),
    isSaving: false,
    error: null,
    calibrate: vi.fn<UseLabelSetupResult["calibrate"]>(),
    isCalibrating: false,
    calibrationError: null,
    ...overrides,
  };
  return value;
}

/** The `min` and `max` the number input named `name` carries. */
function bounds(name: string) {
  const input = screen.getByRole("spinbutton", { name });
  return [input.getAttribute("min"), input.getAttribute("max")];
}

describe("LabelSetupSection", () => {
  it("deletes an own sheet by sending the others back, and offers no delete on a built in one", async () => {
    const value = setup();
    renderLocalised(<LabelSetupSection setup={value} />);

    const deletes = screen.getAllByRole("button", { name: "Delete" });
    // One for the own sheet, one for the profile: the built in sheet has none.
    expect(deletes).toHaveLength(2);
    await userEvent.click(deletes[0]!);

    expect(value.saveStocks).toHaveBeenCalledWith([]);
  });

  it("adds a profile beside the ones already set", async () => {
    const value = setup();
    renderLocalised(<LabelSetupSection setup={value} />);

    const names = screen.getAllByRole("textbox", { name: "Name" });
    await userEvent.type(names[1]!, "Office printer");
    await userEvent.click(screen.getByRole("button", { name: "Add printer" }));

    expect(value.saveProfiles).toHaveBeenCalledWith(
      [
        { name: "Hall printer", right_mm: 1.5, down_mm: -0.5 },
        { name: "Office printer", right_mm: 0, down_mm: 0 },
      ],
      expect.any(Function),
    );
  });

  it("downloads a calibration page for the chosen sheet and printer", async () => {
    const value = setup();
    renderLocalised(<LabelSetupSection setup={value} />);

    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Printer" }),
      "Hall printer",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Download a calibration page" }),
    );

    expect(value.calibrate).toHaveBeenCalledWith("Avery L7651", "Hall printer");
  });

  it("holds each number to the ceiling the server's schema holds it to", () => {
    renderLocalised(<LabelSetupSection setup={setup()} />);

    expect(bounds("Page width (mm)")).toEqual([null, "5080"]);
    expect(bounds("Labels across")).toEqual([null, "1000"]);
    expect(bounds("Right (mm)")).toEqual(["-5", "5"]);
    expect(bounds("Down (mm)")).toEqual(["-5", "5"]);
  });

  it("renders in German", () => {
    renderLocalised(<LabelSetupSection setup={setup()} />, {
      locale: Locale.de,
    });
    expect(screen.getByText("Etikettenbögen und Drucker")).toBeInTheDocument();
  });
});
