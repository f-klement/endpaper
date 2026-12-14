/** Tests for src/pages/CollectionsPage/components/CollectionCard.tsx. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CollectionCard from "../../../../src/pages/CollectionsPage/components/CollectionCard";
import { makeCollection, resetIds } from "../../../factories";
import { renderLocalised } from "../../../utils";

beforeEach(resetIds);

type Props = React.ComponentProps<typeof CollectionCard>;

function renderCard(overrides: Partial<Props> = {}) {
  const props: Props = {
    collection: makeCollection({ id: 3, name: "Ebooks", book_count: 12 }),
    isBusy: false,
    onRename: vi.fn<Props["onRename"]>(),
    onSetPrefix: vi.fn<Props["onSetPrefix"]>(),
    onDelete: vi.fn<Props["onDelete"]>(),
    ...overrides,
  };
  renderLocalised(<CollectionCard {...props} />);
  return props;
}

describe("CollectionCard", () => {
  it("links into the library filtered to this collection", () => {
    renderCard();

    expect(
      screen.getByRole("link", { name: "Show these books" }),
    ).toHaveAttribute("href", "/?collection=3");
  });

  it("sends the new name once", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("  Digital  ");
    const props = renderCard();

    await userEvent.click(screen.getByRole("button", { name: "Rename" }));

    expect(props.onRename).toHaveBeenCalledWith(props.collection, "Digital");
  });

  it("does nothing when the rename is cancelled", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(null);
    const props = renderCard();

    await userEvent.click(screen.getByRole("button", { name: "Rename" }));

    expect(props.onRename).not.toHaveBeenCalled();
  });

  it("does nothing when the rename is left empty", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("   ");
    const props = renderCard();

    await userEvent.click(screen.getByRole("button", { name: "Rename" }));

    expect(props.onRename).not.toHaveBeenCalled();
  });

  it("says how many books a delete would unfile", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const props = renderCard();

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(confirm.mock.calls[0]?.[0]).toContain("12 books");
    expect(props.onDelete).not.toHaveBeenCalled();
  });
});

describe("CollectionCard and the reserved mark", () => {
  it("says a reserved collection is not for loan", () => {
    renderCard({ collection: makeCollection({ access: "reserved" }) });
    expect(screen.getByText("Not for loan")).toBeInTheDocument();
  });

  it("offers a member no control over the mark", () => {
    renderCard();
    expect(
      screen.queryByRole("button", { name: "Mark not for loan" }),
    ).not.toBeInTheDocument();
  });

  it("lets an admin mark an open collection reserved", async () => {
    const props = renderCard({
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Mark not for loan" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(
      props.collection,
      "reserved",
    );
  });

  it("lets an admin open a reserved collection again", async () => {
    const props = renderCard({
      collection: makeCollection({ access: "reserved" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Lend as usual" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(props.collection, "open");
  });
});

describe("CollectionCard and the admins only mark", () => {
  it("says a restricted collection is for admins only", () => {
    renderCard({ collection: makeCollection({ access: "restricted" }) });
    expect(screen.getByText("Admins only")).toBeInTheDocument();
  });

  it("offers a member no control over the admins only mark", () => {
    renderCard();
    expect(
      screen.queryByRole("button", { name: "Mark admins only" }),
    ).not.toBeInTheDocument();
  });

  it("lets an admin mark an open collection admins only", async () => {
    const props = renderCard({
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Mark admins only" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(
      props.collection,
      "restricted",
    );
  });

  it("lets an admin show a restricted collection to every member again", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const props = renderCard({
      collection: makeCollection({ access: "restricted" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Show to every member" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(props.collection, "open");
  });
});

describe("CollectionCard and the approval mark", () => {
  it("says a collection is lent with an admin's approval", () => {
    renderCard({ collection: makeCollection({ access: "approval" }) });
    expect(
      screen.getByText("Lent with an admin's approval"),
    ).toBeInTheDocument();
  });

  it("offers a member no control over the approval mark", () => {
    renderCard();
    expect(
      screen.queryByRole("button", { name: "Lend with an admin's approval" }),
    ).not.toBeInTheDocument();
  });

  it("lets an admin mark an open collection lent with approval", async () => {
    const props = renderCard({
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Lend with an admin's approval" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(
      props.collection,
      "approval",
    );
  });

  it("lets an admin lend an approval collection as usual again", async () => {
    const props = renderCard({
      collection: makeCollection({ access: "approval" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Lend as usual" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(props.collection, "open");
  });

  it("offers no approval mark on a restricted collection", () => {
    renderCard({
      collection: makeCollection({ access: "restricted" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });
    expect(
      screen.queryByRole("button", { name: "Lend with an admin's approval" }),
    ).not.toBeInTheDocument();
  });
});

describe("CollectionCard and leaving the admins only mark", () => {
  it("offers no not for loan mark on a restricted collection", () => {
    renderCard({
      collection: makeCollection({ access: "restricted" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });
    expect(
      screen.queryByRole("button", { name: "Mark not for loan" }),
    ).not.toBeInTheDocument();
  });

  it("keeps a restricted collection when showing it to every member is cancelled", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const props = renderCard({
      collection: makeCollection({ name: "Vault", access: "restricted" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Show to every member" }),
    );

    expect(confirm.mock.calls[0]?.[0]).toContain("visible to them");
    expect(props.onSetAccess).not.toHaveBeenCalled();
  });

  it("says a delete shows a restricted collection's books to every member", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderCard({
      collection: makeCollection({ access: "restricted", book_count: 4 }),
    });

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));

    expect(confirm.mock.calls[0]?.[0]).toContain("every member can then see");
  });
});

describe("CollectionCard and the reading room mark", () => {
  it("says a reading room collection is lent for the day", () => {
    renderCard({ collection: makeCollection({ access: "reading_room" }) });
    expect(
      screen.getByText("Reading room: lent for the day"),
    ).toBeInTheDocument();
  });

  it("offers a member no control over the reading room mark", () => {
    renderCard();
    expect(
      screen.queryByRole("button", { name: "Lend in the reading room only" }),
    ).not.toBeInTheDocument();
  });

  it("lets an admin mark an open collection reading room only, once", async () => {
    const props = renderCard({
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Lend in the reading room only" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledTimes(1);
    expect(props.onSetAccess).toHaveBeenCalledWith(
      props.collection,
      "reading_room",
    );
  });

  it("lets an admin lend a reading room collection as usual again", async () => {
    const props = renderCard({
      collection: makeCollection({ access: "reading_room" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Lend as usual" }),
    );

    expect(props.onSetAccess).toHaveBeenCalledWith(props.collection, "open");
  });

  it("offers no reading room mark on a restricted collection", () => {
    renderCard({
      collection: makeCollection({ access: "restricted" }),
      onSetAccess: vi.fn<NonNullable<Props["onSetAccess"]>>(),
    });
    expect(
      screen.queryByRole("button", { name: "Lend in the reading room only" }),
    ).not.toBeInTheDocument();
  });
});

describe("CollectionCard and the call number prefix", () => {
  it("shows the prefix its call numbers start with", () => {
    renderCard({ collection: makeCollection({ call_number_prefix: "REF" }) });
    expect(screen.getByText("Call numbers start with REF")).toBeInTheDocument();
  });

  it("sends the new prefix trimmed", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("  REF  ");
    const props = renderCard();

    await userEvent.click(
      screen.getByRole("button", { name: "Call number prefix" }),
    );

    expect(props.onSetPrefix).toHaveBeenCalledWith(props.collection, "REF");
  });

  it("clears the prefix when it is left empty", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("   ");
    const props = renderCard({
      collection: makeCollection({ call_number_prefix: "REF" }),
    });

    await userEvent.click(
      screen.getByRole("button", { name: "Call number prefix" }),
    );

    expect(props.onSetPrefix).toHaveBeenCalledWith(props.collection, null);
  });

  it("does nothing when the prefix is cancelled", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(null);
    const props = renderCard();

    await userEvent.click(
      screen.getByRole("button", { name: "Call number prefix" }),
    );

    expect(props.onSetPrefix).not.toHaveBeenCalled();
  });
});
