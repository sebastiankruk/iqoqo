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

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HouseholdJoinPage from "@/app/household/join/[token]/page";
import { HouseholdJoinClient } from "@/components/household/household-join-client";
import { useAppConfig, useProfile } from "@/lib/api/hooks";
import * as householdsApi from "@/lib/api/households";

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
}));

vi.mock("@/lib/capacitor/route-params", () => ({
  useResolvedRouteParam: () => "tok-preview",
}));

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

vi.mock("@/components/dashboard/navbar-wrapper", () => ({
  NavbarWithSuspense: () => <nav data-testid="navbar" />,
}));

vi.mock("@/components/dashboard/footer", () => ({
  Footer: () => <footer data-testid="footer" />,
}));

vi.mock("@/lib/api/hooks", () => ({
  useProfile: vi.fn(),
  useAppConfig: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

/**
 * Render element inside fresh React Query provider.
 *
 * @param ui - Element under test
 * @returns Render result
 */
function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("HouseholdJoinPage & non-mutating invite confirmation (C190)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockPush.mockReset();
    vi.mocked(useAppConfig).mockReturnValue({
      data: { federation_enabled: true, federation_head_mode: false, version: "1.4.0", maintenance_mode: false },
    } as never);
    vi.mocked(useProfile).mockReturnValue({
      data: { id: "user-bob", email: "bob@example.com", display_name: "Bob" },
      isLoading: false,
    } as never);
  });

  it("loads preview cleanly on GET without mutating, and accepts only on explicit button click", async () => {
    const previewSpy = vi.spyOn(householdsApi, "previewHouseholdInvite").mockResolvedValue({
      household_id: 3,
      household_name: "Home Nook",
      household_description: "Shared family shelves",
      member_count: 1,
      role: "member",
      already_member: false,
    });
    const acceptSpy = vi.spyOn(householdsApi, "acceptHouseholdInvite").mockResolvedValue({
      household: {
        id: 3,
        name: "Home Nook",
        member_count: 2,
        shared_item_count: 4,
        members: [],
        invites: [],
        auto_share_items: true,
      },
      membership: {
        id: 11,
        household_id: 3,
        user_id: "user-bob",
        role: "member",
        auto_share_items: true,
      },
      already_member: false,
    });

    const pageEl = await HouseholdJoinPage({ params: Promise.resolve({ token: "tok-preview" }) });
    renderWithQuery(pageEl);

    await waitFor(() => {
      expect(screen.getByText("Home Nook")).toBeInTheDocument();
    });
    expect(previewSpy).toHaveBeenCalledWith("tok-preview");
    expect(acceptSpy).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("join-household-confirm"));
    await waitFor(() => {
      expect(acceptSpy).toHaveBeenCalledWith("tok-preview", {
        auto_share_items: true,
        backfill_existing_items: false,
      });
    });
    expect(mockPush).toHaveBeenCalledWith("/household");
  });

  it("renders invalid/expired invite warning cleanly", async () => {
    vi.spyOn(householdsApi, "previewHouseholdInvite").mockRejectedValue(new Error("Invite expired"));
    renderWithQuery(<HouseholdJoinClient token="expired-tok" />);
    expect(await screen.findByTestId("household-invite-invalid")).toBeInTheDocument();
  });
});
