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

import { apiClient } from "./client";
import type {
  ApiResponse,
  Household,
  HouseholdInviteEntry,
  HouseholdInvitePreview,
  HouseholdMemberEntry,
  MyReadingSummary,
} from "@/types/frbr";

/**
 * List households the authenticated user belongs to.
 *
 * @returns Array of Household objects
 */
export async function getHouseholds(): Promise<Household[]> {
  const res = await apiClient.get<ApiResponse<Household[]>>("/households");
  return res.data.data ?? [];
}

/**
 * Create a new household and enroll the caller as owner.
 *
 * @param payload - Creation request options
 * @param payload.name - Household display name
 * @param payload.description - Optional description
 * @param payload.auto_share_items - Whether new items auto-link to household
 * @param payload.backfill_existing_items - Whether existing items should also link immediately
 * @returns Created Household
 */
export async function createHousehold(payload: {
  name: string;
  description?: string | null;
  auto_share_items?: boolean;
  backfill_existing_items?: boolean;
}): Promise<Household> {
  const res = await apiClient.post<ApiResponse<Household>>("/households", payload);
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to create household");
  return res.data.data;
}

/**
 * Update household metadata (owners only).
 *
 * @param householdId - Household ID
 * @param payload - Fields to update
 * @param payload.name - Updated household name
 * @param payload.description - Updated household description
 * @returns Updated Household
 */
export async function updateHousehold(
  householdId: number,
  payload: { name?: string; description?: string | null }
): Promise<Household> {
  const res = await apiClient.patch<ApiResponse<Household>>(`/households/${householdId}`, payload);
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to update household");
  return res.data.data;
}

/**
 * Dissolve a household and unlink member items while preserving ownership.
 *
 * @param householdId - Household ID
 * @returns Deletion confirmation
 */
export async function deleteHousehold(householdId: number): Promise<{ deleted: boolean; household_id: number }> {
  const res = await apiClient.delete<ApiResponse<{ deleted: boolean; household_id: number }>>(
    `/households/${householdId}`
  );
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to delete household");
  return res.data.data;
}

/**
 * Update caller's auto-share preference or backfill/unshare items in a household.
 *
 * @param householdId - Household ID
 * @param payload - Membership toggle and backfill options
 * @param payload.auto_share_items - Auto-share flag for newly added items
 * @param payload.backfill_existing_items - Link existing unshared items into household
 * @param payload.unshare_existing_items - Unlink existing items from household
 * @returns Updated membership entry and affected item count
 */
export async function updateHouseholdMembership(
  householdId: number,
  payload: { auto_share_items?: boolean; backfill_existing_items?: boolean; unshare_existing_items?: boolean }
): Promise<HouseholdMemberEntry & { affected_items?: number }> {
  const res = await apiClient.patch<ApiResponse<HouseholdMemberEntry & { affected_items?: number }>>(
    `/households/${householdId}/membership`,
    payload
  );
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to update membership");
  return res.data.data;
}

/**
 * Leave a household or remove another member (owner only).
 *
 * @param householdId - Household ID
 * @param memberUserId - User UUID to remove
 * @returns Summary including detached items count
 */
export async function removeHouseholdMember(
  householdId: number,
  memberUserId: string
): Promise<{ removed_user_id: string; detached_items: number }> {
  const res = await apiClient.delete<ApiResponse<{ removed_user_id: string; detached_items: number }>>(
    `/households/${householdId}/members/${encodeURIComponent(memberUserId)}`
  );
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to remove member");
  return res.data.data;
}

/**
 * Generate a hashed household invite link (owners only).
 *
 * @param householdId - Household ID
 * @param payload - Invite role, max uses, and expiry window in hours
 * @param payload.role - Assigned household role for invitees
 * @param payload.max_uses - Maximum number of acceptances allowed
 * @param payload.expires_in_hours - Expiry duration in hours or null
 * @returns Created invite including one-time raw `invite_path` and `invite_url`
 */
export async function createHouseholdInvite(
  householdId: number,
  payload: { role?: "member" | "owner"; max_uses?: number; expires_in_hours?: number | null } = {}
): Promise<HouseholdInviteEntry> {
  const res = await apiClient.post<ApiResponse<HouseholdInviteEntry>>(`/households/${householdId}/invites`, payload);
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to create invite");
  return res.data.data;
}

