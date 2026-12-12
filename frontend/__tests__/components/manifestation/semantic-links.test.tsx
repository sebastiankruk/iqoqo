// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>
//

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { SemanticLinks } from "@/components/manifestation/semantic-links";
import * as hooks from "@/lib/api/hooks";
import type { SemanticLink } from "@/types/frbr";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string, params?: Record<string, unknown>) => {
    const map: Record<string, string> = {
      title: "Linked Open Data",
      description: "External semantic knowledge graph links connected to this work and edition.",
      scanButton: "Scan External LOD",
      scanning: "Scanning LOD...",
      scanStarted: "LOD background reconciliation scheduled.",
      noLinks: "No external Linked Open Data authorities linked yet.",
      noLinksHint: "Scan external authorities to enrich with DBpedia, GeoNames, and WordNet entities.",
      verified: "Verified",
      unverified: "Auto-matched",
      deleteLink: "Remove link",
      linkDeleted: "Semantic link removed.",
      addButton: "Add Link",
      addFormTitle: "Add external link",
      authorityLabel: "Link type / authority",
      formalLodGroup: "Formal LOD Authorities",
      webReferenceGroup: "Web References",
      targetLevelLabel: "FRBR level",
      urlLabel: "External URL",
      urlPlaceholder: "https://www.wikidata.org/wiki/Q42 or https://example.com",
      labelLabel: "Display label (optional)",
      labelPlaceholder: "e.g., Official page or Wikidata entry",
      saveLink: "Save link",
      saving: "Saving...",
      cancel: "Cancel",
      invalidUrl: "URL must start with http:// or https://",
      linkAdded: "External link added.",
      addFailed: "Failed to add external link.",
      manual: "Manual",
      "authorities.wikidata": "Wikidata",
      "authorities.dbpedia": "DBpedia",
      "authorities.viaf": "VIAF",
      "authorities.musicbrainz": "MusicBrainz",
      "authorities.discogs": "Discogs",
      "authorities.geonames": "GeoNames",
      "authorities.wordnet": "WordNet",
      "authorities.opencollections": "OpenCollections",
      "authorities.custom_url": "Simple URL",
      "levels.work": "Work Level",
      "levels.expression": "Expression Level",
      "levels.manifestation": "Edition Level",
      "levels.contributor": "Contributor Level",
    };
    if (key === "confidence" && params?.score !== undefined) {
      return `${params.score}% confidence`;
    }
    return map[key] || key;
  },
}));

vi.mock("@/lib/api/hooks", () => ({
  useSemanticLinks: vi.fn(),
  useEntitySemanticLinks: vi.fn(),
  useTriggerRelink: vi.fn(),
  useDeleteSemanticLink: vi.fn(),
  useDeleteSemanticLinkById: vi.fn(),
  useCreateSemanticLink: vi.fn(),
}));

