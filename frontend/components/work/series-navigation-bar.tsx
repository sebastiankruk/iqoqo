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
import { QueryClientContext } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Layers, Loader2, Plus, Sparkles, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useFetchWorkSeries, useRemoveWorkSeries, useUpsertWorkSeries, useWorkSeries } from "@/lib/api/hooks/series";
import type { RelatedSequenceLinks, WorkSeriesMembership } from "@/types/frbr";

/**
 * Format a numeric series order for compact badge display.
 *
 * @param value - Decimal or integer series sequence number
 * @returns Normalized string label
 */
function formatOrderNumber(value: number | undefined): string {
  const num = value ?? 0;
  return Number.isInteger(num) ? String(num) : String(num);
}

/** Props for {@link SeriesNavigationBar}. */
export interface SeriesNavigationBarProps {
  workId: number;
  initialMemberships?: WorkSeriesMembership[];
  relatedLinks?: RelatedSequenceLinks;
  canCurate?: boolean;
  readOnly?: boolean;
}

interface SeriesNavigationBarContentProps {
  memberships: WorkSeriesMembership[];
  sequelLinks: RelatedSequenceLinks;
  canCurate: boolean;
  readOnly: boolean;
  isFetchingExternal?: boolean;
  isUpserting?: boolean;
  onFetchExternal?: () => Promise<void>;
  onAttach?: (payload: { series_title: string; sequence_order: number; volume_label: string | null }) => Promise<void>;
  onDetach?: (seriesWorkId: number) => Promise<void>;
}

/**
 * Stateless presentation view for series continuity navigation and optional curator actions.
 *
 * @param {SeriesNavigationBarContentProps} props - Presentation props
 * @returns {JSX.Element | null} Rendered bar or null
 */
