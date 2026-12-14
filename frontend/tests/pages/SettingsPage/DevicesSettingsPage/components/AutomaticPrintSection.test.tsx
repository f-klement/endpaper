/** Tests for DevicesSettingsPage/components/AutomaticPrintSection.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type SettingsOut,
} from "../../../../../src/api/generated/model";
import AutomaticPrintSection from "../../../../../src/pages/SettingsPage/DevicesSettingsPage/components/AutomaticPrintSection";
import { renderLocalised } from "../../../../utils";

type SectionProps = React.ComponentProps<typeof AutomaticPrintSection>;

const LABELS = /^Queue labels when a copy is numbered/;
const CARD = /^Queue a card when a card number is issued/;
const NOTICES = /^Queue a letter for an overdue patron without email/;

function renderSection(
  settings: Partial<SettingsOut> = {},
  locale: Locale = Locale.en,
) {
  const props: SectionProps = {
    settings: settings as SettingsOut,
    isSaving: false,
    onSave: vi.fn<SectionProps["onSave"]>(),
  };
  renderLocalised(<AutomaticPrintSection {...props} />, { locale });
  return props;
}

describe("AutomaticPrintSection", () => {
  it("shows every switch off when nothing is stored", () => {
    renderSection();

    expect(screen.getByRole("checkbox", { name: LABELS })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: CARD })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: NOTICES })).not.toBeChecked();
  });

  it("saves the label switch on its own key", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: LABELS }));

    expect(props.onSave).toHaveBeenCalledWith({
      print_labels_at_accession: true,
    });
  });

  it("saves the card switch on its own key", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: CARD }));

    expect(props.onSave).toHaveBeenCalledWith({ print_card_at_issue: true });
  });

  it("saves the overdue letter switch on its own key", async () => {
    const user = userEvent.setup();
    const props = renderSection();

    await user.click(screen.getByRole("checkbox", { name: NOTICES }));

    expect(props.onSave).toHaveBeenCalledWith({ print_overdue_notices: true });
  });

  it("turns a stored switch off", async () => {
    const user = userEvent.setup();
    const props = renderSection({
      print_labels_at_accession: true,
      print_card_at_issue: true,
    });

    await user.click(screen.getByRole("checkbox", { name: CARD }));

    expect(props.onSave).toHaveBeenCalledWith({ print_card_at_issue: false });
  });

  it("speaks German", () => {
    renderSection({}, Locale.de);

    expect(
      screen.getByRole("checkbox", { name: /^Etiketten einreihen/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("checkbox", { name: /^Einen Ausweis einreihen/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("checkbox", { name: /^Ein Mahnschreiben einreihen/ }),
    ).toBeInTheDocument();
  });
});