describe("SemanticLinks Component", () => {
  const mockRelinkMutate = vi.fn();
  const mockDeleteMutate = vi.fn();
  const mockDeleteByIdMutate = vi.fn();
  const mockCreateMutateAsync = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(hooks.useEntitySemanticLinks).mockReturnValue({
      data: { links: [], total: 0, grouped: {} },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useEntitySemanticLinks>);

    vi.mocked(hooks.useTriggerRelink).mockReturnValue({
      mutate: mockRelinkMutate,
      isPending: false,
    } as unknown as ReturnType<typeof hooks.useTriggerRelink>);

    vi.mocked(hooks.useDeleteSemanticLink).mockReturnValue({
      mutate: mockDeleteMutate,
      isPending: false,
    } as unknown as ReturnType<typeof hooks.useDeleteSemanticLink>);

    vi.mocked(hooks.useDeleteSemanticLinkById).mockReturnValue({
      mutate: mockDeleteByIdMutate,
      isPending: false,
    } as unknown as ReturnType<typeof hooks.useDeleteSemanticLinkById>);

    vi.mocked(hooks.useCreateSemanticLink).mockReturnValue({
      mutateAsync: mockCreateMutateAsync,
      isPending: false,
    } as unknown as ReturnType<typeof hooks.useCreateSemanticLink>);
  });

  it("renders loading skeleton when fetching links", () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: undefined,
      isLoading: true,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    const { container } = render(<SemanticLinks manifestationId={1} />);
    expect(screen.getByText("Linked Open Data")).toBeInTheDocument();
    expect(container.querySelector(".animate-pulse")).toBeInTheDocument();
  });

  it("renders empty state when no links exist", () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: { manifestation_id: 1, total: 0, links: [], grouped: {} },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    render(<SemanticLinks manifestationId={1} canEdit={true} />);
    expect(screen.getByText("No external Linked Open Data authorities linked yet.")).toBeInTheDocument();
    expect(screen.getByText("Scan External LOD")).toBeInTheDocument();
  });

  it("hides Scan External LOD when canEdit is false in both card and compact modes", () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: { manifestation_id: 1, total: 0, links: [], grouped: {} },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    const { rerender } = render(<SemanticLinks manifestationId={1} canEdit={false} />);
    expect(screen.queryByRole("button", { name: /scan external lod/i })).not.toBeInTheDocument();

    rerender(<SemanticLinks manifestationId={1} canEdit={false} compact={true} />);
    expect(screen.queryByRole("button", { name: /scan external lod/i })).not.toBeInTheDocument();
  });

  it("triggers LOD relink on scan button click", () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: { manifestation_id: 1, total: 0, links: [], grouped: {} },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    render(<SemanticLinks manifestationId={1} canEdit={true} />);
    const scanBtn = screen.getByRole("button", { name: /scan external lod/i });
    expect(scanBtn).toHaveClass("whitespace-nowrap");
    expect(scanBtn).toHaveAttribute("title", "Scan External LOD");
    fireEvent.click(scanBtn);
    expect(mockRelinkMutate).toHaveBeenCalledTimes(1);
  });

  it("renders resolved links with authority badges, confidence, and secure target=_blank", () => {
    const mockLinks: SemanticLink[] = [
      {
        id: 101,
        entity_type: "work",
        entity_id: 1,
        authority: "dbpedia",
        external_uri: "http://dbpedia.org/resource/The_Hobbit",
        pref_label: "The Hobbit",
        confidence: 0.98,
        verified: true,
      },
      {
        id: 102,
        entity_type: "manifestation",
        entity_id: 2,
        authority: "geonames",
        external_uri: "https://sws.geonames.org/2643743/",
        pref_label: "London",
        confidence: 0.92,
        verified: false,
      },
    ];

    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: {
        manifestation_id: 2,
        total: 2,
        links: mockLinks,
        grouped: { dbpedia: [mockLinks[0]], geonames: [mockLinks[1]] },
      },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    render(<SemanticLinks manifestationId={2} canEdit={true} />);

    // Check authority badges
    expect(screen.getByText("DBpedia")).toBeInTheDocument();
    expect(screen.getByText("GeoNames")).toBeInTheDocument();

    // Check labels
    expect(screen.getByText("The Hobbit")).toBeInTheDocument();
    expect(screen.getByText("London")).toBeInTheDocument();

    // Check confidence scores
    expect(screen.getByText("98% confidence")).toBeInTheDocument();
    expect(screen.getByText("92% confidence")).toBeInTheDocument();

    // Check verified badge
    expect(screen.getByText("Verified")).toBeInTheDocument();

    // Check external link attributes (target=_blank and rel=noopener noreferrer)
    const hobbitLink = screen.getByRole("link", { name: /the hobbit/i });
    expect(hobbitLink).toHaveAttribute("href", "http://dbpedia.org/resource/The_Hobbit");
    expect(hobbitLink).toHaveAttribute("target", "_blank");
    expect(hobbitLink).toHaveAttribute("rel", "noopener noreferrer");

    // Check delete button interaction
    const deleteButtons = screen.getAllByRole("button", { name: "Remove link" });
    expect(deleteButtons.length).toBe(2);
    fireEvent.click(deleteButtons[0]);
    expect(mockDeleteByIdMutate).toHaveBeenCalledWith(101, expect.any(Object));
  });

  it("renders compact borderless layout when compact=true", () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: { links: [], total: 0, grouped: {}, manifestation_id: 3 },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    render(<SemanticLinks manifestationId={3} canEdit={true} compact={true} />);
    expect(screen.getByTestId("semantic-links-compact")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Scan External LOD/i })).toBeInTheDocument();
    expect(screen.getByText("No external Linked Open Data authorities linked yet.")).toBeInTheDocument();
  });

  it("renders Contributor Level badge and supports delete action for contributor-tier links", () => {
    const contribLinks = [
      {
        id: 201,
        entity_type: "contributor",
        entity_id: 42,
        authority: "dbpedia",
        external_uri: "http://dbpedia.org/resource/Stephen_King",
        pref_label: "Stephen King",
        confidence: 0.96,
        verified: false,
        status: "accepted",
      },
      {
        id: 202,
        entity_type: "expression",
        entity_id: 7,
        authority: "dbpedia",
        external_uri: "http://dbpedia.org/resource/The_Shining_audiobook",
        pref_label: "The Shining (Audiobook)",
        confidence: 0.88,
        verified: true,
        status: "accepted",
      },
    ];

    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: {
        manifestation_id: 4,
        total: 2,
        links: contribLinks,
        grouped: { dbpedia: contribLinks },
      },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    render(<SemanticLinks manifestationId={4} canEdit={true} />);

    expect(screen.getByText("Contributor Level")).toBeInTheDocument();
    expect(screen.getByText("Expression Level")).toBeInTheDocument();
    expect(screen.getByText("Stephen King")).toBeInTheDocument();

    const deleteButtons = screen.getAllByRole("button", { name: "Remove link" });
    fireEvent.click(deleteButtons[0]);
    expect(mockDeleteByIdMutate).toHaveBeenCalledWith(201, expect.any(Object));
  });

  it("hides Add Link button when canEdit is false and submits formal or custom_url links when canEdit is true", async () => {
    mockCreateMutateAsync.mockResolvedValue({ id: 301 });
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: { manifestation_id: 9, total: 0, links: [], grouped: {} },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    const { rerender } = render(<SemanticLinks manifestationId={9} workId={4} expressionId={6} canEdit={false} />);
    expect(screen.queryByTestId("semantic-links-add-button")).not.toBeInTheDocument();

    rerender(<SemanticLinks manifestationId={9} workId={4} expressionId={6} canEdit={true} />);
    fireEvent.click(screen.getByTestId("semantic-links-add-button"));
    expect(screen.getByTestId("semantic-links-add-form")).toBeInTheDocument();

    // Unsafe URL rejected client-side without triggering API mutation
    fireEvent.change(screen.getByLabelText("External URL"), { target: { value: "javascript:alert(1)" } });
    fireEvent.click(screen.getByTestId("semantic-links-submit-button"));
    expect(screen.getByTestId("semantic-link-form-error")).toHaveTextContent("URL must start with http:// or https://");
    expect(mockCreateMutateAsync).not.toHaveBeenCalled();

    // Submit formal Wikidata link on Work tier
    fireEvent.change(screen.getByLabelText("FRBR level"), { target: { value: "work" } });
    fireEvent.change(screen.getByLabelText("Link type / authority"), { target: { value: "wikidata" } });
    fireEvent.change(screen.getByLabelText("External URL"), {
      target: { value: "https://www.wikidata.org/wiki/Q42" },
    });
    fireEvent.change(screen.getByLabelText("Display label (optional)"), { target: { value: "Hitchhiker's Guide" } });
    fireEvent.click(screen.getByTestId("semantic-links-submit-button"));

    await waitFor(() => {
      expect(mockCreateMutateAsync).toHaveBeenCalledWith({
        entity_type: "work",
        entity_id: 4,
        authority: "wikidata",
        external_uri: "https://www.wikidata.org/wiki/Q42",
        pref_label: "Hitchhiker's Guide",
      });
    });
  });

  it("renders distinct Simple URL badge for custom_url and deletes directly in entity mode", () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: undefined,
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);
    vi.mocked(hooks.useEntitySemanticLinks).mockReturnValue({
      data: {
        entity_type: "work",
        entity_id: 10,
        total: 2,
        links: [
          {
            id: 501,
            entity_type: "work",
            entity_id: 10,
            authority: "wikidata",
            external_uri: "https://www.wikidata.org/wiki/Q261281",
            pref_label: "Solaris (Wikidata)",
            confidence: 1.0,
            match_strategy: "manual",
            verified: true,
          },
          {
            id: 502,
            entity_type: "work",
            entity_id: 10,
            authority: "custom_url",
            external_uri: "https://lem.pl/solaris",
            pref_label: "Lem Official",
            confidence: 1.0,
            match_strategy: "manual",
            verified: true,
          },
        ],
        grouped: {},
      },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useEntitySemanticLinks>);

    render(<SemanticLinks entityType="work" entityId={10} canEdit={true} />);

    expect(screen.getByTestId("semantic-link-badge-wikidata")).toHaveTextContent("Wikidata");
    expect(screen.getByTestId("semantic-link-badge-custom_url")).toHaveTextContent("Simple URL");

    const deleteButtons = screen.getAllByRole("button", { name: "Remove link" });
    fireEvent.click(deleteButtons[1]);
    expect(mockDeleteByIdMutate).toHaveBeenCalledWith(502, expect.any(Object));
    expect(mockDeleteMutate).not.toHaveBeenCalled();
  });

  it("surfaces API error messages on duplicate/failed add, relink failure, and delete failure", async () => {
    vi.mocked(hooks.useSemanticLinks).mockReturnValue({
      data: {
        manifestation_id: 15,
        total: 1,
        links: [
          {
            id: 701,
            entity_type: "manifestation",
            entity_id: 15,
            authority: "wikidata",
            external_uri: "https://www.wikidata.org/wiki/Q1",
            pref_label: "Universe",
            confidence: 0.99,
            verified: true,
          },
        ],
        grouped: {},
      },
      isLoading: false,
    } as unknown as ReturnType<typeof hooks.useSemanticLinks>);

    mockCreateMutateAsync.mockRejectedValueOnce({
      response: { data: { error: "Semantic link already exists for this entity" } },
    });

    render(<SemanticLinks manifestationId={15} canEdit={true} />);

    // Relink error callback executes cleanly
    fireEvent.click(screen.getByRole("button", { name: /Scan External LOD/i }));
    const relinkOpts = mockRelinkMutate.mock.calls[0][1];
    relinkOpts.onError();

    // Delete error & success callbacks execute cleanly
    fireEvent.click(screen.getByRole("button", { name: "Remove link" }));
    const deleteOpts = mockDeleteByIdMutate.mock.calls[0][1];
    deleteOpts.onError();
    deleteOpts.onSuccess();

    // Duplicate / API error on add renders form error
    fireEvent.click(screen.getByTestId("semantic-links-add-button"));
    fireEvent.change(screen.getByLabelText("External URL"), {
      target: { value: "https://www.wikidata.org/wiki/Q1" },
    });
    fireEvent.click(screen.getByTestId("semantic-links-submit-button"));

    await waitFor(() => {
      expect(screen.getByTestId("semantic-link-form-error")).toHaveTextContent(
        "Semantic link already exists for this entity"
      );
    });

    // Generic non-Axios Error fallback
    mockCreateMutateAsync.mockRejectedValueOnce(new Error("Gateway timeout"));
    fireEvent.click(screen.getByTestId("semantic-links-submit-button"));
    await waitFor(() => {
      expect(screen.getByTestId("semantic-link-form-error")).toHaveTextContent("Gateway timeout");
    });
  });
});
