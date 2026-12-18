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
import { describe, it, expect, vi, beforeEach } from "vitest";
import { PublicProfileClient } from "@/components/public/public-profile-client";
import * as routeParams from "@/lib/capacitor/route-params";
import { useProfile } from "@/lib/api/hooks";
import * as friendsApi from "@/lib/api/friends";

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

vi.mock("@/lib/api/hooks", () => ({
  useProfile: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("@/components/dashboard/navbar-wrapper", () => ({
  NavbarWithSuspense: () => <nav data-testid="navbar">Navbar</nav>,
}));

vi.mock("@/components/dashboard/footer", () => ({
  Footer: () => <footer data-testid="footer">Footer</footer>,
}));

vi.mock("@/components/ui/share-button", () => ({
  ShareButton: () => <button>Share</button>,
}));

vi.mock("@/components/public/check-inventory", () => ({
  CheckInventory: ({ username }: { username: string }) => (
    <div data-testid="check-inventory">Inventory for {username}</div>
  ),
}));

vi.mock("@/components/collection/collection-grid", () => ({
  CollectionGrid: ({ items }: { items: unknown[] }) => (
    <div data-testid="collection-grid">Items count: {items.length}</div>
  ),
}));

vi.mock("@/components/public/public-profile-pager", () => ({
  PublicProfilePager: ({
    currentPage,
    totalPages,
    onPageChange,
  }: {
    currentPage: number;
    totalPages: number;
    onPageChange?: (page: number) => void;
  }) => (
    <div data-testid="pager" data-page={currentPage} data-total-pages={totalPages}>
      {onPageChange && (
        <button type="button" onClick={() => onPageChange(2)}>
          Go Page 2
        </button>
      )}
    </div>
  ),
}));

describe("PublicProfileClient", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    (useProfile as ReturnType<typeof vi.fn>).mockReturnValue({ data: null });
  });

  it("renders initial SSR profile data directly", () => {
    const mockData = {
      user: {
        username: "jane_collector",
        display_name: "Jane Doe",
        bio: "Collector of rare books",
        public_item_count: 42,
      },
      items: [{ id: 1, title: "Book One" } as any],
      meta: { pages: 2, total: 42 },
      currentPage: 1,
    };

    render(<PublicProfileClient initialData={mockData} initialUsername="jane_collector" />);

    expect(screen.getByText("Jane Doe")).toBeInTheDocument();
    expect(screen.getByText("@jane_collector")).toBeInTheDocument();
    expect(screen.getByText("Collector of rare books")).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByTestId("collection-grid")).toHaveTextContent("Items count: 1");
  });

  it("client-hydrates and fetches profile and items on native placeholder", async () => {
    vi.spyOn(routeParams, "useResolvedRouteParam").mockReturnValue("mark_reader");

    const mockUserRes = {
      success: true,
      data: {
        username: "mark_reader",
        display_name: "Mark Twain",
        bio: "Stories from the river",
        public_item_count: 5,
      },
    };

    const mockItemsRes = {
      data: {
        items: [
          { id: 10, title: "Tom Sawyer" },
          { id: 11, title: "Huckleberry Finn" },
        ],
      },
      meta: { pages: 1, total: 2 },
    };

    vi.spyOn(global, "fetch")
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => mockUserRes,
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => mockItemsRes,
      } as Response);

    render(<PublicProfileClient initialData={null} initialUsername="_placeholder" />);

    await waitFor(() => {
      expect(screen.getByText("Mark Twain")).toBeInTheDocument();
    });

    expect(screen.getByText("@mark_reader")).toBeInTheDocument();
    expect(screen.getByTestId("collection-grid")).toHaveTextContent("Items count: 2");
  });

  it("renders user not found when user API returns 404", async () => {
    vi.spyOn(routeParams, "useResolvedRouteParam").mockReturnValue("ghost_user");

    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: false,
      status: 404,
    } as Response);

    render(<PublicProfileClient initialData={null} initialUsername="_placeholder" />);

    await waitFor(() => {
      expect(screen.getByText("User Not Found")).toBeInTheDocument();
    });
  });

  it("supports static-export client pagination across pages when initialData is null", async () => {
    vi.spyOn(routeParams, "useResolvedRouteParam").mockReturnValue("mark_reader");
    window.history.replaceState(null, "", "/u/_placeholder");

    const userRes = {
      success: true,
      data: {
        username: "mark_reader",
        display_name: "Mark Twain",
        public_item_count: 30,
      },
    };
    const fetchSpy = vi
      .spyOn(global, "fetch")
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => userRes } as Response)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          data: { items: [{ id: 1, title: "Item 1" }] },
          meta: { pages: 2, total: 30 },
        }),
      } as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, json: async () => userRes } as Response)
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          data: {
            items: [
              { id: 25, title: "Item 25" },
              { id: 26, title: "Item 26" },
            ],
          },
          meta: { pages: 2, total: 30 },
        }),
      } as Response);

    render(<PublicProfileClient initialData={null} initialUsername="_placeholder" />);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(expect.stringContaining("/public/u/mark_reader/items?page=1&per_page=24"));
    });

    fireEvent.click(screen.getByRole("button", { name: "Go Page 2" }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(expect.stringContaining("/public/u/mark_reader/items?page=2&per_page=24"));
      expect(screen.getByTestId("collection-grid")).toHaveTextContent("Items count: 2");
    });
  });

  it("renders inline Add Friend -> Request Sent and Accept Request -> Filter in Collection View actions", async () => {
    const { apiClient } = await import("@/lib/api/client");
    vi.spyOn(apiClient, "get").mockResolvedValue({ data: { success: false } } as any);
    (useProfile as ReturnType<typeof vi.fn>).mockReturnValue({
      data: { id: "viewer-1", email: "viewer@example.com", public_username: "viewer" },
    });
    const sendSpy = vi.spyOn(friendsApi, "sendFriendRequest").mockResolvedValue({ id: 55, status: "pending" });

    const { rerender } = render(
      <PublicProfileClient
        initialData={{
          user: {
            username: "jane_collector",
            display_name: "Jane Doe",
            public_item_count: 10,
            relationship_status: "none",
            friendship_id: null,
          },
          items: [],
          meta: { pages: 1, total: 0 },
          currentPage: 1,
        }}
        initialUsername="jane_collector"
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /addFriend/i }));
    await waitFor(() => {
      expect(sendSpy).toHaveBeenCalledWith("jane_collector");
      expect(screen.getByRole("button", { name: /requestSentBtn/i })).toBeDisabled();
    });

    const acceptSpy = vi.spyOn(friendsApi, "respondFriendRequest").mockResolvedValue({ id: 77, status: "accepted" });
    rerender(
      <PublicProfileClient
        initialData={{
          user: {
            username: "bob_collector",
            display_name: "Bob Collector",
            public_item_count: 4,
            relationship_status: "incoming_pending",
            friendship_id: 77,
          },
          items: [],
          meta: { pages: 1, total: 0 },
          currentPage: 1,
        }}
        initialUsername="bob_collector"
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /acceptRequest/i }));
    await waitFor(() => {
      expect(acceptSpy).toHaveBeenCalledWith(77, "accept");
      expect(screen.getByRole("link", { name: /filterInCollection/i })).toHaveAttribute(
        "href",
        "/collection?scope=friends&owner_username=bob_collector"
      );
    });
  });
});
