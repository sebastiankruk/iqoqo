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
import { apiFetch, apiClient } from "./client";
import type {
  ApiResponse,
  CreateSemanticLinkPayload,
  FrbrMergePayload,
  FrbrReassignPayload,
  FrbrSplitPayload,
  SemanticLink,
  SemanticLinkEntityType,
  SemanticLinksData,
} from "@/types/frbr";
import type {
  LODReconciliationTaskStatus,
  LODStats,
  LODReconciliationTriggerParams,
  LODReconciliationTriggerResponse,
} from "@/types/admin";

export interface AdminUser {
  id: string;
  email: string;
  display_name?: string | null;
  roles: string[];
  is_active: boolean;
}

/**
 * Fetch a paginated and filtered list of users.
 *
 * @param params - Query parameters
 * @param params.search - Search term for email or display name
 * @param params.status - Filter by status (active/inactive)
 * @param params.page - Page number
 * @param params.limit - Items per page
 * @returns The users and pagination metadata
 */
export async function getUsers(params?: {
  search?: string;
  status?: string;
  page?: number;
  limit?: number;
}): Promise<{ data: AdminUser[]; meta: { total: number; page: number; pages: number } }> {
  const query = new URLSearchParams();
  if (params?.search) query.append("search", params.search);
  if (params?.status && params.status !== "all") query.append("status", params.status);
  if (params?.page) query.append("page", params.page.toString());
  if (params?.limit) query.append("limit", params.limit.toString());

  const res = await apiClient.get<ApiResponse<AdminUser[]>>(`/v1/admin/users?${query.toString()}`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch users");
  }

  // Bypass strict ApiResponse limits to capture pagination metadata
  const meta = (res.data as unknown as { meta: { total: number; page: number; pages: number } }).meta;
  return { data: res.data.data as AdminUser[], meta };
}

/**
 * Update user roles and status.
 *
 * @param userId - The user ID
 * @param data - The update data
 * @returns The updated user
 */
export async function updateUser(userId: string, data: Partial<AdminUser>): Promise<AdminUser> {
  const res = await apiClient.put<ApiResponse<AdminUser>>(`/v1/admin/users/${userId}`, data);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update user");
  }
  return res.data.data as AdminUser;
}

/**
 * Role data from API.
 */
export interface Role {
  id: number;
  name: string;
  is_protected?: boolean;
  member_count?: number;
  permission_count?: number;
}

/**
 * Fetch all available roles for RBAC assignment.
 *
 * @returns The roles
 */
export async function getRoles(): Promise<Role[]> {
  const res = await apiClient.get<ApiResponse<Role[]>>("/v1/admin/roles");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch roles");
  }
  return res.data.data;
}

/**
 * Create a new role.
 *
 * @param name - The role name
 * @returns The created role
 */
export async function createRole(name: string): Promise<Role> {
  const res = await apiClient.post<ApiResponse<Role>>("/v1/admin/roles", { name });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to create role");
  }
  return res.data.data;
}

/**
 * Delete a role by ID.
 *
 * @param roleId - The role ID to delete
 */
export async function deleteRole(roleId: number): Promise<void> {
  const res = await apiClient.delete<ApiResponse<null>>(`/v1/admin/roles/${roleId}`);
  if (!res.data.success) {
    throw new Error(res.data.error ?? "Failed to delete role");
  }
}

/**
 * Permission data from API.
 */
export interface Permission {
  id: number;
  name: string;
  description?: string;
}

/**
 * Fetch all available permissions that can be assigned to roles.
 *
 * @returns The permissions
 */
export async function getPermissions(): Promise<Permission[]> {
  const res = await apiClient.get<ApiResponse<Permission[]>>("/v1/admin/permissions");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch permissions");
  }
  return res.data.data;
}

/**
 * Role permissions data from API.
 */
export interface RolePermissions {
  role_id: number;
  role_name: string;
  permission_ids: number[];
}

/**
 * Fetch permissions for a specific role.
 *
 * @param roleId - The role ID
 * @returns The role permissions
 */
export async function getRolePermissions(roleId: number): Promise<RolePermissions> {
  const res = await apiClient.get<ApiResponse<RolePermissions>>(`/v1/admin/roles/${roleId}/permissions`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch role permissions");
  }
  return res.data.data;
}

/**
 * Update permissions for a specific role.
 *
 * @param roleId - The role ID
 * @param permissionIds - Array of permission IDs to assign
 * @returns The updated role permissions
 */
export async function updateRolePermissions(roleId: number, permissionIds: number[]): Promise<RolePermissions> {
  const res = await apiClient.put<ApiResponse<RolePermissions>>(`/v1/admin/roles/${roleId}/permissions`, {
    permission_ids: permissionIds,
  });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update role permissions");
  }
  return res.data.data;
}

/**
 * Fetch instance settings.
 *
 * @param category - Optional category filter (external_apis, federation, affiliate, internal)
 * @returns The settings
 */
export async function getInstanceSettings(category?: string): Promise<Record<string, unknown>> {
  const query = category ? `?category=${category}` : "";
  return apiFetch<Record<string, unknown>>(`/v1/admin/settings${query}`);
}

/**
 * Update instance settings.
 *
 * @param settings - The new settings
 * @param category - Optional category for RBAC verification
 * @returns The updated settings
 */
export async function updateInstanceSettings(
  settings: Record<string, unknown>,
  category?: string
): Promise<Record<string, unknown>> {
  const query = category ? `?category=${category}` : "";
  const res = await apiClient.put<ApiResponse<Record<string, unknown>>>(`/v1/admin/settings${query}`, settings);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update settings");
  }
  return res.data.data;
}

/**
 * Reveal a masked setting value.
 *
 * @param key - The setting key to reveal
 * @returns The unmasked value
 */
