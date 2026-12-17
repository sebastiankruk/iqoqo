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
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FriendsPage from "@/app/friends/page";
import { FriendsHubClient } from "@/components/friends/friends-hub-client";
import { useProfile } from "@/lib/api/hooks";
import * as friendsApi from "@/lib/api/friends";

const mockReplace = vi.fn();
const mockPush = vi.fn();
let mockSearchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: mockPush }),
  useSearchParams: () => mockSearchParams,
  usePathname: () => "/friends",
}));

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string, values?: Record<string, unknown>) =>
    values?.count !== undefined ? `${key}:${values.count}` : key,
}));

vi.mock("@/components/dashboard/navbar-wrapper", () => ({
  NavbarWithSuspense: () => <nav data-testid="navbar" />,
}));

vi.mock("@/components/dashboard/footer", () => ({
  Footer: () => <footer data-testid="footer" />,
}));

vi.mock("@/lib/api/hooks", () => ({
  useProfile: vi.fn(),
}));

vi.mock("@/lib/hooks/use-debounce", () => ({
  useDebounce: (v: string) => v,
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

/**
 * Render a component wrapped in a fresh React Query provider for isolated unit tests.
 *
 * @param ui - Element under test.
 * @returns Testing Library render result.
 */
function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("FriendsHubClient", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSearchParams = new URLSearchParams();
    (useProfile as ReturnType<typeof vi.fn>).mockReturnValue({
      data: { id: "user-1", email: "me@example.com", public_username: "me" },
      isLoading: false,
    });
    vi.spyOn(friendsApi, "getFriendsList").mockResolvedValue({
      accepted: [
        {
          friendship_id: 11,
          user_id: "user-bob",
          username: "bob",
          display_name: "Bob Reader",
          status: "accepted",
          is_federated: false,
          visible_item_count: 14,
          collection_url: "/u/bob",
        },
      ],
      incoming: [
        {
          friendship_id: 22,
          user_id: "user-dave",
          username: "dave",
          display_name: "Dave Incoming",
          status: "pending",
          is_federated: false,
          collection_url: "/u/dave",
        },
      ],
      outgoing: [],
    });
    vi.spyOn(friendsApi, "getPublicCollectorsDirectory").mockResolvedValue({
      items: [
        {
          user_id: "user-carol",
          username: "carol",
          display_name: "Carol Public",
          visible_item_count: 8,
          relationship_status: "none",
          friendship_id: null,
          collection_url: "/u/carol",
          is_federated: false,
          visibility: "public",
        },
      ],
      total: 1,
      limit: 12,
      offset: 0,
    });
  });

  it("performs Find Friends search and sends a friend request inline", async () => {
    const searchSpy = vi.spyOn(friendsApi, "searchDiscoverableFriends").mockResolvedValue({
      items: [],
      local: [
        {
          user_id: "user-alice",
          username: "alice_reader",
          display_name: "Alice Reader",
          visible_item_count: 5,
          relationship_status: "none",
          friendship_id: null,
          collection_url: "/u/alice_reader",
          is_federated: false,
          visibility: "friends_only",
        },
      ],
      remote: [],
      total: 1,
      limit: 20,
      offset: 0,
    });
    const sendSpy = vi.spyOn(friendsApi, "sendFriendRequest").mockResolvedValue({ id: 99, status: "pending" });

    renderWithQuery(<FriendsHubClient />);

    const input = screen.getByPlaceholderText("searchPlaceholder");
    fireEvent.change(input, { target: { value: "alice" } });

    await waitFor(() => {
      expect(searchSpy).toHaveBeenCalledWith("alice", 20, 0);
      expect(screen.getByText("Alice Reader")).toBeInTheDocument();
      expect(screen.getByText("itemsCount:5")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /addFriend/i }));

    await waitFor(() => {
      expect(sendSpy).toHaveBeenCalledWith("alice_reader");
      expect(screen.getByText("requestSentBadge")).toBeInTheDocument();
    });
  });

  it("renders clickable Friends & Collections cards linking to /u/<username> and filtered /collection", async () => {
    mockSearchParams = new URLSearchParams("tab=friends");
    renderWithQuery(<FriendsHubClient />);

    await waitFor(() => {
      expect(screen.getByText("Bob Reader")).toBeInTheDocument();
    });

    expect(screen.getByRole("link", { name: "Bob Reader" })).toHaveAttribute("href", "/u/bob");
    expect(screen.getByRole("link", { name: "filterInCollection" })).toHaveAttribute(
      "href",
      "/collection?scope=friends&owner_username=bob"
    );
  });

  it("accepts incoming requests in Requests tab and displays Community Directory", async () => {
    const respondSpy = vi.spyOn(friendsApi, "respondFriendRequest").mockResolvedValue({ id: 22, status: "accepted" });
    mockSearchParams = new URLSearchParams("tab=requests");

    renderWithQuery(<FriendsHubClient />);

    await waitFor(() => {
      expect(screen.getByText("Dave Incoming")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /accept/i }));
    await waitFor(() => {
      expect(respondSpy).toHaveBeenCalledWith(22, "accept");
    });

    fireEvent.click(screen.getByRole("tab", { name: /tabDirectory/i }));
    await waitFor(() => {
      expect(screen.getByText("Carol Public")).toBeInTheDocument();
    });
  });

  it("renders federated friend outbox items when ?remote=<actor_id> is active", async () => {
    mockSearchParams = new URLSearchParams("remote=42");
    vi.spyOn(friendsApi, "getRemoteFriendItems").mockResolvedValue({
      actor: {
        actor_id: 42,
        actor_uri: "https://peer.example/users/zoe",
        username: "zoe",
        display_name: "Zoe Peer",
        domain: "peer.example",
        handle: "@zoe@peer.example",
      },
      items: [{ id: "1", name: "Solaris", content_type: "book" }],
      total: 1,
      limit: 20,
      offset: 0,
    });

    renderWithQuery(<FriendsHubClient />);

    await waitFor(() => {
      expect(screen.getByText("Zoe Peer")).toBeInTheDocument();
      expect(screen.getByText("Solaris")).toBeInTheDocument();
    });
  });

  it("renders the /friends route wrapper cleanly", async () => {
    renderWithQuery(<FriendsPage />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "title" })).toBeInTheDocument();
    });
  });

  it("falls back to user_id when adding a discoverable collector without public_username", async () => {
    vi.spyOn(friendsApi, "searchDiscoverableFriends").mockResolvedValue({
      items: [],
      local: [
        {
          user_id: "user-uuid-no-handle",
          username: null,
          display_name: "Ewelina Kruk",
          visible_item_count: 3,
          relationship_status: "none",
          friendship_id: null,
          collection_url: null,
          is_federated: false,
          visibility: "friends_only",
        },
      ],
      remote: [],
      total: 1,
      limit: 20,
      offset: 0,
    });
    const sendSpy = vi.spyOn(friendsApi, "sendFriendRequest").mockResolvedValue({ id: 101, status: "pending" });

    renderWithQuery(<FriendsHubClient />);
    fireEvent.change(screen.getByPlaceholderText("searchPlaceholder"), { target: { value: "kruk" } });

    await waitFor(() => {
      expect(screen.getByText("Ewelina Kruk")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /addFriend/i }));
    await waitFor(() => {
      expect(sendSpy).toHaveBeenCalledWith("user-uuid-no-handle");
    });
  });

  it("supports sending a direct friend request by exact email or handle from Find Friends tab", async () => {
    const sendSpy = vi.spyOn(friendsApi, "sendFriendRequest").mockResolvedValue({ id: 102, status: "pending" });

    renderWithQuery(<FriendsHubClient />);

    const directInput = screen.getByPlaceholderText("directInvitePlaceholder");
    fireEvent.change(directInput, { target: { value: "ewelina.kruk@gmail.com" } });
    fireEvent.click(screen.getByRole("button", { name: /directInviteSubmit/i }));

    await waitFor(() => {
      expect(sendSpy).toHaveBeenCalledWith("ewelina.kruk@gmail.com");
    });
  });

  it("blocks non-http remote outbox URLs and clears statusOverrides when removing/cancelling a request", async () => {
    mockSearchParams = new URLSearchParams("remote=42");
    vi.spyOn(friendsApi, "getRemoteFriendItems").mockResolvedValue({
      actor: {
        actor_id: 42,
        actor_uri: "https://peer.example/users/zoe",
        username: "zoe",
        display_name: "Zoe Peer",
        domain: "peer.example",
        handle: "@zoe@peer.example",
      },
      items: [
        { id: "1", name: "Evil Book", content_type: "book", url: "javascript:alert(1)" },
        { id: "2", name: "Good Book", content_type: "book", url: "https://peer.example/items/2" },
      ],
      total: 2,
      limit: 20,
      offset: 0,
    });

    const { unmount } = renderWithQuery(<FriendsHubClient />);
    await waitFor(() => {
      expect(screen.getByText("Evil Book")).toBeInTheDocument();
      expect(screen.getByText("Good Book")).toBeInTheDocument();
    });
    const links = screen.getAllByRole("link", { name: /openSource/i });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "https://peer.example/items/2");
    unmount();

    mockSearchParams = new URLSearchParams("tab=find");
    vi.spyOn(friendsApi, "searchDiscoverableFriends").mockResolvedValue({
      items: [],
      local: [
        {
          user_id: "user-alice",
          username: "alice_reader",
          display_name: "Alice Reader",
          visible_item_count: 2,
          relationship_status: "none",
          friendship_id: null,
          collection_url: "/u/alice_reader",
          is_federated: false,
          visibility: "friends_only",
        },
      ],
      remote: [],
      total: 1,
      limit: 20,
      offset: 0,
    });
    vi.spyOn(friendsApi, "sendFriendRequest").mockResolvedValue({ id: 99, status: "pending" });
    vi.spyOn(friendsApi, "getFriendsList").mockResolvedValue({
      accepted: [],
      incoming: [],
      outgoing: [
        {
          friendship_id: 99,
          user_id: "user-alice",
          username: "alice_reader",
          display_name: "Alice Reader",
          status: "pending",
          is_federated: false,
        },
      ],
    });
    vi.spyOn(friendsApi, "removeFriend").mockResolvedValue();

    renderWithQuery(<FriendsHubClient />);
    fireEvent.change(screen.getByPlaceholderText("searchPlaceholder"), { target: { value: "alice" } });
    await waitFor(() => expect(screen.getByRole("button", { name: /addFriend/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /addFriend/i }));
    await waitFor(() => expect(screen.getByText("requestSentBadge")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("tab", { name: /tabRequests/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /cancel/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /cancel/i }));

    fireEvent.click(screen.getByRole("tab", { name: /tabFind/i }));
    await waitFor(() => expect(screen.queryByText("requestSentBadge")).not.toBeInTheDocument());
  });
});
