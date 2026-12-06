/**
 * Tests for src/pages/SettingsPage/LibrarySettingsPage/components/PatronValidation/PatronValidationSection.tsx.
 *
 * The section switches SIP2 apart from the door, lists the callers, shows a
 * new caller's secret with its `user.txt` line once, withdraws a caller by its
 * id, and words a refused add in the reader's language.
 */

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { Locale } from "../../../../../../src/api/generated/model";
import { de } from "../../../../../../src/i18n";
import PatronValidationSection from "../../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/PatronValidation";
import {
  mockApi,
  renderWithProviders,
  type MockApi,
} from "../../../../../utils";

const DOOR = /\/api\/patron-validation$/;
const CALLERS = "/api/patron-validation/callers";
const SECRET = "s3cr3t-0f-the-pr0xy";

const PROXY = {
  id: 4,
  name: "Campus proxy",
  created_at: "2026-11-30T09:00:00Z",
  last_asked_at: null,
};

let api: MockApi;

function door(callers: unknown[] = [PROXY]) {
  return { enabled: true, sip2_enabled: false, callers };
}

beforeEach(() => {
  api = mockApi();
  api.on(DOOR, { body: door() }, "GET");
});

afterEach(() => vi.restoreAllMocks());

async function addCaller(name: string) {
  await userEvent.type(await screen.findByLabelText("New caller's name"), name);
  await userEvent.click(screen.getByRole("button", { name: "Add caller" }));
}

it("turns SIP2 on by sending its own switch alone", async () => {
  api.on(DOOR, { body: { ...door(), sip2_enabled: true } }, "PUT");
  renderWithProviders(<PatronValidationSection />);

  await userEvent.click(await screen.findByLabelText("Answer SIP2 vendors"));

  await waitFor(() =>
    expect(api.lastCall(DOOR, "PUT")?.body).toEqual({ sip2_enabled: true }),
  );
});

it("says a caller that never asked has never asked", async () => {
  renderWithProviders(<PatronValidationSection />);

  const row = (await screen.findByText(/Campus proxy/)).closest("li")!;
  expect(within(row).getByText(/never asked/)).toBeInTheDocument();
});

function answerTheAdd() {
  api.on(
    CALLERS,
    {
      status: 201,
      body: { ...PROXY, id: 5, name: "Branch proxy", secret: SECRET },
    },
    "POST",
  );
}

it("shows a new caller's secret in the line EZproxy's user.txt takes", async () => {
  answerTheAdd();
  renderWithProviders(
    <PatronValidationSection webAddress="https://library.example" />,
  );

  await addCaller("Branch proxy");

  expect(
    await screen.findByText(
      `::external=https://library.example/api/patron-validation/check,post=secret=${SECRET}&user=^u&pass=^p&ip=^i`,
    ),
  ).toBeInTheDocument();
  expect(api.lastCall(CALLERS, "POST")?.body).toEqual({
    name: "Branch proxy",
  });
});

it("builds the user.txt line from this page's address while the library has none", async () => {
  answerTheAdd();
  renderWithProviders(<PatronValidationSection webAddress="" />);

  await addCaller("Branch proxy");

  expect(
    await screen.findByText(
      `::external=${window.location.origin}/api/patron-validation/check,post=secret=${SECRET}&user=^u&pass=^p&ip=^i`,
    ),
  ).toBeInTheDocument();
});

it("puts the secret away for good once it is done with", async () => {
  api.on(
    CALLERS,
    { status: 201, body: { ...PROXY, id: 5, secret: SECRET } },
    "POST",
  );
  renderWithProviders(<PatronValidationSection />);
  await addCaller("Branch proxy");
  await screen.findByText(SECRET);

  await userEvent.click(screen.getByRole("button", { name: "Done" }));

  expect(screen.queryByText(SECRET)).toBeNull();
});

it("withdraws a caller by its id once confirmed", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  api.on(`${CALLERS}/4`, { status: 204, body: null }, "DELETE");
  renderWithProviders(<PatronValidationSection />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Withdraw Campus proxy" }),
  );

  await waitFor(() =>
    expect(api.lastCall(`${CALLERS}/4`, "DELETE")).toBeDefined(),
  );
});

it("withdraws nothing when the confirmation is declined", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(false);
  renderWithProviders(<PatronValidationSection />);

  await userEvent.click(
    await screen.findByRole("button", { name: "Withdraw Campus proxy" }),
  );

  expect(api.lastCall(CALLERS, "DELETE")).toBeUndefined();
});

it("words a name another caller has in the reader's language", async () => {
  api.on(
    CALLERS,
    {
      status: 409,
      body: {
        detail: {
          code: "caller_name_taken",
          message: "Another caller has that name.",
        },
      },
    },
    "POST",
  );
  renderWithProviders(<PatronValidationSection />, { locale: Locale.de });

  await userEvent.type(
    await screen.findByLabelText(de["patronValidation.nameLabel"]),
    "Campus proxy",
  );
  await userEvent.click(
    screen.getByRole("button", { name: de["patronValidation.addButton"] }),
  );

  expect(
    await screen.findByText(de["patronValidation.nameTaken"]),
  ).toBeInTheDocument();
});

it("words a full list of callers in the reader's language", async () => {
  api.on(
    CALLERS,
    {
      status: 409,
      body: {
        detail: {
          code: "too_many_callers",
          message: "There are as many callers as there may be.",
        },
      },
    },
    "POST",
  );
  renderWithProviders(<PatronValidationSection />);

  await addCaller("One too many");

  expect(
    await screen.findByText(
      "There are as many callers as there may be. Withdraw one to add another.",
    ),
  ).toBeInTheDocument();
});

it("says every check is refused while there is no caller", async () => {
  api.on(DOOR, { body: door([]) }, "GET");
  renderWithProviders(<PatronValidationSection />);

  expect(
    await screen.findByText(
      "No caller yet: until one is added, every check is refused.",
    ),
  ).toBeInTheDocument();
});