/**
 * Revoke an existing household invite (owners only).
 *
 * @param householdId - Household ID
 * @param inviteId - Invite ID
 * @returns Updated invite metadata
 */
export async function revokeHouseholdInvite(householdId: number, inviteId: number): Promise<HouseholdInviteEntry> {
  const res = await apiClient.delete<ApiResponse<HouseholdInviteEntry>>(
    `/households/${householdId}/invites/${inviteId}`
  );
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to revoke invite");
  return res.data.data;
}

/**
 * Read-only preview of a household invite token (safe for mail scanners and GET renders).
 *
 * @param token - Raw invite token
 * @returns Invite preview metadata
 */
export async function previewHouseholdInvite(token: string): Promise<HouseholdInvitePreview> {
  const res = await apiClient.get<ApiResponse<HouseholdInvitePreview>>(
    `/households/invites/${encodeURIComponent(token)}`
  );
  if (!res.data.data) throw new Error(res.data.error ?? "Invite not found");
  return res.data.data;
}

/**
 * Explicitly join a household using an invite token (POST only).
 *
 * @param token - Raw invite token
 * @param payload - Auto-share and optional existing-item backfill flags
 * @param payload.auto_share_items - Auto-share newly created items
 * @param payload.backfill_existing_items - Share existing owned items on join
 * @returns Joined household and membership record
 */
export async function acceptHouseholdInvite(
  token: string,
  payload: { auto_share_items?: boolean; backfill_existing_items?: boolean } = {}
): Promise<{ household: Household; membership: HouseholdMemberEntry; already_member: boolean }> {
  const res = await apiClient.post<
    ApiResponse<{ household: Household; membership: HouseholdMemberEntry; already_member: boolean }>
  >(`/households/invites/${encodeURIComponent(token)}/accept`, payload);
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to join household");
  return res.data.data;
}

/**
 * Bulk link/unlink owned items to or from a household.
 *
 * @param itemIds - Item IDs owned by caller
 * @param householdId - Target household ID or null to unshare
 * @returns Bulk update count
 */
export async function bulkSetItemsHousehold(
  itemIds: number[],
  householdId: number | null
): Promise<{ updated_count: number; household_id: number | null; item_ids: number[] }> {
  const res = await apiClient.patch<
    ApiResponse<{ updated_count: number; household_id: number | null; item_ids: number[] }>
  >("/items/bulk/household", { item_ids: itemIds, household_id: householdId });
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to update items household");
  return res.data.data;
}

/**
 * Fetch caller's isolated personal reading progress on an item.
 *
 * @param itemId - Physical Item ID
 * @returns Personal reading summary
 */
export async function getMyItemReading(itemId: number): Promise<MyReadingSummary> {
  const res = await apiClient.get<ApiResponse<MyReadingSummary>>(`/items/${itemId}/my-reading`);
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to load reading progress");
  return res.data.data;
}

/**
 * Update caller's isolated personal reading status on an accessible/household item.
 *
 * @param itemId - Physical Item ID
 * @param status - Progress status
 * @returns Updated personal reading summary
 */
export async function updateMyItemReading(itemId: number, status: string): Promise<MyReadingSummary> {
  const res = await apiClient.put<ApiResponse<MyReadingSummary>>(`/items/${itemId}/my-reading`, { status });
  if (!res.data.data) throw new Error(res.data.error ?? "Failed to update reading status");
  return res.data.data;
}

/**
 * Log an isolated reading session for the caller on an accessible/household item.
 *
 * @param itemId - Physical Item ID
 * @param payload - Session details payload
 * @param payload.duration_minutes - Active reading duration in minutes
 * @param payload.pages_read - Optional pages read
 * @param payload.note - Optional personal session note
 * @returns Updated personal reading summary
 */
export async function logMyItemReadingSession(
  itemId: number,
  payload: { duration_minutes: number; pages_read?: number; note?: string }
): Promise<MyReadingSummary> {
  const res = await apiClient.post<
    ApiResponse<{ reading_duration_summary: MyReadingSummary; my_reading: MyReadingSummary }>
  >(`/items/${itemId}/my-reading/sessions`, payload);
  const summary = res.data.data?.my_reading ?? res.data.data?.reading_duration_summary;
  if (!summary) throw new Error(res.data.error ?? "Failed to log reading session");
  return summary;
}
