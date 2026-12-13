import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SourceCitations } from "./SourceCitations";

describe("SourceCitations", () => {
  it("renders nothing when sources are empty", () => {
    const { container } = render(<SourceCitations sources={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it("displays primary citation with additional count and toggles expanded list", () => {
    render(
      <SourceCitations
        sources={[
          {
            document_id: "doc-1",
            document_title: "Roadside Policy Manual",
            page: 2,
            section: "Towing Limits",
            chunk_id: "c-1",
            score: 0.92,
          },
          {
            document_id: "doc-1",
            document_title: "Roadside Policy Manual",
            page: 5,
            section: "Battery Service",
            chunk_id: "c-2",
            score: 0.87,
          },
          {
            document_id: "doc-2",
            document_title: "Coverage Handbook With An Extraordinarily Long Title For Wrapping Checks",
            page: 1,
            section: null,
            chunk_id: "c-3",
            score: 0.81,
          },
        ]}
      />
    );

    const toggle = screen.getByRole("button", {
      name: /Source: Roadside Policy Manual > Towing Limits \(p\. 2\) \(\+2 more\)/i,
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAttribute("aria-controls");
    expect(screen.queryByRole("list", { name: "Source references" })).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");

    const list = screen.getByRole("list", { name: "Source references" });
    expect(list).toBeInTheDocument();
    expect(screen.getByText(/Battery Service/)).toBeInTheDocument();
    expect(
      screen.getByText(
        "Coverage Handbook With An Extraordinarily Long Title For Wrapping Checks"
      )
    ).toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Source references" })).not.toBeInTheDocument();
  });
});