export async function revealSettingValue(key: string): Promise<{ value: string }> {
  const res = await apiClient.post<ApiResponse<{ value: string }>>(`/v1/admin/settings/reveal`, { key });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to reveal setting");
  }
  return res.data.data;
}

// --- FRBR ENTITY TYPES ---

/**
 * A structured contribution entry attached to an FRBR entity.
 */
export interface FrbrContribution {
  role: string;
  name: string;
  sequence?: number;
  contributor_id?: number;
}

export interface FrbrWork {
  id: number;
  title: string;
  meta: Record<string, unknown>;
  contributions?: FrbrContribution[];
  series_memberships?: Array<{ id?: number; series_work_id: number; title?: string; sequence: number }>;
}

export interface FrbrExpression {
  id: number;
  work_id: number;
  content_type: string;
  language: string;
  kind?: string | null;
  meta: Record<string, unknown>;
  contributions?: FrbrContribution[];
}

export interface FrbrManifestation {
  id: number;
  expression_id: number;
  isbn13: string | null;
  upc: string | null;
  ean: string | null;
  publisher: string | null;
  publication_date: string | null;
  format?: string | null;
  format_type?: string | null;
  meta: Record<string, unknown>;
  contributions?: FrbrContribution[];
}

export interface FrbrItem {
  id: number;
  status: string;
  condition: string | null;
  local_barcode?: string | null;
  meta: Record<string, unknown>;
  owner_id: string;
  owner_name?: string;
}

export interface FrbrTree {
  work: FrbrWork | null;
  expression: FrbrExpression | null;
  manifestation: FrbrManifestation;
  items: FrbrItem[];
}

export interface FrbrSearchResult {
  id: number;
  title: string;
  type: "work" | "expression" | "manifestation";
  isbn13?: string | null;
  upc?: string | null;
  ean?: string | null;
  content_type?: string;
}

/**
 * Fetch the full FRBR lineage for a manifestation.
 *
 * @param manifestationId - The manifestation ID
 * @returns The FRBR tree (Work -> Expression -> Manifestation -> Items)
 */
export async function getFrbrTree(manifestationId: number): Promise<FrbrTree> {
  return apiFetch<FrbrTree>(`/v1/admin/frbr/tree/manifestation/${manifestationId}`);
}

/**
 * Update a Work entity.
 *
 * @param workId - The work ID
 * @param data - The update data
 * @param data.title - Optional new title
 * @param data.meta - Optional new metadata
 * @param data.contributions - Optional structured contributions
 * @param data.series_memberships - Optional series memberships (array of series_work_id and sequence)
 * @returns The updated work ID
 */
export async function updateFrbrWork(
  workId: number,
  data: {
    title?: string;
    meta?: Record<string, unknown>;
    contributions?: FrbrContribution[];
    series_memberships?: Array<{ series_work_id: number; sequence: number }>;
  }
): Promise<{ id: number }> {
  const res = await apiClient.put<ApiResponse<{ id: number }>>(`/v1/admin/frbr/work/${workId}`, data);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update work");
  }
  return res.data.data;
}

/**
 * Update an Expression entity.
 *
 * @param expressionId - The expression ID
 * @param data - The update data
 * @param data.work_id - Optional new work ID association
 * @param data.content_type - Optional new content type
 * @param data.language - Optional new language
 * @param data.kind - Optional new expression kind (e.g. "live_performance"; empty string clears to studio/default)
 * @param data.meta - Optional new metadata
 * @param data.contributions - Optional structured contributions
 * @returns The updated expression ID
 */
export async function updateFrbrExpression(
  expressionId: number,
  data: {
    work_id?: number;
    content_type?: string;
    language?: string;
    kind?: string;
    meta?: Record<string, unknown>;
    contributions?: FrbrContribution[];
  }
): Promise<{ id: number }> {
  const res = await apiClient.put<ApiResponse<{ id: number }>>(`/v1/admin/frbr/expression/${expressionId}`, data);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update expression");
  }
  return res.data.data;
}

/**
 * Update a Manifestation entity.
 *
 * @param manifestationId - The manifestation ID
 * @param data - The update data
 * @param data.expression_id - Optional new expression ID association
 * @param data.format - Optional canonical carrier format
 * @param data.format_type - Optional canonical physical format type
 * @param data.isbn13 - Optional new ISBN-13
 * @param data.upc - Optional new UPC
 * @param data.ean - Optional new EAN
 * @param data.publisher - Optional new publisher name
 * @param data.publication_date - Optional new publication date string
 * @param data.meta - Optional new metadata
 * @param data.contributions - Optional structured contributions
 * @returns The updated manifestation ID
 */
export async function updateFrbrManifestation(
  manifestationId: number,
  data: {
    expression_id?: number;
    format?: string;
    format_type?: string;
    isbn13?: string;
    upc?: string;
    ean?: string;
    publisher?: string;
    publication_date?: string;
    meta?: Record<string, unknown>;
    contributions?: FrbrContribution[];
  }
): Promise<{ id: number }> {
  const res = await apiClient.put<ApiResponse<{ id: number }>>(`/v1/admin/frbr/manifestation/${manifestationId}`, data);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update manifestation");
  }
  return res.data.data;
}

/**
 * Update an Item entity.
 *
 * @param itemId - The item ID
 * @param data - The update data
 * @param data.manifestation_id - Optional new manifestation ID association
 * @param data.status - Optional new status
 * @param data.condition - Optional new condition
 * @param data.meta - Optional new metadata
 * @returns The updated item ID
 */
export async function updateFrbrItem(
  itemId: number,
  data: { manifestation_id?: number; status?: string; condition?: string; meta?: Record<string, unknown> }
): Promise<{ id: number }> {
  const res = await apiClient.put<ApiResponse<{ id: number }>>(`/v1/admin/frbr/item/${itemId}`, data);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update item");
  }
  return res.data.data;
}

