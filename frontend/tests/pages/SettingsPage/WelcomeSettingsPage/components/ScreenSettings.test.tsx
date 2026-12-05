/**
 * Tests for
 * src/pages/SettingsPage/WelcomeSettingsPage/components/ScreenSettings.tsx.
 *
 * What each control sends: a switch or a pattern as it changes, and the
 * interval only when the field is left holding a whole number in the range
 * the server takes and different from the saved one.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { WelcomeSettings } from "../../../../../src/api/generated/model";
import ScreenSettings from "../../../../../src/pages/SettingsPage/WelcomeSettingsPage/components/ScreenSettings";
import { renderWithProviders } from "../../../../utils";

const SAVED: Required<WelcomeSettings> = {
  show_name: true,
  show_hours: true,
  show_prompt: true,
  interval_seconds: 60,
  pattern: "seigaiha",
};

function draw() {
  const onChange = vi.fn<(settings: Required<WelcomeSettings>) => void>();
  renderWithProviders(
    <ScreenSettings settings={SAVED} disabled={false} onChange={onChange} />,
  );
  const interval = screen.getByLabelText(/^Seconds each picture stays/);
  return { onChange, interval };
}

/** Type a value into the interval and leave the field. */
function leaveIntervalAt(interval: HTMLElement, value: string) {
  fireEvent.change(interval, { target: { value } });
  fireEvent.blur(interval);
}

describe("ScreenSettings", () => {
  it("sends each switch as it changes", async () => {
    const { onChange } = draw();
    const user = userEvent.setup();

    await user.click(screen.getByLabelText("The library's name"));
    await user.click(screen.getByLabelText("Today's opening hours"));
    await user.click(
      screen.getByLabelText("The invitation to search the catalogue"),
    );

    expect(onChange.mock.calls).toEqual([
      [{ ...SAVED, show_name: false }],
      [{ ...SAVED, show_hours: false }],
      [{ ...SAVED, show_prompt: false }],
    ]);
  });

  it("sends a pattern as it is chosen", async () => {
    const { onChange } = draw();
    const user = userEvent.setup();

    await user.selectOptions(
      screen.getByLabelText("Pattern without a picture"),
      "willow",
    );

    expect(onChange).toHaveBeenCalledWith({ ...SAVED, pattern: "willow" });
  });

  it("sends an interval in range when the field is left", () => {
    const { onChange, interval } = draw();

    leaveIntervalAt(interval, "90");

    expect(onChange).toHaveBeenCalledWith({ ...SAVED, interval_seconds: 90 });
  });

  it("sends nothing when the interval is left as it was saved", () => {
    const { onChange, interval } = draw();

    leaveIntervalAt(interval, "60");

    expect(onChange).not.toHaveBeenCalled();
  });

  it.each([
    ["under the range", "14"],
    ["over the range", "601"],
    ["that is not whole", "20.5"],
  ])("puts back the saved interval for a value %s", (_, typed) => {
    const { onChange, interval } = draw();

    leaveIntervalAt(interval, typed);

    expect(onChange).not.toHaveBeenCalled();
    expect(interval).toHaveValue(60);
  });
});
