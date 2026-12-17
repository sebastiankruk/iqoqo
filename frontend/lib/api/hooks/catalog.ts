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

"use client";

import { useQuery, useMutation, useQueryClient, useInfiniteQuery } from "@tanstack/react-query";
import { apiClient, apiFetch } from "../client";
import type {
  Item,
  CatalogEntry,
  IsbnMeta,
  ApiResponse,
  WorkShelfEntry,
  ExpressionShelfEntry,
  WorkPartEntry,
  TaxonomiesResponse,
  SemanticLinksData,
  CreateSemanticLinkPayload,
  WorkDetail,
  ExpressionDetail,
  CatalogGraphData,
  GraphAnchorEntityType,
  GraphRootSearchResult,
  ManifestationImage,
  ManifestationStats,
} from "@/types/frbr";

import { getMyItemReading, logMyItemReadingSession, updateMyItemReading } from "../households";
import { createSemanticLink, deleteSemanticLinkById, getEntitySemanticLinks } from "../admin";
import { queryKeys } from "./query-keys";

/**
 * Custom hook to fetch the application configuration.
 *
 * @returns {import('@tanstack/react-query').UseQueryResult<{ federation_enabled: boolean; version: string; maintenance_mode: boolean }>} Query result containing the app config
 */
export function useAppConfig() {
  return useQuery({
    queryKey: queryKeys.config,
    queryFn: () =>
      apiFetch<{
        federation_enabled: boolean;
        federation_head_mode: boolean;
        version: string;
        maintenance_mode: boolean;
      }>("/config"),
    staleTime: 60 * 60 * 1000,
  });
}

/* ── Items list ──────────────────────────────────────────────────────────── */

/**
 * Custom hook to fetch a list of items.
 *
 * @param page - Page number
 * @param limit - Items per page
 * @param statuses - Filter by statuses
 * @param query - Search query
 * @param sort - Sort order (updated, added, title, title-desc, author)
 * @param enabled - Whether the query is enabled
 * @param category - Category filter
 * @param formatFilter - Format filter
 * @param borrowed - Filter by borrowed status
 * @param missingCover - Filter items missing a cover
 * @param missingId - Filter items missing an external identifier
 * @param ownerOnly - Filter to only items owned by requester
 * @returns {import('@tanstack/react-query').UseQueryResult<ApiResponse<Item[]>>} Query result
 */
export function useItems(
  page = 1,
  limit = 20,
  statuses?: string[],
  query?: string,
  sort?: string,
  enabled = true,
  category?: string,
  formatFilter?: string,
  borrowed?: boolean,
  missingCover?: boolean,
  missingId?: boolean,
  ownerOnly?: boolean
) {
  return useQuery({
    queryKey: [
      ...queryKeys.items(page, limit, statuses, query, sort, category, formatFilter),
      borrowed,
      missingCover,
      missingId,
      ownerOnly,
    ],
    queryFn: async () => {
      const params: Record<string, string | number | boolean> = { page, limit };
      if (statuses && statuses.length > 0) {
        params.statuses = statuses.join(",");
      }
      if (query && query.length > 0) {
        params.q = query;
      }
      if (sort) {
        params.sort = sort;
      }
      if (category) {
        params.category = category;
      }
      if (formatFilter) {
        params.format = formatFilter;
      }
      if (borrowed) {
        params.borrowed = true;
      }
      if (missingCover) {
        params.missing_cover = true;
      }
      if (missingId) {
        params.missing_id = true;
      }
      if (ownerOnly) {
        params.owner_only = true;
      }
      const res = await apiClient.get<ApiResponse<Item[]>>("/items", { params });
      return res.data;
    },
    staleTime: 10_000,
    enabled,
  });
}

/**
 * Custom hook to fetch an infinite scrolling list of items.
 *
 * @param limit - Items per page
 * @param statuses - Filter by statuses
 * @param query - Search query
 * @param sort - Sort order (updated, added, title, title-desc, author)
 * @param enabled - Whether the query is enabled
 * @param category - Category filter
 * @param formatFilter - Format filter
 * @param borrowed - Filter by borrowed status
 * @param missingCover - Filter items missing a cover
 * @param missingId - Filter items missing an external identifier
 * @param tags - Filter by tags
 * @param collections - Filter by collections
 * @param genres - Filter by genres
 * @param publishers - Filter by publishers
 * @param includePublic - Whether to include public items
 * @returns {import('@tanstack/react-query').UseInfiniteQueryResult<ApiResponse<Item[]>>} Infinite query result
 */