/**
 * Unified function to update any FRBR entity.
 *
 * @param type - Entity type (work, expression, manifestation, item)
 * @param id - Entity ID
 * @param data - Update data
 * @returns The updated entity ID
 */
/** A discriminated payload for updating a single FRBR entity. */
export type FrbrEntityUpdatePayload =
  | {
      type: "work";
      id: number;
      data: Parameters<typeof updateFrbrWork>[1];
    }
  | {
      type: "expression";
      id: number;
      data: Parameters<typeof updateFrbrExpression>[1];
    }
  | {
      type: "manifestation";
      id: number;
      data: Parameters<typeof updateFrbrManifestation>[1];
    }
  | {
      type: "item";
      id: number;
      data: Parameters<typeof updateFrbrItem>[1];
    };

/**
 * Update one FRBR entity through its level-specific API operation.
 *
 * @param payload - The discriminated entity update and typed fields.
 * @returns The updated entity ID.
 */
export async function updateFrbrEntity(payload: FrbrEntityUpdatePayload): Promise<{ id: number }> {
  switch (payload.type) {
    case "work":
      return updateFrbrWork(payload.id, payload.data);
    case "expression":
      return updateFrbrExpression(payload.id, payload.data);
    case "manifestation":
      return updateFrbrManifestation(payload.id, payload.data);
    case "item":
      return updateFrbrItem(payload.id, payload.data);
  }
}

/**
 * Search for FRBR entities by title or identifier.
 *
 * @param query - Search query
 * @param entityType - Entity type to search (work, expression, manifestation)
 * @param limit - Max results
 * @returns Search results
 */
export async function searchFrbrEntities(
  query: string,
  entityType: "work" | "expression" | "manifestation" = "manifestation",
  limit: number = 20
): Promise<FrbrSearchResult[]> {
  const params = new URLSearchParams({ q: query, type: entityType, limit: limit.toString() });
  const res = await apiFetch<FrbrSearchResult[]>(`/v1/admin/frbr/search?${params.toString()}`);
  return res;
}

export interface UploadCoverResponse {
  success: boolean;
  data?: {
    cover_url: string;
  };
  error?: string;
}

/**
 * Upload a cropped cover art blob to be attached to a specific entity.
 *
 * @param entityType - Either 'manifestation' or 'item'.
 * @param entityId - The target entity ID.
 * @param blob - The generated valid blob payload.
 * @param filename - Optional target filename (defaults to cover.jpg).
 * @returns The api response metadata.
 */
export async function uploadEntityCover(
  entityType: "manifestation" | "item",
  entityId: number,
  blob: Blob,
  filename: string = "cover.jpg"
): Promise<UploadCoverResponse> {
  const formData = new FormData();
  formData.append("file", blob, filename);
  formData.append("entity_type", entityType);
  formData.append("entity_id", entityId.toString());

  const response = await apiClient.post<UploadCoverResponse>("/v1/admin/media/upload-cover", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });

  return response.data;
}

// ---------------------------------------------------------------------------
// FRBR Relation Management API Client
// ---------------------------------------------------------------------------

/**
 * Reassign an entity's parent to a new parent at the adjacent FRBR level.
 *
 * @param payload - The reassign payload
 * @returns The updated entity ID
 */
export async function reassignFrbrParent(payload: FrbrReassignPayload): Promise<{ id: number }> {
  const res = await apiClient.post<ApiResponse<{ id: number }>>("/v1/admin/frbr/relations/reassign", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to reassign FRBR parent");
  }
  return res.data.data;
}

/**
 * Merge two entities at the same FRBR level, reparenting children and contributions.
 *
 * @param payload - The merge payload
 * @returns The target entity ID
 */
export async function mergeFrbrEntities(payload: FrbrMergePayload): Promise<{ id: number }> {
  const res = await apiClient.post<ApiResponse<{ id: number }>>("/v1/admin/frbr/relations/merge", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to merge FRBR entities");
  }
  return res.data.data;
}

/**
 * Split selected children from an entity into a newly created sibling entity.
 *
 * @param payload - The split payload
 * @returns The new entity ID
 */
export async function splitFrbrEntity(payload: FrbrSplitPayload): Promise<{ id: number }> {
  const res = await apiClient.post<ApiResponse<{ id: number }>>("/v1/admin/frbr/relations/split", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to split FRBR entity");
  }
  return res.data.data;
}

// ---------------------------------------------------------------------------
// Linked Open Data (LOD) Reconciliation Management API Client
// ---------------------------------------------------------------------------

/**
 * Trigger background batch reconciliation of Linked Open Data links across the catalog.
 *
 * @param params - Optional reconciliation filter and throttling parameters
 * @returns The scheduled task information
 */
export async function triggerLodReconciliation(
  params?: LODReconciliationTriggerParams
): Promise<LODReconciliationTriggerResponse> {
  const res = await apiClient.post<ApiResponse<LODReconciliationTriggerResponse>>(
    "/v1/admin/lod/reconcile",
    params ?? {}
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to trigger LOD reconciliation");
  }
  return res.data.data;
}

/**
 * Retrieve the status and progress of a batch LOD reconciliation task.
 *
 * @param taskId - The Celery task ID
 * @returns The task status and metrics
 */
export async function getLodTaskStatus(taskId: string): Promise<LODReconciliationTaskStatus> {
  const res = await apiClient.get<ApiResponse<LODReconciliationTaskStatus>>(`/v1/admin/lod/tasks/${taskId}`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch LOD task status");
  }
  return res.data.data;
}

/**
 * Retrieve lifetime statistics for Linked Open Data links in the catalog.
 *
 * @returns Aggregate LOD link counts by authority
 */
