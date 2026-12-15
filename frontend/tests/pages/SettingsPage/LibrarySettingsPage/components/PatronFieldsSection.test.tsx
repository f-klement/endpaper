/** Tests for
 * src/pages/SettingsPage/LibrarySettingsPage/components/PatronFieldsSection.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PatronFieldOut } from "../../../../../src/api/generated/model";
import { ApiError } from "../../../../../src/api/mutator";
import PatronFieldsSection from "../../../../../src/pages/SettingsPage/LibrarySettingsPage/components/PatronFieldsSection";
import { renderLocalised } from "../../../../utils";

const SCHOOL: PatronFieldOut = { id: 3, name: "School class" };

type SectionProps = React.ComponentProps<typeof PatronFieldsSection>;

function renderSection(overrides: Partial<SectionProps> = {}) {
  const props: SectionProps = {
    fields: [SCHOOL],
    isBusy: false,
    error: null,
    onDefine: vi.fn<SectionProps["onDefine"]>(),
    onRename: vi.fn<SectionProps["onRename"]>((_id, _name, callbacks) =>
      callbacks.onSuccess(),
    ),
    onRemove: vi.fn<SectionProps["onRemove"]>(),
    ...overrides,
  };
  renderLocalised(<PatronFieldsSection {...props} />);
  return props;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PatronFieldsSection", () => {
  it("defines a field under the name typed, trimmed", async () => {
    const props = renderSection();

    await userEvent.type(screen.getByLabelText("Detail name"), "  Locker ");
    await userEvent.click(screen.getByRole("button", { name: "Add detail" }));

    expect(props.onDefine).toHaveBeenCalledWith("Locker");
  });

  it("keeps the name typed and shows the refusal when the server refuses a rename", async () => {
    renderSection({
      onRename: vi.fn<SectionProps["onRename"]>((_id, _name, callbacks) =>
        callbacks.onError(new Error("Another patron field has this name.")),
      ),
    });

    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getByLabelText("New name for School class");
    await userEvent.clear(box);
    await userEvent.type(box, "Locker");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByLabelText("New name for School class")).toHaveValue(
      "Locker",
    );
    expect(
      screen.getByText("Another patron field has this name."),
    ).toBeInTheDocument();
  });

  it("words a refusal past the field bound in the reader's language", () => {
    renderSection({
      error: new ApiError(
        "No more patron fields can be defined.",
        409,
        undefined,
        "fields_full",
      ),
    });

    expect(
      screen.getByText(
        "No more details can be defined. Delete one to add another.",
      ),
    ).toBeInTheDocument();
  });

  it("deletes a field only once the admin confirms", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const onRemove = vi.fn<SectionProps["onRemove"]>();
    renderSection({ onRemove });
    const remove = screen.getByRole("button", { name: "Delete" });

    await userEvent.click(remove);
    confirm.mockReturnValue(true);
    await userEvent.click(remove);

    expect(onRemove.mock.calls).toEqual([[3]]);
  });
});
