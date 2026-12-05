/** Tests for src/pages/StationPage/components/StationEnded.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import StationEnded from "../../../../src/pages/StationPage/components/StationEnded";
import { stationPreference } from "../../../../src/lib/station";
import { renderLocalised } from "../../../utils";

describe("StationEnded", () => {
  it("says the station stopped working rather than offering a login form", () => {
    renderLocalised(<StationEnded />);
    expect(screen.getByText(/no longer works/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
  });

  it("forgets the marker for a person who means to sign in as themselves", async () => {
    stationPreference.write("Shelf");
    renderLocalised(<StationEnded />);

    await userEvent.click(
      screen.getByRole("button", { name: "Sign in as yourself" }),
    );

    expect(stationPreference.read()).toBeNull();
  });
});