export async function getLodStats(): Promise<LODStats> {
  const res = await apiClient.get<ApiResponse<LODStats>>("/v1/admin/lod/stats");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch LOD stats");
  }
  return res.data.data;
}

export interface LODCleanupResult {
  dry_run: boolean;
  total_evaluated: number;
  demoted: number;
  rejected: number;
  unchanged: number;
  sample_demotions?: Array<Record<string, unknown>>;
}

/**
 * Trigger dry-run or applied cleanup of low-confidence LOD links.
 *
 * @param dryRun - Whether to evaluate without committing changes (default true)
 * @returns Result summary of evaluated, demoted, and unchanged links
 */
export async function triggerLodCleanup(dryRun = true): Promise<LODCleanupResult> {
  const res = await apiClient.post<ApiResponse<LODCleanupResult>>("/v1/admin/lod/cleanup", {
    dry_run: dryRun,
  });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to trigger LOD cleanup");
  }
  return res.data.data;
}

/**
 * Retrieve the currently executing batch LOD reconciliation task, or null.
 *
 * @returns Active task ID and status if a task is running, otherwise nulls.
 */
export async function getActiveLodTask(): Promise<{
  active_task_id: string | null;
  task: LODReconciliationTaskStatus | null;
}> {
  const res = await apiClient.get<
    ApiResponse<{
      active_task_id: string | null;
      task: LODReconciliationTaskStatus | null;
    }>
  >("/v1/admin/lod/tasks/active");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch active LOD task");
  }
  return res.data.data;
}

/**
 * Cancel the active batch LOD reconciliation task.
 *
 * @param taskId - Optional specific task ID to cancel
 * @returns Object with cancelled task ID
 */
export async function cancelLodTask(taskId?: string | null): Promise<{ task_id: string | null }> {
  const url = taskId ? `/v1/admin/lod/tasks/${taskId}/cancel` : "/v1/admin/lod/cancel";
  const res = await apiClient.post<ApiResponse<{ task_id: string | null }>>(url);
  if (!res.data.success) {
    throw new Error(res.data.error ?? "Failed to cancel LOD task");
  }
  return res.data.data ?? { task_id: taskId ?? null };
}

// --- Duplicate Detection ---

/** Entity tier a duplicate candidate belongs to. */
export type DuplicateEntityTier = "work" | "expression" | "manifestation";

/** Lifecycle status of a duplicate candidate. */
export type DuplicateCandidateStatus = "pending" | "merged" | "dismissed";

/**
 * Which stage decided a candidate.
 *
 * `heuristic` means the deterministic classifier queued it, so `confidence` is
 * null and the decision is categorical. `llama` means a local model returned a
 * probability. The two must never be presented as the same kind of number: a
 * classifier "1.0" means "these records share an edition identifier", which is a
 * far stronger claim than a model's "0.99".
 */
export type DuplicateResolutionSource = "heuristic" | "llama";

/**
 * One side of a Work duplicate, as rendered by the review comparison table.
 */
export interface DuplicateWorkSide {
  tier: "work";
  id: number;
  title: string | null;
  sort_title: string | null;
  creators: string[];
  expression_count: number;
  genres: string | string[] | null;
  description_present: boolean;
}

/**
 * One side of an Expression duplicate, as rendered by the review comparison table.
 */
export interface DuplicateExpressionSide {
  tier: "expression";
  id: number;
  label: string | null;
  language: string | null;
  content_type: string | null;
  manifestation_count: number;
  creators: string[];
  cover_url?: string | null;
}

/**
 * One side of a Manifestation duplicate.
 *
 * ISBN-family identifiers appear only here: they are edition-defining on the
 * Manifestation (FRBRoo F3) and never on the Work or Expression.
 */
export interface DuplicateManifestationSide {
  tier: "manifestation";
  id: number;
  title: string;
  creators: string[];
  isbn13: string | null;
  ean: string | null;
  upc: string | null;
  barcode: string | null;
  format: string | null;
  publisher: string | null;
  publication_date: string | null;
  label: string | null;
  catalog_number: string | null;
  language: string | null;
  content_type: string | null;
  work_title: string | null;
  work_id: number | null;
  item_count: number;
  cover_url: string | null;
}

/** Either side of a candidate, discriminated by the entity tier it came from. */
export type DuplicateSide = DuplicateWorkSide | DuplicateExpressionSide | DuplicateManifestationSide;

/** A queued duplicate pair awaiting administrative review. */
export interface DuplicateCandidate {
  id: number;
  entity_tier: DuplicateEntityTier;
  source_id: number;
  target_id: number;
  /** Null for a candidate queued by the deterministic classifier, which has no probability. */
  confidence: number | null;
  llm_reasoning: string | null;
  /** Which stage decided this candidate; see `DuplicateResolutionSource`. */
  resolution_source: DuplicateResolutionSource;
  status: DuplicateCandidateStatus;
  created_at: string;
  resolved_at: string | null;
  resolved_by_id: string | null;
  resolved_by_email: string | null;
  source: DuplicateSide | null;
  target: DuplicateSide | null;
}

/** Counters returned by a detection run. */
export interface DuplicateDetectionReport {
  tier: string;
  threshold: number;
  dry_run: boolean;
  entities_screened: number;
  candidate_pairs: number;
  llm_evaluations: number;
  llm_failures: number;
  below_threshold: number;
  already_known: number;
  created: number;
  work_candidates: number;
  expression_candidates: number;
  manifestation_candidates: number;
}

/** Result of merging one candidate's pair. */
export interface DuplicateMergeResult {
  candidate_id: number;
  entity_tier: DuplicateEntityTier;
  primary_id: number;
  merged_id: number;
}

