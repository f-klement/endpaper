/**
 * Tests for src/lib/welcomeFrame.ts.
 *
 * The CSS each fit draws, and the window a frame shows of an image. The
 * nesting property is why the preview draws only 16:9 and 9:16: what both of
 * those show, every shape between them shows, so it is checked over a grid of
 * image and screen shapes rather than at one.
 */

import { describe, expect, it } from "vitest";

import {
  cropOf,
  DEFAULT_CROP,
  focusAt,
  frameStyle,
  visibleWindow,
  type Crop,
  type Window,
} from "../../src/lib/welcomeFrame";

const WIDE = 16 / 9;
const TALL = 9 / 16;

/** Float slack: the windows are sums of a few products. */
const SLACK = 1e-9;

function fill(focus_x: number, focus_y: number, zoom: number): Crop {
  return { fit: "fill", focus_x, focus_y, zoom };
}

function contains(outer: Window, inner: Window): boolean {
  return (
    outer.left <= inner.left + SLACK &&
    outer.top <= inner.top + SLACK &&
    outer.left + outer.width + SLACK >= inner.left + inner.width &&
    outer.top + outer.height + SLACK >= inner.top + inner.height
  );
}

function intersection(a: Window, b: Window): Window {
  const left = Math.max(a.left, b.left);
  const top = Math.max(a.top, b.top);
  return {
    left,
    top,
    width: Math.min(a.left + a.width, b.left + b.width) - left,
    height: Math.min(a.top + a.height, b.top + b.height) - top,
  };
}

/** The grid: steps from `from` to `to` inclusive. */
function steps(from: number, to: number, count: number): number[] {
  return Array.from(
    { length: count + 1 },
    (_, index) => from + ((to - from) * index) / count,
  );
}

describe("frameStyle", () => {
  it("covers the frame under fill, at the focus, zoomed about it", () => {
    expect(frameStyle(fill(0.25, 0.8, 1.5))).toEqual({
      objectFit: "cover",
      objectPosition: "25% 80%",
      transform: "scale(1.5)",
      transformOrigin: "25% 80%",
    });
  });

  it("makes the focus point the transform origin", () => {
    for (const [x, y] of [
      [0, 0],
      [1, 1],
      [0.333, 0.9],
    ] as const) {
      const style = frameStyle(fill(x, y, 3));
      expect(style.transformOrigin).toBe(style.objectPosition);
    }
  });

  it("contains the image under fit, with no focus and no zoom", () => {
    expect(frameStyle({ ...fill(0.1, 0.1, 3), fit: "fit" })).toEqual({
      objectFit: "contain",
    });
  });

  it("stretches the image under stretch, with no focus and no zoom", () => {
    expect(frameStyle({ ...fill(0.9, 0.2, 2), fit: "stretch" })).toEqual({
      objectFit: "fill",
    });
  });
});

describe("cropOf", () => {
  it("reads an answer's absent fields as the server's defaults", () => {
    expect(cropOf({})).toEqual(DEFAULT_CROP);
  });
});

describe("visibleWindow", () => {
  it("shows the whole of an image the frame's own shape", () => {
    expect(visibleWindow(DEFAULT_CROP, WIDE, WIDE)).toEqual({
      left: 0,
      top: 0,
      width: 1,
      height: 1,
    });
  });

  it("shows the whole image under fit and stretch, whatever the shapes", () => {
    for (const fit of ["fit", "stretch"] as const) {
      expect(visibleWindow({ ...fill(0, 0, 4), fit }, 3, TALL)).toEqual({
        left: 0,
        top: 0,
        width: 1,
        height: 1,
      });
    }
  });

  it("keeps the focus point in view on both preview shapes at every zoom", () => {
    for (const imageAspect of steps(0.25, 4, 15)) {
      for (const zoom of steps(1, 4, 6)) {
        for (const focus of steps(0, 1, 4)) {
          for (const frame of [WIDE, TALL]) {
            const shown = visibleWindow(
              fill(focus, 1 - focus, zoom),
              imageAspect,
              frame,
            );
            expect(shown.left).toBeLessThanOrEqual(focus + SLACK);
            expect(shown.left + shown.width).toBeGreaterThanOrEqual(
              focus - SLACK,
            );
            expect(shown.top).toBeLessThanOrEqual(1 - focus + SLACK);
            expect(shown.top + shown.height).toBeGreaterThanOrEqual(
              1 - focus - SLACK,
            );
          }
        }
      }
    }
  });

  it("shows at every shape between 9:16 and 16:9 what both of them show", () => {
    let checked = 0;
    for (const imageAspect of steps(0.25, 4, 15)) {
      for (const zoom of [1, 1.5, 4]) {
        for (const focus of steps(0, 1, 4)) {
          const crop = fill(focus, focus / 2, zoom);
          const both = intersection(
            visibleWindow(crop, imageAspect, WIDE),
            visibleWindow(crop, imageAspect, TALL),
          );
          for (const screen of steps(TALL, WIDE, 12)) {
            expect(
              contains(visibleWindow(crop, imageAspect, screen), both),
            ).toBe(true);
            checked += 1;
          }
        }
      }
    }
    // The grid, so a loop that stopped iterating cannot pass empty.
    expect(checked).toBe(16 * 3 * 5 * 13);
  });

  it("narrows by the zoom", () => {
    expect(visibleWindow(fill(0.5, 0.5, 2), 1, 1)).toEqual({
      left: 0.25,
      top: 0.25,
      width: 0.5,
      height: 0.5,
    });
  });
});

describe("focusAt", () => {
  it("lands the focus on the image point under the press", () => {
    // A square image in a wide frame shows its full width and the middle 9/16
    // of its height, so the frame's top edge is image row 7/32.
    const next = focusAt(DEFAULT_CROP, 1, WIDE, 0.25, 0);
    expect(next.focus_x).toBeCloseTo(0.25);
    expect(next.focus_y).toBeCloseTo(7 / 32);
  });

  it("leaves a crop without a focus unchanged", () => {
    const fit: Crop = { ...DEFAULT_CROP, fit: "fit" };
    expect(focusAt(fit, 1, WIDE, 0, 0)).toBe(fit);
  });

  it("keeps a press outside the frame inside the image", () => {
    const next = focusAt(DEFAULT_CROP, 1, 1, -2, 3);
    expect(next.focus_x).toBe(0);
    expect(next.focus_y).toBe(1);
  });
});
