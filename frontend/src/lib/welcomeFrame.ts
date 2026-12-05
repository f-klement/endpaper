/**
 * How one welcome image meets a screen: the CSS that draws its crop, and the
 * part of the image a screen of a given shape shows.
 *
 * **One function draws the crop everywhere.** The settings preview and the
 * Lectern both style the `<img>` with `frameStyle`, so the preview is the
 * Lectern at a smaller size rather than a second renderer that can disagree
 * with it. The server stores the numbers and never applies them.
 */
import type { WelcomeCrop, WelcomeFit } from "../api/generated/model";

/** The crop with every field present, as the server defaults it. */
export interface Crop {
  fit: WelcomeFit;
  focus_x: number;
  focus_y: number;
  zoom: number;
}

export const DEFAULT_CROP: Crop = {
  fit: "fill",
  focus_x: 0.5,
  focus_y: 0.5,
  zoom: 1,
};

/**
 * The template's pattern until an admin picks another, as the server defaults
 * it (Q41).
 */
export const DEFAULT_PATTERN = "seigaiha";

/** The fields `frameStyle` sets, each assignable to React's `CSSProperties`. */
export interface FrameStyle {
  objectFit: "cover" | "contain" | "fill";
  objectPosition?: string;
  transform?: string;
  transformOrigin?: string;
}

/** A crop as the API answered it, its absent fields at their defaults. */
export function cropOf(crop: WelcomeCrop): Crop {
  return {
    fit: crop.fit ?? DEFAULT_CROP.fit,
    focus_x: crop.focus_x ?? DEFAULT_CROP.focus_x,
    focus_y: crop.focus_y ?? DEFAULT_CROP.focus_y,
    zoom: crop.zoom ?? DEFAULT_CROP.zoom,
  };
}

function percent(fraction: number): string {
  return `${Math.round(fraction * 10000) / 100}%`;
}

/**
 * The style of the `<img>` filling a frame.
 *
 * Under `fill` the focus point is both the object position and the transform
 * origin. **The origin is what keeps the point in view at every zoom**: the
 * object position puts image point `fx` at frame point `fx`, and scaling about
 * that same frame point leaves it where it is. Scale about the centre instead
 * and a focus near an edge is pushed out of the frame by the zoom. `fit` and
 * `stretch` show the whole image, so they take neither.
 */
export function frameStyle(crop: Crop): FrameStyle {
  if (crop.fit === "fit") return { objectFit: "contain" };
  if (crop.fit === "stretch") return { objectFit: "fill" };
  const origin = `${percent(crop.focus_x)} ${percent(crop.focus_y)}`;
  return {
    objectFit: "cover",
    objectPosition: origin,
    transform: `scale(${crop.zoom})`,
    transformOrigin: origin,
  };
}

/** A rectangle of the image, each side a fraction of its width or height. */
export interface Window {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * One axis of the window: its start and its length, both fractions.
 *
 * `share` is the length the frame shows of this axis before the zoom. Placing
 * it so the focus sits at the same fraction of the window as of the image is
 * what `object-position` does, and the zoom about that point keeps the rule.
 */
function axis(share: number, focus: number, zoom: number): [number, number] {
  const length = share / zoom;
  return [focus * (1 - length), length];
}

/**
 * The part of an image a frame shows, as `frameStyle` draws it.
 *
 * Both aspects are width over height. `fit` and `stretch` show all of it. Under
 * `fill` the frame covers the image's narrower side, so a wider frame shows
 * more of the width and less of the height, monotonically. That monotony is
 * why the preview draws only the two extremes: what 16:9 and 9:16 both show,
 * every shape between them shows too.
 */
export function visibleWindow(
  crop: Crop,
  imageAspect: number,
  frameAspect: number,
): Window {
  if (crop.fit !== "fill") return { left: 0, top: 0, width: 1, height: 1 };
  const across = Math.min(1, frameAspect / imageAspect);
  const down = Math.min(1, imageAspect / frameAspect);
  const [left, width] = axis(across, crop.focus_x, crop.zoom);
  const [top, height] = axis(down, crop.focus_y, crop.zoom);
  return { left, top, width, height };
}

function clamp(fraction: number): number {
  return Math.min(1, Math.max(0, fraction));
}

/**
 * The image point under a point of the frame, as a new focus.
 *
 * `x` and `y` are fractions of the frame. Read through the window the frame
 * shows now, so a tap lands the focus on what the admin tapped. Only `fill`
 * has a focus; the other fits answer the crop unchanged.
 */
export function focusAt(
  crop: Crop,
  imageAspect: number,
  frameAspect: number,
  x: number,
  y: number,
): Crop {
  if (crop.fit !== "fill") return crop;
  const shown = visibleWindow(crop, imageAspect, frameAspect);
  return {
    ...crop,
    focus_x: clamp(shown.left + clamp(x) * shown.width),
    focus_y: clamp(shown.top + clamp(y) * shown.height),
  };
}