/** Filters for the duplicate review queue. */
export interface DuplicateQueryParams {
  status?: DuplicateCandidateStatus | "all";
  entity_tier?: DuplicateEntityTier;
  min_confidence?: number;
  page?: number;
  limit?: number;
}

/**
 * Fetch a filtered, paginated page of duplicate candidates.
 *
 * @param params - Optional status, tier, confidence, and pagination filters
 * @returns The candidates and total matching count
 */
export async function getDuplicateCandidates(params?: DuplicateQueryParams): Promise<{
  data: DuplicateCandidate[];
  meta: { total: number; page: number; limit: number };
}> {
  const query = new URLSearchParams();
  if (params?.status) query.append("status", params.status);
  if (params?.entity_tier) query.append("entity_tier", params.entity_tier);
  if (params?.min_confidence !== undefined) query.append("min_confidence", params.min_confidence.toString());
  if (params?.page) query.append("page", params.page.toString());
  if (params?.limit) query.append("limit", params.limit.toString());

  const res = await apiClient.get<ApiResponse<DuplicateCandidate[]>>(`/v1/admin/duplicates?${query.toString()}`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch duplicate candidates");
  }

  const meta = (res.data as unknown as { meta: { total: number; page: number; limit: number } }).meta;
  return { data: res.data.data, meta };
}

/**
 * Dismiss a candidate as a false positive so it is never re-queued.
 *
 * @param candidateId - The candidate to dismiss
 * @returns The updated candidate
 */
export async function dismissDuplicateCandidate(candidateId: number): Promise<DuplicateCandidate> {
  const res = await apiClient.post<ApiResponse<DuplicateCandidate>>(`/v1/admin/duplicates/${candidateId}/dismiss`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to dismiss duplicate candidate");
  }
  return res.data.data;
}

/**
 * Merge a candidate's two entities, keeping the chosen primary.
 *
 * @param candidateId - The candidate to resolve
 * @param primaryId - Entity id to keep; the other side is merged into it
 * @returns The surviving entity id and the merged-away id
 */
export async function mergeDuplicateCandidate(candidateId: number, primaryId: number): Promise<DuplicateMergeResult> {
  const res = await apiClient.post<ApiResponse<DuplicateMergeResult>>(`/v1/admin/duplicates/${candidateId}/merge`, {
    primary_id: primaryId,
  });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to merge duplicate candidate");
  }
  return res.data.data;
}

/**
 * Trigger a duplicate detection run.
 *
 * @param params - Detection run options
 * @param params.tier - Entity tier to screen, or "all"
 * @param params.threshold - Minimum LLM confidence required to queue a candidate
 * @param params.limit - Maximum number of catalog entities to load per tier
 * @param params.dry_run - Evaluate and report without writing candidate rows
 * @returns Counters describing the run
 */
export async function runDuplicateScan(params?: {
  tier?: DuplicateEntityTier | "all";
  threshold?: number;
  limit?: number;
  dry_run?: boolean;
}): Promise<DuplicateDetectionReport> {
  const res = await apiClient.post<ApiResponse<DuplicateDetectionReport>>("/v1/admin/duplicates/scan", params ?? {});
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to run duplicate scan");
  }
  return res.data.data;
}

export interface OwnershipAccount {
  id: string;
  email: string;
  username?: string;
  display_name?: string;
  is_active: boolean;
}

export interface OwnershipSourceItem {
  id: number;
  title: string;
  format?: string | null;
  is_hidden: boolean;
  collection_status?: string | null;
  cover_url?: string | null;
}

export interface OwnershipPreviewResponse {
  source: {
    id: string;
    username: string;
    display_name: string;
  };
  target: {
    id: string;
    username: string;
    display_name: string;
  };
  mode: "single" | "selected" | "all";
  item_ids: number[];
  total_count: number;
  hidden_count: number;
  lent_count: number;
  fingerprint: string;
}

export interface OwnershipReassignResult {
  success: boolean;
  transferred_count: number;
  source_id: string;
  target_id: string;
  mode: string;
}

/**
 * Fetch candidate user accounts for ownership reassignment.
 *
 * @returns List of active and inactive user accounts.
 */
export async function getOwnershipAccounts(): Promise<OwnershipAccount[]> {
  const res = await apiClient.get<ApiResponse<OwnershipAccount[]>>("/v1/admin/ownership/accounts");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch accounts");
  }
  return res.data.data;
}

export interface GetOwnershipItemsOptions {
  q?: string;
  collection_status?: string;
  format?: string;
  item_id?: number | string;
}

/**
 * Fetch paginated physical items owned by a source account.
 *
 * @param sourceUserId - UUID of current owner.
 * @param page - Target page index (1-based).
 * @param limit - Page size.
 * @param options - Optional search and filtering parameters.
 * @returns Paginated source items.
 */
export async function getOwnershipItems(
  sourceUserId: string,
  page: number = 1,
  limit: number = 20,
  options?: GetOwnershipItemsOptions
): Promise<{ items: OwnershipSourceItem[]; total: number; pages: number }> {
  const params = new URLSearchParams({
    source_user_id: sourceUserId,
    page: String(page),
    limit: String(limit),
  });
  if (options?.q) params.set("q", options.q);
  if (options?.collection_status) params.set("collection_status", options.collection_status);
  if (options?.format) params.set("format", options.format);
  if (options?.item_id) params.set("item_id", String(options.item_id));

  const res = await apiClient.get<{
    success: boolean;
    data: OwnershipSourceItem[];
    pagination: { total: number; page: number; limit: number; pages: number };
    error?: string;
  }>(`/v1/admin/ownership/items?${params.toString()}`);
  if (!res.data.success) {
    throw new Error(res.data.error ?? "Failed to fetch source items");
  }
  return {
    items: res.data.data,
    total: res.data.pagination.total,
    pages: res.data.pagination.pages,
  };
}

