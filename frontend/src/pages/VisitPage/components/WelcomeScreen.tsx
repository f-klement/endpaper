import { useEffect, useEffectEvent, useState, type ReactNode } from "react";

import type {
  LibraryProfile,
  WelcomeImageOut,
  WelcomeScreen as Screen,
} from "../../../api/generated/model";
import { useTranslation } from "../../../i18n";
import { DEFAULT_PATTERN, cropOf } from "../../../lib/welcomeFrame";
import { WelcomeFrame, type WelcomeOverlay } from "../../components";

/** The wait between pictures where the admin set none (design section 7). */
const DEFAULT_INTERVAL_SECONDS = 60;

/** The crossfade between pictures; a cut under reduced motion. */
const CROSSFADE = "opacity 1s ease-in-out";

/**
 * Where the words sit at each step, a picture changing or a minute passing: a
 * few pixels each way, so a screen left on all night does not burn them in.
 */
const DRIFT: readonly (readonly [number, number])[] = [
  [0, 0],
  [4, -3],
  [-3, -5],
  [-5, 2],
  [3, 4],
];

const MINUTE_MS = 60_000;

interface WelcomeScreenProps {
  /** The public read, or undefined until it answers or where it failed. */
  screen: Screen | undefined;
  profile: LibraryProfile | undefined;
}

/**
 * The Lectern's welcome screen, over the whole window: the admin's pictures in
 * turn, or the template where there are none or none loads.
 *
 * **The template is always drawn underneath**, and a picture is drawn over it
 * only once it has loaded, so a picture that fails or is slow shows the
 * template rather than a blank or a broken image, and a failed read is the
 * template and never an error. Every picture is in the page from the start,
 * so the next one has loaded before its turn.
 */
export default function WelcomeScreen({ screen, profile }: WelcomeScreenProps) {
  const { t } = useTranslation();
  const images = screen?.images ?? [];
  const intervalMs =
    (screen?.interval_seconds ?? DEFAULT_INTERVAL_SECONDS) * 1000;
  const rotation = useRotation(images, intervalMs);
  const now = useMinuteClock();
  const [still] = useState(prefersReducedMotion);
  const shift = DRIFT[(rotation.turns + now.minutes) % DRIFT.length];
  const shared = {
    pattern: screen?.pattern ?? DEFAULT_PATTERN,
    overlay: overlayOf(screen, profile),
    now: now.date,
    label: t("lectern.welcome"),
    shift,
  };

  return (
    <section
      aria-label={t("lectern.welcome")}
      className="fixed inset-0 z-50 cursor-pointer"
    >
      <div aria-hidden={rotation.shown !== null} className="absolute inset-0">
        <WelcomeFrame image={null} {...shared} />
      </div>
      {images.map((image) => (
        <Layer
          key={image.token}
          shown={rotation.shown === image.token}
          still={still}
        >
          <WelcomeFrame
            image={{ src: image.url, crop: cropOf(image) }}
            onImageSize={() => rotation.loaded(image.token)}
            {...shared}
          />
        </Layer>
      ))}
    </section>
  );
}

/**
 * One picture or the template, filling the screen, faded in while it is the
 * one shown. Hidden from a screen reader while it is not.
 */
function Layer({
  shown,
  still,
  children,
}: {
  shown: boolean;
  still: boolean;
  children: ReactNode;
}) {
  return (
    <div
      aria-hidden={!shown}
      data-shown={shown}
      className="absolute inset-0"
      style={{ opacity: shown ? 1 : 0, transition: still ? "none" : CROSSFADE }}
    >
      {children}
    </div>
  );
}

/** Whether this screen asks for no animation; read once per show. */
function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The overlay's lines from the two reads; the switches default to on, as the server's do. */
function overlayOf(
  screen: Screen | undefined,
  profile: LibraryProfile | undefined,
): WelcomeOverlay {
  return { ...linesOf(profile), ...switchesOf(screen) };
}

/** The library's name and hours; empty and none until the profile is read. */
function linesOf(
  profile: LibraryProfile | undefined,
): Pick<WelcomeOverlay, "name" | "hours"> {
  return { name: profile?.name ?? "", hours: profile?.opening_hours ?? null };
}

/** Which lines are shown; each defaults to on, as the server's do. */
function switchesOf(
  screen: Screen | undefined,
): Pick<WelcomeOverlay, "showName" | "showHours" | "showPrompt"> {
  return {
    showName: screen?.show_name ?? true,
    showHours: screen?.show_hours ?? true,
    showPrompt: screen?.show_prompt ?? true,
  };
}

interface Rotation {
  /** The token of the picture shown, or null for the template. */
  shown: string | null;
  /** How many times the picture has changed, for the drift. */
  turns: number;
  loaded: (token: string) => void;
}

/**
 * Which picture is shown: the next one that has loaded, every `intervalMs`.
 *
 * **Only a loaded picture takes a turn**, so one that fails is skipped without
 * being named, and the template shows while none has loaded. **One picture
 * sets no timer**, so it never rotates.
 */
function useRotation(
  images: readonly WelcomeImageOut[],
  intervalMs: number,
): Rotation {
  const [ready, setReady] = useState<ReadonlySet<string>>(() => new Set());
  const [current, setCurrent] = useState<string | null>(null);
  const [turns, setTurns] = useState(0);
  const order = images.filter((image) => ready.has(image.token));
  const shown =
    order.find((image) => image.token === current)?.token ??
    order[0]?.token ??
    null;
  const many = images.length > 1;
  const turn = useEffectEvent(() => {
    setTurns((count) => count + 1);
    setCurrent(nextOf(order, shown));
  });

  // Keyed on the count and the interval alone: keyed on what is shown, every
  // load and every minute's redraw would start the wait again.
  useEffect(() => {
    if (!many) return;
    const timer = setInterval(() => turn(), intervalMs);
    return () => clearInterval(timer);
  }, [many, intervalMs]);

  return {
    shown,
    turns,
    loaded: (token) =>
      setReady((before) =>
        before.has(token) ? before : new Set(before).add(token),
      ),
  };
}

/** The loaded picture after `shown`, wrapping; `shown` itself where it is the only one. */
function nextOf(
  order: readonly WelcomeImageOut[],
  shown: string | null,
): string | null {
  const at = order.findIndex((image) => image.token === shown);
  return order[(at + 1) % order.length]?.token ?? null;
}

/**
 * The terminal's own time, read again at each minute: the template's clock,
 * and the date today's hours are read for, which turns at the terminal's
 * midnight. `minutes` counts the turns, for the drift.
 */
function useMinuteClock(): { date: Date; minutes: number } {
  const [clock, setClock] = useState(() => ({ date: new Date(), minutes: 0 }));

  useEffect(() => {
    const timer = setTimeout(
      () =>
        setClock((before) => ({
          date: new Date(),
          minutes: before.minutes + 1,
        })),
      MINUTE_MS - (clock.date.getTime() % MINUTE_MS),
    );
    return () => clearTimeout(timer);
  }, [clock]);

  return clock;
}
