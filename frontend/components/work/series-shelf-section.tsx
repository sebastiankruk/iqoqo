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

import React, { useContext, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { QueryClientContext } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, BookOpen, CheckCircle2, Layers, Loader2, Save } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useReorderSeriesEntries, useSeriesEntries } from "@/lib/api/hooks/series";
import { getCoverUrl } from "@/lib/utils";
import type { SeriesShelfEntry } from "@/types/frbr";

/**
 * Resolve display sequence badge text for a Series Shelf entry.
 *
 * @param entry - Series shelf entry item
 * @returns Custom volume label or prefixed sequence number
 */
function formatOrderLabel(entry: SeriesShelfEntry): string {
  if (entry.volume_label) return entry.volume_label;
  return `#${entry.sequence_order}`;
}

/** Props for {@link SeriesShelfSection}. */
export interface SeriesShelfSectionProps {
  seriesWorkId: number;
  workKind?: string | null;
  canCurate?: boolean;
  readOnly?: boolean;
}

/**
 * Renders the ordered Series Shelf container section with completion progress bar,
 * ownership/reading/wishlist badges, and inline decimal curator reordering.
 *
 * @param {SeriesShelfSectionProps} props - Component props
 * @returns {JSX.Element | null} Series shelf section or null for non-series Works
 */
/**
 * Connected body for {@link SeriesShelfSection} when a React Query client provider is active.
 *
 * @param {SeriesShelfSectionProps} props - Component props
 * @returns {JSX.Element | null} Series shelf section or null
 */