export interface OwnershipPreviewPayload {
  source_user_id: string;
  target_user_id: string;
  mode: "single" | "selected" | "all";
  item_ids?: number[];
}

export interface OwnershipReassignPayload {
  source_user_id: string;
  target_user_id: string;
  mode: "single" | "selected" | "all";
  expected_fingerprint: string;
  expected_count: number;
  item_ids?: number[];
}

/**
 * Request server-side calculation of ownership reassignment preview and fingerprint.
 *
 * @param payload - Transfer scope parameters.
 * @returns Reassignment preview and deterministic cryptographic fingerprint.
 */
export async function previewOwnershipReassignment(
  payload: OwnershipPreviewPayload
): Promise<OwnershipPreviewResponse> {
  const res = await apiClient.post<ApiResponse<OwnershipPreviewResponse>>("/v1/admin/ownership/preview", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to preview reassignment");
  }
  return res.data.data;
}

/**
 * Execute atomic ownership reassignment against an expected preview fingerprint.
 *
 * @param payload - Execution parameters with fingerprint and count guards.
 * @returns Execution result summary.
 */
export async function executeOwnershipReassignment(
  payload: OwnershipReassignPayload
): Promise<OwnershipReassignResult> {
  const res = await apiClient.post<ApiResponse<OwnershipReassignResult>>("/v1/admin/ownership/reassign", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to execute reassignment");
  }
  return res.data.data;
}

export interface CustodianProviderMergeSelections {
  work?: Record<string, { value: unknown; provider?: string } | unknown>;
  expression?: Record<string, { value: unknown; provider?: string } | unknown>;
  manifestation?: Record<string, { value: unknown; provider?: string } | unknown>;
  _provenance?: Record<string, string>;
}

export interface CustodianProviderMergeResult {
  manifestation_id: number;
  expression_id: number | null;
  work_id: number | null;
  diff: Record<string, Record<string, { before: unknown; after: unknown }>>;
}

/**
 * Submit custodian-selected provider fragments to atomically merge across FRBR tiers.
 *
 * @param manifestationId - Manifestation ID.
 * @param selections - Per-tier attribute selections.
 * @returns Merge outcome summary.
 */
export async function mergeCustodianProviderMetadata(
  manifestationId: number,
  selections: CustodianProviderMergeSelections
): Promise<CustodianProviderMergeResult> {
  const res = await apiClient.post<ApiResponse<CustodianProviderMergeResult>>(
    `/v1/admin/frbr/manifestation/${manifestationId}/provider-merge`,
    { selections }
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to merge provider metadata");
  }
  return res.data.data;
}

export type WorkRelationType =
  "is_adaptation_of" | "is_derivative_of" | "inspired_by" | "sequel_to" | "spin_off_of" | "companion_to";

export interface WorkLinkCandidate {
  id: number;
  source_work_id: number;
  target_work_id: number;
  source_work_title: string | null;
  target_work_title: string | null;
  source_categories: string[];
  target_categories: string[];
  proposed_relation_type: WorkRelationType;
  confidence: number;
  resolution_source: "heuristic" | "llm";
  llm_reasoning: string | null;
  status: "pending" | "accepted" | "dismissed";
  created_at: string | null;
  resolved_at: string | null;
}

