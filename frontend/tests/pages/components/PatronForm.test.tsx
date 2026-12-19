/** Tests for src/pages/components/PatronForm: the register form two pages hold. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type PatronCategoryOut,
  type PatronCreate,
} from "../../../src/api/generated/model";
import { ApiError } from "../../../src/api/mutator";
import { PatronForm } from "../../../src/pages/components";
import { BLANK_DRAFT } from "../../../src/pages/types";
import { renderLocalised } from "../../utils";

const CHILDREN: PatronCategoryOut = {
  id: 7,
  name: "Children",
  patron_count: 0,
  created_at: "2026-11-01T00:00:00Z",
  retired_at: null,
};

function renderForm(error: unknown = null) {
  const onSubmit = vi.fn<(body: PatronCreate) => void>();
  renderLocalised(
    <PatronForm
      title="Register a patron"
      initial={BLANK_DRAFT}
      submitLabel="Register"
      busyLabel="Registering..."
      isSaving={false}
      error={error}
      onSubmit={onSubmit}
      onClose={() => {}}
    />,
  );
  return onSubmit;
}

describe("PatronForm", () => {
  it("sends every value trimmed and every empty box as nothing", async () => {
    const onSubmit = renderForm();
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "  Lovelace ");
    await user.type(screen.getByLabelText("Given names"), " Ada  ");
    await user.type(screen.getByLabelText(/^Card number/), "A-1001");
    await user.type(screen.getByLabelText("Phone"), "   ");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(onSubmit).toHaveBeenCalledWith({
      surname: "Lovelace",
      given_names: "Ada",
      preferred_name: null,
      card_number: "A-1001",
      email: null,
      phone: null,
      street: null,
      house_number: null,
      postcode: null,
      city: null,
      expires_on: null,
      category_id: null,
      fee_exempt: false,
      extra_fields: [],
    });
  });

  it("holds the submit button while the surname is only spaces", async () => {
    renderForm();
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "   ");
    await user.type(screen.getByLabelText(/^Card number/), "A-1001");

    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
  });

  it("sends a patron with no given names when that box is left empty", async () => {
    const onSubmit = renderForm();
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "Ode");
    await user.type(screen.getByLabelText(/^Card number/), "K-41");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ surname: "Ode", given_names: null }),
    );
  });

  it("holds the submit on a blank card number where none is issued, as on an edit", async () => {
    renderForm();
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "Lovelace");

    expect(screen.getByRole("button", { name: "Register" })).toBeDisabled();
  });

  it("sends a blank card number as null where the server issues one", async () => {
    const onSubmit = vi.fn<(body: PatronCreate) => void>();
    renderLocalised(
      <PatronForm
        title="Register a patron"
        initial={BLANK_DRAFT}
        issuesCard
        submitLabel="Register"
        busyLabel="Registering..."
        isSaving={false}
        error={null}
        onSubmit={onSubmit}
        onClose={() => {}}
      />,
    );
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.type(screen.getByLabelText(/^Card number/), "   ");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ card_number: null }),
    );
  });

  it("asks to be warned of a duplicate on registering, and registers anyway once warned", async () => {
    const onSubmit = vi.fn<(body: PatronCreate) => void>();
    const { rerender } = renderLocalised(registering(onSubmit, null));
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.click(screen.getByRole("button", { name: "Register" }));

    rerender(registering(onSubmit, DUPLICATE));
    expect(screen.getByText(/may already be registered/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(
      onSubmit.mock.calls.map(([body]) => body.warn_of_duplicates),
    ).toEqual([true, undefined]);
  });

  it("asks to be warned again when the name is changed after a warning", async () => {
    const onSubmit = vi.fn<(body: PatronCreate) => void>();
    const { rerender } = renderLocalised(registering(onSubmit, null));
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.click(screen.getByRole("button", { name: "Register" }));

    rerender(registering(onSubmit, DUPLICATE));
    await user.type(screen.getByLabelText("Surname"), " Byron");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(
      onSubmit.mock.calls.map(([body]) => [
        body.surname,
        body.warn_of_duplicates,
      ]),
    ).toEqual([
      ["Lovelace", true],
      ["Lovelace Byron", true],
    ]);
  });

  it("sends the value typed in a field an admin defined", async () => {
    const onSubmit = vi.fn<(body: PatronCreate) => void>();
    renderLocalised(
      <PatronForm
        title="Register a patron"
        initial={BLANK_DRAFT}
        submitLabel="Register"
        busyLabel="Registering..."
        isSaving={false}
        error={null}
        fields={[{ id: 3, name: "School class" }]}
        onSubmit={onSubmit}
        onClose={() => {}}
      />,
    );
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.type(screen.getByLabelText(/^Card number/), "A-1001");
    await user.type(screen.getByLabelText("School class"), " 4b ");
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        extra_fields: [{ field_id: 3, value: "4b" }],
      }),
    );
  });

  it("shows the server's refusal inside the form", () => {
    renderForm(
      new ApiError("Another patron already carries this card number.", 409),
    );

    expect(
      screen.getByText("Another patron already carries this card number."),
    ).toBeInTheDocument();
  });

  it("words a card number shaped like a copy's in the reader's language", () => {
    renderLocalised(
      <PatronForm
        title="Register a patron"
        initial={BLANK_DRAFT}
        submitLabel="Register"
        busyLabel="Registering..."
        isSaving={false}
        error={
          new ApiError(
            "This card number reads as a copy's number or an ISBN. Choose another.",
            409,
            undefined,
            "card_copy_shaped",
          )
        }
        onSubmit={() => {}}
        onClose={() => {}}
      />,
      { locale: Locale.de },
    );

    expect(screen.getByText(/Wähl eine andere\./)).toBeInTheDocument();
  });

  it("draws no fee terms where no categories are offered", () => {
    renderForm();

    expect(screen.queryByLabelText("Category")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^No fees/)).not.toBeInTheDocument();
  });

  it("sends the chosen category and the no fees mark", async () => {
    const onSubmit = vi.fn<(body: PatronCreate) => void>();
    renderLocalised(
      <PatronForm
        title="Register a patron"
        initial={BLANK_DRAFT}
        submitLabel="Register"
        busyLabel="Registering..."
        isSaving={false}
        error={null}
        categories={[CHILDREN]}
        onSubmit={onSubmit}
        onClose={() => {}}
      />,
    );
    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Surname"), "Lovelace");
    await user.type(screen.getByLabelText(/^Card number/), "A-1001");
    await user.selectOptions(screen.getByLabelText("Category"), "Children");
    await user.click(screen.getByLabelText(/^No fees/));
    await user.click(screen.getByRole("button", { name: "Register" }));

    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ category_id: 7, fee_exempt: true }),
    );
  });

  it("words a retired category's refusal in the reader's language", () => {
    renderForm(
      new ApiError(
        "Category unavailable",
        422,
        undefined,
        "category_unavailable",
      ),
    );

    expect(
      screen.getByText(
        "This category is retired or no longer exists. Choose another.",
      ),
    ).toBeInTheDocument();
  });

  it("offers no forgetting box on a form opened without one", () => {
    renderForm();

    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("sends the forgetting switch when the desk changes it", async () => {
    const onSubmit = renderEdit(false);
    const user = userEvent.setup();

    await user.click(
      screen.getByRole("checkbox", { name: /^Forgets returned loans/ }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSubmit.mock.lastCall?.[0].forgets_returned_loans).toBe(true);
  });

  it("leaves the forgetting switch out when the desk did not change it", async () => {
    const onSubmit = renderEdit(true);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSubmit).toHaveBeenCalledOnce();
    expect(onSubmit.mock.lastCall?.[0]).not.toHaveProperty(
      "forgets_returned_loans",
    );
  });

  it("sends only the courtesy mail the desk changed", async () => {
    const onSubmit = renderEdit(false);
    const user = userEvent.setup();

    await user.click(
      screen.getByRole("checkbox", { name: "A loan is due soon" }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    const body = onSubmit.mock.lastCall?.[0];
    expect(body).toMatchObject({ wants_due_soon_mail: false });
    expect(body).not.toHaveProperty("wants_pickup_mail");
    expect(body).not.toHaveProperty("wants_expiry_mail");
  });

  it("turns the automatic renewal off for a patron at the desk", async () => {
    const onSubmit = renderEdit(false);
    const user = userEvent.setup();

    await user.click(
      screen.getByRole("checkbox", {
        name: "Renew loans by themselves where their category's terms do",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(onSubmit.mock.lastCall?.[0]).toMatchObject({
      wants_auto_renewal: false,
    });
  });
});

/** The server's answer when the body may repeat a registered patron. */
const DUPLICATE = new ApiError(
  "Possible duplicate",
  409,
  undefined,
  "possible_duplicate",
);

/** The registering form, as the patron register draws it. */
function registering(onSubmit: (body: PatronCreate) => void, error: unknown) {
  return (
    <PatronForm
      title="Register a patron"
      initial={BLANK_DRAFT}
      issuesCard
      submitLabel="Register"
      busyLabel="Registering..."
      isSaving={false}
      error={error}
      onSubmit={onSubmit}
      onClose={() => {}}
    />
  );
}

/** The edit of a registered patron, the switch read off the record. */
function renderEdit(initialForgets: boolean) {
  const onSubmit = vi.fn<(body: PatronCreate) => void>();
  renderLocalised(
    <PatronForm
      title="Edit"
      initial={{
        ...BLANK_DRAFT,
        surname: "Lovelace",
        given_names: "Ada",
        card_number: "A-1001",
      }}
      submitLabel="Save"
      busyLabel="Saving..."
      isSaving={false}
      error={null}
      initialForgets={initialForgets}
      initialMails={{
        wants_pickup_mail: true,
        wants_due_soon_mail: true,
        wants_expiry_mail: true,
        wants_auto_renewal: true,
      }}
      onSubmit={onSubmit}
      onClose={() => {}}
    />,
  );
  return onSubmit;
}
