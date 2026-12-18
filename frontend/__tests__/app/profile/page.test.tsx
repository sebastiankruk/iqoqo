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

// Mock the API client BEFORE importing the component
vi.mock("@/lib/api/client", () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
  apiFetch: vi.fn(),
}));

// Mock dashboard components
vi.mock("@/components/dashboard/navbar", () => ({
  /** @returns {JSX.Element} Navbar mock */
  Navbar: () => <div data-testid="navbar">Navbar</div>,
}));

vi.mock("@/components/dashboard/footer", () => ({
  /** @returns {JSX.Element} Footer mock */
  Footer: () => <div data-testid="footer">Footer</div>,
}));

// Mock useAppConfig and useProfile so they don't compete with apiFetch mocks via useQuery
vi.mock("@/lib/api/hooks", async importOriginal => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useAppConfig: vi.fn(),
    useProfile: vi.fn().mockReturnValue({ data: { role: "admin", roles: ["admin"] }, isLoading: false }),
  };
});

// Mock MyEscalations component to decouple profile page test
vi.mock("@/components/escalation/my-escalations", () => ({
  MyEscalations: () => <div data-testid="my-escalations">My Escalations</div>,
}));

// Mock export API function
vi.mock("@/lib/api/export", async importOriginal => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    downloadCollectionExport: vi.fn().mockResolvedValue(undefined),
  };
});

// Mock federation API functions
vi.mock("@/lib/api/federation", () => ({
  getFederationConsent: vi.fn().mockResolvedValue({
    user_id: "test-user-id",
    federated_profile: false,
    federated_collection: false,
    updated_at: "2026-10-16T12:00:00Z",
  }),
  updateFederationConsent: vi.fn().mockResolvedValue({
    user_id: "test-user-id",
    federated_profile: true,
    federated_collection: false,
    updated_at: "2026-10-16T12:00:00Z",
  }),
}));

import ProfilePage from "@/app/profile/page";
import { apiClient, apiFetch } from "@/lib/api/client";
import { downloadCollectionExport } from "@/lib/api/export";
import { useAppConfig } from "@/lib/api/hooks";
import * as platform from "@/lib/capacitor/platform";
import * as storage from "@/lib/capacitor/storage";