export interface WorkRelationItem {
  id: number;
  source_work_id: number;
  target_work_id: number;
  source_work_title: string | null;
  target_work_title: string | null;
  source_categories: string[];
  target_categories: string[];
  relation_type: WorkRelationType;
  notes: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface WorkLinkScanReport {
  works_scanned: number;
  candidate_pairs: number;
  llm_evaluations: number;
  llm_failures: number;
  below_threshold: number;
  already_known: number;
  created: number;
  would_create: number;
  dry_run: boolean;
  engine: "heuristic" | "llama";
}

/**
 * List pending or historical cross-media Work link candidates.
 *
 * @param params - Optional status and pagination filters.
 * @param params.status - Candidate status filter.
 * @param params.limit - Maximum number of rows to return.
 * @param params.offset - Pagination offset.
 * @returns Paginated candidate items and total count.
 */
export async function listWorkLinkCandidates(
  params: { status?: "pending" | "accepted" | "dismissed" | "all"; limit?: number; offset?: number } = {}
): Promise<{ items: WorkLinkCandidate[]; total: number }> {
  const res = await apiClient.get<ApiResponse<WorkLinkCandidate[]> & { meta?: { total: number } }>(
    "/v1/admin/work-links/candidates",
    { params }
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to load work link candidates");
  }
  return { items: res.data.data, total: res.data.meta?.total ?? res.data.data.length };
}

/**
 * List confirmed cross-media WorkRelation links.
 *
 * @param params - Optional work ID, relation type, and pagination filters.
 * @param params.work_id - Filter by source or target Work ID.
 * @param params.relation_type - Filter by controlled relation type.
 * @param params.limit - Maximum number of rows to return.
 * @param params.offset - Pagination offset.
 * @returns Paginated relation items and total count.
 */
export async function listWorkRelations(
  params: { work_id?: number; relation_type?: string; limit?: number; offset?: number } = {}
): Promise<{ items: WorkRelationItem[]; total: number }> {
  const res = await apiClient.get<ApiResponse<WorkRelationItem[]> & { meta?: { total: number } }>(
    "/v1/admin/work-links",
    { params }
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to load work relations");
  }
  return { items: res.data.data, total: res.data.meta?.total ?? res.data.data.length };
}

/**
 * Trigger a cross-media Work link reconciliation scan.
 *
 * @param payload - Scan engine, threshold, limit, and dry-run options.
 * @param payload.engine - Reconciliation engine (`heuristic` or `llama`).
 * @param payload.threshold - Minimum confidence threshold.
 * @param payload.limit - Maximum number of Works to scan.
 * @param payload.dry_run - Whether to skip persisting candidates.
 * @returns Summary counters from the scan run.
 */
export async function scanWorkLinks(
  payload: { engine?: "heuristic" | "llama"; threshold?: number; limit?: number; dry_run?: boolean } = {}
): Promise<WorkLinkScanReport> {
  const res = await apiClient.post<ApiResponse<WorkLinkScanReport>>("/v1/admin/work-links/scan", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to scan work links");
  }
  return res.data.data;
}

/**
 * Confirm a pending cross-media candidate into a WorkRelation.
 *
 * @param candidateId - Candidate primary key.
 * @param payload - Optional relation type, work direction overrides, and notes.
 * @param payload.relation_type - Override relation type.
 * @param payload.source_work_id - Override derived source Work ID.
 * @param payload.target_work_id - Override original target Work ID.
 * @param payload.notes - Optional custodian notes.
 * @returns Updated candidate and created WorkRelation.
 */
export async function acceptWorkLinkCandidate(
  candidateId: number,
  payload: { relation_type?: WorkRelationType; source_work_id?: number; target_work_id?: number; notes?: string } = {}
): Promise<{ candidate: WorkLinkCandidate; relation: WorkRelationItem }> {
  const res = await apiClient.post<ApiResponse<{ candidate: WorkLinkCandidate; relation: WorkRelationItem }>>(
    `/v1/admin/work-links/candidates/${candidateId}/accept`,
    payload
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to accept work link candidate");
  }
  return res.data.data;
}

/**
 * Dismiss a cross-media Work link candidate.
 *
 * @param candidateId - Candidate primary key.
 * @returns Updated candidate record.
 */
export async function dismissWorkLinkCandidate(candidateId: number): Promise<WorkLinkCandidate> {
  const res = await apiClient.post<ApiResponse<WorkLinkCandidate>>(
    `/v1/admin/work-links/candidates/${candidateId}/dismiss`
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to dismiss work link candidate");
  }
  return res.data.data;
}

/**
 * Manually link two Works with a controlled cross-media WorkRelation.
 *
 * @param payload - Source Work ID, target Work ID, relation type, and optional notes.
 * @param payload.source_work_id - Derived source Work ID.
 * @param payload.target_work_id - Original target Work ID.
 * @param payload.relation_type - Controlled relation type.
 * @param payload.notes - Optional custodian notes.
 * @returns Created WorkRelation record.
 */
export async function createWorkRelation(payload: {
  source_work_id: number;
  target_work_id: number;
  relation_type: WorkRelationType;
  notes?: string;
}): Promise<WorkRelationItem> {
  const res = await apiClient.post<ApiResponse<WorkRelationItem>>("/v1/admin/work-links", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to create work relation");
  }
  return res.data.data;
}

export interface AllegroSystemStatus {
  configured: boolean;
  allegro_token_active: boolean;
  reason?: string;
  refresh_error?: string | null;
  refresh_failed_at?: number | null;
  token_age_hours?: number | null;
}

export interface SystemStatusResponse {
  status?: string;
  version?: string;
  allegro_token_active?: boolean;
  allegro?: AllegroSystemStatus;
}

/**
 * Fetch system integration health status (including Allegro OAuth token state).
 */
export async function getSystemStatus(): Promise<SystemStatusResponse> {
  const res = await apiClient.get<ApiResponse<SystemStatusResponse>>("/system/status");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch system status");
  }
  return res.data.data;
}

/**
 * Delete a confirmed cross-media WorkRelation.
 *
 * @param relationId - WorkRelation primary key.
 */
export async function deleteWorkRelation(relationId: number): Promise<void> {
  const res = await apiClient.delete<ApiResponse<unknown>>(`/v1/admin/work-links/${relationId}`);
  if (!res.data.success) {
    throw new Error(res.data.error ?? "Failed to delete work relation");
  }
}

/**
 * Fetch grouped semantic links for a Work, Expression, Manifestation, or Contributor.
 *
 * @param entityType - Target entity tier ('work', 'expression', 'manifestation', 'contributor').
 * @param entityId - Primary key of the target entity.
 * @returns Grouped SemanticLinksData payload.
 */
export async function getEntitySemanticLinks(
  entityType: SemanticLinkEntityType | string,
  entityId: number
): Promise<SemanticLinksData> {
  const res = await apiClient.get<ApiResponse<SemanticLinksData>>("/semantic-links", {
    params: { entity_type: entityType, entity_id: entityId },
  });
  if (!res?.data?.success || !res?.data?.data) {
    return { entity_type: entityType, entity_id: entityId, total: 0, links: [], grouped: {} };
  }
  return res.data.data;
}

/**
 * Attach a manual LOD authority link or simple reference URL onto an entity.
 *
 * @param payload - Entity target, authority discriminator, URL, and optional label.
 * @returns Created SemanticLink record.
 */
export async function createSemanticLink(payload: CreateSemanticLinkPayload): Promise<SemanticLink> {
  const res = await apiClient.post<ApiResponse<SemanticLink>>("/semantic-links", payload);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to create semantic link");
  }
  return res.data.data;
}

/**
 * Delete a semantic link by primary key.
 *
 * @param linkId - SemanticLink primary key.
 */
export async function deleteSemanticLinkById(linkId: number): Promise<void> {
  await apiClient.delete(`/semantic-links/${linkId}`);
}

export interface EtlPluginRunItem {
  id: number;
  plugin_name: string;
  trigger: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  budget_seconds: number;
  processed_count: number;
  updated_count: number;
  failed_count: number;
  skipped_count: number;
  timed_out: boolean;
  error: string | null;
  summary_json: Record<string, unknown> | null;
}

