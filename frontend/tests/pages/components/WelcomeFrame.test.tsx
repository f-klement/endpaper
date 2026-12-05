/**
 * Tests for src/pages/components/WelcomeFrame.tsx.
 *
 * The frame the settings preview and the Lectern share: the image styled by
 * `frameStyle`, the template without one, the overlay behind its switches,
 * and the editor's press and arrow keys as fractions of the frame.
 */

import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DEFAULT_CROP, type Crop } from "../../../src/lib/welcomeFrame";
import {
  WelcomeFrame,
  type WelcomeOverlay,
} from "../../../src/pages/components";
import { renderWithProviders } from "../../utils";

const OVERLAY: WelcomeOverlay = {
  name: "Town Library",
  hours: { week: {} },
  showName: true,
  showHours: true,
  showPrompt: true,
};

const NOW = new Date(2026, 10, 29, 9, 5);

const FILL: Crop = { fit: "fill", focus_x: 0.2, focus_y: 0.7, zoom: 2 };

function draw(props: Partial<Parameters<typeof WelcomeFrame>[0]> = {}) {
  return renderWithProviders(
    <WelcomeFrame
      aspect={16 / 9}
      image={{ src: "data:image/jpeg;base64,AA==", crop: FILL }}
      pattern="seigaiha"
      overlay={OVERLAY}
      now={NOW}
      label="On a wide screen"
      {...props}
    />,
  );
}

function picture(): HTMLImageElement {
  const img = document.querySelector("img");
  if (img === null) throw new Error("no image drawn");
  return img;
}

describe("WelcomeFrame", () => {
  it("zooms the picture about its focus point", () => {
    draw();

    expect(picture().style.transformOrigin).toBe("20% 70%");
    expect(picture().style.objectPosition).toBe("20% 70%");
    expect(picture().style.transform).toBe("scale(2)");
    expect(picture().style.objectFit).toBe("cover");
  });

  it("contains the picture under fit, with no zoom", () => {
    draw({ image: { src: "data:,", crop: { ...FILL, fit: "fit" } } });

    expect(picture().style.objectFit).toBe("contain");
    expect(picture().style.transform).toBe("");
  });

  it("lays the name, today's hours and the prompt over the picture", () => {
    draw();

    expect(screen.getByText("Town Library")).toBeInTheDocument();
    expect(screen.getByText("Closed today")).toBeInTheDocument();
    expect(screen.getByText("Search the catalogue")).toBeInTheDocument();
  });

  it("draws no line whose switch is off", () => {
    draw({
      overlay: {
        ...OVERLAY,
        showName: false,
        showHours: false,
        showPrompt: false,
      },
    });

    expect(screen.queryByText("Town Library")).not.toBeInTheDocument();
    expect(screen.queryByText("Closed today")).not.toBeInTheDocument();
    expect(screen.queryByText("Search the catalogue")).not.toBeInTheDocument();
  });

  it("draws the template with the clock where there is no picture", () => {
    draw({ image: null });

    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText("Town Library")).toBeInTheDocument();
    expect(screen.getByText(/9:05/)).toBeInTheDocument();
  });

  it("marks the focus point only under fill, and only when asked", () => {
    const { unmount } = draw({ showFocus: true });
    const dot = screen.getByTestId("welcome-focus");
    expect(dot.style.left).toBe("20%");
    expect(dot.style.top).toBe("70%");
    unmount();

    draw({ showFocus: true, image: { src: "data:,", crop: DEFAULT_CROP } });
    expect(screen.getByTestId("welcome-focus")).toBeInTheDocument();
  });

  it("marks no focus point under stretch", () => {
    draw({
      showFocus: true,
      image: { src: "data:,", crop: { ...FILL, fit: "stretch" } },
    });

    expect(screen.queryByTestId("welcome-focus")).not.toBeInTheDocument();
  });

  it("reports a press as fractions of the frame", () => {
    const onPoint = vi.fn<(x: number, y: number) => void>();
    draw({ onPoint });
    const frame = screen.getByRole("group", { name: "On a wide screen" });
    frame.getBoundingClientRect = () =>
      ({ left: 100, top: 50, width: 400, height: 200 }) as DOMRect;

    fireEvent.pointerDown(frame, { clientX: 200, clientY: 200 });

    expect(onPoint).toHaveBeenCalledWith(0.25, 0.75);
  });

  it("moves the focus a step per arrow key", () => {
    const onNudge = vi.fn<(dx: number, dy: number) => void>();
    draw({ onPoint: () => {}, onNudge });
    const frame = screen.getByRole("group", { name: "On a wide screen" });

    fireEvent.keyDown(frame, { key: "ArrowLeft" });
    fireEvent.keyDown(frame, { key: "ArrowDown" });
    fireEvent.keyDown(frame, { key: "Enter" });

    expect(onNudge.mock.calls).toEqual([
      [-1, 0],
      [0, 1],
    ]);
  });

  it("follows a drag only while a button is held", () => {
    const onPoint = vi.fn<(x: number, y: number) => void>();
    draw({ onPoint });
    const frame = screen.getByRole("group", { name: "On a wide screen" });
    frame.getBoundingClientRect = () =>
      ({ left: 0, top: 0, width: 100, height: 100 }) as DOMRect;

    fireEvent.pointerMove(frame, { clientX: 10, clientY: 10, buttons: 0 });
    fireEvent.pointerMove(frame, { clientX: 50, clientY: 20, buttons: 1 });

    expect(onPoint.mock.calls).toEqual([[0.5, 0.2]]);
  });

  it("reports no press on a frame that has no size yet", () => {
    const onPoint = vi.fn<(x: number, y: number) => void>();
    draw({ onPoint });
    const frame = screen.getByRole("group", { name: "On a wide screen" });
    frame.getBoundingClientRect = () =>
      ({ left: 0, top: 0, width: 0, height: 0 }) as DOMRect;

    fireEvent.pointerDown(frame, { clientX: 10, clientY: 10 });

    expect(onPoint).not.toHaveBeenCalled();
  });

  it("leaves an arrow key alone where nothing takes a nudge", () => {
    draw({ onPoint: () => {} });
    const frame = screen.getByRole("group", { name: "On a wide screen" });

    // `fireEvent` answers false only when the handler prevented the default.
    expect(fireEvent.keyDown(frame, { key: "ArrowLeft" })).toBe(true);
  });

  it("reports the picture's own size once it loads", () => {
    const onImageSize = vi.fn<(width: number, height: number) => void>();
    draw({ onImageSize });
    Object.defineProperty(picture(), "naturalWidth", { value: 1600 });
    Object.defineProperty(picture(), "naturalHeight", { value: 1200 });

    fireEvent.load(picture());

    expect(onImageSize).toHaveBeenCalledWith(1600, 1200);
  });

  it("loads quietly where nobody asked for the size", () => {
    draw();

    expect(fireEvent.load(picture())).toBe(true);
  });

  it("is one image to a reader where it takes no input", () => {
    draw();

    expect(
      screen.getByRole("img", { name: "On a wide screen" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
  });
});
