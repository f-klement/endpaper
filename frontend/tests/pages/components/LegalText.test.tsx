/** Tests for src/pages/components/LegalText.tsx: an admin's text drawn as text, never as markup. */

import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import LegalText from "../../../src/pages/components/LegalText";
import { renderLocalised } from "../../utils";

describe("LegalText", () => {
  it("draws markup in the text as its characters", () => {
    const { container } = renderLocalised(
      <LegalText text={'<img src=x onerror="alert(1)"><script>x</script>'} />,
    );
    expect(container.querySelector("img, script")).toBeNull();
    expect(screen.getByText(/<script>x<\/script>/)).toBeInTheDocument();
  });

  it("draws a heading, a list and bold", () => {
    renderLocalised(<LegalText text={"## Data\n\n- **name**\n- mail"} />);
    expect(screen.getByRole("heading", { name: "Data" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByText("name").tagName).toBe("STRONG");
  });

  it("draws a web link as a link", () => {
    renderLocalised(<LegalText text="[Town](https://town.example)" />);
    expect(screen.getByRole("link", { name: "Town" })).toHaveAttribute(
      "href",
      "https://town.example",
    );
  });

  it("prints a link's words and address where nothing may be followed", () => {
    renderLocalised(
      <LegalText text="[Town](https://town.example)" followable={false} />,
    );
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText("Town (https://town.example)")).toBeInTheDocument();
  });

  it("keeps a line break inside a paragraph", () => {
    const { container } = renderLocalised(<LegalText text={"a\nb"} />);
    expect(container.querySelectorAll("br")).toHaveLength(1);
  });

  it("draws a repeated block, item, line and run under keys that never collide", () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      renderLocalised(
        <LegalText
          text={"- a\n- a\n\nTel.\nTel.\n\n**b** and **b**\n\nTel.\nTel."}
        />,
      );
      expect(screen.getAllByRole("listitem")).toHaveLength(2);
      expect(errors).not.toHaveBeenCalled();
    } finally {
      errors.mockRestore();
    }
  });
});