export interface EtlPluginConfig {
  name: string;
  description: string;
  enabled: boolean;
  budget_minutes: number;
  cooldown_days: number;
  latest_run: EtlPluginRunItem | null;
}

export interface EtlRunHistoryResponse {
  items: EtlPluginRunItem[];
  total: number;
  page: number;
  per_page: number;
  pages: number;
}

/**
 * Fetch registered nightly ETL plugins and their active InstanceSettings budgets.
 */
export async function getAdminEtlPlugins(): Promise<EtlPluginConfig[]> {
  const res = await apiClient.get<ApiResponse<{ plugins: EtlPluginConfig[] }>>("/v1/admin/etl/plugins");
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to load ETL plugins");
  }
  return res.data.data.plugins;
}

/**
 * Update per-plugin nightly ETL configuration (enabled, budget_minutes, cooldown_days).
 */
export async function updateAdminEtlPlugin(
  pluginName: string,
  payload: { enabled?: boolean; budget_minutes?: number; cooldown_days?: number }
): Promise<EtlPluginConfig> {
  const res = await apiClient.put<ApiResponse<EtlPluginConfig>>(
    `/v1/admin/etl/plugins/${encodeURIComponent(pluginName)}`,
    payload
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to update ETL plugin");
  }
  return res.data.data;
}

/**
 * Trigger a single ETL plugin run on demand via Celery.
 */
export async function triggerAdminEtlPlugin(
  pluginName: string,
  payload?: { dry_run?: boolean; force?: boolean; budget_minutes?: number }
): Promise<{ task_id: string; plugin_name: string; status: string }> {
  const res = await apiClient.post<ApiResponse<{ task_id: string; plugin_name: string; status: string }>>(
    `/v1/admin/etl/plugins/${encodeURIComponent(pluginName)}/run`,
    payload ?? {}
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to trigger ETL plugin");
  }
  return res.data.data;
}

/**
 * Fetch SQL-paginated ETL plugin run history.
 */
export async function getAdminEtlRuns(params?: {
  plugin_name?: string;
  page?: number;
  per_page?: number;
}): Promise<EtlRunHistoryResponse> {
  const res = await apiClient.get<ApiResponse<EtlRunHistoryResponse>>("/v1/admin/etl/runs", { params });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to load ETL run history");
  }
  return res.data.data;
}

export interface CoverRefetchResult {
  manifestation_id: number;
  outcome: "replaced" | "kept_existing" | "skipped";
  cover_url: string | null;
  cover_source: string | null;
}

export interface BatchCoverRefetchSummary {
  checked: number;
  replaced: number;
  kept_existing: number;
  skipped: number;
  errors: number;
  timed_out: boolean;
  dry_run: boolean;
  candidates_by_tier: Record<string, number>;
}

/**
 * Trigger single-manifestation authoritative-only real cover refetch (C165).
 */
export async function refetchManifestationRealCover(manifestationId: number): Promise<CoverRefetchResult> {
  const res = await apiClient.post<ApiResponse<CoverRefetchResult>>(`/manifestations/${manifestationId}/cover/refetch`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to refetch cover");
  }
  return res.data.data;
}

/**
 * Enqueue async batch cover recheck job in Admin Cover Art tab (C165).
 */
export async function triggerAdminBatchCoverRefetch(payload?: {
  limit?: number;
  budget_seconds?: number;
  media_type?: string;
  dry_run?: boolean;
  force?: boolean;
}): Promise<{ task_id: string; status: string }> {
  const res = await apiClient.post<ApiResponse<{ task_id: string; status: string }>>(
    "/v1/admin/covers/refetch-ai",
    payload ?? {}
  );
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to start batch cover recheck");
  }
  return res.data.data;
}

/**
 * Poll status of an async batch cover recheck task (C165).
 */
export async function getAdminBatchCoverRefetchStatus(
  taskId: string
): Promise<{ task_id: string; status: string; result?: BatchCoverRefetchSummary; error?: string }> {
  const res = await apiClient.get<
    ApiResponse<{ task_id: string; status: string; result?: BatchCoverRefetchSummary; error?: string }>
  >(`/v1/admin/covers/refetch-ai/${encodeURIComponent(taskId)}`);
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Failed to fetch batch cover recheck status");
  }
  return res.data.data;
}

/**
 * Cancel a running batch cover recheck task (C165).
 */
export async function cancelAdminBatchCoverRefetch(taskId: string): Promise<void> {
  await apiClient.post(`/v1/admin/covers/refetch-ai/${encodeURIComponent(taskId)}/cancel`);
}

export interface BulkDuplicateResult {
  dismissed?: number;
  merged?: number;
  succeeded_count: number;
  failed: number;
  failed_count: number;
  errors: Array<{ candidate_id: number; error: string }>;
}

/**
 * Bulk-dismiss up to 50 duplicate candidates (C177).
 */
export async function bulkDismissDuplicates(candidateIds: number[]): Promise<BulkDuplicateResult> {
  const res = await apiClient.post<ApiResponse<BulkDuplicateResult>>("/v1/admin/duplicates/bulk-dismiss", {
    candidate_ids: candidateIds,
  });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Bulk dismiss failed");
  }
  return res.data.data;
}

/**
 * Bulk-merge up to 50 duplicate candidates (C177).
 */
export async function bulkMergeDuplicates(
  items: Array<{ candidate_id: number; primary_id: number }>
): Promise<BulkDuplicateResult> {
  const res = await apiClient.post<ApiResponse<BulkDuplicateResult>>("/v1/admin/duplicates/bulk-merge", {
    items,
  });
  if (!res.data.success || !res.data.data) {
    throw new Error(res.data.error ?? "Bulk merge failed");
  }
  return res.data.data;
}
