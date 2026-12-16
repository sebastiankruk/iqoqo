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
import { vi, describe, it, expect, beforeEach, type Mock } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import LoginPage from "@/app/login/page";
import { useAuthProviders } from "@/hooks/use-auth-providers";
import { useSearchParams } from "next/navigation";
import { Browser } from "@capacitor/browser";
import * as platform from "@/lib/capacitor/platform";
import * as storage from "@/lib/capacitor/storage";

vi.mock("@capacitor/browser", () => ({
  Browser: {
    open: vi.fn().mockResolvedValue(undefined),
    close: vi.fn().mockResolvedValue(undefined),
  },
}));

vi.mock("@/hooks/use-auth-providers", () => ({
  useAuthProviders: vi.fn(),
}));

/**
 * Creates a test query client with retries disabled.
 *
 * @returns {QueryClient} The query client instance.
 */
const createTestQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

/**
 * Renders a component wrapped in a QueryClientProvider.
 *
 * @param {React.ReactElement} component - The component to render.
 * @returns {import('@testing-library/react').RenderResult} The render result.
 */
const renderWithQueryClient = (component: React.ReactElement) => {
  const testQueryClient = createTestQueryClient();
  return render(<QueryClientProvider client={testQueryClient}>{component}</QueryClientProvider>);
};

describe("LoginPage", () => {
  let alertMock: Mock;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams() as any);
    global.fetch = vi.fn();
    process.env.NEXT_PUBLIC_API_URL = "/api";
    vi.mocked(useAuthProviders).mockReturnValue({
      data: { google: true },
      isLoading: false,
      isSuccess: true,
    } as any);

    Object.defineProperty(window, "location", {
      value: { href: "" },
      writable: true,
    });

    // Fix: explicitly mock window.alert since it doesn't exist in jsdom by default
    alertMock = vi.fn();
    window.alert = alertMock;
  });

  it("renders login form and Google SSO button when Google is enabled", () => {
    renderWithQueryClient(<LoginPage />);
    expect(screen.getByPlaceholderText("Email")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign In$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign in with Google/i })).toBeInTheDocument();
  });

  it("suppresses Google SSO button when Google is disabled", () => {
    vi.mocked(useAuthProviders).mockReturnValue({
      data: { google: false },
      isLoading: false,
      isSuccess: true,
    } as any);
    renderWithQueryClient(<LoginPage />);
    expect(screen.getByPlaceholderText("Email")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign In$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sign in with Google/i })).not.toBeInTheDocument();
  });

  it("displays oauth_not_configured message when error query parameter is present", () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams("error=oauth_not_configured") as any);
    renderWithQueryClient(<LoginPage />);
    expect(screen.getByText(/Google sign-in is not configured on this instance/i)).toBeInTheDocument();
  });

  it("displays oauth_exchange_failed localized message when error query parameter is present", () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams("error=oauth_exchange_failed") as any);
    renderWithQueryClient(<LoginPage />);
    expect(screen.getByText(/Failed to complete sign-in. Please try again./i)).toBeInTheDocument();
  });

  it("redirects to Google SSO when button is clicked", () => {
    renderWithQueryClient(<LoginPage />);
    fireEvent.click(screen.getByRole("button", { name: /Sign in with Google/i }));
    expect(window.location.href).toContain("/api/auth/login/google");
  });

  it("opens system browser via Capacitor Browser.open when running in native app", async () => {
    vi.spyOn(platform, "isNativeApp").mockReturnValue(true);
    vi.spyOn(storage, "getInstanceUrl").mockResolvedValue("https://preview.iqoqo.cc");

    renderWithQueryClient(<LoginPage />);
    fireEvent.click(screen.getByRole("button", { name: /Sign in with Google/i }));

    await waitFor(() => {
      expect(Browser.open).toHaveBeenCalledWith({
        url: "https://preview.iqoqo.cc/api/auth/login/google?mobile_origin=capacitor",
      });
    });
  });

  it("handles successful local login and redirects", async () => {
    (global.fetch as Mock)
      .mockResolvedValueOnce({
        ok: true,
        /**
         * Mock for json response.
         *
         * @returns {Promise<{token: string}>} The mocked json response.
         */
        json: async () => ({ token: "mock-jwt-token" }),
      })
      .mockResolvedValueOnce({
        ok: true,
        /**
         * Mock for exchange json response.
         *
         * @returns {Promise<{redirectUrl: string}>} The mocked json response.
         */
        json: async () => ({ redirectUrl: "/" }),
      });

    renderWithQueryClient(<LoginPage />);
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "test@iqoqo.local" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "password123" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/auth/login"),
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ email: "test@iqoqo.local", password: "password123" }),
        })
      );
    });
  });

  it("handles failed local login and shows error message", async () => {
    (global.fetch as Mock).mockResolvedValueOnce({
      ok: false,
      /**
       * Mock for json response.
       *
       * @returns {Promise<{error: string}>} The mocked json response.
       */
      json: async () => ({ error: "Invalid credentials" }),
    });

    renderWithQueryClient(<LoginPage />);
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "wrong@iqoqo.local" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "wrong123" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() => {
      expect(screen.getByText("Invalid credentials")).toBeInTheDocument();
    });
  });

  it("handles mfa_required by rendering 2FA challenge and submitting otp_code", async () => {
    (global.fetch as Mock)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ mfa_required: true, message: "Two-factor authentication required" }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ token: "mfa-success-jwt-token" }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ redirectUrl: "/collection" }),
      });

    renderWithQueryClient(<LoginPage />);
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "mfa_user@iqoqo.local" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "password123" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    // MFA challenge form is rendered
    await waitFor(() => {
      expect(screen.getByPlaceholderText("123456 or recovery code")).toBeDefined();
    });

    // Enter OTP code and submit
    fireEvent.change(screen.getByPlaceholderText("123456 or recovery code"), { target: { value: "654321" } });
    fireEvent.click(screen.getByRole("button", { name: "Verify & Sign In" }));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/auth/login"),
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ email: "mfa_user@iqoqo.local", password: "password123", otp_code: "654321" }),
        })
      );
    });
  });

  it("renders an explicit error alert when login fetch throws or auth-exchange fails", async () => {
    (global.fetch as Mock).mockRejectedValueOnce(new Error("Network offline"));

    renderWithQueryClient(<LoginPage />);
    fireEvent.change(screen.getByPlaceholderText("Email"), { target: { value: "user@iqoqo.local" } });
    fireEvent.change(screen.getByPlaceholderText("Password"), { target: { value: "password123" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign In" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Network offline");
  });

  it("renders SSO provider retry error alert when useAuthProviders errors", () => {
    const mockRefetch = vi.fn();
    vi.mocked(useAuthProviders).mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      refetch: mockRefetch,
    } as any);

    renderWithQueryClient(<LoginPage />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Unable to check SSO providers right now.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(mockRefetch).toHaveBeenCalled();
  });
});
