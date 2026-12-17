/**
 * Tests for
 * src/pages/SettingsPage/PublicCatalogueSettingsPage/PublicCatalogueSettingsPage.tsx.
 *
 * The screen that publishes a catalogue, which is the one setting in this
 * application that makes rows readable with no session at all. Three things are
 * asserted and the third is the one that matters:
 *
 * 1. publishing is disabled until library mode is on, which is advice to this
 *    client (the guarantee is on the server, in
 *    `settings_store.public_catalogue_is_published`);
 * 2. turning it **off** is immediate, because making something less public is
 *    not a decision anybody needs protecting from;
 * 3. turning it **on** goes through a confirmation that **names what becomes
 *    public**, rather than asking "are you sure".
 */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fc from "fast-check";
import { beforeEach, describe, expect, it } from "vitest";

import PublicCatalogueSettingsPage from "../../../../src/pages/SettingsPage/PublicCatalogueSettingsPage";
import { mockApi, renderWithProviders, type MockApi } from "../../../utils";
import { answersOf } from "../../../lib/schemaArbitrary";
import { holds, PROFILE, PROPERTY, witness } from "../../../property";
import { forget, overSchema } from "../../../schemaPage";

let api: MockApi;

const BASE = {
  google_books_enabled: false,
  google_books_api_key_preview: "",
  has_google_books_api_key: false,
  goodreads_lookup_enabled: false,
  default_locale: "en",
  library_mode: false,
  public_catalogue_enabled: false,
  public_catalogue_indexing_enabled: false,
  public_catalogue_published: false,
  sru_server_enabled: false,
  oai_provider_enabled: false,
  oai_admin_email: "",
  public_availability_enabled: false,
};

function settings(overrides: Record<string, unknown> = {}) {
  api.on(/\/api\/settings$/, { body: { ...BASE, ...overrides } });
}

function render() {
  return renderWithProviders(<PublicCatalogueSettingsPage />);
}

beforeEach(() => {
  localStorage.clear();
  api = mockApi();
  api.on("/api/settings/features", {
    body: {
      goodreads_lookup_enabled: false,
      default_locale: "en",
    },
  });
  api.on("/api/news", { body: [] }, "GET");
  settings();
});

