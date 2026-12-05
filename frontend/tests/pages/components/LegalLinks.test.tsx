/** Tests for src/pages/components/LegalLinks.tsx: the address and the legal page links, and one page's body. */

import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Locale, type LegalPages } from "../../../src/api/generated/model";
import {
  LegalFooter,
  LegalLinks,
  LegalPageBody,
} from "../../../src/pages/components";
import {
  mockApi,
  onALibraryWithAnImprint,
  renderLocalised,
  renderWithProviders,
} from "../../utils";

const PAGES: LegalPages = {
  address: "Town Library\nMain Street 1",
  imprint: { text: "# Imprint\n\nThe town", link: "" },
  privacy: { text: "", link: "https://town.example/privacy" },
  accessibility: { text: "", link: "", conformance: "partial" },
};

describe("LegalLinks", () => {
  it("links a written page here and a hosted one where it is hosted", () => {
    renderLocalised(<LegalLinks pages={PAGES} />);
    expect(screen.getByRole("link", { name: "Imprint" })).toHaveAttribute(
      "href",
      "/legal/imprint",
    );
    expect(
      screen.getByRole("link", { name: "Privacy notice" }),
    ).toHaveAttribute("href", "https://town.example/privacy");
  });

  it("leaves out a page with neither text nor link", () => {
    renderLocalised(<LegalLinks pages={PAGES} />);
    expect(
      screen.queryByRole("link", { name: "Accessibility statement" }),
    ).not.toBeInTheDocument();
  });

  it("shows the address with its lines", () => {
    renderLocalised(<LegalLinks pages={PAGES} />);
    expect(screen.getByLabelText("Address")).toHaveTextContent(
      "Town Library Main Street 1",
    );
  });

  it("draws nothing with nothing to show", () => {
    const { container } = renderLocalised(<LegalLinks pages={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("offers each page as a button where pages open in place", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn<(kind: string) => void>();
    renderLocalised(<LegalLinks pages={PAGES} onOpen={onOpen} />);
    await user.click(screen.getByRole("button", { name: "Privacy notice" }));
    expect(onOpen).toHaveBeenCalledWith("privacy");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("names the pages in German", () => {
    renderLocalised(<LegalLinks pages={PAGES} />, { locale: Locale.de });
    expect(screen.getByRole("link", { name: "Impressum" })).toBeInTheDocument();
  });
});

describe("LegalFooter", () => {
  it("links a library's pages from its public read", async () => {
    onALibraryWithAnImprint(mockApi());
    renderWithProviders(<LegalFooter />);
    expect(
      await screen.findByRole("link", { name: "Imprint" }),
    ).toHaveAttribute("href", "/legal/imprint");
  });
});

describe("LegalPageBody", () => {
  it("draws a written page's text", () => {
    renderLocalised(<LegalPageBody kind="imprint" pages={PAGES} followable />);
    expect(
      screen.getByRole("heading", { name: "Imprint" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The town")).toBeInTheDocument();
  });

  it("states the accessibility statement's conformance status", () => {
    renderLocalised(
      <LegalPageBody kind="accessibility" pages={PAGES} followable />,
      { locale: Locale.de },
    );
    expect(
      screen.getByText(
        "Diese Website ist mit den Anforderungen an die Barrierefreiheit teilweise vereinbar.",
      ),
    ).toBeInTheDocument();
  });

  it("states no conformance status on any other page", () => {
    renderLocalised(<LegalPageBody kind="imprint" pages={PAGES} followable />, {
      locale: Locale.de,
    });
    expect(screen.queryByText(/Barrierefreiheit/)).not.toBeInTheDocument();
  });

  it("links to where a hosted page is published", () => {
    renderLocalised(<LegalPageBody kind="privacy" pages={PAGES} followable />);
    expect(
      screen.getByRole("link", { name: "https://town.example/privacy" }),
    ).toHaveAttribute("href", "https://town.example/privacy");
  });

  it("prints that address unlinked where nothing may be followed", () => {
    renderLocalised(
      <LegalPageBody kind="privacy" pages={PAGES} followable={false} />,
    );
    expect(
      screen.getByText(
        "This page is published at https://town.example/privacy.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
