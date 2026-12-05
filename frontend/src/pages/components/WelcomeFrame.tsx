import { useMemo, type KeyboardEvent, type PointerEvent } from "react";

import type { OpeningHours } from "../../api/generated/model";
import { useTranslation } from "../../i18n";
import { wallClock } from "../../lib/date";
import { todayLine } from "../../lib/openingHours";
import { DEFAULT_PATTERN, frameStyle, type Crop } from "../../lib/welcomeFrame";
import { useTheme } from "../../theme";
import {
  PATTERNS,
  patternDataUri,
  wallpaperColours,
} from "../../theme/patterns";

/** What is drawn over the image, each line behind its own switch. */
export interface WelcomeOverlay {
  name: string;
  hours: OpeningHours | null;
  showName: boolean;
  showHours: boolean;
  showPrompt: boolean;
}

interface WelcomeFrameProps {
  /** Width over height. Where absent the frame fills its parent, as on a Lectern. */
  aspect?: number;
  /** The image and its crop, or `null` for the template. */
  image: { src: string; crop: Crop } | null;
  /** The template's pattern by id, drawn behind the bars of `fit` too. */
  pattern: string;
  overlay: WelcomeOverlay;
  /** The moment the hours line and the clock are read for: the terminal's own. */
  now: Date;
  label: string;
  /** Marks the focus point, for the editor. */
  showFocus?: boolean;
  /** A press or a drag on the frame, as fractions of its width and height. */
  onPoint?: (x: number, y: number) => void;
  /** An arrow key on the frame, as a step in each axis. */
  onNudge?: (dx: number, dy: number) => void;
  onImageSize?: (width: number, height: number) => void;
  /**
   * Moves the words by a few pixels, so a screen left on for hours does not
   * burn them in. In pixels, each axis.
   */
  shift?: readonly [number, number];
}

const NUDGE: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

/**
 * The welcome screen at any size: the image drawn by `frameStyle`, or the
 * template, with the overlay a Lectern lays over it.
 *
 * Here rather than in `src/components/` because it names opening hours, and
 * here rather than in one page because two draw it: the settings preview and
 * the Lectern. **The text is sized in `cqmin`**, a share of the frame's own
 * shorter side, so the preview shows the overlay at the proportion the Lectern
 * will rather than at the settings page's font size.
 */
export default function WelcomeFrame({
  aspect,
  image,
  pattern,
  overlay,
  now,
  label,
  showFocus = false,
  onPoint,
  onNudge,
  onImageSize,
  shift = STILL,
}: WelcomeFrameProps) {
  const tile = usePatternTile(pattern);
  const name = overlay.showName ? overlay.name.trim() : "";

  return (
    <div
      aria-label={label}
      {...frameInput(onPoint, onNudge)}
      style={{
        aspectRatio: aspect,
        // A frame of no shape fills its parent: `size` containment gives a
        // block no height of its own, so it would otherwise be drawn 0 high.
        ...(aspect === undefined && FILLS_PARENT),
        containerType: "size",
        backgroundImage: tile || undefined,
      }}
    >
      {image ? (
        <Picture
          image={image}
          showFocus={showFocus}
          onImageSize={onImageSize}
        />
      ) : (
        <Template name={name} now={now} shift={shift} />
      )}
      <Overlay
        name={image ? name : ""}
        overlay={overlay}
        now={now}
        shift={shift}
      />
    </div>
  );
}

const FILLS_PARENT = { width: "100%", height: "100%" } as const;

const STILL: readonly [number, number] = [0, 0];

const FRAME = "relative overflow-hidden bg-paper-50 dark:bg-paper-950";

/**
 * The frame's role and handlers: one image to a reader where it takes no
 * input, and a focusable group taking presses, drags and arrow keys where
 * `onPoint` is given.
 */
function frameInput(
  onPoint: WelcomeFrameProps["onPoint"],
  onNudge: WelcomeFrameProps["onNudge"],
) {
  if (onPoint === undefined) return { role: "img", className: FRAME };
  return {
    role: "group",
    tabIndex: 0,
    className: `${FRAME} cursor-crosshair touch-none`,
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
      event.currentTarget.setPointerCapture?.(event.pointerId);
      pointAt(event, onPoint);
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
      if (event.buttons !== 0) pointAt(event, onPoint);
    },
    onKeyDown: (event: KeyboardEvent<HTMLDivElement>) =>
      nudgeBy(event, onNudge),
  };
}

