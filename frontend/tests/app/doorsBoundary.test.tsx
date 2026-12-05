import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthMode } from "../../src/api/generated/model";
import { createTestQueryClient, mockApi } from "../utils";

/**
 * The App of a fresh module registry. The suite runs `isolate: false`, so a
 * file that warms the lazy pages (App.test.tsx does, in an `afterAll`) leaves
 * the landing's `lazy()` object resolved for every file after it in the
 * worker, and React then draws no fallback at all. A reset registry makes the
 * landing a module that has to be fetched again.
 */
async function freshApp() {
  vi.resetModules();
  return (await import("../../src/app/App")).default;
}

/**
 * The device landing is a lazy import drawn with no `Suspense` above it, so
 * the boundary around it in `app/App.tsx` is the only thing that shows a
 * loading state while its chunk arrives.
 *
 * The App is imported inside the test, after a registry reset, so the
 * landing's `lazy()` object is unresolved at the one moment a missing boundary
 * shows, whatever ran before this file. A lazy object stays resolved once it
 * has loaded, so a second test here could not tell.
 */
describe("the device doors on a direct load", () => {
  beforeEach(() => {
    const api = mockApi();
    api.on("/auth/config", {
      body: { auth_mode: AuthMode.local, registration_enabled: true },
    });
    api.on("/api/settings/login-image", {
      status: 404,
      body: { detail: "none" },
    });
    api.on("/api/settings/features", {
      body: {
        default_locale: "en",
        goodreads_lookup_enabled: false,
        library_mode: true,
        public_catalogue_published: false,
      },
    });
    window.history.pushState({}, "", "/device");
  });

  it("shows the loading state while the landing's chunk arrives", async () => {
    const App = await freshApp();
    // A transient spinner cannot be awaited, so record every one drawn.
    const seen: string[] = [];
    const watch = new MutationObserver(() => {
      for (const status of document.querySelectorAll('[role="status"]')) {
        seen.push(status.getAttribute("aria-label") ?? "");
      }
    });
    watch.observe(document.body, { childList: true, subtree: true });

    render(<App queryClient={createTestQueryClient()} />);
    expect(
      await screen.findByRole("button", { name: /Staff sign in/ }),
    ).toBeInTheDocument();
    watch.disconnect();
    expect(seen).toContain("Loading...");
  });
});
