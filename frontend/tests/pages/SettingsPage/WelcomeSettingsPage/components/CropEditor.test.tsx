/**
 * Tests for
 * src/pages/SettingsPage/WelcomeSettingsPage/components/CropEditor.tsx.
 *
 * How the editor moves the crop it saves: a press, a drag or an arrow key
 * moves the focus under fill only, a press waits on the picture's shape, and
 * the slider sets the zoom. Nothing leaves until Save.
 */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DEFAULT_CROP, type Crop } from "../../../../../src/lib/welcomeFrame";
import CropEditor from "../../../../../src/pages/SettingsPage/WelcomeSettingsPage/components/CropEditor";
import type { WelcomeOverlay } from "../../../../../src/pages/components";
import { renderWithProviders } from "../../../../utils";

const OVERLAY: WelcomeOverlay = {
  name: "Town Library",
  hours: null,
  showName: true,
  showHours: false,
  showPrompt: true,
};

function draw(initial: Crop, aspect: number | null = 16 / 9) {
  const onSave = vi.fn<(crop: Crop) => void>();
  renderWithProviders(
    <CropEditor
      src="data:image/jpeg;base64,AA=="
      aspect={aspect}
      initial={initial}
      overlay={OVERLAY}
      pattern="seigaiha"
      now={new Date(2026, 10, 29, 9, 5)}
      isSaving={false}
      onSave={onSave}
      onCancel={() => {}}
    />,
  );
  const wide = screen.getByRole("group", { name: "On a wide screen" });
  wide.getBoundingClientRect = () =>
    ({ left: 0, top: 0, width: 160, height: 90 }) as DOMRect;
  return { onSave, wide };
}

/** Save, and the crop it sent. */
function saved(onSave: ReturnType<typeof draw>["onSave"]): Crop | undefined {
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  return onSave.mock.calls[0]?.[0];
}

/** The wide frame's picture reporting its own size. */
function loads(width: number, height: number) {
  const img = screen
    .getByRole("group", { name: "On a wide screen" })
    .querySelector("img");
  if (img === null) throw new Error("no image drawn");
  Object.defineProperty(img, "naturalWidth", { value: width });
  Object.defineProperty(img, "naturalHeight", { value: height });
  fireEvent.load(img);
}

describe("CropEditor", () => {
  it("moves the focus a step per arrow key under fill", () => {
    const { onSave, wide } = draw(DEFAULT_CROP);

    fireEvent.keyDown(wide, { key: "ArrowRight" });
    fireEvent.keyDown(wide, { key: "ArrowUp" });

    const crop = saved(onSave);
    expect(crop?.focus_x).toBeCloseTo(0.52);
    expect(crop?.focus_y).toBeCloseTo(0.48);
  });

  it("keeps a nudged focus inside the picture", () => {
    const { onSave, wide } = draw({ ...DEFAULT_CROP, focus_x: 1 });

    fireEvent.keyDown(wide, { key: "ArrowRight" });

    expect(saved(onSave)?.focus_x).toBe(1);
  });

  it("moves no focus by key outside fill", () => {
    const initial: Crop = { ...DEFAULT_CROP, fit: "fit" };
    const { onSave, wide } = draw(initial);

    fireEvent.keyDown(wide, { key: "ArrowRight" });

    expect(saved(onSave)).toEqual(initial);
  });

  it("moves the focus to a press once the picture's shape is known", () => {
    const { onSave, wide } = draw(DEFAULT_CROP);

    fireEvent.pointerDown(wide, { clientX: 40, clientY: 45 });

    expect(saved(onSave)).toEqual({
      ...DEFAULT_CROP,
      focus_x: 0.25,
      focus_y: 0.5,
    });
  });

  it("takes no press before the picture's shape is known", () => {
    const { onSave, wide } = draw(DEFAULT_CROP, null);

    fireEvent.pointerDown(wide, { clientX: 40, clientY: 45 });

    expect(saved(onSave)).toEqual(DEFAULT_CROP);
  });

  it("learns the picture's shape from its load where it was not given", () => {
    const { onSave, wide } = draw(DEFAULT_CROP, null);

    loads(1600, 900);
    fireEvent.pointerDown(wide, { clientX: 40, clientY: 45 });

    expect(saved(onSave)?.focus_x).toBe(0.25);
  });

  it("learns no shape from a load reporting no height", () => {
    const { onSave, wide } = draw(DEFAULT_CROP, null);

    loads(1600, 0);
    fireEvent.pointerDown(wide, { clientX: 40, clientY: 45 });

    expect(saved(onSave)).toEqual(DEFAULT_CROP);
  });

  it("saves the zoom set on the slider", () => {
    const { onSave } = draw(DEFAULT_CROP);

    fireEvent.change(screen.getByLabelText("Zoom"), {
      target: { value: "2.5" },
    });

    expect(saved(onSave)?.zoom).toBe(2.5);
  });

  it("saves the fit chosen", async () => {
    const { onSave } = draw(DEFAULT_CROP);

    await userEvent.setup().click(screen.getByRole("radio", { name: "Fit" }));

    expect(saved(onSave)?.fit).toBe("fit");
  });
});