export function useInfiniteItems(
  limit = 20,
  statuses?: string[],
  query?: string,
  sort?: string,
  enabled = true,
  category?: string,
  formatFilter?: string,
  borrowed?: boolean,
  missingCover?: boolean,
  missingId?: boolean,
  tags?: string[],
  collections?: string[],
  genres?: string[],
  publishers?: string[],
  includePublic = false,
  lodAuthority?: string,
  lodStatus?: string,
  scope?: "personal" | "friends" | "household" | "global",
  hasMap?: boolean,
  visibility?: string[],
  expressionKind?: string,
  locations?: string[],
  ownerUsername?: string,
  householdId?: number | null
) {
  return useInfiniteQuery({
    queryKey: [
      ...queryKeys.items(
        1,
        limit,
        statuses,
        query,
        sort,
        category,
        formatFilter,
        tags,
        collections,
        genres,
        publishers
      ),
      "infinite",
      borrowed,
      missingCover,
      missingId,
      includePublic,
      lodAuthority,
      lodStatus,
      scope,
      hasMap,
      visibility,
      expressionKind,
      locations,
      scope === "friends" ? ownerUsername || "" : "",
      scope === "household" ? (householdId ?? "") : "",
    ],
    initialPageParam: 1,
    queryFn: async ({ pageParam = 1 }) => {
      const params: Record<string, string | number | boolean> = { page: pageParam, limit };
      if (statuses && statuses.length > 0) params.statuses = statuses.join(",");
      if (query && query.length > 0) params.q = query;
      if (sort) params.sort = sort;
      if (category) params.category = category;
      if (expressionKind) params.expression_kind = expressionKind;
      if (formatFilter) params.format = formatFilter;
      if (borrowed) params.borrowed = true;
      if (missingCover) params.missing_cover = true;
      if (missingId) params.missing_id = true;
      if (hasMap) params.has_map = true;
      if (tags && tags.length > 0) params.tags = tags.join(",");
      if (collections && collections.length > 0) params.collections = collections.join(",");
      if (genres && genres.length > 0) params.genres = genres.join(",");
      if (publishers && publishers.length > 0) params.publishers = publishers.join(",");
      if (includePublic) params.include_public = true;
      if (lodAuthority) params.lod_authority = lodAuthority;
      if (lodStatus) params.lod_status = lodStatus;
      if (scope) params.scope = scope;
      if (scope === "friends" && ownerUsername) params.owner_username = ownerUsername;
      if (scope === "household" && householdId) params.household_id = householdId;
      if (visibility && visibility.length > 0) params.visibility = visibility.join(",");
      if (locations && locations.length > 0) params.location = locations.join(",");
      const res = await apiClient.get<ApiResponse<Item[]>>("/items", { params });
      return res.data;
    },
    getNextPageParam: lastPage => {
      if (lastPage.meta && lastPage.meta.page < lastPage.meta.pages) {
        return lastPage.meta.page + 1;
      }
      return undefined;
    },
    staleTime: 10_000,
    enabled,
  });
}

/* ── Manifestations list (global catalog) ─────────────────────────────────── */

/**
 * Custom hook to fetch a list of manifestations.
 *
 * @param page - Page number
 * @param limit - Items per page
 * @param query - Search query
 * @param enabled - Whether the query is enabled
 * @param category - Category filter
 * @param formatFilter - Format filter
 * @param missingCover - Filter manifestations missing a cover
 * @param missingId - Filter manifestations missing an external identifier
 * @returns {import('@tanstack/react-query').UseQueryResult<ApiResponse<CatalogEntry[]>>} Query result
 */
export function useManifestations(
  page = 1,
  limit = 20,
  query?: string,
  enabled = true,
  category?: string,
  formatFilter?: string,
  missingCover?: boolean,
  missingId?: boolean
) {
  return useQuery({
    queryKey: [...queryKeys.manifestations(page, limit, query, category, formatFilter), missingCover, missingId],
    queryFn: async () => {
      const params: Record<string, string | number> = { page, limit };
      if (query && query.length > 0) {
        params.q = query;
      }
      if (category) {
        params.category = category;
      }
      if (formatFilter) {
        params.format = formatFilter;
      }
      if (missingCover) {
        (params as Record<string, string | number | boolean>).missing_cover = true;
      }
      if (missingId) {
        (params as Record<string, string | number | boolean>).missing_id = true;
      }
      const res = await apiClient.get<ApiResponse<CatalogEntry[]>>("/manifestations", { params });
      return res.data;
    },
    staleTime: 10_000,
    enabled,
  });
}

/**
 * Custom hook to fetch an infinite scrolling list of manifestations.
 *
 * @param limit - Items per page
 * @param query - Search query
 * @param enabled - Whether the query is enabled
 * @param category - Category filter
 * @param formatFilter - Format filter
 * @param missingCover - Filter manifestations missing a cover
 * @param missingId - Filter manifestations missing an external identifier
 * @param tags - Optional tags filter
 * @param collections - Optional collections filter
 * @param genres - Optional genres filter
 * @param publishers - Optional publishers filter
 * @param statuses - Optional statuses filter
 * @param ownership - Optional ownership filter
 * @returns {import('@tanstack/react-query').UseInfiniteQueryResult<ApiResponse<CatalogEntry[]>>} Infinite query result
 */
