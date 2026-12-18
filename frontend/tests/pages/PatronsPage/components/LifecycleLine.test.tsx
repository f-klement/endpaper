/** Tests for src/pages/PatronsPage/components/LifecycleLine.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Locale, type PatronOut } from "../../../../src/api/generated/model";
import LifecycleLine from "../../../../src/pages/PatronsPage/components/LifecycleLine";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

const LOCK = "/api/patrons/7/lock";

function makePatron(overrides: Partial<PatronOut> = {}): PatronOut {
  return {
    id: 7,
    card_number: "A-1007",
    surname: "Byron",
    given_names: "Lena",
    enrolled_at: "2024-01-01T12:00:00Z",
    ...overrides,
  };
}

let api: MockApi;

beforeEach(() => {
  api = mockApi().on(LOCK, { body: makePatron() }, "DELETE");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("LifecycleLine", () => {
  it("says nothing of a patron the lifecycle has not reached", () => {
    const { container } = renderWithProviders(
      <LifecycleLine patron={makePatron()} />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("lifts a lock when the admin unlocks the patron", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <LifecycleLine
        patron={makePatron({ locked_at: "2026-11-02T03:00:00" })}
      />,
    );

    expect(
      screen.getByText(/^Locked on .* their sign in is refused\./),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Unlock" }));

    await vi.waitFor(() => expect(api.lastCall(LOCK, "DELETE")).toBeDefined());
  });

  it("says an anonymised row waits for deletion and offers no unlock", () => {
    renderWithProviders(
      <LifecycleLine
        patron={makePatron({
          locked_at: "2026-05-02T03:00:00",
          anonymised_at: "2026-11-02T03:00:00",
        })}
      />,
    );

    expect(screen.getByText(/^Anonymised on /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unlock" })).toBeNull();
  });

  it("says a refused unlock", async () => {
    api.on(LOCK, { status: 404, body: { detail: "Not found." } }, "DELETE");
    const user = userEvent.setup();
    renderWithProviders(
      <LifecycleLine
        patron={makePatron({ locked_at: "2026-11-02T03:00:00" })}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Unlock" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Not found.");
  });

  it("speaks German", () => {
    renderWithProviders(
      <LifecycleLine
        patron={makePatron({ locked_at: "2026-11-02T03:00:00" })}
      />,
      { locale: Locale.de },
    );

    expect(
      screen.getByRole("button", { name: "Entsperren" }),
    ).toBeInTheDocument();
  });
});
