/**
 * Tests for
 * src/pages/SettingsPage/WelcomeSettingsPage/WelcomeSettingsPage.tsx.
 *
 * What the admin page sends and when: a new picture's bytes and crop in one
 * multipart request on Save and not before, a reframed picture's crop with no
 * bytes, a delete only once the admin confirms it, and nothing at all to a
 * member or in a household, who meet the 404 page. The decoder and the canvas
 * are stood in on the global, since a test DOM has neither.
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  FeatureFlagsOut,
  WelcomeScreen,
} from "../../../../src/api/generated/model";
import WelcomeSettingsPage from "../../../../src/pages/SettingsPage/WelcomeSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";

let api: MockApi;

const TOKEN = "0123456789abcdef";

const SCREEN: WelcomeScreen = {
  images: [],
  show_name: true,
  show_hours: true,
  show_prompt: true,
  interval_seconds: 60,
  pattern: "seigaiha",
};

const ONE_PICTURE: WelcomeScreen = {
  ...SCREEN,
  images: [
    {
      token: TOKEN,
      url: `/api/welcome/images/${TOKEN}`,
      fit: "fill",
      focus_x: 0.3,
      focus_y: 0.4,
      zoom: 1.5,
    },
  ],
};

function features(libraryMode: boolean) {
  const flags: FeatureFlagsOut = {
    default_locale: "en",
    goodreads_lookup_enabled: false,
    library_mode: libraryMode,
  };
  api.on("/api/settings/features", { body: flags });
}

function welcome(answer: WelcomeScreen) {
  api.on(/\/api\/welcome\/settings$/, { body: answer }, "GET");
}

/** Stand in a decoder and a canvas, so a picked file becomes a small JPEG. */
function decodable() {
  vi.stubGlobal("createImageBitmap", async () => ({
    width: 1600,
    height: 1200,
    close: () => {},
  }));
  vi.stubGlobal(
    "OffscreenCanvas",
    class {
      getContext() {
        return { fillRect: () => {}, drawImage: () => {} };
      }
      async convertToBlob() {
        return new Blob(["jpeg"], { type: "image/jpeg" });
      }
    },
  );
}

/** The requests that change something: everything but a read. */
function writes() {
  return api.calls.filter((call) => call.method !== "GET");
}

/** Every request under the welcome screen's own routes. */
function welcomeCalls() {
  return api.calls.filter((call) => call.url.includes("/api/welcome"));
}

function render(isAdmin = true) {
  return renderWithProviders(<WelcomeSettingsPage isAdmin={isAdmin} />);
}

/** Pick a file and wait for the editor it opens. */
async function pickPicture() {
  const user = userEvent.setup();
  render();
  await user.upload(
    await screen.findByLabelText("Add a picture"),
    new File(["raw"], "hall.png", { type: "image/png" }),
  );
  const editor = await screen.findByRole("region", { name: "Framing" });
  return { user, editor };
}

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  features(true);
  welcome(SCREEN);
  api.on("/api/library/profile", {
    body: { name: "Town Library", opening_hours: null },
  });
});

