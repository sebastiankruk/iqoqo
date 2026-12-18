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

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "./query-keys";
import {
  fetchWorkSeriesExternal,
  getSeriesEntries,
  getWorkSeriesNavigation,
  removeWorkSeries,
  reorderSeriesEntries,
  upsertWorkSeries,
} from "../series";
import type { RelatedSequenceLinks, WorkSeriesMembership } from "@/types/frbr";

/**
 * Query hook returning per-series navigation bars for a Work.
 *
 * @param workId - Target Work ID
 * @param initialMemberships - Optional initial memberships embedded in WorkDetail
 * @param initialRelatedLinks - Optional sequel_to fallback links from WorkDetail
 * @returns React Query result with series memberships and sequence fallback links
 */
export function useWorkSeries(
  workId: number,
  initialMemberships?: WorkSeriesMembership[],
  initialRelatedLinks?: RelatedSequenceLinks
) {
  return useQuery({
    queryKey: queryKeys.workSeries(workId),
    queryFn: () => getWorkSeriesNavigation(workId),
    enabled: workId > 0,
    initialData:
      initialMemberships !== undefined
        ? {
            series_memberships: initialMemberships,
            related_sequence_links: initialRelatedLinks,
          }
        : undefined,
    staleTime: 30_000,
  });
}

/**
 * Query hook returning paginated entries and completion summary for a series container Work.
 *
 * @param seriesId - Container series Work ID
 * @param limit - Entries per page
 * @param offset - Pagination offset
 * @param enabled - Whether the query should execute
 * @returns React Query result with SeriesShelfPayload
 */
export function useSeriesEntries(seriesId: number, limit = 24, offset = 0, enabled = true) {
  return useQuery({
    queryKey: queryKeys.seriesEntries(seriesId, limit, offset),
    queryFn: () => getSeriesEntries(seriesId, { limit, offset }),
    enabled: enabled && seriesId > 0,
    staleTime: 15_000,
  });
}

/**
 * Mutation hook to attach or update a Work in a series container.
 *
 * @param workId - Member Work ID
 * @returns Mutation object
 */
export function useUpsertWorkSeries(workId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      series_work_id?: number;
      series_title?: string;
      sequence?: number;
      sequence_order?: number;
      volume_label?: string | null;
    }) => upsertWorkSeries(workId, payload),
    onSuccess: data => {
      qc.invalidateQueries({ queryKey: queryKeys.work(workId) });
      qc.invalidateQueries({ queryKey: queryKeys.workSeries(workId) });
      if (data?.series_work_id) {
        qc.invalidateQueries({ queryKey: ["series-entries", data.series_work_id] });
      }
    },
  });
}

/**
 * Mutation hook to detach a Work from a series container.
 *
 * @param workId - Member Work ID
 * @returns Mutation object
 */
export function useRemoveWorkSeries(workId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (seriesWorkId: number) => removeWorkSeries(workId, seriesWorkId),
    onSuccess: (_, seriesWorkId) => {
      qc.invalidateQueries({ queryKey: queryKeys.work(workId) });
      qc.invalidateQueries({ queryKey: queryKeys.workSeries(workId) });
      qc.invalidateQueries({ queryKey: ["series-entries", seriesWorkId] });
    },
  });
}

/**
 * Mutation hook for curator decimal reordering of entries within a series shelf.
 *
 * @param seriesId - Series container Work ID
 * @returns Mutation object
 */
export function useReorderSeriesEntries(seriesId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (entries: Array<{ work_id: number; sequence_order?: number; volume_label?: string | null }>) =>
      reorderSeriesEntries(seriesId, entries),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["series-entries", seriesId] });
      qc.invalidateQueries({ queryKey: ["work-series"] });
      qc.invalidateQueries({ queryKey: queryKeys.work(seriesId) });
    },
  });
}

/**
 * Mutation hook for on-demand multi-provider series enrichment.
 *
 * @param workId - Target Work ID
 * @returns Mutation object
 */
export function useFetchWorkSeries(workId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => fetchWorkSeriesExternal(workId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.work(workId) });
      qc.invalidateQueries({ queryKey: queryKeys.workSeries(workId) });
    },
  });
}