export function useInfiniteManifestations(
  limit = 20,
  query?: string,
  enabled = true,
  category?: string,
  formatFilter?: string,
  missingCover?: boolean,
  missingId?: boolean,
  tags?: string[],
  collections?: string[],
  genres?: string[],
  publishers?: string[],
  statuses?: string[],
  ownership?: string[],
  lodAuthority?: string,
  lodStatus?: string,
  hasMap?: boolean,
  expressionKind?: string,
  sort?: string
) {
  return useInfiniteQuery({
    queryKey: [
      ...queryKeys.manifestations(
        1,
        limit,
        query,
        category,
        formatFilter,
        tags,
        collections,
        genres,
        publishers,
        statuses,
        ownership,
        sort
      ),
      "infinite",
      missingCover,
      missingId,
      ownership,
      lodAuthority,
      lodStatus,
      hasMap,
      expressionKind,
    ],
    initialPageParam: 1,
    queryFn: async ({ pageParam = 1 }) => {
      const params: Record<string, string | number | boolean> = { page: pageParam, limit };
      if (query && query.length > 0) params.q = query;
      if (sort) params.sort = sort;
      if (category) params.category = category;
      if (expressionKind) params.expression_kind = expressionKind;
      if (formatFilter) params.format = formatFilter;
      if (missingCover) params.missing_cover = true;
      if (missingId) params.missing_id = true;
      if (hasMap) params.has_map = true;
      if (tags && tags.length > 0) params.tags = tags.join(",");
      if (collections && collections.length > 0) params.collections = collections.join(",");
      if (genres && genres.length > 0) params.genres = genres.join(",");
      if (publishers && publishers.length > 0) params.publishers = publishers.join(",");
      if (statuses && statuses.length > 0) params.statuses = statuses.join(",");
      if (ownership && ownership.length > 0) params.ownership = ownership.join(",");
      if (lodAuthority) params.lod_authority = lodAuthority;
      if (lodStatus) params.lod_status = lodStatus;
      const res = await apiClient.get<ApiResponse<CatalogEntry[]>>("/manifestations", { params });
      return res.data;
    },
    getNextPageParam: lastPage => {
      if (lastPage.meta && lastPage.meta.page < lastPage.meta.pages) {
        return lastPage.meta.page + 1;
      }
      return undefined;
    },
    staleTime: 10_000,
    enabled,
  });
}

/**
 * Custom hook to fetch a single manifestation by ID.
 *
 * @param id - Manifestation ID
 * @param initialData - Optional initial data for SSR pre-fetching
 * @returns {import('@tanstack/react-query').UseQueryResult<CatalogEntry>} Query result
 */
export function useManifestation(id: number, initialData?: CatalogEntry | null) {
  return useQuery({
    queryKey: queryKeys.manifestation(id),
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<CatalogEntry>>(`/manifestations/${id}`);
      return res.data?.data ?? null;
    },
    enabled: id > 0,
    initialData: initialData ?? undefined,
    // SSR initialData is fetched unauthenticated, so mark it stale immediately
    // to trigger an authenticated client fetch for user_owns / wishlist_item_id.
    initialDataUpdatedAt: initialData ? 0 : undefined,
  });
}

/**
 * Fetch community-contributed cover and edition scan images for a Manifestation.
 *
 * @param id - The Manifestation ID
 * @returns Query result containing ManifestationImage array
 */
export function useManifestationImages(id: number) {
  return useQuery({
    queryKey: ["manifestation-images", id],
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<ManifestationImage[]>>(`/manifestations/${id}/images`);
      return res.data?.data ?? [];
    },
    enabled: id > 0,
  });
}

/**
 * Fetch anonymized reading statistics and monthly popularity over time for a Manifestation.
 *
 * @param id - The Manifestation ID
 * @returns Query result containing ManifestationStats
 */
export function useManifestationStats(id: number) {
  return useQuery({
    queryKey: ["manifestation-stats", id],
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<ManifestationStats>>(`/manifestations/${id}/stats`);
      return res.data?.data ?? null;
    },
    enabled: id > 0,
  });
}

/**
 * Custom hook to fetch a single Work by its numeric ID.
 *
 * @param id - The Work ID
 * @param initialData - Optional initial data for SSR pre-fetching
 * @returns Query result containing the WorkDetail
 */
export function useWork(id: number, initialData?: WorkDetail | null) {
  return useQuery({
    queryKey: queryKeys.work(id),
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<WorkDetail>>(`/works/${id}`);
      return res.data?.data ?? null;
    },
    enabled: id > 0,
    initialData: initialData ?? undefined,
    initialDataUpdatedAt: initialData ? 0 : undefined,
  });
}

/**
 * Custom hook to fetch a single Expression by its numeric ID.
 *
 * @param id - The Expression ID
 * @param initialData - Optional initial data for SSR pre-fetching
 * @returns Query result containing the ExpressionDetail
 */
export function useExpression(id: number, initialData?: ExpressionDetail | null) {
  return useQuery({
    queryKey: queryKeys.expression(id),
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<ExpressionDetail>>(`/expressions/${id}`);
      return res.data?.data ?? null;
    },
    enabled: id > 0,
    initialData: initialData ?? undefined,
  });
}