function SeriesShelfSectionConnected({
  seriesWorkId,
  workKind,
  canCurate = false,
  readOnly = false,
}: SeriesShelfSectionProps) {
  const t = useTranslations("Series");
  const [limit, setLimit] = useState(24);
  const { data: shelf, isLoading } = useSeriesEntries(
    seriesWorkId,
    limit,
    0,
    seriesWorkId > 0 && (workKind === undefined || workKind === "series")
  );
  const reorderMutation = useReorderSeriesEntries(seriesWorkId);

  const [isEditing, setIsEditing] = useState(false);
  const [draftOrder, setDraftOrder] = useState<number[]>([]);
  const [drafts, setDrafts] = useState<Record<number, { sequence_order: string; volume_label: string }>>({});

  const entries = shelf?.entries ?? [];
  const entriesByWorkId = new Map(entries.map(entry => [entry.work_id, entry]));
  const displayedEntries =
    isEditing && draftOrder.length === entries.length
      ? draftOrder.map(wid => entriesByWorkId.get(wid)).filter((e): e is SeriesShelfEntry => Boolean(e))
      : entries;
  const summary = shelf?.summary ?? { total_entries: 0, owned_count: 0, read_count: 0, wishlist_count: 0 };
  const isSeriesContainer = workKind === "series" || entries.length > 0;

  if (!isSeriesContainer) {
    return null;
  }

  const startEditing = () => {
    const nextDrafts: Record<number, { sequence_order: string; volume_label: string }> = {};
    for (const entry of entries) {
      nextDrafts[entry.work_id] = {
        sequence_order: String(entry.sequence_order),
        volume_label: entry.volume_label || "",
      };
    }
    setDraftOrder(entries.map(entry => entry.work_id));
    setDrafts(nextDrafts);
    setIsEditing(true);
  };

  const handleMove = (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= displayedEntries.length) return;
    const current = displayedEntries[index];
    const neighbor = displayedEntries[targetIndex];
    setDraftOrder(prev => {
      const next = prev.length === entries.length ? [...prev] : entries.map(e => e.work_id);
      const tmp = next[index];
      next[index] = next[targetIndex];
      next[targetIndex] = tmp;
      return next;
    });
    setDrafts(prev => ({
      ...prev,
      [current.work_id]: {
        sequence_order: prev[neighbor.work_id]?.sequence_order ?? String(neighbor.sequence_order),
        volume_label: prev[current.work_id]?.volume_label ?? (current.volume_label || ""),
      },
      [neighbor.work_id]: {
        sequence_order: prev[current.work_id]?.sequence_order ?? String(current.sequence_order),
        volume_label: prev[neighbor.work_id]?.volume_label ?? (neighbor.volume_label || ""),
      },
    }));
  };

  const handleSaveOrder = async () => {
    const updates = displayedEntries.map(entry => {
      const draft = drafts[entry.work_id];
      const parsed = draft ? Number.parseFloat(draft.sequence_order) : entry.sequence_order;
      return {
        work_id: entry.work_id,
        sequence_order: Number.isFinite(parsed) ? parsed : entry.sequence_order,
        volume_label: draft ? draft.volume_label.trim() || null : (entry.volume_label ?? null),
      };
    });
    try {
      await reorderMutation.mutateAsync(updates);
      toast.success(t("reorderSuccess"));
      setIsEditing(false);
    } catch {
      toast.error(t("reorderError"));
    }
  };

  const completionPct =
    summary.total_entries > 0 ? Math.min(100, Math.round((summary.owned_count / summary.total_entries) * 100)) : 0;

  return (
    <section className="mx-auto max-w-6xl px-4 pb-8 sm:px-6" data-testid="series-shelf-section">
      <div className="rounded-xl border border-border/70 bg-card/60 p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 font-serif text-xl font-bold text-foreground">
              <Layers className="h-5 w-5 text-primary" />
              <span>{t("shelfTitle")}</span>
            </h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span data-testid="series-owned-summary">
                {t("ownedOfTotal", { owned: summary.owned_count, total: summary.total_entries })}
              </span>
              <span>·</span>
              <span data-testid="series-read-summary">
                {t("readOfTotal", { read: summary.read_count, total: summary.total_entries })}
              </span>
              {summary.wishlist_count > 0 && (
                <>
                  <span>·</span>
                  <span>{t("wishlistCount", { count: summary.wishlist_count })}</span>
                </>
              )}
            </div>
          </div>

          {canCurate && !readOnly && entries.length > 0 && (
            <div className="flex items-center gap-2">
              {!isEditing ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={startEditing}
                  data-testid="series-curate-order-btn"
                >
                  {t("editOrderButton")}
                </Button>
              ) : (
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setIsEditing(false)}
                    disabled={reorderMutation.isPending}
                  >
                    {t("cancelOrderButton")}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    className="gap-1.5"
                    onClick={handleSaveOrder}
                    disabled={reorderMutation.isPending}
                    data-testid="series-save-order-btn"
                  >
                    {reorderMutation.isPending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Save className="h-3.5 w-3.5" />
                    )}
                    <span>{t("saveOrderButton")}</span>
                  </Button>
                </>
              )}
            </div>
          )}
        </div>

        {/* Completion Progress Bar */}
        {summary.total_entries > 0 && (
          <div className="mb-5">
            <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-primary transition-all"
                style={{ width: `${completionPct}%` }}
                aria-label={`${completionPct}%`}
              />
            </div>
          </div>
        )}

        {isLoading && entries.length === 0 ? (
          <div className="flex justify-center py-8">
            <Loader2 className="h-6 w-6 animate-spin text-primary" />
          </div>
        ) : entries.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">{t("emptyShelf")}</p>
        ) : (
          <div className="space-y-2.5">
            {displayedEntries.map((entry, idx) => {
              const cover = getCoverUrl(entry.cover_url || undefined);
              const draft = drafts[entry.work_id];
              return (
                <div
                  key={entry.id || entry.work_id}
                  className="flex flex-col gap-3 rounded-lg border border-border/60 bg-background/80 p-3 transition-colors hover:border-primary/40 sm:flex-row sm:items-center"
                  data-testid={`series-shelf-entry-${entry.work_id}`}
                >
                  <div className="flex min-w-0 flex-1 items-center gap-3">
                    <Badge variant="secondary" className="shrink-0 font-mono text-xs">
                      {formatOrderLabel(entry)}
                    </Badge>

                    <div className="relative h-14 w-10 shrink-0 overflow-hidden rounded border border-border/60 bg-muted">
                      {cover ? (
                        <Image src={cover} alt={entry.title} fill sizes="40px" unoptimized className="object-cover" />
                      ) : (
                        <div className="flex h-full w-full items-center justify-center text-muted-foreground/50">
                          <BookOpen className="h-4 w-4" />
                        </div>
                      )}
                    </div>

                    <div className="min-w-0 flex-1">
                      <Link
                        href={`/work/${entry.work_id}`}
                        className="line-clamp-1 font-serif text-base font-semibold text-foreground hover:text-primary hover:underline"
                      >
                        {entry.title}
                      </Link>
                      {entry.authors.length > 0 && (
                        <p className="line-clamp-1 text-xs text-muted-foreground">{entry.authors.join(", ")}</p>
                      )}
                    </div>
                  </div>

                  {!isEditing ? (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {entry.user_owns && (
                        <Badge variant="default" className="text-[11px]">
                          {t("badgeOwned")}
                        </Badge>
                      )}
                      {(entry.work_reading_status === "read" || entry.work_reading_status === "completed") && (
                        <Badge variant="secondary" className="gap-1 text-[11px]">
                          <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                          <span>{t("badgeRead")}</span>
                        </Badge>
                      )}
                      {(entry.work_reading_status === "reading" ||
                        entry.work_reading_status === "currently_reading") && (
                        <Badge variant="outline" className="text-[11px]">
                          {t("badgeReading")}
                        </Badge>
                      )}
                      {!entry.user_owns && entry.in_wishlist && (
                        <Badge variant="outline" className="text-[11px]">
                          {t("badgeWishlist")}
                        </Badge>
                      )}
                      <Badge variant="outline" className="font-mono text-[10px] text-muted-foreground">
                        {t("sourceLabel", { source: entry.source })}
                      </Badge>
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="number"
                        step="0.1"
                        className="h-8 w-24 rounded-md border border-input bg-background px-2 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                        aria-label={`sequence-${entry.work_id}`}
                        value={draft?.sequence_order ?? String(entry.sequence_order)}
                        onChange={e =>
                          setDrafts(prev => ({
                            ...prev,
                            [entry.work_id]: {
                              sequence_order: e.target.value,
                              volume_label: prev[entry.work_id]?.volume_label ?? (entry.volume_label || ""),
                            },
                          }))
                        }
                      />
                      <input
                        className="h-8 w-36 rounded-md border border-input bg-background px-2 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                        placeholder={t("volumeLabelPlaceholder")}
                        aria-label={`volume-label-${entry.work_id}`}
                        value={draft?.volume_label ?? (entry.volume_label || "")}
                        onChange={e =>
                          setDrafts(prev => ({
                            ...prev,
                            [entry.work_id]: {
                              sequence_order: prev[entry.work_id]?.sequence_order ?? String(entry.sequence_order),
                              volume_label: e.target.value,
                            },
                          }))
                        }
                      />
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7"
                        disabled={idx === 0}
                        onClick={() => handleMove(idx, -1)}
                        aria-label={`move-up-${entry.work_id}`}
                      >
                        <ArrowUp className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7"
                        disabled={idx === displayedEntries.length - 1}
                        onClick={() => handleMove(idx, 1)}
                        aria-label={`move-down-${entry.work_id}`}
                      >
                        <ArrowDown className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {shelf?.pagination?.has_more && (
          <div className="mt-4 flex justify-center">
            <Button type="button" variant="outline" size="sm" onClick={() => setLimit(prev => prev + 24)}>
              {t("loadMore")}
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

/**
 * Renders the ordered Series Shelf container section with completion progress bar,
 * ownership/reading/wishlist badges, and inline decimal curator reordering.
 *
 * @param {SeriesShelfSectionProps} props - Component props
 * @returns {JSX.Element | null} Series shelf section or null for non-series Works or missing QueryClient
 */
export function SeriesShelfSection(props: SeriesShelfSectionProps) {
  const queryClient = useContext(QueryClientContext);
  if (!queryClient) {
    return null;
  }
  return <SeriesShelfSectionConnected {...props} />;
}
