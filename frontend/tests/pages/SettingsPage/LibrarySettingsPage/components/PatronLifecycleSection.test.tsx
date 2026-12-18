/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/PatronLifecycleSection.tsx. */

import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type SettingsOut,
} from "../../../../../src/api/generated/model";
import { ApiError } from "../../../../../src/api/mutator";
import PatronLifecycleSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/PatronLifecycleSection";
import { renderLocalised } from "../../../../utils";

type SectionProps = React.ComponentProps<typeof PatronLifecycleSection>;

function renderSection(
  settings: Partial<SettingsOut> = {},
  locale: Locale = Locale.en,
) {
  const props: SectionProps = {
    settings: settings as SettingsOut,
    isSaving: false,
    saveError: null,
    onSave: vi.fn<SectionProps["onSave"]>(),
  };
  const { rerender } = renderLocalised(<PatronLifecycleSection {...props} />, {
    locale,
  });
  /** The server's answer to the last write: the section rendered with it. */
  const refuse = (saveError: unknown) =>
    rerender(<PatronLifecycleSection {...props} saveError={saveError} />);
  return { ...props, refuse };
}

/** The 409 a lifecycle write awaiting its count gets. */
function unconfirmed(
  count: number,
  counts: { lock: number; anonymise: number; delete: number },
) {
  return new ApiError(
    "Confirm their count.",
    409,
    undefined,
    "lifecycle_unconfirmed",
    count,
    undefined,
    undefined,
    counts,
  );
}

const SWITCH = /^Lock, anonymise and delete lapsed patrons/;

describe("PatronLifecycleSection", () => {
  it("is off until an admin switches it on", () => {
    renderSection();

    expect(screen.getByRole("checkbox", { name: SWITCH })).not.toBeChecked();
  });

  it("saves the switch on its own key", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: SWITCH }));

    expect(props.onSave).toHaveBeenCalledWith({
      patron_lifecycle_enabled: true,
    });
  });

  it("shows the default months before any is stored", () => {
    renderSection();

    expect(screen.getByLabelText("Lock after (months)")).toHaveValue(24);
    expect(screen.getByLabelText("Anonymise after (months)")).toHaveValue(30);
    expect(screen.getByLabelText("Delete after (months)")).toHaveValue(36);
  });

  it("saves the three months together once one is changed", async () => {
    const user = userEvent.setup();
    const props = renderSection({ patron_lock_months: 12 });

    fireEvent.change(screen.getByLabelText("Delete after (months)"), {
      target: { value: "48" },
    });
    await user.click(screen.getByRole("button", { name: "Save months" }));

    expect(props.onSave).toHaveBeenCalledWith({
      patron_lock_months: 12,
      patron_anonymise_months: 30,
      patron_delete_months: 48,
    });
  });

  it("offers no save for a count the server would refuse", () => {
    renderSection();

    fireEvent.change(screen.getByLabelText("Lock after (months)"), {
      target: { value: "0" },
    });

    expect(screen.queryByRole("button", { name: "Save months" })).toBeNull();
  });

  it("switches on with the count it showed once the admin confirms it", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: SWITCH }));
    props.refuse(unconfirmed(3, { lock: 1, anonymise: 0, delete: 2 }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "1 locked, 0 anonymised, 2 deleted",
    );
    await user.click(screen.getByRole("button", { name: "Switch on" }));

    expect(props.onSave).toHaveBeenLastCalledWith({
      patron_lifecycle_enabled: true,
      patron_lifecycle_confirm_count: 3,
    });
  });

  it("confirms the months it counted, not a draft edited under the count", async () => {
    const user = userEvent.setup();
    const props = renderSection({ patron_lifecycle_enabled: true });

    fireEvent.change(screen.getByLabelText("Lock after (months)"), {
      target: { value: "12" },
    });
    await user.click(screen.getByRole("button", { name: "Save months" }));
    props.refuse(unconfirmed(5, { lock: 5, anonymise: 0, delete: 0 }));
    fireEvent.change(screen.getByLabelText("Delete after (months)"), {
      target: { value: "13" },
    });
    await user.click(
      screen.getByRole("button", { name: "Confirm and save months" }),
    );

    expect(props.onSave).toHaveBeenLastCalledWith({
      patron_lock_months: 12,
      patron_anonymise_months: 30,
      patron_delete_months: 36,
      patron_lifecycle_confirm_count: 5,
    });
  });

  it("confirms the second save's months when a second save came before the confirm", async () => {
    const user = userEvent.setup();
    const props = renderSection({ patron_lifecycle_enabled: true });

    fireEvent.change(screen.getByLabelText("Delete after (months)"), {
      target: { value: "13" },
    });
    await user.click(screen.getByRole("button", { name: "Save months" }));
    props.refuse(unconfirmed(7, { lock: 0, anonymise: 0, delete: 7 }));
    fireEvent.change(screen.getByLabelText("Delete after (months)"), {
      target: { value: "36" },
    });
    fireEvent.change(screen.getByLabelText("Lock after (months)"), {
      target: { value: "12" },
    });
    await user.click(screen.getByRole("button", { name: "Save months" }));
    props.refuse(unconfirmed(5, { lock: 5, anonymise: 0, delete: 0 }));
    await user.click(
      screen.getByRole("button", { name: "Confirm and save months" }),
    );

    expect(props.onSave).toHaveBeenLastCalledWith({
      patron_lock_months: 12,
      patron_anonymise_months: 30,
      patron_delete_months: 36,
      patron_lifecycle_confirm_count: 5,
    });
  });

  it("counts a stage the server named no figure for as none", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: SWITCH }));
    props.refuse(
      new ApiError("Confirm.", 409, undefined, "lifecycle_unconfirmed", 4),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "0 locked, 0 anonymised, 0 deleted",
    );
  });

  it("offers no confirm for an unconfirmed refusal that carries no count", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: SWITCH }));
    props.refuse(
      new ApiError(
        "Confirm the count.",
        409,
        undefined,
        "lifecycle_unconfirmed",
      ),
    );

    expect(screen.getByText("Confirm the count.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Switch on" })).toBeNull();
  });

  it("shows another refusal in the server's words with nothing to confirm", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: SWITCH }));
    props.refuse(
      new ApiError(
        "Admins only.",
        403,
        undefined,
        "forbidden",
        3,
        undefined,
        undefined,
        {
          lock: 3,
        },
      ),
    );

    expect(screen.getByText("Admins only.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Switch on" })).toBeNull();
  });

  it("shows a failure that is no answer from the server with nothing to confirm", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: SWITCH }));
    props.refuse(new Error("The save broke."));

    expect(screen.getByText("The save broke.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Switch on" })).toBeNull();
  });

  it("speaks German", () => {
    renderSection({}, Locale.de);

    expect(screen.getByLabelText("Sperren nach (Monaten)")).toBeInTheDocument();
  });
});