/* ── Shelves & Views ─────────────────────────────────────────────────────── */

/**
 * React Query hook to fetch the specialized Works Shelf view for the authenticated user.
 * Grouped at the F1 Work level, aggregating manifestations.
 *
 * @param enabled - Whether the query is enabled or not.
 * @param query - Optional search query to filter by work title or creator name.
 * @param category - Optional content_type category filter (e.g. 'text', 'music').
 * @param tags - Optional tags filter.
 * @param collections - Optional collections filter.
 * @param genres - Optional genres filter.
 * @param publishers - Optional publishers filter.
 * @param statuses - Optional statuses filter.
 * @param formats - Optional formats filter.
 * @param ownership - Optional ownership filter.
 * @returns The query result containing the works shelf entries.
 */
export function useWorksShelf(
  enabled = true,
  query?: string,
  category?: string,
  tags?: string[],
  collections?: string[],
  genres?: string[],
  publishers?: string[],
  statuses?: string[],
  formats?: string[],
  ownership?: string[]
) {
  return useQuery({
    queryKey: queryKeys.worksShelf(
      query,
      category,
      tags,
      collections,
      genres,
      publishers,
      statuses,
      formats,
      ownership
    ),
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (query && query.length > 0) params.q = query;
      if (category) params.category = category;
      if (tags && tags.length > 0) params.tags = tags.join(",");
      if (collections && collections.length > 0) params.collections = collections.join(",");
      if (genres && genres.length > 0) params.genres = genres.join(",");
      if (publishers && publishers.length > 0) params.publishers = publishers.join(",");
      if (statuses && statuses.length > 0) params.statuses = statuses.join(",");
      if (formats && formats.length > 0) params.formats = formats.join(",");
      if (ownership && ownership.length > 0) params.ownership = ownership.join(",");
      const res = await apiClient.get<ApiResponse<WorkShelfEntry[]>>("/works/shelf", { params });
      return res.data;
    },
    staleTime: 30_000,
    enabled,
  });
}

/**
 * Custom hook to fetch an infinite scrolling list of works shelf entries.
 *
 * @param limit - Items per page
 * @param enabled - Whether the query is enabled
 * @param query - Search query
 * @param category - Category filter
 * @param tags - Tags filter
 * @param collections - Collections filter
 * @param genres - Genres filter
 * @param publishers - Publishers filter
 * @param statuses - Statuses filter
 * @param formats - Formats filter
 * @param ownership - Ownership filter
 * @returns {import('@tanstack/react-query').UseInfiniteQueryResult<ApiResponse<WorkShelfEntry[]>>} Infinite query result
 */
export function useInfiniteWorksShelf(
  limit = 20,
  enabled = true,
  query?: string,
  category?: string,
  tags?: string[],
  collections?: string[],
  genres?: string[],
  publishers?: string[],
  statuses?: string[],
  formats?: string[],
  ownership?: string[]
) {
  return useInfiniteQuery({
    queryKey: [
      ...queryKeys.worksShelf(query, category, tags, collections, genres, publishers, statuses, formats, ownership),
      "infinite",
    ],
    initialPageParam: 0,
    queryFn: async ({ pageParam = 0 }) => {
      const params: Record<string, string | number> = { offset: pageParam, limit };
      if (query && query.length > 0) params.q = query;
      if (category) params.category = category;
      if (tags && tags.length > 0) params.tags = tags.join(",");
      if (collections && collections.length > 0) params.collections = collections.join(",");
      if (genres && genres.length > 0) params.genres = genres.join(",");
      if (publishers && publishers.length > 0) params.publishers = publishers.join(",");
      if (statuses && statuses.length > 0) params.statuses = statuses.join(",");
      if (formats && formats.length > 0) params.formats = formats.join(",");
      if (ownership && ownership.length > 0) params.ownership = ownership.join(",");
      const res = await apiClient.get<ApiResponse<WorkShelfEntry[]>>("/works/shelf", { params });
      return res.data;
    },
    getNextPageParam: lastPage => {
      if (lastPage.pagination?.has_more) {
        return lastPage.pagination.offset + lastPage.pagination.limit;
      }
      return undefined;
    },
    staleTime: 30_000,
    enabled,
  });
}

/**
 * React Query hook to fetch the specialized Expressions Shelf view for the authenticated user.
 * Grouped at the F2 Expression level, showing different languages or content types.
 *
 * @param enabled - Whether the query is enabled or not.
 * @param query - Optional search query to filter by work title or creator name.
 * @param category - Optional content_type category filter (e.g. 'text', 'music').
 * @param tags - Optional tags filter.
 * @param collections - Optional collections filter.
 * @param genres - Optional genres filter.
 * @param publishers - Optional publishers filter.
 * @param statuses - Optional statuses filter.
 * @param formats - Optional formats filter.
 * @param ownership - Optional ownership filter.
 * @returns The query result containing the expressions shelf entries.
 */