describe("ProfilePage", () => {
  const mockProfileData = {
    id: "test-user-id",
    email: "user@iqoqo.local",
    display_name: "Test User",
    avatar_url: null,
    visibility: "private" as const,
    created_at: "2026-01-01T00:00:00Z",
    consents: {
      consent_type: "all",
      is_granted: true,
      policy_version: "1.0",
      timestamp: "2026-01-01T00:00:00Z",
      telemetry: true,
      federation: false,
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();

    // Default: federation disabled (federation button won't render)
    vi.mocked(useAppConfig).mockReturnValue({ data: { federation_enabled: false, version: "0.0.7" } } as never);

    // Mock the apiFetch function to return profile data for /profile/ and empty list for /escalations/mine
    vi.mocked(apiFetch).mockImplementation((path: string) => {
      if (path === "/profile/") return Promise.resolve(mockProfileData) as never;
      if (path === "/escalations/mine") return Promise.resolve([]) as never;
      return Promise.resolve(null) as never;
    });
  });

  it("renders loading state initially, then profile data", async () => {
    render(<ProfilePage />);
    expect(screen.getByText("Loading...")).toBeInTheDocument();

    await waitFor(() => {
      // Email appears in the header and again in the email-verification card,
      // so assert on the card's explicitly-labelled element rather than
      // loosening the query to "at least one match".
      expect(screen.getByTestId("account-email")).toHaveTextContent("user@iqoqo.local");
      // Display name is in an input field
      expect(screen.getByDisplayValue("Test User")).toBeInTheDocument();
    });

    // Verify apiFetch was called with the correct path
    expect(apiFetch).toHaveBeenCalledWith("/profile/");
  });

  it("toggles GDPR consents", async () => {
    // Enable federation so the federation consent button renders
    vi.mocked(useAppConfig).mockReturnValue({ data: { federation_enabled: true, version: "0.0.7" } } as never);

    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByDisplayValue("Test User")).toBeInTheDocument();
    });

    // Mock the POST request for the consent toggle
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: {
        success: true,
        data: {},
        error: null,
      },
    } as never);

    // With federation_enabled: true, the federation button appears before telemetry
    const federationButtons = screen.getAllByRole("button", { name: /Opted/i });

    // Click the first "Opted" button — the federation one
    fireEvent.click(federationButtons[0]);

    // Assert the API was called with federation consent
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith(
        "/profile/consent",
        expect.objectContaining({
          consent_type: "federation",
          is_granted: true,
        })
      );
    });
  });

  it("toggles telemetry consent specifically", async () => {
    vi.mocked(useAppConfig).mockReturnValue({ data: { federation_enabled: false, version: "0.0.7" } } as never);

    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByDisplayValue("Test User")).toBeInTheDocument();
    });

    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: {
        success: true,
        data: {},
        error: null,
      },
    } as never);

    // Get telemetry opt-in button
    const telemetryButton = screen.getByRole("button", { name: "Opted In" });
    fireEvent.click(telemetryButton);

    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith(
        "/profile/consent",
        expect.objectContaining({
          consent_type: "telemetry",
          is_granted: false,
        })
      );
    });
  });

  it("renders export collection card with format selection and download button", async () => {
    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByText("Export Collection")).toBeInTheDocument();
    });

    const formatSelect = screen.getByLabelText("Export Format");
    expect(formatSelect).toBeInTheDocument();
    expect(formatSelect).toHaveValue("json-ld");

    const exportBtn = screen.getByRole("button", { name: "Export Collection Button" });
    expect(exportBtn).toBeInTheDocument();
    expect(exportBtn).toHaveTextContent("Download Export");
  });

  it("handles format change and triggers downloadCollectionExport", async () => {
    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByText("Export Collection")).toBeInTheDocument();
    });

    const formatSelect = screen.getByLabelText("Export Format");
    fireEvent.change(formatSelect, { target: { value: "turtle" } });
    expect(formatSelect).toHaveValue("turtle");

    const exportBtn = screen.getByRole("button", { name: "Export Collection Button" });
    fireEvent.click(exportBtn);

    await waitFor(() => {
      expect(downloadCollectionExport).toHaveBeenCalledWith("turtle");
    });
  });

  it("offers a real deletion flow instead of a disabled placeholder", async () => {
    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Delete Account" })).toBeInTheDocument();
    });

    // Account deletion is confirmed by email now, so the control is live rather
    // than permanently disabled with a "coming soon" tooltip. What this pins is
    // that it is no longer inert.
    const deleteBtn = screen.getByRole("button", { name: "Delete Account" });
    expect(deleteBtn).toBeEnabled();
    expect(deleteBtn).not.toHaveAttribute("title", expect.stringContaining("Coming in"));
    expect(screen.queryByText("Coming in v0.8.2")).not.toBeInTheDocument();
  });

  it("explains that verification is required before deletion", async () => {
    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByTestId("account-email")).toBeInTheDocument();
    });

    // An unverified address cannot delete an account, so the page has to say so
    // before the user ever reaches the dialog.
    expect(screen.getByTestId("email-unverified-state")).toBeInTheDocument();
  });

  it("renders default_item_visibility radio inputs and submits updated setting on save", async () => {
    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByDisplayValue("Test User")).toBeInTheDocument();
    });

    vi.mocked(apiClient.put).mockResolvedValueOnce({
      data: {
        success: true,
        data: {},
        error: null,
      },
    } as never);

    // Find radio button for default_item_visibility="public"
    const publicRadio = screen.getByRole("radio", {
      name: /New scanned or ingested items default to public/i,
    });
    expect(publicRadio).toBeInTheDocument();
    fireEvent.click(publicRadio);

    const saveBtn = screen.getByRole("button", { name: "Save Profile" });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(apiClient.put).toHaveBeenCalledWith(
        "/profile/",
        expect.objectContaining({
          default_item_visibility: "public",
        })
      );
    });
  });

  it("renders FederationConsentSettings when federation_enabled is true", async () => {
    vi.mocked(useAppConfig).mockReturnValue({
      data: { federation_enabled: true, version: "0.9.0" },
    } as never);

    render(<ProfilePage />);

    await waitFor(() => {
      expect(screen.getByText("Federation Privacy")).toBeInTheDocument();
    });
  });

  it("renders an explicit error alert and retry control when loading profile fails", async () => {
    vi.mocked(apiFetch).mockRejectedValueOnce(new Error("Server error 500"));

    render(<ProfilePage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Failed to load profile");
    expect(alert).toHaveTextContent("Server error 500");

    vi.mocked(apiFetch).mockResolvedValueOnce(mockProfileData as never);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    await waitFor(() => {
      expect(screen.getByDisplayValue("Test User")).toBeInTheDocument();
    });
  });

  it("logs out through apiClient and removes auth token on native mobile", async () => {
    vi.spyOn(platform, "isNativeApp").mockReturnValue(true);
    const removeSpy = vi.spyOn(storage, "removeAuthToken").mockResolvedValue();
    vi.mocked(apiClient.post).mockResolvedValueOnce({ data: { success: true } } as never);

    render(<ProfilePage />);
    const logoutBtn = await screen.findByRole("button", { name: "Log Out" });
    fireEvent.click(logoutBtn);

    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith("/auth/logout");
      expect(removeSpy).toHaveBeenCalled();
    });
  });

  it("does not embed redundant FriendsCard connections UI inside /profile", async () => {
    render(<ProfilePage />);

    await screen.findByDisplayValue("Test User");
    expect(screen.queryByTestId("friends-card")).not.toBeInTheDocument();
  });
});
