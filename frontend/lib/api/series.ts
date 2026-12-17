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
  RelatedSequenceLinks,
  SeriesFetchResult,
  SeriesShelfPayload,
  WorkSeriesMembership,
} from "@/types/frbr";

interface WorkSeriesApiResponse extends ApiResponse<WorkSeriesMembership[]> {
  related_sequence_links?: RelatedSequenceLinks;
}

/**
 * Fetch per-series memberships and neighbor navigation links for a Work.
 *
 * @param workId - Target Work ID
 * @returns Series memberships and sequel_to fallback links
 */
export async function getWorkSeriesNavigation(workId: number): Promise<{
  series_memberships: WorkSeriesMembership[];
  related_sequence_links?: RelatedSequenceLinks;
}> {
  const res = await apiClient.get<WorkSeriesApiResponse>(`/works/${workId}/series`);
  return {
    series_memberships: res.data?.data ?? [],
    related_sequence_links: res.data?.related_sequence_links,
  };
}

/**
 * Fetch paginated entries and collector progress totals for a series container Work.
 *
 * @param seriesId - Container series Work ID
 * @param params - Optional pagination query parameters
 * @param params.limit - Maximum entries per page
 * @param params.offset - Zero-based offset
 * @returns Series shelf payload or null
 */
export async function getSeriesEntries(
  seriesId: number,
  params?: { limit?: number; offset?: number }
): Promise<SeriesShelfPayload | null> {
  const res = await apiClient.get<ApiResponse<SeriesShelfPayload>>(`/works/${seriesId}/series-entries`, {
    params,
  });
  return res.data?.data ?? null;
}

/**
 * Attach or update a Work in a series container with optional fractional sequence order.
 *
 * @param workId - Target Work ID
 * @param payload - Membership details
 * @param payload.series_work_id - Existing series container Work ID
 * @param payload.series_title - Title to resolve or auto-create a series container
 * @param payload.sequence - Legacy integer sequence
 * @param payload.sequence_order - Fractional ordering number (e.g. 1.5)
 * @param payload.volume_label - Optional display label
 * @param payload.source - Provenance source label
 * @returns Persisted series membership
 */
export async function upsertWorkSeries(
  workId: number,
  payload: {
    series_work_id?: number;
    series_title?: string;
    sequence?: number;
    sequence_order?: number;
    volume_label?: string | null;
    source?: string;
  }
): Promise<WorkSeriesMembership | null> {
  const res = await apiClient.post<ApiResponse<WorkSeriesMembership>>(`/works/${workId}/series`, payload);
  return res.data?.data ?? null;
}

/**
 * Detach a Work from a series container.
 *
 * @param workId - Member Work ID
 * @param seriesWorkId - Series container Work ID
 * @returns Promise resolving on removal
 */
export async function removeWorkSeries(workId: number, seriesWorkId: number): Promise<void> {
  await apiClient.delete(`/works/${workId}/series/${seriesWorkId}`);
}

/**
 * Atomically update fractional positions and labels for entries in a series.
 *
 * @param seriesId - Container series Work ID
 * @param entries - Ordered updates per member Work
 * @returns Updated membership records
 */
export async function reorderSeriesEntries(
  seriesId: number,
  entries: Array<{ work_id: number; sequence_order?: number; volume_label?: string | null }>
): Promise<WorkSeriesMembership[]> {
  const res = await apiClient.patch<ApiResponse<WorkSeriesMembership[]>>(`/works/${seriesId}/series-entries/reorder`, {
    entries,
  });
  return res.data?.data ?? [];
}

/**
 * Trigger multi-provider external series discovery for a Work (Wikidata, TMDB, OpenLibrary/BN MARC).
 *
 * @param workId - Target Work ID
 * @returns Enrichment summary
 */
export async function fetchWorkSeriesExternal(workId: number): Promise<SeriesFetchResult | null> {
  const res = await apiClient.post<ApiResponse<SeriesFetchResult>>(`/works/${workId}/series/fetch`);
  return res.data?.data ?? null;
}
