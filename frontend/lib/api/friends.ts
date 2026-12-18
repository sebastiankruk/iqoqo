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
import { apiClient } from "@/lib/api/client";
import type { ApiResponse } from "@/types/frbr";

export type RelationshipStatus = "none" | "incoming_pending" | "outgoing_pending" | "accepted" | "self";

export interface FriendEntry {
  friendship_id: number | string;
  user_id: string;
  username: string;
  display_name?: string | null;
  avatar_url?: string | null;
  status: string;
  created_at?: string | null;
  is_federated: boolean;
  actor_uri?: string | null;
  handle?: string;
  domain?: string | null;
  visible_item_count?: number | null;
  collection_url?: string | null;
}

export interface FriendsListResponse {
  accepted: FriendEntry[];
  incoming: FriendEntry[];
  outgoing: FriendEntry[];
}

export interface DiscoverableCollector {
  user_id: string;
  username: string | null;
  display_name: string | null;
  avatar_url?: string | null;
  bio?: string | null;
  visibility?: "public" | "friends_only" | "private";
  visible_item_count: number | null;
  relationship_status: RelationshipStatus;
  friendship_id: number | string | null;
  collection_url: string | null;
  is_federated: boolean;
  handle?: string;
  domain?: string;
  actor_uri?: string;
}

export interface FriendSearchResponse {
  items: DiscoverableCollector[];
  local: DiscoverableCollector[];
  remote: DiscoverableCollector[];
  total: number;
  limit: number;
  offset: number;
}

export interface CollectorDirectoryResponse {
  items: DiscoverableCollector[];
  total: number;
  limit: number;
  offset: number;
}

export interface RemoteFriendCollectionItem {
  id?: string | number;
  name?: string;
  title?: string;
  summary?: string;
  content_type?: string;
  format?: string;
  status?: string;
  image?: string;
  cover_url?: string;
  url?: string;
}

export interface RemoteFriendItemsResponse {
  actor: {
    actor_id: number;
    actor_uri: string;
    username?: string | null;
    display_name?: string | null;
    domain?: string | null;
    handle: string;
  };
  items: RemoteFriendCollectionItem[];
  total: number;
  limit: number;
  offset: number;
}

/**
 * Fetch the authenticated user's accepted friends, incoming requests, and outgoing requests.
 */
export async function getFriendsList(): Promise<FriendsListResponse> {
  const res = await apiClient.get<ApiResponse<FriendsListResponse>>("/profile/friends");
  const data = res.data?.data;
  return {
    accepted: Array.isArray(data?.accepted) ? data.accepted : [],
    incoming: Array.isArray(data?.incoming) ? data.incoming : [],
    outgoing: Array.isArray(data?.outgoing) ? data.outgoing : [],
  };
}

/**
 * Search discoverable local collectors and optional federated @user@domain handles.
 */
export async function searchDiscoverableFriends(q: string, limit = 20, offset = 0): Promise<FriendSearchResponse> {
  const res = await apiClient.get<ApiResponse<FriendSearchResponse>>("/profile/friends/search", {
    params: { q, limit, offset },
  });
  const data = res.data?.data;
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    local: Array.isArray(data?.local) ? data.local : [],
    remote: Array.isArray(data?.remote) ? data.remote : [],
    total: typeof data?.total === "number" ? data.total : 0,
    limit: typeof data?.limit === "number" ? data.limit : limit,
    offset: typeof data?.offset === "number" ? data.offset : offset,
  };
}

/**
 * Fetch paginated discoverable collectors directory.
 */
export async function getPublicCollectorsDirectory(
  q?: string,
  limit = 20,
  offset = 0
): Promise<CollectorDirectoryResponse> {
  const params: Record<string, string | number> = { limit, offset };
  if (q && q.trim()) params.q = q.trim();
  const res = await apiClient.get<ApiResponse<CollectorDirectoryResponse>>("/public/directory/collectors", { params });
  const data = res.data?.data;
  return {
    items: Array.isArray(data?.items) ? data.items : [],
    total: typeof data?.total === "number" ? data.total : 0,
    limit: typeof data?.limit === "number" ? data.limit : limit,
    offset: typeof data?.offset === "number" ? data.offset : offset,
  };
}

/**
 * Send a friend request by local username, email, or federated handle.
 */
export async function sendFriendRequest(identifier: string): Promise<{ id?: number | string; status?: string }> {
  const res = await apiClient.post<ApiResponse<{ id?: number | string; status?: string }>>("/profile/friends/request", {
    identifier,
  });
  return res.data?.data ?? {};
}

/**
 * Accept or reject an incoming friend request.
 */
export async function respondFriendRequest(
  friendshipId: number | string,
  action: "accept" | "reject"
): Promise<{ id?: number | string; status?: string }> {
  const res = await apiClient.post<ApiResponse<{ id?: number | string; status?: string }>>(
    `/profile/friends/${encodeURIComponent(String(friendshipId))}/respond`,
    { action }
  );
  return res.data?.data ?? {};
}

/**
 * Remove an accepted friend or cancel an outgoing request.
 */
export async function removeFriend(friendshipId: number | string): Promise<void> {
  await apiClient.delete(`/profile/friends/${encodeURIComponent(String(friendshipId))}`);
}

/**
 * Fetch bounded public outbox items for an accepted federated friend.
 */
export async function getRemoteFriendItems(
  actorId: number | string,
  limit = 20,
  offset = 0,
  refresh = false
): Promise<RemoteFriendItemsResponse> {
  const res = await apiClient.get<ApiResponse<RemoteFriendItemsResponse>>(
    `/profile/friends/remote/${encodeURIComponent(String(actorId))}/items`,
    { params: { limit, offset, refresh: refresh ? "true" : undefined } }
  );
  if (!res.data?.success || !res.data?.data) {
    throw new Error(res.data?.error ?? "Failed to fetch remote friend items");
  }
  return res.data.data;
}