describe("PublicCatalogueSettingsPage", () => {
  it("refuses a member who is not an admin in a sentence", async () => {
    api.on(
      /\/api\/settings$/,
      { status: 403, body: { detail: "Admins only" } },
      "GET",
    );
    render();

    expect(
      await screen.findByText("Only an admin can change these."),
    ).toBeInTheDocument();
  });

  it("cannot publish while library mode is off", async () => {
    render();
    expect(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    ).toBeDisabled();
  });

  it("says why, rather than leaving a dead control", async () => {
    render();
    expect(
      await screen.findByText(
        "Turn on library mode first. A catalogue cannot be published without it.",
      ),
    ).toBeInTheDocument();
  });

  it("turns library mode on without a confirmation, since it publishes nothing", async () => {
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Catalogue this library as a library",
      }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ library_mode: true });
  });

  it("asks before publishing, and names what becomes public", async () => {
    settings({ library_mode: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );

    expect(
      await screen.findByText(/Publish this catalogue\?/),
    ).toBeInTheDocument();
    // The four sentences the dialog exists for. A dialog that only asked "are
    // you sure" would move the decision without informing it.
    expect(screen.getByText(/^Shown:/)).toBeInTheDocument();
    expect(screen.getByText(/^Not shown:/)).toBeInTheDocument();
    expect(screen.getByText(/Private books stay private/)).toBeInTheDocument();
    expect(
      screen.getByText(/Search engines are told to stay away/),
    ).toBeInTheDocument();
  });

  it("names availability in the confirmation only while it is stored on", async () => {
    settings({ library_mode: true, public_availability_enabled: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );

    expect(await screen.findByText(/^Shown as well:/)).toBeInTheDocument();
  });

  it("leaves availability out of the confirmation while it is off", async () => {
    settings({ library_mode: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );

    await screen.findByText(/Publish this catalogue\?/);
    expect(screen.queryByText(/^Shown as well:/)).not.toBeInTheDocument();
  });

  it("names the library in numbers in the confirmation while it is stored on", async () => {
    settings({ library_mode: true, public_numbers_enabled: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );

    expect(
      await screen.findByText(/^Shown as well: each ended year/),
    ).toBeInTheDocument();
  });

  it("writes nothing until the confirmation is accepted", async () => {
    settings({ library_mode: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );

    expect(api.calls.filter((call) => call.method === "PUT")).toEqual([]);
  });

  it("publishes once the confirmation is accepted", async () => {
    settings({ library_mode: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "Publish" }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ public_catalogue_enabled: true });
  });

  it("writes nothing when the confirmation is cancelled", async () => {
    settings({ library_mode: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "Cancel" }),
    );

    expect(api.calls.filter((call) => call.method === "PUT")).toEqual([]);
  });

  it("unpublishes with no confirmation at all", async () => {
    // Making something less public is not a decision anybody needs protecting
    // from, and a confirmation here would put a step between a household and
    // taking its catalogue back down.
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
    });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ public_catalogue_enabled: false });
  });

  it("confirms when library mode republishes a catalogue in one click", async () => {
    // **The second route into publishing, which had no confirmation.** With
    // the publish row stored true and library mode off, turning library mode
    // on republishes immediately, and #95's "publishing takes two deliberate
    // acts" held only on the other route.
    settings({ library_mode: false, public_catalogue_enabled: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Catalogue this library as a library",
      }),
    );

    expect(
      await screen.findByText(/Publish this catalogue\?/),
    ).toBeInTheDocument();
    expect(api.calls.filter((call) => call.method === "PUT")).toEqual([]);
  });

  it("writes only the switch that was touched when that is confirmed", async () => {
    // The confirmation is shared, so it has to write the row the reader
    // actually reached for rather than the one it was first written for.
    settings({ library_mode: false, public_catalogue_enabled: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Catalogue this library as a library",
      }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "Publish" }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ library_mode: true });
  });

  it("does not claim library mode publishes nothing when it would", async () => {
    // The hint is true in every state but this one, and this is the state a
    // household reads immediately before publishing by accident.
    settings({ library_mode: false, public_catalogue_enabled: true });
    render();

    expect(
      await screen.findByText(/turning this back on republishes/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/It publishes nothing/)).not.toBeInTheDocument();
  });

  it("still says library mode publishes nothing when it does not", async () => {
    // The diagonal. Without it the rule above is satisfied by deleting the
    // reassuring sentence altogether.
    settings({ library_mode: false, public_catalogue_enabled: false });
    render();

    expect(await screen.findByText(/It publishes nothing/)).toBeInTheDocument();
  });

  it("says before library mode goes on that it turns the overdue emails on", async () => {
    // #24: the first switch on also turns on mail to patrons and the
    // household, and the admin flipping it is told at that moment.
    settings({ library_mode: false });
    render();

    expect(
      await screen.findByText(/also turns on the overdue emails/i),
    ).toBeInTheDocument();
  });

  it("stops saying so once library mode is on", async () => {
    // The diagonal: a mode already on turns nothing on by being shown.
    settings({ library_mode: true });
    render();

    await screen.findByText(/It publishes nothing/);
    expect(
      screen.queryByText(/also turns on the overdue emails/i),
    ).not.toBeInTheDocument();
  });

  it("turns library mode off without a confirmation", async () => {
    // Only publishing is confirmed. Making something less public never is.
    settings({ library_mode: true, public_catalogue_enabled: true });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Catalogue this library as a library",
      }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ library_mode: false });
  });

  it("cannot invite a crawler to a catalogue that is not published", async () => {
    settings({ library_mode: true });
    render();
    expect(
      await screen.findByRole("checkbox", {
        name: "Let search engines index it",
      }),
    ).toBeDisabled();
  });

  it("offers a look at what a visitor sees once it is live", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
    });
    render();

    expect(
      await screen.findByRole("link", { name: "See what a visitor sees" }),
    ).toHaveAttribute("href", "/catalogue");
  });

  it("cannot serve SRU from a catalogue that is not published", async () => {
    settings({ library_mode: true, sru_server_enabled: true });
    render();
    expect(
      await screen.findByRole("checkbox", {
        name: "Serve this catalogue over SRU",
      }),
    ).toBeDisabled();
    expect(
      screen.getByText(
        "Publish the catalogue first. SRU serves only a published catalogue.",
      ),
    ).toBeInTheDocument();
  });

  it("switches SRU on for a published catalogue without a confirmation", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
    });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Serve this catalogue over SRU",
      }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ sru_server_enabled: true });
  });

  it("cannot serve OAI-PMH from a catalogue that is not published", async () => {
    settings({ library_mode: true, oai_provider_enabled: true });
    render();
    expect(
      await screen.findByRole("checkbox", {
        name: "Let aggregators harvest this catalogue over OAI-PMH",
      }),
    ).toBeDisabled();
  });

  it("cannot turn OAI-PMH on without a contact address, and says why", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
    });
    render();
    expect(
      await screen.findByRole("checkbox", {
        name: "Let aggregators harvest this catalogue over OAI-PMH",
      }),
    ).toBeDisabled();
    expect(
      screen.getByText(
        "Enter a repository contact address below first. OAI-PMH shows it to every aggregator.",
      ),
    ).toBeInTheDocument();
  });

  it("saves the contact address on its own", async () => {
    render();
    await userEvent.type(
      await screen.findByLabelText("Repository contact address"),
      "catalogue@library.example",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save address" }));

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({
      oai_admin_email: "catalogue@library.example",
    });
  });

  it("switches OAI-PMH on without writing the SRU switch", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
      oai_admin_email: "catalogue@library.example",
    });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Let aggregators harvest this catalogue over OAI-PMH",
      }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ oai_provider_enabled: true });
  });

  it("cannot show availability from a catalogue that is not published", async () => {
    settings({ library_mode: true });
    render();
    expect(
      await screen.findByRole("checkbox", {
        name: "Show whether a book is on the shelf or on loan",
      }),
    ).toBeDisabled();
  });

  it("switches availability on for a published catalogue", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
    });
    render();
    await userEvent.click(
      await screen.findByRole("checkbox", {
        name: "Show whether a book is on the shelf or on loan",
      }),
    );

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ public_availability_enabled: true });
  });

  it("switches new on the shelf off from its stored default", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: true,
      public_catalogue_published: true,
      public_new_arrivals_enabled: true,
    });
    render();
    const toggle = await screen.findByRole("checkbox", {
      name: "Show new on the shelf",
    });
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ public_new_arrivals_enabled: false });
  });

  it("switches new on the shelf off before the catalogue is published", async () => {
    settings({
      library_mode: true,
      public_catalogue_enabled: false,
      public_catalogue_published: false,
      public_new_arrivals_enabled: true,
    });
    render();
    const toggle = await screen.findByRole("checkbox", {
      name: "Show new on the shelf",
    });
    expect(toggle).toBeEnabled();
    await userEvent.click(toggle);

    const write = api.calls.find((call) => call.method === "PUT");
    expect(write?.body).toEqual({ public_new_arrivals_enabled: false });
  });

  it("cannot switch new on the shelf outside library mode", async () => {
    render();
    expect(
      await screen.findByRole("checkbox", { name: "Show new on the shelf" }),
    ).toBeDisabled();
  });

  it("reads the stored rows, not the conjunction, for the switches", async () => {
    // A publish row stored true while library mode is off is treated as off by
    // the server. The screen still has to show it as stored, or an admin turns
    // it on twice and watches it come back off.
    settings({ library_mode: false, public_catalogue_enabled: true });
    render();

    expect(
      await screen.findByRole("checkbox", {
        name: "Let anyone search this catalogue",
      }),
    ).toBeChecked();
  });
});