function SeriesNavigationBarContent({
  memberships,
  sequelLinks,
  canCurate,
  readOnly,
  isFetchingExternal = false,
  isUpserting = false,
  onFetchExternal,
  onAttach,
  onDetach,
}: SeriesNavigationBarContentProps) {
  const t = useTranslations("Series");
  const [showAddForm, setShowAddForm] = useState(false);
  const [seriesTitle, setSeriesTitle] = useState("");
  const [sequenceInput, setSequenceInput] = useState("1");
  const [volumeLabelInput, setVolumeLabelInput] = useState("");

  const hasSequelLinks = sequelLinks.predecessors.length > 0 || sequelLinks.successors.length > 0;
  if (memberships.length === 0 && !hasSequelLinks && !(canCurate && !readOnly && onFetchExternal)) {
    return null;
  }

  const handleAttachSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onAttach) return;
    const cleanedTitle = seriesTitle.trim();
    if (!cleanedTitle) return;
    const parsedOrder = Number.parseFloat(sequenceInput || "0");
    await onAttach({
      series_title: cleanedTitle,
      sequence_order: Number.isFinite(parsedOrder) ? parsedOrder : 0,
      volume_label: volumeLabelInput.trim() || null,
    });
    setSeriesTitle("");
    setSequenceInput("1");
    setVolumeLabelInput("");
    setShowAddForm(false);
  };

  return (
    <section
      className="space-y-2.5 rounded-lg border border-border/70 bg-muted/20 p-3.5"
      aria-label={t("sectionTitle")}
      data-testid="series-navigation-bar"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          <Layers className="h-3.5 w-3.5 text-primary" />
          {t("sectionTitle")}
        </span>

        {canCurate && !readOnly && onFetchExternal && onAttach && (
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 gap-1.5 text-xs"
              onClick={onFetchExternal}
              disabled={isFetchingExternal}
              data-testid="fetch-series-info-btn"
            >
              {isFetchingExternal ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Sparkles className="h-3 w-3 text-primary" />
              )}
              <span>{isFetchingExternal ? t("fetchingSeries") : t("fetchSeriesInfo")}</span>
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 gap-1 text-xs"
              onClick={() => setShowAddForm(v => !v)}
              data-testid="toggle-add-series-btn"
            >
              <Plus className="h-3 w-3" />
              <span>{t("addToSeries")}</span>
            </Button>
          </div>
        )}
      </div>

      {showAddForm && canCurate && !readOnly && onAttach && (
        <form
          onSubmit={handleAttachSubmit}
          className="grid grid-cols-1 gap-2 rounded-md border border-border/60 bg-background/80 p-2.5 sm:grid-cols-[1fr_110px_140px_auto]"
          data-testid="add-series-form"
        >
          <input
            value={seriesTitle}
            onChange={e => setSeriesTitle(e.target.value)}
            placeholder={t("seriesTitlePlaceholder")}
            aria-label={t("seriesTitlePlaceholder")}
            className="h-8 rounded-md border border-input bg-background px-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
            required
          />
          <input
            type="number"
            step="0.1"
            value={sequenceInput}
            onChange={e => setSequenceInput(e.target.value)}
            aria-label={t("sequenceOrderLabel")}
            className="h-8 rounded-md border border-input bg-background px-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
          />
          <input
            value={volumeLabelInput}
            onChange={e => setVolumeLabelInput(e.target.value)}
            placeholder={t("volumeLabelPlaceholder")}
            aria-label={t("volumeLabelPlaceholder")}
            className="h-8 rounded-md border border-input bg-background px-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
          />
          <Button type="submit" size="sm" className="h-8 text-xs" disabled={isUpserting}>
            {t("attachButton")}
          </Button>
        </form>
      )}

      {memberships.length > 0 && (
        <div className="space-y-2">
          {memberships.map(m => {
            const seqDisplay = m.volume_label || `#${formatOrderNumber(m.sequence_order ?? m.sequence)}`;
            return (
              <div
                key={m.series_work_id}
                className="flex flex-col gap-2 rounded-md border border-border/60 bg-background/70 px-3 py-2 sm:flex-row sm:items-center sm:justify-between"
                data-testid={`series-nav-row-${m.series_work_id}`}
              >
                <div className="flex min-w-0 flex-1 items-center gap-2">
                  {m.previous_work ? (
                    <Link
                      href={`/work/${m.previous_work.id}`}
                      className="inline-flex max-w-[180px] items-center gap-1 truncate rounded px-1.5 py-0.5 text-xs font-medium text-foreground transition-colors hover:bg-muted hover:text-primary"
                      title={m.previous_work.title}
                      data-testid={`series-prev-link-${m.series_work_id}`}
                    >
                      <ArrowLeft className="h-3.5 w-3.5 shrink-0" />
                      <span className="truncate">{m.previous_work.title}</span>
                    </Link>
                  ) : (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 text-xs text-muted-foreground/70">
                      <ArrowLeft className="h-3 w-3 shrink-0" />
                      <span>{t("noPrevious")}</span>
                    </span>
                  )}
                </div>

                <div className="flex items-center justify-center gap-1.5">
                  <Link href={`/work/${m.series_work_id}`} data-testid={`series-container-link-${m.series_work_id}`}>
                    <Badge
                      variant="outline"
                      className="cursor-pointer gap-1.5 border-primary/30 bg-primary/5 px-2.5 py-1 text-xs font-medium text-primary hover:bg-primary/10"
                    >
                      <Layers className="h-3 w-3" />
                      <span>{m.title || `${t("seriesLabel")} #${m.series_work_id}`}</span>
                      <span className="font-mono text-[11px] text-foreground/80">{seqDisplay}</span>
                    </Badge>
                  </Link>
                  {canCurate && !readOnly && onDetach && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="h-6 w-6 text-muted-foreground hover:text-destructive"
                      onClick={() => onDetach(m.series_work_id)}
                      aria-label={t("detachButton")}
                      title={t("detachButton")}
                    >
                      <Trash2 className="h-3 w-3" />
                    </Button>
                  )}
                </div>

                <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
                  {m.next_work ? (
                    <Link
                      href={`/work/${m.next_work.id}`}
                      className="inline-flex max-w-[180px] items-center gap-1 truncate rounded px-1.5 py-0.5 text-xs font-medium text-foreground transition-colors hover:bg-muted hover:text-primary"
                      title={m.next_work.title}
                      data-testid={`series-next-link-${m.series_work_id}`}
                    >
                      <span className="truncate">{m.next_work.title}</span>
                      <ArrowRight className="h-3.5 w-3.5 shrink-0" />
                    </Link>
                  ) : (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 text-xs text-muted-foreground/70">
                      <span>{t("noNext")}</span>
                      <ArrowRight className="h-3 w-3 shrink-0" />
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {memberships.length === 0 && hasSequelLinks && (
        <div
          className="flex flex-wrap items-center gap-2 rounded-md border border-border/60 bg-background/70 px-3 py-2 text-xs"
          data-testid="sequel-fallback-bar"
        >
          <span className="font-semibold text-muted-foreground">{t("sequelLinksTitle")}:</span>
          {sequelLinks.predecessors.map(p => (
            <Link
              key={`pred-${p.id}`}
              href={`/work/${p.id}`}
              className="inline-flex items-center gap-1 text-primary hover:underline"
            >
              <ArrowLeft className="h-3 w-3" />
              <span>
                {t("predecessorPrefix")}: {p.title}
              </span>
            </Link>
          ))}
          {sequelLinks.successors.map(s => (
            <Link
              key={`succ-${s.id}`}
              href={`/work/${s.id}`}
              className="inline-flex items-center gap-1 text-primary hover:underline"
            >
              <span>
                {t("successorPrefix")}: {s.title}
              </span>
              <ArrowRight className="h-3 w-3" />
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * Connected inner bar enabled only when a React Query client provider is present.
 *
 * @param {SeriesNavigationBarProps} props - Component props
 * @returns {JSX.Element | null} Connected series bar
 */
function SeriesNavigationBarConnected({
  workId,
  initialMemberships,
  relatedLinks,
  canCurate = false,
  readOnly = false,
}: SeriesNavigationBarProps) {
  const t = useTranslations("Series");
  const { data: navData } = useWorkSeries(workId, initialMemberships, relatedLinks);
  const fetchMutation = useFetchWorkSeries(workId);
  const upsertMutation = useUpsertWorkSeries(workId);
  const removeMutation = useRemoveWorkSeries(workId);

  const handleFetchExternal = async () => {
    try {
      const summary = await fetchMutation.mutateAsync();
      const attachedCount = summary?.attached?.length ?? 0;
      if (attachedCount > 0) {
        toast.success(t("fetchSuccess", { count: attachedCount }));
      } else {
        toast.info(t("fetchEmpty"));
      }
    } catch {
      toast.error(t("fetchError"));
    }
  };

  const handleAttach = async (payload: {
    series_title: string;
    sequence_order: number;
    volume_label: string | null;
  }) => {
    try {
      await upsertMutation.mutateAsync(payload);
      toast.success(t("attachSuccess"));
    } catch {
      toast.error(t("attachError"));
    }
  };

  const handleDetach = async (seriesWorkId: number) => {
    try {
      await removeMutation.mutateAsync(seriesWorkId);
      toast.success(t("detachSuccess"));
    } catch {
      toast.error(t("detachError"));
    }
  };

  return (
    <SeriesNavigationBarContent
      memberships={navData?.series_memberships ?? []}
      sequelLinks={navData?.related_sequence_links ?? { predecessors: [], successors: [] }}
      canCurate={canCurate}
      readOnly={readOnly}
      isFetchingExternal={fetchMutation.isPending}
      isUpserting={upsertMutation.isPending}
      onFetchExternal={handleFetchExternal}
      onAttach={handleAttach}
      onDetach={handleDetach}
    />
  );
}

/**
 * Displays independent per-series Previous/Next navigation bars and optional curator controls
 * across Work, Manifestation, and Item detail views.
 *
 * @param {SeriesNavigationBarProps} props - Component props
 * @returns {JSX.Element | null} Series navigation panel or null when empty
 */
export function SeriesNavigationBar(props: SeriesNavigationBarProps) {
  const queryClient = useContext(QueryClientContext);
  if (props.workId <= 0) {
    return null;
  }
  if (!queryClient) {
    return (
      <SeriesNavigationBarContent
        memberships={props.initialMemberships ?? []}
        sequelLinks={props.relatedLinks ?? { predecessors: [], successors: [] }}
        canCurate={Boolean(props.canCurate)}
        readOnly={Boolean(props.readOnly)}
      />
    );
  }
  return <SeriesNavigationBarConnected {...props} />;
}