export function useExpressionsShelf(
  enabled = true,
  query?: string,
  category?: string,
  tags?: string[],
  collections?: string[],
  genres?: string[],
  publishers?: string[],
  statuses?: string[],
  formats?: string[],
  ownership?: string[]
) {
  return useQuery({
    queryKey: queryKeys.expressionsShelf(
      query,
      category,
      tags,
      collections,
      genres,
      publishers,
      statuses,
      formats,
      ownership
    ),
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (query && query.length > 0) params.q = query;
      if (category) params.category = category;
      if (tags && tags.length > 0) params.tags = tags.join(",");
      if (collections && collections.length > 0) params.collections = collections.join(",");
      if (genres && genres.length > 0) params.genres = genres.join(",");
      if (publishers && publishers.length > 0) params.publishers = publishers.join(",");
      if (statuses && statuses.length > 0) params.statuses = statuses.join(",");
      if (formats && formats.length > 0) params.formats = formats.join(",");
      if (ownership && ownership.length > 0) params.ownership = ownership.join(",");
      const res = await apiClient.get<ApiResponse<ExpressionShelfEntry[]>>("/expressions/shelf", { params });
      return res.data;
    },
    staleTime: 30_000,
    enabled,
  });
}

/**
 * Custom hook to fetch an infinite scrolling list of expressions shelf entries.
 *
 * @param limit - Items per page
 * @param enabled - Whether the query is enabled
 * @param query - Search query
 * @param category - Category filter
 * @param tags - Tags filter
 * @param collections - Collections filter
 * @param genres - Genres filter
 * @param publishers - Publishers filter
 * @param statuses - Statuses filter
 * @param formats - Formats filter
 * @param ownership - Ownership filter
 * @returns {import('@tanstack/react-query').UseInfiniteQueryResult<ApiResponse<ExpressionShelfEntry[]>>} Infinite query result
 */
export function useInfiniteExpressionsShelf(
  limit = 20,
  enabled = true,
  query?: string,
  category?: string,
  tags?: string[],
  collections?: string[],
  genres?: string[],
  publishers?: string[],
  statuses?: string[],
  formats?: string[],
  ownership?: string[]
) {
  return useInfiniteQuery({
    queryKey: [
      ...queryKeys.expressionsShelf(
        query,
        category,
        tags,
        collections,
        genres,
        publishers,
        statuses,
        formats,
        ownership
      ),
      "infinite",
    ],
    initialPageParam: 0,
    queryFn: async ({ pageParam = 0 }) => {
      const params: Record<string, string | number> = { offset: pageParam, limit };
      if (query && query.length > 0) params.q = query;
      if (category) params.category = category;
      if (tags && tags.length > 0) params.tags = tags.join(",");
      if (collections && collections.length > 0) params.collections = collections.join(",");
      if (genres && genres.length > 0) params.genres = genres.join(",");
      if (publishers && publishers.length > 0) params.publishers = publishers.join(",");
      if (statuses && statuses.length > 0) params.statuses = statuses.join(",");
      if (formats && formats.length > 0) params.formats = formats.join(",");
      if (ownership && ownership.length > 0) params.ownership = ownership.join(",");
      const res = await apiClient.get<ApiResponse<ExpressionShelfEntry[]>>("/expressions/shelf", { params });
      return res.data;
    },
    getNextPageParam: lastPage => {
      if (lastPage.pagination?.has_more) {
        return lastPage.pagination.offset + lastPage.pagination.limit;
      }
      return undefined;
    },
    staleTime: 30_000,
    enabled,
  });
}

/**
 * React Query hook to fetch the parts/sequence of a complex work (e.g. book series).
 * Grouped at the F15 Complex Work level.
 *
 * @param workId - The database ID of the container work.
 * @returns The query result containing the work parts.
 */
export function useWorkParts(workId: number) {
  return useQuery({
    queryKey: queryKeys.workParts(workId),
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<WorkPartEntry[]>>(`/works/${workId}/parts`);
      return res.data;
    },
    enabled: !!workId,
  });
}

/* ── Single item ─────────────────────────────────────────────────────────── */

/**
 * Custom hook to fetch a single item by ID.
 *
 * @param id - Item ID
 * @param initialData - Optional initial data for SSR pre-fetching
 * @returns {import('@tanstack/react-query').UseQueryResult<Item>} Query result
 */
export function useItem(id: number, initialData?: Item | null) {
  return useQuery({
    queryKey: queryKeys.item(id),
    queryFn: () => apiFetch<Item>(`/items/${id}`),
    enabled: id !== 0 && !isNaN(id),
    initialData: initialData ?? undefined,
  });
}

/** Payload for logging a reading session on an owned physical item. */
export interface LogReadingSessionPayload {
  duration_minutes: number;
  pages_read?: number;
  note?: string;
}

/**
 * Custom hook to log a reading session on an owned physical item.
 *
 * @param itemId - Item ID
 * @returns Mutation for logging a reading session
 */
