/** Tests for src/pages/CollectionsPage/components/MoveRule.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import MoveRule from "../../../../src/pages/CollectionsPage/components/MoveRule";
import { makeCollection, resetIds } from "../../../factories";
import { renderLocalised } from "../../../utils";

beforeEach(resetIds);

type Props = React.ComponentProps<typeof MoveRule>;

const NEW = makeCollection({ id: 1, name: "New" });
const FICTION = makeCollection({ id: 2, name: "Fiction" });
const ARCHIVE = makeCollection({
  id: 3,
  name: "Archive",
  access: "restricted",
});

function renderRule(overrides: Partial<Props> = {}) {
  const props: Props = {
    collection: NEW,
    collections: [NEW, FICTION, ARCHIVE],
    isBusy: false,
    onSetMoves: vi.fn<Props["onSetMoves"]>(),
    ...overrides,
  };
  renderLocalised(<MoveRule {...props} />);
  return props;
}

describe("MoveRule", () => {
  it("offers neither the collection itself nor an admins only one as the destination", async () => {
    renderRule();

    await userEvent.click(
      screen.getByRole("button", { name: "Move copies on by themselves" }),
    );

    expect(
      screen.getAllByRole("option").map((option) => option.textContent),
    ).toEqual(["Fiction"]);
  });

  it("sends the days and the destination together", async () => {
    const props = renderRule();

    await userEvent.click(
      screen.getByRole("button", { name: "Move copies on by themselves" }),
    );
    const days = screen.getByRole("spinbutton", { name: "Days after adding" });
    await userEvent.clear(days);
    await userEvent.type(days, "45");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(props.onSetMoves).toHaveBeenCalledWith(NEW, {
      days: 45,
      destinationId: 2,
    });
  });

  it("saves only a whole number of days from 1 to 3650", async () => {
    renderRule();

    await userEvent.click(
      screen.getByRole("button", { name: "Move copies on by themselves" }),
    );
    const days = screen.getByRole("spinbutton", { name: "Days after adding" });
    const save = screen.getByRole("button", { name: "Save" });
    const allows = async (typed: string) => {
      await userEvent.clear(days);
      await userEvent.type(days, typed);
      return !(save as HTMLButtonElement).disabled;
    };

    expect({
      "0": await allows("0"),
      "1": await allows("1"),
      "3650": await allows("3650"),
      "3651": await allows("3651"),
      "1.5": await allows("1.5"),
    }).toEqual({
      "0": false,
      "1": true,
      "3650": true,
      "3651": false,
      "1.5": false,
    });
  });

  it("opens on the destination the rule already names", async () => {
    const poetry = makeCollection({ id: 4, name: "Poetry" });
    const moving = { ...NEW, moves_after_days: 30, moves_to_collection_id: 4 };
    renderRule({ collection: moving, collections: [moving, FICTION, poetry] });

    await userEvent.click(
      screen.getByRole("button", { name: "Move copies on by themselves" }),
    );

    expect(
      screen.getByRole<HTMLSelectElement>("combobox", {
        name: "Move to",
      }).value,
    ).toBe("4");
  });

  it("saves the first offered destination when the rule names one the picker does not offer", async () => {
    const moving = { ...NEW, moves_after_days: 30, moves_to_collection_id: 9 };
    const props = renderRule({
      collection: moving,
      collections: [moving, FICTION, ARCHIVE],
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Move copies on by themselves" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(props.onSetMoves).toHaveBeenCalledWith(moving, {
      days: 30,
      destinationId: 2,
    });
  });

  it("offers an admins only collection no rule", () => {
    renderRule({ collection: ARCHIVE });

    expect(
      screen.queryByRole("button", { name: "Move copies on by themselves" }),
    ).toBeNull();
  });

  it("stops a rule with null", async () => {
    const moving = { ...NEW, moves_after_days: 30, moves_to_collection_id: 2 };
    const props = renderRule({ collection: moving });

    await userEvent.click(
      screen.getByRole("button", { name: "Stop moving copies on" }),
    );

    expect(props.onSetMoves).toHaveBeenCalledWith(moving, null);
  });
});
