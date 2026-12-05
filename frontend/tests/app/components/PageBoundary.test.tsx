/** Tests for src/app/components/PageBoundary.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { lazy } from "react";
import { Link, Route, Routes } from "react-router-dom";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
  type Mock,
} from "vitest";

import { watchChunkLoads } from "../../../src/app/chunkLoads";
import PageBoundary from "../../../src/app/components/PageBoundary";
import { renderWithProviders } from "../../utils";

/**
 * A screen whose chunk will not load, failing the way a build's preload helper
 * fails it: the event on the target the watcher listens on, then the rejection.
 */
function unloadable() {
  const target = new EventTarget();
  const stop = watchChunkLoads(target);
  const Screen = lazy(async () => {
    const error = new TypeError("Failed to fetch dynamically imported module");
    target.dispatchEvent(
      Object.assign(new Event("vite:preloadError"), { payload: error }),
    );
    stop();
    throw error;
  });
  return Screen;
}

function Crashes(): never {
  throw new Error("a render crash");
}

describe("PageBoundary", () => {
  // Every arm stands in for the document's reload, so a chunk failure here
  // never reloads the test's own document.
  const location = window.location;
  let reload: Mock<Location["reload"]>;

  beforeEach(() => {
    reload = vi.fn<Location["reload"]>();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...location, reload },
    });
  });

  afterEach(() => {
    Object.defineProperty(window, "location", {
      configurable: true,
      value: location,
    });
  });

  it("shows a spinner while a screen's chunk loads", () => {
    const Pending = lazy(() => new Promise<never>(() => {}));
    renderWithProviders(
      <PageBoundary>
        <Pending />
      </PageBoundary>,
    );

    expect(
      screen.getByRole("status", { name: "Loading..." }),
    ).toBeInTheDocument();
  });

  it("reloads once when a screen's chunk will not load", async () => {
    // The automatic reload lives here and not on the event: a screen that
    // failed to load holds nothing to lose.
    const Screen = unloadable();
    renderWithProviders(
      <PageBoundary>
        <Screen />
      </PageBoundary>,
    );

    await screen.findByRole("heading", { name: "This screen did not load" });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("offers a reload when a screen's chunk will not load", async () => {
    const Screen = unloadable();
    renderWithProviders(
      <PageBoundary>
        <Screen />
      </PageBoundary>,
    );

    expect(
      await screen.findByRole("heading", { name: "This screen did not load" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reload the page" }),
    ).toHaveFocus();
  });

  it("shows the error page for any other crash, and reloads nothing", () => {
    renderWithProviders(
      <PageBoundary>
        <Crashes />
      </PageBoundary>,
    );

    expect(
      screen.getByRole("heading", { name: "Something broke" }),
    ).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
  });

  it("clears a failure when the path changes", async () => {
    const Screen = unloadable();
    renderWithProviders(
      <>
        <Link to="/elsewhere">Elsewhere</Link>
        <PageBoundary>
          <Routes>
            <Route path="/" element={<Screen />} />
            <Route path="/elsewhere" element={<p>Somewhere else</p>} />
          </Routes>
        </PageBoundary>
      </>,
    );
    await screen.findByRole("heading", { name: "This screen did not load" });

    await userEvent
      .setup()
      .click(screen.getByRole("link", { name: "Elsewhere" }));

    expect(await screen.findByText("Somewhere else")).toBeInTheDocument();
  });
});
