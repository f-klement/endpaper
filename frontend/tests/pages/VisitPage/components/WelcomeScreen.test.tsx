/**
 * Tests for src/pages/VisitPage/components/WelcomeScreen.tsx: the pictures in
 * turn at the admin's interval, a picture that will not load left out, the
 * crossfade cut under reduced motion, the words drifting against burn in,
 * and today's hours read from the terminal's own clock.
 */

import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  LibraryProfile,
  WelcomeScreen as Screen,
} from "../../../../src/api/generated/model";
import WelcomeScreen from "../../../../src/pages/VisitPage/components/WelcomeScreen";
import { renderWithProviders } from "../../../utils";

const PROFILE: LibraryProfile = {
  name: "Town Library",
  opening_hours: { week: { mon: [{ opens: "09:00", closes: "18:00" }] } },
};

const INTERVAL_MS = 15_000;

/** A screen of `count` pictures, `a` onward, turning every fifteen seconds. */
function pictures(count: number): Screen {
  return {
    interval_seconds: INTERVAL_MS / 1000,
    images: ["a", "b", "c"].slice(0, count).map((letter) => ({
      token: letter.repeat(16),
      url: `/covers/welcome_${letter}.webp`,
    })),
  };
}

function draw(read: Screen | undefined) {
  return renderWithProviders(<WelcomeScreen screen={read} profile={PROFILE} />);
}

function picture(letter: string): HTMLImageElement {
  const found = document.querySelector<HTMLImageElement>(
    `img[src="/covers/welcome_${letter}.webp"]`,
  );
  if (found === null) throw new Error(`no picture ${letter}`);
  return found;
}

/** The letter of the picture shown, or null where the template is. */
function shown(): string | null {
  const layer = document.querySelector('[data-shown="true"] img');
  return layer?.getAttribute("src")?.match(/welcome_(\w)/)?.[1] ?? null;
}

/** The layer a reader is given: the shown picture's, or the template's. */
/** The wrapper of the prompt, which carries the drift. */
function words(): HTMLElement | null {
  return within(visible()).getByText("Search the catalogue").parentElement;
}

function wordsTransform(): string | undefined {
  return words()?.style.transform;
}

/** The template's name, with the drift it carries. */
function nameTransform(): string | undefined {
  return within(visible()).getByText("Town Library").parentElement?.style
    .transform;
}

function visible(): HTMLElement {
  const layers = within(
    screen.getByRole("region", { name: "Welcome screen" }),
  ).getAllByRole("img", { name: "Welcome screen" });
  const [only, ...more] = layers;
  if (only === undefined || more.length > 0)
    throw new Error(`${layers.length} visible layers`);
  return only;
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  // On the minute, so the clock's own turn lands a whole minute on.
  vi.setSystemTime(new Date(2026, 10, 30, 10, 0, 0));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the welcome screen's pictures", () => {
  it("turn at the interval and not before, wrapping to the first", () => {
    draw(pictures(3));
    for (const letter of "abc") fireEvent.load(picture(letter));
    expect(shown()).toBe("a");

    advance(INTERVAL_MS - 1);
    expect(shown()).toBe("a");
    advance(1);
    expect(shown()).toBe("b");
    advance(INTERVAL_MS);
    expect(shown()).toBe("c");
    advance(INTERVAL_MS);
    expect(shown()).toBe("a");
  });

  it("never turn when there is one, and its words stay put", () => {
    draw(pictures(1));
    fireEvent.load(picture("a"));
    const before = wordsTransform();

    advance(3 * INTERVAL_MS);

    expect(shown()).toBe("a");
    expect(wordsTransform()).toBe(before);
  });

  it("leave out one that would not load", () => {
    draw(pictures(3));
    fireEvent.load(picture("a"));
    fireEvent.error(picture("b"));
    fireEvent.load(picture("c"));

    advance(INTERVAL_MS);

    expect(shown()).toBe("c");
  });

  it("give way to the template where none loads", () => {
    draw(pictures(2));
    fireEvent.error(picture("a"));
    fireEvent.error(picture("b"));

    advance(INTERVAL_MS);

    expect(shown()).toBeNull();
    expect(within(visible()).getByText("Town Library")).toBeInTheDocument();
  });

  it.each([
    [true, "none"],
    [false, "opacity 1s ease-in-out"],
  ])("under reduced motion %s, change by %s", (reduced, transition) => {
    const real = window.matchMedia.bind(window);
    vi.spyOn(window, "matchMedia").mockImplementation((query) =>
      query === "(prefers-reduced-motion: reduce)"
        ? ({ ...real(query), matches: reduced } as MediaQueryList)
        : real(query),
    );
    draw(pictures(2));

    const layer = picture("a").closest<HTMLElement>("[data-shown]");
    expect(layer?.style.transition).toBe(transition);
  });
});

describe("the welcome screen's words", () => {
  it("move at each turn of the pictures, the gradient under them staying at the edge", () => {
    draw(pictures(3));
    for (const letter of "abc") fireEvent.load(picture(letter));
    const before = words()?.style.transform;

    advance(INTERVAL_MS);

    expect(words()?.style.transform).not.toBe(before);
    expect(words()?.parentElement?.style.transform).toBe("");
  });

  it("move on the template each minute", () => {
    draw(undefined);
    const before = nameTransform();

    advance(60_000);

    expect(nameTransform()).not.toBe(before);
  });
});

describe("the welcome screen's hours", () => {
  it("follow the terminal's date past its midnight", () => {
    vi.setSystemTime(new Date(2026, 10, 30, 23, 59, 0));
    draw(undefined);
    expect(within(visible()).getByText(/^Open today/)).toBeInTheDocument();

    advance(60_000);

    expect(within(visible()).getByText("Closed today")).toBeInTheDocument();
  });
});