describe("WelcomeSettingsPage, a new picture", () => {
  it("sends nothing when the framing is cancelled", async () => {
    decodable();
    const { user, editor } = await pickPicture();

    await user.click(within(editor).getByRole("button", { name: "Cancel" }));

    expect(
      screen.queryByRole("region", { name: "Framing" }),
    ).not.toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("sends the bytes and the crop in one multipart request on Save", async () => {
    decodable();
    api.on("/api/welcome/images", { body: ONE_PICTURE }, "POST");
    const { user, editor } = await pickPicture();

    await user.click(within(editor).getByRole("radio", { name: "Fit" }));
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    await vi.waitFor(() => expect(writes()).toHaveLength(1));
    const [sent] = writes();
    expect(sent?.method).toBe("POST");
    expect(sent?.url).toMatch(/\/api\/welcome\/images$/);
    const body = sent?.body;
    expect(body).toBeInstanceOf(FormData);
    const form = body as FormData;
    expect(form.get("fit")).toBe("fit");
    expect(form.get("focus_x")).toBe("0.5");
    expect(form.get("focus_y")).toBe("0.5");
    expect(form.get("zoom")).toBe("1");
    const file = form.get("file");
    expect(file).toBeInstanceOf(File);
    expect((file as File).type).toBe("image/jpeg");
  });

  it("draws the picked picture from a data URL", async () => {
    decodable();
    const { editor } = await pickPicture();

    for (const img of editor.querySelectorAll("img")) {
      expect(img.getAttribute("src")).toMatch(/^data:image\/jpeg;base64,/);
    }
    expect(editor.querySelectorAll("img")).toHaveLength(2);
  });

  it("says so and sends nothing where the browser cannot read the picture", async () => {
    vi.stubGlobal("createImageBitmap", async () => {
      throw new DOMException("undecodable", "InvalidStateError");
    });
    const user = userEvent.setup();
    render();

    await user.upload(
      await screen.findByLabelText("Add a picture"),
      new File(["raw"], "hall.heic", { type: "image/heic" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This browser cannot read that picture",
    );
    expect(writes()).toEqual([]);
  });

  it("says the picture is too large and sends nothing when no quality fits the cap", async () => {
    vi.stubGlobal("createImageBitmap", async () => ({
      width: 3840,
      height: 3840,
      close: () => {},
    }));
    vi.stubGlobal(
      "OffscreenCanvas",
      class {
        getContext() {
          return { fillRect: () => {}, drawImage: () => {} };
        }
        async convertToBlob() {
          return new Blob([new Uint8Array(5 * 1024 * 1024 + 1)]);
        }
      },
    );
    const user = userEvent.setup();
    render();

    await user.upload(
      await screen.findByLabelText("Add a picture"),
      new File(["raw"], "noise.png", { type: "image/png" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That picture is too large to send",
    );
    expect(
      screen.queryByRole("region", { name: "Framing" }),
    ).not.toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("drops a refused upload's error once a later write succeeds", async () => {
    decodable();
    api.on(
      "/api/welcome/images",
      { status: 413, body: { detail: "Image must be 5 MB or smaller" } },
      "POST",
    );
    api.on(/\/api\/welcome\/settings$/, { body: SCREEN }, "PUT");
    const { user, editor } = await pickPicture();

    await user.click(within(editor).getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText("Image must be 5 MB or smaller"),
    ).toBeInTheDocument();
    await user.click(screen.getByLabelText("The library's name"));

    await vi.waitFor(() =>
      expect(writes().map((call) => call.method)).toEqual(["POST", "PUT"]),
    );
    await vi.waitFor(() =>
      expect(
        screen.queryByText("Image must be 5 MB or smaller"),
      ).not.toBeInTheDocument(),
    );
  });
});

describe("WelcomeSettingsPage, a saved picture", () => {
  it("sends the new crop and no bytes when it is reframed", async () => {
    welcome(ONE_PICTURE);
    api.on(`/api/welcome/images/${TOKEN}`, { body: ONE_PICTURE }, "PATCH");
    const user = userEvent.setup();
    render();

    await user.click(
      await screen.findByRole("button", { name: "Frame picture 1" }),
    );
    const editor = screen.getByRole("region", { name: "Framing" });
    await user.click(within(editor).getByRole("radio", { name: "Stretch" }));
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    await vi.waitFor(() => expect(writes()).toHaveLength(1));
    const [sent] = writes();
    expect(sent?.method).toBe("PATCH");
    expect(sent?.url).toMatch(new RegExp(`/api/welcome/images/${TOKEN}$`));
    expect(sent?.body).toEqual({
      fit: "stretch",
      focus_x: 0.3,
      focus_y: 0.4,
      zoom: 1.5,
    });
  });

  it("asks before deleting, and sends nothing when the admin declines", async () => {
    welcome(ONE_PICTURE);
    const asked = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    render();

    await user.click(
      await screen.findByRole("button", { name: "Delete picture 1" }),
    );

    expect(asked).toHaveBeenCalledWith(
      "Delete picture 1? It leaves the welcome screen at once and cannot be undone.",
    );
    expect(writes()).toEqual([]);
  });

  it("deletes once the admin confirms", async () => {
    welcome(ONE_PICTURE);
    api.on(`/api/welcome/images/${TOKEN}`, { body: SCREEN }, "DELETE");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    render();

    await user.click(
      await screen.findByRole("button", { name: "Delete picture 1" }),
    );

    await vi.waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]?.method).toBe("DELETE");
    expect(writes()[0]?.url).toMatch(
      new RegExp(`/api/welcome/images/${TOKEN}$`),
    );
  });
});

describe("WelcomeSettingsPage, who is shown it", () => {
  it("draws the 404 page to a member and asks nothing of the welcome routes", async () => {
    render(false);

    expect(await screen.findByText("Nothing here")).toBeInTheDocument();
    expect(welcomeCalls()).toEqual([]);
  });

  it("draws the 404 page in a household and asks nothing of the welcome routes", async () => {
    features(false);
    render(true);

    expect(await screen.findByText("Nothing here")).toBeInTheDocument();
    expect(welcomeCalls()).toEqual([]);
    expect(
      api.calls.filter((call) => call.url.includes("/api/library/profile")),
    ).toEqual([]);
  });

  it("draws the editor to an admin in library mode", async () => {
    render(true);

    expect(await screen.findByLabelText("Add a picture")).toBeInTheDocument();
    expect(welcomeCalls().map((call) => call.method)).toEqual(["GET"]);
  });
});

describe("WelcomeSettingsPage, an answer", () => {
  it("draws the server's defaults for settings an answer leaves out", async () => {
    welcome({ images: [] });
    render(true);

    expect(
      await screen.findByLabelText(/^Seconds each picture stays/),
    ).toHaveValue(60);
    expect(screen.getByLabelText("The library's name")).toBeChecked();
    expect(screen.getByLabelText("Today's opening hours")).toBeChecked();
    expect(
      screen.getByLabelText("The invitation to search the catalogue"),
    ).toBeChecked();
    expect(screen.getByLabelText("Pattern without a picture")).toHaveValue(
      "seigaiha",
    );
  });
});