export function useLogReadingSession(itemId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (payload: LogReadingSessionPayload) => {
      const response = await apiClient.post(`/items/${itemId}/reading-sessions`, payload);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.item(itemId) });
      queryClient.invalidateQueries({ queryKey: ["manifestation"] });
    },
  });
}

/**
 * Fetch caller's isolated personal reading progress on an item.
 *
 * @param itemId - Physical Item ID
 * @param enabled - Whether the query should execute
 * @returns Personal reading summary query result
 */
export function useMyItemReading(itemId: number, enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.item(itemId), "my-reading"] as const,
    queryFn: () => getMyItemReading(itemId),
    enabled: enabled && itemId > 0,
  });
}

/**
 * Update caller's isolated personal reading status on an accessible/household item.
 *
 * @param itemId - Physical Item ID
 * @returns Mutation for updating personal reading status
 */
export function useUpdateMyItemReading(itemId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (status: string) => updateMyItemReading(itemId, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.item(itemId) });
      queryClient.invalidateQueries({ queryKey: [...queryKeys.item(itemId), "my-reading"] });
      queryClient.invalidateQueries({ queryKey: ["works", "shelf"] });
      queryClient.invalidateQueries({ queryKey: ["manifestation"] });
    },
  });
}

/**
 * Log an isolated reading session for the caller on an accessible/household item.
 *
 * @param itemId - Physical Item ID
 * @returns Mutation for logging an isolated reading session
 */
export function useLogMyItemReadingSession(itemId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: LogReadingSessionPayload) => logMyItemReadingSession(itemId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.item(itemId) });
      queryClient.invalidateQueries({ queryKey: [...queryKeys.item(itemId), "my-reading"] });
      queryClient.invalidateQueries({ queryKey: ["manifestation"] });
    },
  });
}

/* ── Rest of the hooks ─────────────────────────────────────────────────────── */

/**
 * Custom hook to add a new item.
 *
 * @returns {import('@tanstack/react-query').UseMutationResult<{ item_id: number; manifestation_id: number }, Error, { isbn?: string; manifestation_id?: number; metadata?: IsbnMeta }>} Mutation result
 */
export function useAddItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      isbn,
      manifestation_id,
      metadata,
    }: {
      isbn?: string;
      manifestation_id?: number;
      metadata?: IsbnMeta;
    }) => {
      if (manifestation_id) {
        const res = await apiClient.post<ApiResponse<{ item_id: number; manifestation_id: number }>>(
          `/manifestations/${manifestation_id}/add`
        );
        return res.data.data!;
      } else if (isbn) {
        const res = await apiClient.post<ApiResponse<{ item_id: number; manifestation_id: number }>>(
          `/item/${isbn}`,
          metadata ?? {}
        );
        return res.data.data!;
      }
      throw new Error("Either isbn or manifestation_id must be provided");
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.stats() });
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["wishlist"] });
      qc.invalidateQueries({ queryKey: ["works", "shelf"] });
      qc.invalidateQueries({ queryKey: ["expressions", "shelf"] });
    },
  });
}

/**
 * Custom hook to fetch an item with polling, specifically designed to update when the cover status is 'pending'.
 *
 * @param initialData - Initial item data
 * @returns {{ item: Item | undefined }} Object containing the item
 */
export function useManifestationWithPolling(initialData: Item) {
  const { data: item } = useQuery({
    queryKey: queryKeys.item(initialData.id),
    queryFn: () => apiFetch<Item>(`/items/${initialData.id}`),
    initialData: initialData,
    refetchInterval: query => {
      const data = query.state.data;
      const status =
        data?.cover_status ??
        (data?.manifestation_meta?.["cover_status"] as string | undefined) ??
        (data?.meta?.["cover_status"] as string | undefined);
      return status === "pending" || status === "processing" ? 3000 : false;
    },
  });
  return { item };
}

type ManualItemPayload = {
  Title: string;
  Authors: string[];
  Format: string;
  ISBN?: string;
  PublicationDate?: string;
  Publisher?: string;
  Description?: string;
  collection_status?: string;
  tags?: string[];
  genres?: string[];
};

/**
 * Custom hook to add a new item manually when ISBN is not available.
 *
 * @returns {import('@tanstack/react-query').UseMutationResult<ApiResponse<{ item_id: number | null; intent_id?: number; manifestation_id: number }>, Error, ManualItemPayload>} Mutation result
 */
export function useAddManualItem() {
  const qc = useQueryClient();
  return useMutation<
    ApiResponse<{ item_id: number | null; intent_id?: number; manifestation_id: number }>,
    Error,
    ManualItemPayload
  >({
    mutationFn: async (metadata: ManualItemPayload) => {
      const res = await apiClient.post<
        ApiResponse<{ item_id: number | null; intent_id?: number; manifestation_id: number }>
      >("/items/manual", metadata);
      return res.data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.stats() });
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["wishlist"] });
      qc.invalidateQueries({ queryKey: ["manifestations"] });
      qc.invalidateQueries({ queryKey: ["works", "shelf"] });
      qc.invalidateQueries({ queryKey: ["expressions", "shelf"] });
    },
  });
}

