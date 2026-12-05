/** Tests for src/pages/BookDetail/components/OpenAccessPanel. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  type OpenAccessOfferOut,
} from "../../../../src/api/generated/model";
import OpenAccessPanel from "../../../../src/pages/BookDetail/components/OpenAccessPanel";
import { renderLocalised } from "../../../utils";

const DOI = "10.11647/obp.0095";
const COPY = "https://doi.org/10.11647/obp.0095";

function offerOf(
  overrides: Partial<OpenAccessOfferOut> = {},
): OpenAccessOfferOut {
  return {
    doi: DOI,
    doi_stored: false,
    open_copy: {
      url: COPY,
      license: "cc-by",
      host_type: "publisher",
      version: "publishedVersion",
    },
    link_stored: false,
    copy_asked: true,
    ...overrides,
  };
}

function renderPanel(
  offer: OpenAccessOfferOut | null,
  { locale = Locale.en }: { locale?: Locale } = {},
) {
  const onAsk = vi.fn<() => void>();
  const onAccept = vi.fn<(halves: { doi: boolean; link: boolean }) => void>();
  renderLocalised(
    <OpenAccessPanel
      offer={offer}
      onAsk={onAsk}
      isAsking={false}
      onAccept={onAccept}
      isAccepting={false}
      error={null}
    />,
    { locale },
  );
  return { onAsk, onAccept };
}

describe("the open access offer on the book page", () => {
  it("asks nobody until the button is pressed", async () => {
    const { onAsk } = renderPanel(null);

    await userEvent.click(
      screen.getByRole("button", { name: "Look for a free online copy" }),
    );

    expect(onAsk).toHaveBeenCalledOnce();
  });

  it("shows the copy with Unpaywall's words, opening elsewhere without an opener", () => {
    renderPanel(offerOf());

    const link = screen.getByRole("link", { name: COPY });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("cc-by, publishedVersion")).toBeInTheDocument();
    expect(screen.getByText(`DOI found: ${DOI}`)).toBeInTheDocument();
  });

  it("keeps both halves with one press", async () => {
    const { onAccept } = renderPanel(offerOf());

    await userEvent.click(screen.getByRole("button", { name: "Keep both" }));

    expect(onAccept).toHaveBeenCalledWith({ doi: true, link: true });
  });

  it("offers only the half the book does not carry yet", async () => {
    const { onAccept } = renderPanel(offerOf({ doi_stored: true }));

    expect(screen.queryByRole("button", { name: "Keep the DOI" })).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: "Keep the link" }),
    );

    expect(onAccept).toHaveBeenCalledWith({ doi: false, link: true });
  });

  it("says Unpaywall was not asked while no contact address is set", () => {
    renderPanel(offerOf({ open_copy: null, copy_asked: false }));

    expect(screen.getByText(/Unpaywall was not asked/)).toBeInTheDocument();
  });

  it("says nothing of Unpaywall when Crossref registers no DOI", () => {
    renderPanel(offerOf({ doi: null, open_copy: null, copy_asked: false }));

    expect(screen.queryByText(/Unpaywall/)).toBeNull();
  });

  it("says in German when Crossref registers no DOI", () => {
    renderPanel(offerOf({ doi: null, open_copy: null }), { locale: Locale.de });

    expect(
      screen.getByText("Crossref verzeichnet keine DOI für dieses Buch."),
    ).toBeInTheDocument();
  });
});
