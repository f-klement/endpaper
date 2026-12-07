/** Tests for src/components/ConfirmDialog.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import ConfirmDialog from "../../src/components/ConfirmDialog";
import { renderLocalised } from "../utils";

function ask(confirmDisabled = false) {
  const onConfirm = vi.fn<() => void>();
  const onClose = vi.fn<() => void>();
  renderLocalised(
    <ConfirmDialog
      title="Declare this loan lost?"
      confirmLabel="Declare lost"
      confirmDisabled={confirmDisabled}
      onConfirm={onConfirm}
      onClose={onClose}
    >
      <p>The loan closes as lost.</p>
    </ConfirmDialog>,
  );
  return { onConfirm, onClose };
}

describe("ConfirmDialog", () => {
  it("says what confirming does under its title", () => {
    ask();

    expect(
      screen.getByRole("dialog", { name: "Declare this loan lost?" }),
    ).toHaveTextContent("The loan closes as lost.");
  });

  it("acts and closes on confirm", async () => {
    const { onConfirm, onClose } = ask();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Declare lost" }));

    expect(onConfirm).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("acts once on a second click landing before the close", async () => {
    const { onConfirm } = ask();
    const user = userEvent.setup();
    const confirm = screen.getByRole("button", { name: "Declare lost" });

    await user.click(confirm);
    await user.click(confirm);

    expect(onConfirm).toHaveBeenCalledOnce();
  });

  it("closes without acting on cancel", async () => {
    const { onConfirm, onClose } = ask();

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Cancel" }));

    expect(onConfirm).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("acts on nothing while the way forward is held shut", async () => {
    const { onConfirm } = ask(true);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Declare lost" }));

    expect(onConfirm).not.toHaveBeenCalled();
  });
});
