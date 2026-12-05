/**
 * Tests for src/pages/DeviceLandingPage: the doors a signed out browser on a
 * library sees, and the remembered door, which picks a screen and changes no
 * request.
 */

import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Route, Routes } from "react-router-dom";

import type { UserOut } from "../../../src/api/generated/model";
import { signInDoorPreference } from "../../../src/lib/signInDoor";
import DeviceLandingPage from "../../../src/pages/DeviceLandingPage";
import { POLL_INTERVAL_MS } from "../../../src/pages/DeviceLandingPage/hooks";
import { makeUser, resetIds } from "../../factories";
import {
  mockApi,
  onALibraryWithAnImprint,
  renderWithProviders,
  type MockApi,
} from "../../utils";

type OnSignIn = (user: UserOut, token: string) => void;

let api: MockApi;

beforeEach(() => {
  resetIds();
  api = mockApi();
  api.on("/auth/config", { body: { registration_enabled: true } });
  api.on("/api/settings/login-image", { status: 404, body: { detail: "" } });
  api.on("/api/settings/features", {
    body: {
      default_locale: "en",
      goodreads_lookup_enabled: false,
      library_mode: true,
    },
  });
  api.on("/auth/login", {
    body: { access_token: "t", token_type: "bearer", user: makeUser() },
  });
});

function render(onSignIn: OnSignIn = vi.fn<OnSignIn>()) {
  return renderWithProviders(<DeviceLandingPage onSignIn={onSignIn} />);
}

async function signInAsKim() {
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Username"), "kim");
  await user.type(screen.getByLabelText("Password"), "password123");
  await user.click(screen.getByRole("button", { name: "Sign In" }));
}

/**
 * Every request but the legal pages' read, which the footer makes on its own
 * clock whatever door is open, so a count of what a door asks leaves it out.
 */
function doorCalls() {
  return api.calls.filter((call) => !call.url.includes("/api/library/legal"));
}

/** What the page asked the server, in order: path, method and body. */
function requests() {
  return doorCalls().map(({ url, method, body }) => ({
    path: new URL(url, "http://x").pathname,
    method,
    body,
  }));
}

describe("DeviceLandingPage", () => {
  it("opens on the doors when this browser has signed in through none", async () => {
    render();
    expect(
      await screen.findByRole("button", { name: /Staff sign in/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /This is a scanning station/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /This is a Lectern/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Sign In" }),
    ).not.toBeInTheDocument();
  });

  it("opens the login form behind the staff door, with a way back", async () => {
    render();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Staff sign in/ }));
    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Use this device another way" }),
    );
    expect(
      screen.getByRole("button", { name: /Staff sign in/ }),
    ).toBeInTheDocument();
  });

  it("says how an admin in the room joins a station, and opening a door asks nothing", async () => {
    render();
    const user = userEvent.setup();
    const before = doorCalls().length;
    await user.click(
      screen.getByRole("button", { name: /This is a scanning station/ }),
    );
    expect(
      screen.getByText(/shows a code for a scanning station/),
    ).toBeVisible();
    await user.click(
      screen.getByRole("button", { name: "Back to the choices" }),
    );
    await user.click(screen.getByRole("button", { name: /This is a Lectern/ }));
    expect(screen.getByText(/shows a code for a Lectern/)).toBeVisible();
    expect(doorCalls().length).toBe(before);
  });

  it("hands the account on and remembers the staff door once a sign in worked", async () => {
    const onSignIn = vi.fn<OnSignIn>();
    render(onSignIn);
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /Staff sign in/ }));
    await signInAsKim();

    await waitFor(() => expect(onSignIn).toHaveBeenCalled());
    expect(signInDoorPreference.read()).toBe("staff");
  });

  it("remembers nothing for a door opened and left", async () => {
    render();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Staff sign in/ }));
    await user.click(
      await screen.findByRole("button", {
        name: "Use this device another way",
      }),
    );
    expect(signInDoorPreference.read()).toBeNull();
  });

  it("opens on the login form for a browser that signed in through the staff door", async () => {
    signInDoorPreference.write("staff");
    render();
    expect(
      await screen.findByRole("button", { name: "Sign In" }),
    ).toBeInTheDocument();
  });

  it("opens on the doors for a stored door this version does not draw", async () => {
    localStorage.setItem(signInDoorPreference.key, "patron");
    render();
    expect(
      await screen.findByRole("button", { name: /Staff sign in/ }),
    ).toBeInTheDocument();
  });

  it("sends the same requests through a remembered door as through a chosen one", async () => {
    // The door picks the first screen and nothing else. Chosen by a tap, then
    // remembered: every request either way, the sign in's body included.
    const first = render();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: /Staff sign in/ }));
    await signInAsKim();
    await waitFor(() =>
      expect(api.lastCall("/auth/login", "POST")).toBeDefined(),
    );
    const chosen = requests();
    first.unmount();

    api.calls.length = 0;
    expect(signInDoorPreference.read()).toBe("staff");
    render();
    await signInAsKim();
    await waitFor(() =>
      expect(api.lastCall("/auth/login", "POST")).toBeDefined(),
    );

    expect(requests()).toEqual(chosen);
  });
});