/**
 * Custom hook to update an item.
 *
 * @param id - Item ID
 * @returns {import('@tanstack/react-query').UseMutationResult<ApiResponse<{ id: number }>, Error, Partial<Item>>} Mutation result
 */
export function useUpdateItem(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (data: Partial<Item>) => {
      const res = await apiClient.put<ApiResponse<{ id: number }>>(`/items/${id}`, data);
      return res.data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.item(id) });
      qc.invalidateQueries({ queryKey: ["items"] });
      qc.invalidateQueries({ queryKey: ["households"] });
    },
  });
}

/**
 * Custom hook to delete an item.
 *
 * @returns {import('@tanstack/react-query').UseMutationResult<number, Error, number>} Mutation result
 */
export function useDeleteItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/items/${id}`);
      return id;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.stats() });
      qc.invalidateQueries({ queryKey: ["items"] });
    },
  });
}

/**
 * Custom hook to regenerate the cover for a manifestation.
 *
 * @returns {import('@tanstack/react-query').UseMutationResult<unknown, Error, number>} Mutation result
 */
export function useRegenerateCover() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (manifestationId: number) => {
      const res = await apiClient.post(`/manifestations/${manifestationId}/regenerate-cover`);
      return res.data;
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["items"] });
    },
  });
}

/**
 * Custom hook to fetch recent manifestations.
 *
 * @param limit - Maximum number of items
 * @returns {import('@tanstack/react-query').UseQueryResult<CatalogEntry[]>} Query result
 */
export function useRecentManifestations(limit = 10) {
  return useQuery({
    queryKey: ["recentManifestations", limit],
    queryFn: () => apiFetch<CatalogEntry[]>("/manifestations/recent", { limit }),
    staleTime: 30_000,
  });
}

/**
 * Custom hook to fetch all global taxonomies.
 *
 * @param {object} [options] - Options for fetching taxonomies.
 * @param {"global" | "user"} [options.scope] - The scope of the taxonomies to fetch. Defaults to 'global'.
 * @param {Record<string, string>} [options.filters] - Additional filters to narrow taxonomy values.
 * @returns {import('@tanstack/react-query').UseQueryResult<TaxonomiesResponse>} The query result
 */
export function useTaxonomies(options?: { scope?: "global" | "user"; filters?: Record<string, string> }) {
  const scope = options?.scope || "global";
  const filters = options?.filters;
  return useQuery({
    queryKey: ["taxonomies", scope, filters],
    queryFn: async () => {
      const params = new URLSearchParams({ scope });
      if (filters) {
        Object.entries(filters).forEach(([k, v]) => {
          if (v) params.set(k, v);
        });
      }
      const res = await apiClient.get<ApiResponse<TaxonomiesResponse>>(`/taxonomies?${params.toString()}`);
      return res.data.data;
    },
    staleTime: 60_000,
  });
}

/**
 * Custom hook to fetch Linked Open Data external semantic links for a manifestation.
 *
 * @param manifestationId - Manifestation entity ID.
 * @returns Query result containing SemanticLinksData.
 */
export function useSemanticLinks(manifestationId: number) {
  return useQuery({
    queryKey: queryKeys.semanticLinks(manifestationId),
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<SemanticLinksData>>(
        `/manifestations/${manifestationId}/semantic-links`
      );
      return res.data.data;
    },
    enabled: !!manifestationId && manifestationId > 0,
    staleTime: 60_000,
  });
}

/**
 * Mutation hook to trigger on-demand background LOD re-linking for a manifestation.
 *
 * @param manifestationId - Manifestation entity ID.
 * @returns TanStack Mutation result object.
 */
export function useTriggerRelink(manifestationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const res = await apiClient.post<ApiResponse<{ task_id: string; message: string; status: string }>>(
        `/manifestations/${manifestationId}/semantic-links/relink`
      );
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.semanticLinks(manifestationId) });
    },
  });
}

/**
 * Mutation hook to delete/dismiss an incorrect semantic link.
 *
 * @param manifestationId - Manifestation entity ID.
 * @returns TanStack Mutation result object.
 */
export function useDeleteSemanticLink(manifestationId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (linkId: number) => {
      await apiClient.delete(`/manifestations/${manifestationId}/semantic-links/${linkId}`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.semanticLinks(manifestationId) });
      queryClient.invalidateQueries({ queryKey: ["semantic-links"] });
    },
  });
}

/**
 * Fetch grouped semantic links for a Work, Expression, Manifestation, or Contributor.
 *
 * @param entityType - Target FRBR or Contributor tier.
 * @param entityId - Entity primary key.
 * @param enabled - Whether the query should execute.
 * @returns Query result containing SemanticLinksData.
 */
export function useEntitySemanticLinks(entityType: string, entityId: number, enabled = true) {
  return useQuery({
    queryKey: queryKeys.entitySemanticLinks(entityType, entityId),
    queryFn: () => getEntitySemanticLinks(entityType, entityId),
    enabled: Boolean(enabled && entityType && entityId > 0),
    staleTime: 60_000,
  });
}

/**
 * Create a manual LOD authority link or simple reference URL and invalidate matching link caches.
 *
 * @param options - Optional manifestation/entity cache scope for targeted invalidation.
 * @param options.manifestationId - Manifestation context ID if hosted on a Manifestation/Item page.
 * @param options.entityType - Direct entity tier if hosted on a Work/Expression page.
 * @param options.entityId - Direct entity ID if hosted on a Work/Expression page.
 * @returns TanStack Mutation result object.
 */
export function useCreateSemanticLink(options?: { manifestationId?: number; entityType?: string; entityId?: number }) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateSemanticLinkPayload) => createSemanticLink(payload),
    onSuccess: (_data, variables) => {
      if (options?.manifestationId && options.manifestationId > 0) {
        queryClient.invalidateQueries({ queryKey: queryKeys.semanticLinks(options.manifestationId) });
      }
      if (options?.entityType && options?.entityId && options.entityId > 0) {
        queryClient.invalidateQueries({
          queryKey: queryKeys.entitySemanticLinks(options.entityType, options.entityId),
        });
      }
      queryClient.invalidateQueries({
        queryKey: queryKeys.entitySemanticLinks(variables.entity_type, variables.entity_id),
      });
      queryClient.invalidateQueries({ queryKey: ["semantic-links"] });
    },
  });
}

/**
 * Delete a semantic link by ID (across Work, Expression, Manifestation, or Contributor).
 *
 * @param options - Optional manifestation/entity cache scope for targeted invalidation.
 * @param options.manifestationId - Manifestation context ID if hosted on a Manifestation/Item page.
 * @param options.entityType - Direct entity tier if hosted on a Work/Expression page.
 * @param options.entityId - Direct entity ID if hosted on a Work/Expression page.
 * @returns TanStack Mutation result object.
 */
export function useDeleteSemanticLinkById(options?: {
  manifestationId?: number;
  entityType?: string;
  entityId?: number;
}) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (linkId: number) => deleteSemanticLinkById(linkId),
    onSuccess: () => {
      if (options?.manifestationId && options.manifestationId > 0) {
        queryClient.invalidateQueries({ queryKey: queryKeys.semanticLinks(options.manifestationId) });
      }
      if (options?.entityType && options?.entityId && options.entityId > 0) {
        queryClient.invalidateQueries({
          queryKey: queryKeys.entitySemanticLinks(options.entityType, options.entityId),
        });
      }
      queryClient.invalidateQueries({ queryKey: ["semantic-links"] });
    },
  });
}

/**
 * Custom hook to fetch bounded, visibility-safe FRBR neighborhood graph data.
 */
export function useCatalogGraph(
  entityType: GraphAnchorEntityType | string,
  entityId: number,
  depth = 1,
  enabled = true
) {
  return useQuery({
    queryKey: queryKeys.catalogGraph(entityType, entityId, depth),
    queryFn: async () => {
      const res = await apiClient.get<ApiResponse<CatalogGraphData>>("/catalog/graph", {
        params: {
          entity_type: entityType,
          entity_id: entityId,
          depth,
        },
      });
      return res.data.data;
    },
    enabled: Boolean(enabled && entityType && entityId > 0),
    staleTime: 30_000,
  });
}

/**
 * Custom hook to fetch the bounded, visibility-safe full-library concept graph.
 */
export function useCatalogLibraryGraph(entityTypes?: string, edgeTypes?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.catalogLibraryGraph(entityTypes, edgeTypes),
    queryFn: async () => {
      const params: Record<string, string> = { mode: "library" };
      if (entityTypes) params.entity_types = entityTypes;
      if (edgeTypes) params.edge_types = edgeTypes;
      const res = await apiClient.get<ApiResponse<CatalogGraphData>>("/catalog/graph", {
        params,
      });
      return res.data.data;
    },
    enabled,
    staleTime: 30_000,
  });
}

/**
 * Custom hook to search visibility-safe FRBR and contributor root candidates for the graph picker.
 */
export function useCatalogGraphSearch(q: string, types?: string, limit = 10, enabled = true) {
  const trimmed = q.trim();
  return useQuery({
    queryKey: queryKeys.catalogGraphSearch(trimmed, types, limit),
    queryFn: async () => {
      const params: Record<string, string | number> = { q: trimmed, limit };
      if (types && types !== "all") params.types = types;
      const res = await apiClient.get<ApiResponse<GraphRootSearchResult[]>>("/catalog/graph/search", {
        params,
      });
      return res.data.data ?? [];
    },
    enabled: Boolean(enabled && trimmed.length >= 2),
    staleTime: 15_000,
  });
}

export { queryKeys } from "./query-keys";
