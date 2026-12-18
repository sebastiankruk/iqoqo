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
import HouseholdPage from "@/app/household/page";
import { HouseholdHubClient } from "@/components/household/household-hub-client";
import { useAppConfig, useProfile } from "@/lib/api/hooks";
import * as householdsApi from "@/lib/api/households";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string, values?: Record<string, unknown>) =>
    values?.name ? `${key}:${String(values.name)}` : key,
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
 * Render UI wrapped in an isolated React Query client.
 *
 * @param ui - React element under test
 * @returns Render result
 */
function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("HouseholdHubClient & /household page (C190)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.mocked(useAppConfig).mockReturnValue({
      data: { federation_enabled: true, federation_head_mode: false, version: "1.4.0", maintenance_mode: false },
    } as never);
    vi.mocked(useProfile).mockReturnValue({
      data: {
        id: "user-alice",
        email: "alice@example.com",
        display_name: "Alice Home",
        public_username: "alice_home",
      },
      isLoading: false,
    } as never);
  });

  it("renders HouseholdPage wrapper and creates a new household", async () => {
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([]);
    const createSpy = vi.spyOn(householdsApi, "createHousehold").mockResolvedValue({
      id: 1,
      name: "Oak Library",
      description: "Main shelves",
      member_count: 1,
      shared_item_count: 0,
      my_role: "owner",
      auto_share_items: true,
      members: [],
      invites: [],
    });

    renderWithQuery(<HouseholdPage />);

    const nameInput = await screen.findByLabelText("nameLabel");
    fireEvent.change(nameInput, { target: { value: "Oak Library" } });
    fireEvent.click(screen.getByRole("button", { name: /createButton/i }));

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith({
        name: "Oak Library",
        description: null,
        auto_share_items: true,
        backfill_existing_items: true,
      });
    });
  });

  it("generates an invite link, supports backfill, and allows leaving/removing members", async () => {
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([
      {
        id: 7,
        name: "Family Books",
        member_count: 2,
        shared_item_count: 5,
        my_role: "owner",
        auto_share_items: true,
        members: [
          {
            id: 1,
            household_id: 7,
            user_id: "user-alice",
            display_name: "Alice Home",
            public_username: "alice_home",
            role: "owner",
            auto_share_items: true,
          },
          {
            id: 2,
            household_id: 7,
            user_id: "user-bob",
            display_name: "Bob Home",
            public_username: "bob_home",
            role: "member",
            auto_share_items: true,
          },
        ],
        invites: [],
      },
    ]);

    const inviteSpy = vi.spyOn(householdsApi, "createHouseholdInvite").mockResolvedValue({
      id: 99,
      household_id: 7,
      role: "member",
      max_uses: 5,
      uses_count: 0,
      is_active: true,
      invite_path: "/household/join/secret_tok_99",
    });
    const removeSpy = vi.spyOn(householdsApi, "removeHouseholdMember").mockResolvedValue({
      removed_user_id: "user-bob",
      detached_items: 2,
    });

    renderWithQuery(<HouseholdHubClient />);

    const card = await screen.findByTestId("household-card-7");
    expect(card).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /browseHomeLibrary/i })).toHaveAttribute(
      "href",
      "/collection?scope=household&household_id=7"
    );

    fireEvent.click(screen.getByTestId("generate-invite-7"));
    await waitFor(() => {
      expect(inviteSpy).toHaveBeenCalledWith(7, { role: "member", max_uses: 5 });
    });
    expect(await screen.findByTestId("generated-invite-box")).toHaveTextContent("/household/join/secret_tok_99");

    fireEvent.click(screen.getByRole("button", { name: /removeMember/i }));
    expect(removeSpy).not.toHaveBeenCalled();

    const confirmBtn = await screen.findByTestId("household-confirm-action-btn");
    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(removeSpy).toHaveBeenCalledWith(7, "user-bob");
    });
  });

  it("requires confirmation dialog before deleting household or unsharing all items", async () => {
    vi.spyOn(householdsApi, "getHouseholds").mockResolvedValue([
      {
        id: 7,
        name: "Family Books",
        member_count: 1,
        shared_item_count: 3,
        my_role: "owner",
        auto_share_items: true,
        members: [
          {
            id: 1,
            household_id: 7,
            user_id: "user-alice",
            display_name: "Alice Home",
            role: "owner",
            auto_share_items: true,
          },
        ],
        invites: [],
      },
    ]);
    const deleteSpy = vi.spyOn(householdsApi, "deleteHousehold").mockResolvedValue({ deleted: true, household_id: 7 });
    const membershipSpy = vi.spyOn(householdsApi, "updateHouseholdMembership").mockResolvedValue({
      id: 1,
      household_id: 7,
      user_id: "user-alice",
      role: "owner",
      auto_share_items: true,
      affected_items: 3,
    });

    renderWithQuery(<HouseholdHubClient />);
    await screen.findByTestId("household-card-7");

    fireEvent.click(screen.getByRole("button", { name: /deleteHousehold/i }));
    expect(deleteSpy).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByTestId("household-confirm-action-btn"));
    await waitFor(() => expect(deleteSpy).toHaveBeenCalledWith(7));

    fireEvent.click(screen.getByRole("button", { name: /unshareExistingButton/i }));
    expect(membershipSpy).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByTestId("household-confirm-action-btn"));
    await waitFor(() => expect(membershipSpy).toHaveBeenCalledWith(7, { unshare_existing_items: true }));
  });
});
