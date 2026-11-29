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
"use client";

import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { useTranslations } from "next-intl";
import { useItems } from "@/lib/api/hooks";
import { useWishlist } from "@/lib/api/wishlist";
import { getCoverTimestamp, getCoverUrl } from "@/lib/utils";
import {
  CompactMediaTile,
  formatDashboardCreatorCaption,
  resolveCompactMediaPresentation,
  resolveSafeHttpCoverFallback,
} from "./compact-media-tile";

/**
 * "Current Context" section – shows items on the wish list ("Wish List") and currently reading ("Currently Reading")
 * as minimalist cover-first horizontal shelves (`w-16 sm:w-20`).
 * Falls back to a placeholder card if none exist.
 *
 * @returns {JSX.Element} The component
 */
export function CurrentContext() {
  const t = useTranslations("CurrentContext");
  const { data: readingData, isLoading: isLoadingReading } = useItems(1, 10, ["reading"]);
  const { data: wishListData, isLoading: isLoadingWishList } = useWishlist({ limit: 10 });

  const readingItems = Array.isArray(readingData?.data)
    ? readingData.data.filter(item => item.status === "reading")
    : [];
  const wishListItems = wishListData?.data ?? [];
  const isLoading = isLoadingReading || isLoadingWishList;

  if (isLoading) {
    return (
      <section aria-label={t("ariaLabelActive")}>
        <h2 className="mb-5 font-serif text-xl font-bold text-foreground">{t("titleBoth")}</h2>
        <div className="flex gap-3 overflow-x-auto pb-2 scrollbar-hide">
          {[0, 1, 2, 3].map(i => (
            <div key={i} className="w-16 shrink-0 sm:w-20">
              <div className="mb-2 aspect-[2/3] w-16 animate-pulse rounded-md bg-muted shadow-sm sm:w-20" />
              <div className="h-3 animate-pulse rounded bg-muted" />
              <div className="mt-1 h-2.5 w-2/3 animate-pulse rounded bg-muted" />
            </div>
          ))}
        </div>
      </section>
    );
  }

  if (readingItems.length === 0 && wishListItems.length === 0) {
    return (
      <section aria-label={t("ariaLabelActive")}>
        <div className="mb-5 flex items-center gap-2">
          <h2 className="font-serif text-xl font-bold text-foreground">{t("titleBoth")}</h2>
        </div>
        <div className="rounded-xl border border-dashed border-border bg-card p-8 text-center">
          <p className="text-sm text-muted-foreground">
            {t("emptyState")}
            <Link href="/collection" className="text-accent underline-offset-2 hover:underline">
              {t("browseCollection")}
            </Link>
            {t("toAddItems")}
          </p>
        </div>
      </section>
    );
  }

  return (
    <div className="space-y-8">
      {/* Currently Reading Section - Only renders if there are items */}
      {readingItems.length > 0 && (
        <section aria-label={t("ariaLabelReading")}>
          <div className="mb-5 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <h2 className="font-serif text-xl font-bold text-foreground">{t("titleReading")}</h2>
              <span className="rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-semibold text-accent">
                {readingItems.length} {t("active")}
              </span>
            </div>
            <Link
              href="/collection?status=reading"
              className="flex items-center gap-1 text-sm font-medium text-accent transition-colors hover:text-accent/80"
            >
              {t("viewAll")}
              <ChevronRight className="h-4 w-4" />
            </Link>
          </div>

          <div data-testid="dashboard-reading-strip" className="flex gap-3 overflow-x-auto pb-2 scrollbar-hide">
            {readingItems.map(item => {
              const tMeta = item.manifestation_meta || item.meta;
              const timestamp = getCoverTimestamp(item.manifestation_meta, item.meta);
              const coverUrl =
                getCoverUrl(item.cover_url || undefined, timestamp) ||
                getCoverUrl(item.manifestation_meta?.["cover_url"] as string | undefined, timestamp) ||
                getCoverUrl(item.meta?.["cover_url"] as string | undefined, timestamp);
              const hasLegacyCoverUrl =
                Boolean(item.manifestation_meta?.["cover_url"]) || Boolean(item.meta?.["cover_url"]);

              const contentType =
                item.content_type ??
                item.expression?.content_type ??
                (item.manifestation_meta?.["type"] as string | undefined);
              const format = (item.format ??
                (item.manifestation_meta?.["format"] as string | undefined) ??
                (item.manifestation_meta?.["Format"] as string | undefined) ??
                (item.meta?.["format"] as string | undefined) ??
                item.medium_type) as string | undefined;
              const workType = item.work_type ?? (item.work?.meta?.["work_type"] as string | undefined);
              const mediumType = item.medium_type ?? (item.manifestation_meta?.["medium_type"] as string | undefined);

              const { isSquare, MediaIcon } = resolveCompactMediaPresentation({
                contentType,
                kind: item.expression?.kind,
                format,
                workType,
                mediumType,
              });

              const creator = formatDashboardCreatorCaption({
                authors: item.authors,
                issue_number: item.issue_number,
                cumulative_issue_number: item.cumulative_issue_number,
                publication_month: item.publication_month,
                publication_year: item.publication_year,
                publisher: item.publisher,
                meta: tMeta,
              });

              return (
                <CompactMediaTile
                  key={item.id}
                  href={`/item/${item.id}`}
                  title={item.title || t("untitled")}
                  creator={creator}
                  coverUrl={coverUrl}
                  isSquare={isSquare}
                  mediaIcon={MediaIcon}
                  isGeneratedCover={item.cover_status === "ready" && !hasLegacyCoverUrl}
                  isProcessingCover={item.cover_status === "processing" || item.cover_status === "pending"}
                  isHidden={Boolean(item.is_hidden)}
                  testId={`reading-tile-${item.id}`}
                />
              );
            })}
          </div>
        </section>
      )}

      {/* Wish List Section - Only renders if there are items */}
      {wishListItems.length > 0 && (
        <section aria-label={t("ariaLabelWishList")}>
          <div className="mb-5 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <h2 className="font-serif text-xl font-bold text-foreground">{t("titleWishList")}</h2>
              <span className="rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-semibold text-accent">
                {wishListItems.length} {t("active")}
              </span>
            </div>
            <Link
              href="/wishlist"
              className="flex items-center gap-1 text-sm font-medium text-accent transition-colors hover:text-accent/80"
            >
              {t("viewAll")}
              <ChevronRight className="h-4 w-4" />
            </Link>
          </div>

          <div data-testid="dashboard-wishlist-strip" className="flex gap-3 overflow-x-auto pb-2 scrollbar-hide">
            {wishListItems.map(item => {
              const timestamp = getCoverTimestamp(item.manifestation_meta);
              const coverUrl =
                getCoverUrl(item.cover_url || undefined, timestamp) ||
                getCoverUrl(item.manifestation_meta?.["cover_url"] as string | undefined, timestamp) ||
                resolveSafeHttpCoverFallback(item.cover_url) ||
                resolveSafeHttpCoverFallback(item.manifestation_meta?.["cover_url"] as string | undefined);

              const contentType = item.content_type ?? item.expression?.content_type;
              const format =
                (item.manifestation_meta?.["format"] as string | undefined) ??
                (item.manifestation_meta?.["Format"] as string | undefined) ??
                item.medium_type;

              const { isSquare, MediaIcon } = resolveCompactMediaPresentation({
                contentType,
                kind: item.expression?.kind,
                format,
                workType: item.work_type,
                mediumType: item.medium_type,
              });

              const creator = formatDashboardCreatorCaption({
                authors: item.authors,
                publisher: item.publisher,
                meta: item.manifestation_meta,
              });

              const targetHref = item.manifestation_id
                ? `/manifestation/${item.manifestation_id}`
                : item.work_id
                  ? `/work/${item.work_id}`
                  : "/wishlist";

              return (
                <CompactMediaTile
                  key={item.id}
                  href={targetHref}
                  title={item.title || t("untitled")}
                  creator={creator}
                  coverUrl={coverUrl}
                  isSquare={isSquare}
                  mediaIcon={MediaIcon}
                  testId={`wishlist-tile-${item.id}`}
                />
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}