/** A field of an answer, or `undefined` for one that is not an object. */
const field = (body: unknown, key: string) =>
  (body as Record<string, unknown> | undefined)?.[key];

describe("PublicCatalogueSettingsPage over any answer the schema permits", () => {
  // What the page's hooks are handed is drawn from `openapi.json`, per
  // request. `tests/schemaPage.tsx` holds what the page may not do. Every
  // request this page makes for a signed in account declares a 401 beside its
  // 200, and an admin only one a 403, so both are drawn as well.
  it("is drawn a catalogue switched on and switched off", async () => {
    await witness(answersOf("get_settings"), {
      "is switched on": (answer) =>
        field(answer.body, "public_catalogue_enabled") === true,
      "is switched off": (answer) =>
        field(answer.body, "public_catalogue_enabled") === false,
    });
  });

  it("neither throws nor shows a value nobody can name", PROPERTY, async () => {
    expect(
      await holds(
        fc.gen(),
        async (answers) => {
          try {
            const rendered = await overSchema(
              <PublicCatalogueSettingsPage />,
              answers,
            );
            expect(rendered.problems).toEqual([]);
            // The page shows no string an answer carries, only switches, so
            // the reach is the publish switch an answer turned on, which is
            // off where the answer says nothing. Asked here, before `forget`
            // empties the page.
            return (
              within(rendered.container).queryByRole<HTMLInputElement>(
                "checkbox",
                { name: "Let anyone search this catalogue" },
              )?.checked === true
            );
          } finally {
            forget();
          }
        },
        {
          "ticked the publish switch the settings turned on": (_, ticked) =>
            ticked,
        },
      ),
    ).toBe(PROFILE.runs);
  });
});

