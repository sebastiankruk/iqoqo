// Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.

import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, describe, it, expect, beforeEach } from "vitest";
import { ManualEntryForm } from "@/components/scanner/manual-entry-form";
import * as apiClient from "@/lib/api/client";

// Mock the API client so no real network requests are made
vi.mock("@/lib/api/client", () => ({
  apiFetch: vi.fn(),
  apiClient: { get: vi.fn() },
}));

// Mock sonner toast so no real DOM notifications are triggered
vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock("@/lib/api/escalations", () => ({
  useCreateNewMediaTypeEscalation: () => ({
    mutate: vi.fn(),
    isPending: false,
  }),
}));

describe("ManualEntryForm", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders all form fields correctly with initial values", () => {
    const mockSubmit = vi.fn();
    const mockCancel = vi.fn();

    render(
      <ManualEntryForm
        onSubmit={mockSubmit}
        onCancel={mockCancel}
        initialIdentifier="9780131103627"
        initialFormat="book"
      />
    );

    expect(screen.getByText("Manual Item Entry")).toBeInTheDocument();
    expect(screen.getByDisplayValue("9780131103627")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Book (Generic)")).toBeInTheDocument();
  });

  it("handles form submission with correct data", async () => {
    const mockSubmit = vi.fn().mockResolvedValue(undefined);
    const mockCancel = vi.fn();

    render(<ManualEntryForm onSubmit={mockSubmit} onCancel={mockCancel} />);

    // Fill required field
    fireEvent.change(screen.getByLabelText(/Title \*/i), {
      target: { value: "The C Programming Language" },
    });

    // Fill optional fields
    fireEvent.change(screen.getByLabelText(/Creator\(s\)/i), {
      target: { value: "Brian W. Kernighan, Dennis M. Ritchie" },
    });
    fireEvent.change(screen.getByLabelText(/Publisher/i), {
      target: { value: "Prentice Hall" },
    });

    const submitBtn = screen.getByRole("button", { name: /Save Manual Entry/i });
    expect(submitBtn).not.toBeDisabled();

    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockSubmit).toHaveBeenCalledWith({
        title: "The C Programming Language",
        authors: "Brian W. Kernighan, Dennis M. Ritchie",
        identifier: "",
        publisher: "Prentice Hall",
        year: "",
        format: "book",
        coverFile: null,
      });
    });
  });

  it("triggers onCancel when close button is clicked", () => {
    const mockSubmit = vi.fn();
    const mockCancel = vi.fn();

    render(<ManualEntryForm onSubmit={mockSubmit} onCancel={mockCancel} />);

    const cancelBtn = screen.getByRole("button", { name: /Close manual entry/i });
    fireEvent.click(cancelBtn);

    expect(mockCancel).toHaveBeenCalledOnce();
  });

  it("renders a cover file input for manual cover upload", () => {
    const mockSubmit = vi.fn();
    const mockCancel = vi.fn();

    render(<ManualEntryForm onSubmit={mockSubmit} onCancel={mockCancel} />);

    expect(screen.getByLabelText(/Manual Cover Upload/i)).toBeInTheDocument();
    const fileInput = document.querySelector('input[type="file"]');
    expect(fileInput).toBeInTheDocument();
    expect(fileInput).toHaveAttribute("accept", "image/*");
  });

  /**
   * Phase 4 (0.7.8) – UX Polish: Lookup Loading State
   *
   * Verifies that while a slow ISBN/barcode metadata lookup is in-flight:
   * - A spinner ("Searching...") button appears in the DOM
   * - The lookup button and identifier input are both disabled (preventing double-click)
   * - After the promise resolves, all controls re-enable
   */
  it("Phase 4: displays a loading state and prevents double clicks during metadata lookup", async () => {
    const user = userEvent.setup();

    // Intercept apiFetch to simulate a slow network response
    let resolveApi!: (value: unknown) => void;
    const slowPromise = new Promise(resolve => {
      resolveApi = resolve;
    });
    vi.mocked(apiClient.apiFetch).mockReturnValue(slowPromise as never);

    render(<ManualEntryForm onSubmit={vi.fn()} onCancel={vi.fn()} />);

    // Type an identifier to enable the Lookup button
    const identifierInput = screen.getByPlaceholderText(/9780261102385/i);
    await user.type(identifierInput, "9780141182803");

    const lookupButton = screen.getByRole("button", { name: /Look up metadata for identifier/i });

    // Click Lookup – this should fire handleLookup and set isLookingUp=true
    await user.click(lookupButton);

    // Assert Phase 4 UX: spinner text appears and controls are locked
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Look up metadata for identifier/i })).toBeDisabled();
    });
    expect(identifierInput).toBeDisabled();
    // The submit button must also be disabled during lookup
    expect(screen.getByRole("button", { name: /Save Manual Entry/i })).toBeDisabled();

    // Resolve the slow promise to simulate network response arriving
    act(() => {
      resolveApi({ title: "1984", authors: "George Orwell", year: "1949" });
    });

    // Assert that controls re-enable once the promise settles
    await waitFor(() => {
      expect(identifierInput).not.toBeDisabled();
    });
    expect(screen.getByRole("button", { name: /Look up metadata for identifier/i })).not.toBeDisabled();
  });

  it("renders thumbnail preview upon gallery file selection and supports removal", async () => {
    const mockSubmit = vi.fn().mockResolvedValue(undefined);
    const mockCancel = vi.fn();

    render(<ManualEntryForm onSubmit={mockSubmit} onCancel={mockCancel} />);

    // Check single upload button is rendered when no file
    const uploadBtn = screen.getByRole("button", { name: /Upload Cover/i });
    expect(uploadBtn).toBeInTheDocument();

    // Clicking Upload Cover opens dialog with source choices
    fireEvent.click(uploadBtn);
    const choosePhotosBtn = screen.getByRole("button", { name: /Choose from Photos/i });
    expect(choosePhotosBtn).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Take Photo/i })).toBeInTheDocument();

    // Select Choose from Photos to trigger gallery picker
    fireEvent.click(choosePhotosBtn);

    const file = new File(["dummy cover data"], "custom-cover.jpg", { type: "image/jpeg" });
    const galleryInput = document.getElementById("manual-cover-gallery") as HTMLInputElement;

    fireEvent.change(galleryInput, { target: { files: [file] } });

    // Thumbnail preview rendered
    await waitFor(() => {
      expect(screen.getByAltText(/Cover preview/i)).toBeInTheDocument();
      expect(screen.getByText("custom-cover.jpg")).toBeInTheDocument();
    });

    // Remove cover
    const removeBtn = screen.getByRole("button", { name: /Remove/i });
    fireEvent.click(removeBtn);

    await waitFor(() => {
      expect(screen.queryByAltText(/Cover preview/i)).not.toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Upload Cover/i })).toBeInTheDocument();
    });
  });

  it("submits staged cover file in form submission payload", async () => {
    const mockSubmit = vi.fn().mockResolvedValue(undefined);
    const mockCancel = vi.fn();

    const initialCover = new File(["test image"], "initial-photo.png", { type: "image/png" });

    render(
      <ManualEntryForm
        onSubmit={mockSubmit}
        onCancel={mockCancel}
        initialTitle="Cover Test Book"
        initialCoverFile={initialCover}
      />
    );

    // Initial cover preview is immediately rendered
    expect(screen.getByAltText(/Cover preview/i)).toBeInTheDocument();
    expect(screen.getByText("initial-photo.png")).toBeInTheDocument();

    const submitBtn = screen.getByRole("button", { name: /Save Manual Entry/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(mockSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          title: "Cover Test Book",
          coverFile: initialCover,
        })
      );
    });
  });

  it("passes ?format=lego on inline lookup and preserves LEGO format", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.apiFetch).mockResolvedValueOnce({
      title: "Sagrada Família",
      category: "lego",
      format: "standard_set",
      set_number: "21065-1",
    } as never);

    const mockSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <ManualEntryForm
        onSubmit={mockSubmit}
        onCancel={vi.fn()}
        initialFormat={"lego" as never}
        initialIdentifier="21065"
      />
    );

    await user.click(screen.getByRole("button", { name: /Look up metadata for identifier/i }));

    await waitFor(() => {
      expect(apiClient.apiFetch).toHaveBeenCalledWith("/lookup/21065?format=lego");
    });

    await waitFor(() => {
      expect(screen.getByDisplayValue("Sagrada Família")).toBeInTheDocument();
    });
    expect(screen.getByLabelText(/^Format$/i)).toHaveValue("standard_set");
  });

  it("passes ?format=technic_set on inline lookup and preserves specific LEGO sub-format", async () => {
    const user = userEvent.setup();
    vi.mocked(apiClient.apiFetch).mockResolvedValueOnce({
      title: "Bugatti Chiron",
      category: "lego",
      format: "standard_set",
      set_number: "42083-1",
    } as never);

    render(
      <ManualEntryForm
        onSubmit={vi.fn()}
        onCancel={vi.fn()}
        initialFormat={"technic_set" as never}
        initialIdentifier="42083"
      />
    );

    await user.click(screen.getByRole("button", { name: /Look up metadata for identifier/i }));

    await waitFor(() => {
      expect(apiClient.apiFetch).toHaveBeenCalledWith("/lookup/42083?format=technic_set");
    });
    expect(screen.getByLabelText(/^Format$/i)).toHaveValue("technic_set");
  });
});
