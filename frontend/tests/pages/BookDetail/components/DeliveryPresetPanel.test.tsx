/** Tests for src/pages/BookDetail/components/DeliveryPresetPanel.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { NO_PRESET, type DeliveryPreset } from "../../../../src/lib/carryOver";
import DeliveryPresetPanel from "../../../../src/pages/BookDetail/components/DeliveryPresetPanel";
import { makeCollection } from "../../../factories";
import { renderLocalised } from "../../../utils";

const SET: DeliveryPreset = {
  collectionId: 3,
  purchaseSource: "Hugendubel",
  priceMinor: 1299,
  currency: "EUR",
  purchasedAt: "2026-12-01",
};

function renderPanel(preset: DeliveryPreset, isSet = preset !== NO_PRESET) {
  const onChange = vi.fn<(preset: DeliveryPreset) => void>();
  renderLocalised(
    <DeliveryPresetPanel
      preset={preset}
      isSet={isSet}
      collections={[makeCollection({ id: 3, name: "Class sets" })]}
      onChange={onChange}
    />,
  );
  return onChange;
}

describe("DeliveryPresetPanel", () => {
  it("says what every new copy gets while a preset is set", () => {
    renderPanel(SET);

    expect(
      screen.getByText(
        "Every copy added here gets: Class sets, Hugendubel, 12.99 EUR, 2026-12-01",
      ),
    ).toBeInTheDocument();
  });

  it("clears the preset in one press", async () => {
    const onChange = renderPanel(SET);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Clear" }));

    expect(onChange).toHaveBeenCalledWith(NO_PRESET);
  });

  it("saves what was typed, the price as cents", async () => {
    const onChange = renderPanel(NO_PRESET);
    const user = userEvent.setup();

    await user.click(
      screen.getByRole("button", { name: "Set delivery details" }),
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Collection" }),
      "Class sets",
    );
    await user.type(
      screen.getByRole("textbox", { name: "Bought from" }),
      "Hugendubel",
    );
    await user.type(
      screen.getByRole("textbox", { name: "Price paid" }),
      "12,99",
    );
    await user.type(screen.getByRole("textbox", { name: "Currency" }), "eur");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onChange).toHaveBeenCalledWith({
      collectionId: 3,
      purchaseSource: "Hugendubel",
      priceMinor: 1299,
      currency: "EUR",
      purchasedAt: "",
    });
  });

  it("refuses a price that is not one and keeps nothing", async () => {
    const onChange = renderPanel(NO_PRESET);
    const user = userEvent.setup();

    await user.click(
      screen.getByRole("button", { name: "Set delivery details" }),
    );
    await user.type(screen.getByRole("textbox", { name: "Price paid" }), "abc");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("offers a clear for a stored preset it can name nothing of", async () => {
    // A preset whose one field was a collection no longer offered reaches the
    // panel blank, and is still stored until cleared.
    const onChange = renderPanel(NO_PRESET, true);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Clear" }));

    expect(onChange).toHaveBeenCalledWith(NO_PRESET);
  });
});