/** The landing beside the two enrolment pages an approval opens. */
function renderRouted() {
  return renderWithProviders(
    <Routes>
      <Route
        path="/"
        element={<DeviceLandingPage onSignIn={vi.fn<OnSignIn>()} />}
      />
      <Route path="/enrol" element={<p>station enrolment</p>} />
      <Route path="/visit/enrol" element={<p>Lectern enrolment</p>} />
    </Routes>,
  );
}

async function askThrough(door: RegExp, name: string) {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: door }));
  await user.type(screen.getByLabelText("A name for this device"), name);
  await user.click(screen.getByRole("button", { name: "Ask an admin" }));
  await screen.findByText("ABCD-2345");
}

async function nextPoll() {
  await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
}

const polls = () =>
  api.calls.filter((call) => call.url.includes("/api/devices/poll"));

describe("DeviceLandingPage asking for an admin", () => {
  const ASKED = {
    code: "ABCD2345",
    secret: "the-polling-secret",
    expires_at: "2026-11-30T12:10:00Z",
  };

  beforeEach(() => {
    // The poll's interval alone runs on a clock the test moves; user-event
    // and every request keep real timers.
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    api.on("/api/devices/ask", { status: 201, body: ASKED }, "POST");
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("asks as its door's kind with the name typed, and shows the code in two groups", async () => {
    renderRouted();
    await askThrough(/This is a Lectern/, "  Reading room  ");
    expect(api.lastCall("/api/devices/ask", "POST")?.body).toEqual({
      kind: "visitor",
      label: "Reading room",
    });
    expect(screen.getByText("ABCD-2345")).toHaveAccessibleName(
      "Code A B C D 2 3 4 5",
    );
  });

  it("asks nothing until the device is named and the ask is sent", async () => {
    renderRouted();
    const before = doorCalls().length;
    await userEvent
      .setup()
      .click(
        screen.getByRole("button", { name: /This is a scanning station/ }),
      );
    expect(screen.getByRole("button", { name: "Ask an admin" })).toBeDisabled();
    await nextPoll();
    expect(doorCalls().length).toBe(before);
  });

  it("keeps waiting while no admin has joined it", async () => {
    api.on("/api/devices/poll", { body: { approved_as: null } }, "POST");
    const page = renderRouted();
    await askThrough(/This is a scanning station/, "Shelf phone");
    await nextPoll();
    await waitFor(() => expect(polls()).toHaveLength(1));
    expect(polls()[0]?.body).toEqual({ secret: "the-polling-secret" });
    expect(page.path()).toBe("/");
    expect(screen.getByText("ABCD-2345")).toBeVisible();
  });

  it("opens the enrolment of the kind the admin chose, not the kind it asked as", async () => {
    api.on("/api/devices/poll", { body: { approved_as: "station" } }, "POST");
    const page = renderRouted();
    await askThrough(/This is a Lectern/, "Reading room");
    await nextPoll();
    expect(await screen.findByText("station enrolment")).toBeVisible();
    expect(page.path()).toBe("/enrol#the-polling-secret");
  });

  it("opens a Lectern's enrolment once an admin joins it as one", async () => {
    api.on("/api/devices/poll", { body: { approved_as: "visitor" } }, "POST");
    const page = renderRouted();
    await askThrough(/This is a Lectern/, "Reading room");
    await nextPoll();
    expect(await screen.findByText("Lectern enrolment")).toBeVisible();
    expect(page.path()).toBe("/visit/enrol#the-polling-secret");
  });

  it("polls again after a dropped poll", async () => {
    api.on("/api/devices/poll", { status: 503, body: { detail: "" } }, "POST");
    renderRouted();
    await askThrough(/This is a scanning station/, "Shelf phone");
    await nextPoll();
    await waitFor(() => expect(polls()).toHaveLength(1));
    await nextPoll();
    await waitFor(() => expect(polls()).toHaveLength(2));
    expect(screen.getByText("ABCD-2345")).toBeVisible();
  });

  it("stops polling once the server no longer knows the secret, and offers a new ask", async () => {
    api.on("/api/devices/poll", { status: 403, body: { detail: "" } }, "POST");
    renderRouted();
    await askThrough(/This is a scanning station/, "Shelf phone");
    await nextPoll();
    expect(
      await screen.findByText(/No admin joined this device in time/),
    ).toBeVisible();
    await nextPoll();
    expect(polls()).toHaveLength(1);
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Ask again" }));
    expect(screen.getByLabelText("A name for this device")).toBeVisible();
  });

  it("says a proxy signing people in is why it cannot ask", async () => {
    api.on(
      "/api/devices/ask",
      {
        status: 409,
        body: { detail: { message: "refused", code: "station_under_proxy" } },
      },
      "POST",
    );
    renderRouted();
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", { name: /This is a scanning station/ }),
    );
    await user.type(screen.getByLabelText("A name for this device"), "Desk");
    await user.click(screen.getByRole("button", { name: "Ask an admin" }));
    expect(
      await screen.findByText(/while a proxy signs people in/),
    ).toBeVisible();
  });

  it("does not blame HTTPS for a 409 that carries a code it does not know", async () => {
    api.on(
      "/api/devices/ask",
      {
        status: 409,
        body: {
          detail: { message: "refused", code: "lectern_outside_a_library" },
        },
      },
      "POST",
    );
    renderRouted();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /This is a Lectern/ }));
    await user.type(screen.getByLabelText("A name for this device"), "Hall");
    await user.click(screen.getByRole("button", { name: "Ask an admin" }));
    expect(
      await screen.findByText("Could not ask an admin. Try again."),
    ).toBeVisible();
    expect(screen.queryByText(/served over HTTPS/)).toBeNull();
  });

  it("says too many devices are asking when the server is at its cap", async () => {
    api.on("/api/devices/ask", { status: 429, body: { detail: "" } }, "POST");
    renderRouted();
    const user = userEvent.setup();
    await user.click(
      screen.getByRole("button", { name: /This is a scanning station/ }),
    );
    await user.type(screen.getByLabelText("A name for this device"), "Desk");
    await user.click(screen.getByRole("button", { name: "Ask an admin" }));
    expect(
      await screen.findByText(/Too many devices are asking/),
    ).toBeVisible();
  });
});

describe("the legal pages under the doors", () => {
  it("links the library's imprint on a library", async () => {
    onALibraryWithAnImprint(api);
    render();
    expect(
      await screen.findByRole("link", { name: "Imprint" }),
    ).toHaveAttribute("href", "/legal/imprint");
  });
});