/** A pointer on the frame as fractions of its width and height. */
function pointAt(
  event: PointerEvent<HTMLDivElement>,
  onPoint: (x: number, y: number) => void,
) {
  const box = event.currentTarget.getBoundingClientRect();
  if (box.width === 0 || box.height === 0) return;
  onPoint(
    (event.clientX - box.left) / box.width,
    (event.clientY - box.top) / box.height,
  );
}

/** An arrow key as a step in each axis; any other key is left alone. */
function nudgeBy(
  event: KeyboardEvent<HTMLDivElement>,
  onNudge: WelcomeFrameProps["onNudge"],
) {
  const step = NUDGE[event.key];
  if (!step || !onNudge) return;
  event.preventDefault();
  onNudge(step[0], step[1]);
}

/** The image as framed, and the focus point where the editor asks for it. */
function Picture({
  image,
  showFocus,
  onImageSize,
}: {
  image: { src: string; crop: Crop };
  showFocus: boolean;
  onImageSize: WelcomeFrameProps["onImageSize"];
}) {
  const { crop } = image;
  return (
    <>
      <img
        src={image.src}
        alt=""
        draggable={false}
        onLoad={(event) =>
          onImageSize?.(
            event.currentTarget.naturalWidth,
            event.currentTarget.naturalHeight,
          )
        }
        className="absolute inset-0 h-full w-full select-none"
        style={frameStyle(crop)}
      />
      {showFocus && crop.fit === "fill" && (
        <span
          data-testid="welcome-focus"
          aria-hidden="true"
          className="absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-accent-fill shadow"
          style={{
            left: `${crop.focus_x * 100}%`,
            top: `${crop.focus_y * 100}%`,
          }}
        />
      )}
    </>
  );
}

/**
 * The lines along the bottom edge. `name` is empty over the template, which
 * draws the name itself.
 */
function Overlay({
  name,
  overlay,
  now,
  shift,
}: {
  name: string;
  overlay: WelcomeOverlay;
  now: Date;
  shift: readonly [number, number];
}) {
  const { t, locale } = useTranslation();
  const hours = overlay.showHours
    ? todayLine(overlay.hours, now, locale, t)
    : null;
  return (
    <div
      className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/75 to-transparent text-white"
      style={{ padding: "6cqmin 5cqmin 5cqmin" }}
    >
      {/* Only the words drift: moving the gradient too would lift it off the
          bottom edge and bare a strip of photograph under it. */}
      <div style={{ transform: shifted(shift) }}>
        {name && (
          <p className="font-semibold" style={{ fontSize: "6cqmin" }}>
            {name}
          </p>
        )}
        {hours && <p style={{ fontSize: "3.5cqmin" }}>{hours}</p>}
        {overlay.showPrompt && (
          <p className="font-medium" style={{ fontSize: "4cqmin" }}>
            {t("welcome.prompt")}
          </p>
        )}
      </div>
    </div>
  );
}

/** The template: the pattern, the name and a large clock, no photograph. */
function Template({
  name,
  now,
  shift,
}: {
  name: string;
  now: Date;
  shift: readonly [number, number];
}) {
  const { locale } = useTranslation();
  const clock = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  return (
    <div
      className="absolute inset-0 flex flex-col items-center justify-center text-paper-900 dark:text-paper-100"
      style={{ transform: shifted(shift) }}
    >
      {name && (
        <p className="font-semibold" style={{ fontSize: "7cqmin" }}>
          {name}
        </p>
      )}
      <p className="font-light tabular-nums" style={{ fontSize: "18cqmin" }}>
        {wallClock(clock, locale)}
      </p>
    </div>
  );
}

/** A shift as a transform; none where it is nil, so a still frame carries none. */
function shifted([x, y]: readonly [number, number]): string | undefined {
  return x === 0 && y === 0 ? undefined : `translate(${x}px, ${y}px)`;
}

/**
 * The tile for a pattern id in the current theme, or `""` where it cannot be
 * drawn. An id this build does not draw falls back to the default rather than
 * to nothing, so the template is never bare.
 *
 * Read while drawing rather than in an effect, so the first paint has it and a
 * theme change redraws it: `theme` changes only once the provider has put its
 * class on the document, so the tokens read here are already the new ones.
 */
function usePatternTile(id: string): string {
  const { theme } = useTheme();
  return useMemo(() => {
    const pattern =
      PATTERNS.find((each) => each.id === id) ??
      PATTERNS.find((each) => each.id === DEFAULT_PATTERN);
    return pattern
      ? patternDataUri(pattern, theme, wallpaperColours(theme))
      : "";
  }, [id, theme]);
}
