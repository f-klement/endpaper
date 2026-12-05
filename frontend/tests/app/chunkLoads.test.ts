/** Tests for src/app/chunkLoads.ts: a chunk that will not load. */

import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
  type Mock,
} from "vitest";

import {
  isChunkFailure,
  reloadOnce,
  watchChunkLoads,
} from "../../src/app/chunkLoads";
import { whileStorageRefuses } from "../storageRefusal";

const MARKER = "endpaper.chunk-reload";

/** What Vite's preload helper fires when an `import()` rejects. */
function failChunk(target: EventTarget): Error {
  const error = new TypeError("Failed to fetch dynamically imported module");
  target.dispatchEvent(
    Object.assign(new Event("vite:preloadError"), { payload: error }),
  );
  return error;
}

describe("watchChunkLoads", () => {
  it("marks the error the import rejected with, so a boundary can tell", () => {
    const target = new EventTarget();
    const stop = watchChunkLoads(target);

    const error = failChunk(target);
    stop();

    expect(isChunkFailure(error)).toBe(true);
    expect(isChunkFailure(new Error("a render crash"))).toBe(false);
  });

  it("reloads nothing itself, so a failed import inside a page keeps its form", () => {
    // The scanner and the handlers' own imports fail through this event too,
    // under a form somebody is filling in. Only the page boundary reloads.
    const location = window.location;
    const reload = vi.fn<Location["reload"]>();
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...location, reload },
    });
    const stop = watchChunkLoads(window);
    try {
      failChunk(window);
    } finally {
      stop();
      Object.defineProperty(window, "location", {
        configurable: true,
        value: location,
      });
    }

    expect(reload).not.toHaveBeenCalled();
  });

  it("stops marking once unsubscribed", () => {
    const target = new EventTarget();
    watchChunkLoads(target)();

    expect(isChunkFailure(failChunk(target))).toBe(false);
  });
});

describe("reloadOnce", () => {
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

  it("reloads and records when it did", () => {
    reloadOnce();

    expect(reload).toHaveBeenCalledTimes(1);
    expect(sessionStorage.getItem(MARKER)).not.toBeNull();
  });

  it("reloads once for a second failure in the same page load", () => {
    reloadOnce();
    reloadOnce();

    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("does not reload again when the last reload was just now", () => {
    sessionStorage.setItem(MARKER, String(Date.now()));

    reloadOnce();

    expect(reload).not.toHaveBeenCalled();
  });

  it("reloads again once the last reload is long past", () => {
    sessionStorage.setItem(MARKER, String(Date.now() - 60_000));

    reloadOnce();

    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("does not reload when it cannot count the reload", () => {
    whileStorageRefuses("setItem", () => reloadOnce(), sessionStorage);

    expect(reload).not.toHaveBeenCalled();
  });
});