async function publish(title: string, body: string) {
  await userEvent.type(
    await screen.findByRole("textbox", { name: "Headline" }),
    title,
  );
  await userEvent.type(screen.getByRole("textbox", { name: "Text" }), body);
}

const posted = () =>
  api.calls.find(
    (call) => call.method === "POST" && call.url.endsWith("/api/news"),
  )?.body;

describe("the library news", () => {
  it("publishes an item for the public catalogue alone unless its box is ticked", async () => {
    settings({ library_mode: true });
    api.on("/api/news", { status: 201, body: {} }, "POST");
    render();
    await publish("Summer hours", "Closed Mondays.");
    await userEvent.click(screen.getByRole("button", { name: "Post news" }));

    expect(posted()).toEqual({
      title: "Summer hours",
      body: "Closed Mondays.",
      on_lectern: false,
    });
  });

  it("puts an item on the Lectern too when its box is ticked", async () => {
    settings({ library_mode: true });
    api.on("/api/news", { status: 201, body: {} }, "POST");
    render();
    await publish("Reading club", "Thursdays at six.");
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Also on the Lectern" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Post news" }));

    expect(posted()).toMatchObject({ on_lectern: true });
  });

  it("edits an item whole under its own id, its Lectern box as stored", async () => {
    settings({ library_mode: true });
    api.on(
      "/api/news",
      {
        body: [
          {
            id: 4,
            title: "Reading club",
            body: "Thursdays at six.",
            on_lectern: true,
            published_at: "2026-12-01T09:00:00Z",
          },
        ],
      },
      "GET",
    );
    api.on("/api/news/4", { body: {} }, "PUT");
    render();
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const text = screen.getByRole("textbox", { name: "Text" });
    await userEvent.clear(text);
    await userEvent.type(text, "Fridays at six.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const write = api.calls.find((call) => call.method === "PUT");
    expect([write?.url, write?.body]).toEqual([
      expect.stringMatching(/\/api\/news\/4$/),
      { title: "Reading club", body: "Fridays at six.", on_lectern: true },
    ]);
  });

  it("deletes an item under its own id", async () => {
    settings({ library_mode: true });
    api.on(
      "/api/news",
      {
        body: [
          {
            id: 7,
            title: "Summer hours",
            body: "Closed Mondays.",
            on_lectern: false,
            published_at: "2026-12-01T21:00:00Z",
          },
        ],
      },
      "GET",
    );
    api.on("/api/news/7", { status: 204 }, "DELETE");
    render();
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete" }),
    );

    const removal = api.calls.find((call) => call.method === "DELETE");
    expect(removal?.url).toMatch(/\/api\/news\/7$/);
  });

  it("keeps the item in the form from being deleted under it", async () => {
    settings({ library_mode: true });
    api.on(
      "/api/news",
      {
        body: [
          {
            id: 7,
            title: "Summer hours",
            body: "Closed Mondays.",
            on_lectern: false,
            published_at: "2026-12-01T21:00:00Z",
          },
        ],
      },
      "GET",
    );
    render();
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));

    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  });

  it("says why the news did not load", async () => {
    settings({ library_mode: true });
    api.on(
      "/api/news",
      { status: 500, body: { detail: "News is down." } },
      "GET",
    );
    render();

    expect(await screen.findByText("News is down.")).toBeInTheDocument();
  });

  it("is not offered in a household, and asks nothing", async () => {
    render();
    await screen.findByRole("checkbox", {
      name: "Catalogue this library as a library",
    });

    expect(screen.queryByRole("textbox", { name: "Headline" })).toBeNull();
    expect(api.calls.some((call) => call.url.includes("/api/news"))).toBe(
      false,
    );
  });
});
