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

import { useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { Item } from "@/types/frbr";
import { isAudioMedia, getCoverUrl, getCoverTimestamp } from "@/lib/utils";
import { isBoardGameFormat, isVideoFormat } from "@/lib/media-classification";
import { hasMeta, readMeta, readMetaChain } from "@/lib/meta";
import { resolveMediaBadge, composeMediaBadgeLabel } from "@/lib/media-badge";
import { useWorkParts, useUpdateItem } from "@/lib/api/hooks";
import {
  Disc,
  BookOpen,
  Calendar,
  ChevronRight,
  GitBranch,
  Home,
  MapPin,
  Pencil,
  Check,
  X,
  Music,
  Video,
  Gamepad2,
} from "lucide-react";
import { TagCloud } from "@/components/ui/tag-cloud";

import { DiscoveryPivot } from "./discovery-pivot";

/**
 * Static English labels for badge segments (this header is not localized).
 *
 * @param key - The badge segment key (book / movie / music / audiobook / game / concert)
 * @returns The English display label for the segment
 */
const ITEM_HEADER_LABELS = (key: string): string =>
  (
    ({
      book: "Book",
      movie: "Movie",
      music: "Music",
      audiobook: "Audiobook",
      game: "Game",
      concert: "Concert",
    }) as Record<string, string>
  )[key] ?? key;

/** Fallback spellings for an item's identifier when `Item.isbn` is absent. */
const IDENTIFIER_KEYS = ["isbn", "barcode", "ISBN", "Barcode"] as const;

interface ItemHeaderProps {
  item: Item;
}

/**
 * Normalizes authors to always be an array.
 * Handles cases where authors might be stored as a string instead of an array.
 *
 * @param authors - The authors value (string, array, or null/undefined)
 * @returns An array of author strings
 */
function normalizeAuthors(authors: unknown): string[] {
  const isReal = (value: string) => {
    const cleaned = value.trim().toLowerCase();
    return Boolean(cleaned) && cleaned !== "unknown" && cleaned !== "n/a" && cleaned !== "none";
  };
  if (!authors) return [];
  if (Array.isArray(authors)) return authors.filter((a): a is string => typeof a === "string" && isReal(a));
  if (typeof authors === "string" && isReal(authors)) return [authors.trim()];
  return [];
}

/**
 * Responsive item header component.
 *
 * @param props - Component props
 * @param props.item - The item to display
 * @returns {JSX.Element} The component
 */
export function ItemHeader({ item }: ItemHeaderProps) {
  const tGraph = useTranslations("graph");
  const tCta = useTranslations("ItemDetail.primaryCta");
  const tHousehold = useTranslations("ItemDetail.household");
  const updateItem = useUpdateItem(item.id);
  const isOwner = Boolean(item.is_owner);
  const isHouseholdCompanion = Boolean(item.is_household_member);
  const canEditLocation = item.id > 0 && (isOwner || isHouseholdCompanion);

  const [editingLocation, setEditingLocation] = useState(false);
  const [locationDraft, setLocationDraft] = useState(item.physical_location ?? "");

  const handleSaveLocation = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    try {
      await updateItem.mutateAsync({ physical_location: locationDraft.trim() || null });
      toast.success(tHousehold("locationSavedToast"));
      setEditingLocation(false);
    } catch {
      toast.error(tHousehold("locationErrorToast"));
    }
  };

  const work = item.work;
  const meta = item.manifestation_meta ?? {};
  const tags = Array.from(new Set([...(item.tags ?? []), ...((meta["tags"] as string[] | undefined) ?? [])]));

  const { data: partsResponse } = useWorkParts(work?.container_work_id ?? work?.id ?? 0);
  const parts = partsResponse?.data ?? [];
  const isSeries = parts.length > 0;

  const title = work?.title ?? item.title ?? "Untitled";

  const timestamp = getCoverTimestamp(meta, item.meta);

  // Cover cascade: item's own cover → manifestation meta cover_url → item meta cover_url → placeholder
  const coverUrl =
    getCoverUrl(item.cover_url || undefined, timestamp) ||
    getCoverUrl(item.manifestation_meta?.["cover_url"] as string | undefined, timestamp) ||
    getCoverUrl(meta["cover_url"] as string | undefined, timestamp) ||
    "/file.svg";

  const format = readMeta<string>(meta, "format") || readMeta<string>(item.meta ?? {}, "format") || "book";
  const isAudio = isAudioMedia(format);
  const isVideo = isVideoFormat(format);
  const isGame = isBoardGameFormat(format);
  const isBook = !isAudio && !isVideo && !isGame;
  // ISBN is a canonical field on Item; `barcode` is the provider's fallback.
  const identifier = item.isbn || readMetaChain<string>(meta, IDENTIFIER_KEYS);
  const publisher = item.publisher || readMeta<string>(meta, "publisher");
  const year = readMeta<string>(meta, "year");

  // Compose "Type[ / Kind][ / Format]" (e.g. "Music / Vinyl", "Movie / Concert / Blu-ray")
  const badge = resolveMediaBadge(
    item.expression?.content_type ?? (item.manifestation_meta?.type as string | undefined),
    item.expression?.kind,
    format
  );
  const composedLabel = composeMediaBadgeLabel(badge, ITEM_HEADER_LABELS);

  const badgeLabel = isSeries ? `${composedLabel} (Series)` : composedLabel;

  const handlePrimaryStatusUpdate = (status: Item["status"]) => {
    updateItem.mutate(
      { status },
      {
        onSuccess: () => toast.success(tCta("statusUpdated", { status: status.replace(/_/g, " ") })),
        onError: e => toast.error(e instanceof Error ? e.message : String(e)),
      }
    );
  };

  const primaryCtaConfig = (() => {
    if (!item.is_owner) return null;
    if (isBook && item.status !== "read") {
      const nextStatus: Item["status"] = item.status === "reading" ? "read" : "reading";
      return {
        label: item.status === "reading" ? tCta("markAsRead") : tCta("logReading"),
        nextStatus,
        icon: <BookOpen className="h-3.5 w-3.5" />,
      };
    }
    if (isAudio && item.status !== "listened") {
      const nextStatus: Item["status"] = item.status === "listening" ? "listened" : "listening";
      return {
        label: item.status === "listening" ? tCta("markAsListened") : tCta("nowListening"),
        nextStatus,
        icon: <Music className="h-3.5 w-3.5" />,
      };
    }
    if (isVideo && item.status !== "watched") {
      return {
        label: tCta("markAsWatched"),
        nextStatus: "watched" as Item["status"],
        icon: <Video className="h-3.5 w-3.5" />,
      };
    }
    if (isGame) {
      return {
        label: tCta("logPlay"),
        nextStatus: "played" as Item["status"],
        icon: <Gamepad2 className="h-3.5 w-3.5" />,
      };
    }
    return null;
  })();

  return (
    <div className="flex flex-col md:flex-row gap-6 lg:gap-10 mb-4 items-start">
      {/* Cover Image shown on mobile/tablet only (< lg); desktop renders SidebarCover */}
      <div
        className={`lg:hidden w-full md:w-1/3 shrink-0 overflow-hidden rounded-xl shadow-2xl bg-muted relative ${isAudio ? "aspect-square" : "aspect-[2/3]"}`}
      >
        <Image
          src={coverUrl}
          alt={`Cover of ${title}`}
          fill
          className="object-cover"
          sizes="(max-width: 768px) 100vw, (max-width: 1200px) 33vw, 25vw"
          priority
          unoptimized
          itemProp="image"
        />
      </div>

      <div className="flex flex-col flex-1 w-full">
        {/* FRBR Hierarchy Breadcrumbs */}
        <nav
          aria-label="FRBR Hierarchy"
          className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground mb-3"
        >
          {(item.work?.id || item.work_id) && (
            <>
              <Link
                href={`/work/${item.work?.id || item.work_id}`}
                className="hover:text-primary hover:underline transition-colors font-medium"
              >
                Work{item.work?.title || item.work_title ? `: ${item.work?.title || item.work_title}` : ""}
              </Link>
              <ChevronRight className="h-3 w-3 text-muted-foreground/60 shrink-0" aria-hidden="true" />
            </>
          )}

          {(item.expression?.id || item.expression_id) && (
            <>
              <Link
                href={`/expression/${item.expression?.id || item.expression_id}`}
                className="hover:text-primary hover:underline transition-colors font-medium"
              >
                Expression
                {item.expression?.language || item.expression?.content_type
                  ? `: ${[item.expression.language, item.expression.content_type].filter(Boolean).join(" - ")}`
                  : ""}
              </Link>
              <ChevronRight className="h-3 w-3 text-muted-foreground/60 shrink-0" aria-hidden="true" />
            </>
          )}

          {item.manifestation_id && (
            <>
              <Link
                href={`/manifestation/${item.manifestation_id}`}
                className="hover:text-primary hover:underline transition-colors font-medium"
              >
                Manifestation
              </Link>
              <ChevronRight className="h-3 w-3 text-muted-foreground/60 shrink-0" aria-hidden="true" />
            </>
          )}

          <span className="text-foreground font-semibold" aria-current="page">
            Item
          </span>
        </nav>

        {/* Media type & Home Library badges */}
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <Badge
            variant={isSeries ? "default" : isAudio ? "secondary" : "outline"}
            className="flex items-center gap-1.5 px-3 py-1 text-xs font-semibold uppercase tracking-wider"
          >
            {badge.isAudio ? <Disc className="h-3 w-3" /> : <BookOpen className="h-3 w-3" />}
            {badgeLabel}
          </Badge>
          {!isOwner && (isHouseholdCompanion || Boolean(item.household_id)) && (
            <Badge
              variant="secondary"
              data-testid="household-owner-attribution"
              className="flex items-center gap-1.5 px-3 py-1 text-xs font-medium"
            >
              <Home className="h-3 w-3 text-primary" />
              <span>
                {tHousehold("ownedByLabel", {
                  owner: item.owner_display_name || item.owner_name || tHousehold("memberFallback"),
                })}
              </span>
            </Badge>
          )}
        </div>

        {/* Tags */}
        {tags.length > 0 && (
          <div className="mb-2">
            <TagCloud tags={tags} pivotType="tags" maxInitial={10} />
          </div>
        )}

        {/* Core details (Title + Authors before action buttons) */}
        <div className="space-y-1.5 mb-3">
          <h1
            className="text-3xl md:text-4xl lg:text-5xl font-extrabold tracking-tight font-serif text-foreground leading-tight"
            property="schema:name"
            itemProp="name"
          >
            {title}
          </h1>
          {normalizeAuthors(work?.authors ?? item.authors).length > 0 && (
            <div
              className="flex flex-wrap items-center gap-1 text-xl md:text-2xl text-muted-foreground font-medium"
              property="schema:author"
              typeof="Person"
              itemProp="author"
              itemScope
              itemType="https://schema.org/Person"
            >
              {normalizeAuthors(work?.authors ?? item.authors).map((author, idx, arr) => (
                <span key={author} property="schema:name" itemProp="name">
                  <DiscoveryPivot
                    type="q"
                    value={author}
                    variant="link"
                    className="hover:text-primary transition-colors"
                  />
                  {idx < arr.length - 1 && <span className="text-muted-foreground/60">,&nbsp;</span>}
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Above-the-Fold Primary & Graph Actions */}
        {(primaryCtaConfig || item.id > 0) && (
          <div className="flex flex-wrap items-center gap-2 mb-4">
            {primaryCtaConfig && (
              <Button
                type="button"
                variant="default"
                size="sm"
                data-testid="primary-consumption-cta"
                disabled={updateItem.isPending}
                onClick={() => handlePrimaryStatusUpdate(primaryCtaConfig.nextStatus)}
                className="gap-1.5 h-8 font-semibold shadow-sm"
              >
                {primaryCtaConfig.icon}
                <span>{primaryCtaConfig.label}</span>
              </Button>
            )}
            {item.id > 0 && (
              <Button asChild variant="outline" size="sm" data-testid="explore-graph-link" className="gap-1.5 h-8">
                <Link href={`/graph?type=item&id=${item.id}`}>
                  <GitBranch className="h-3.5 w-3.5 text-primary" />
                  <span>{tGraph("exploreGraph")}</span>
                </Link>
              </Button>
            )}
          </div>
        )}

        {/* Quick Meta block */}
        {(identifier || publisher || year || canEditLocation || hasMeta(meta, "pages") || hasMeta(meta, "tracks")) && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm bg-muted/30 px-4 py-3 rounded-xl mb-2 border border-border/50">
            {canEditLocation && (
              <div className="space-y-1 sm:col-span-2" data-testid="household-location-editor">
                <span className="text-muted-foreground block text-[10px] uppercase font-bold tracking-widest flex items-center gap-1">
                  <MapPin className="h-2.5 w-2.5" />
                  {tHousehold("physicalLocationLabel")}
                </span>
                {editingLocation ? (
                  <form onSubmit={handleSaveLocation} className="flex items-center gap-2 pt-0.5">
                    <input
                      type="text"
                      maxLength={255}
                      data-testid="household-location-input"
                      value={locationDraft}
                      onChange={e => setLocationDraft(e.target.value)}
                      placeholder={tHousehold("locationPlaceholder")}
                      className="flex h-8 flex-1 rounded-md border border-input bg-background px-2.5 text-xs text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      className="h-8 px-2.5 text-xs"
                      disabled={updateItem.isPending}
                      data-testid="household-location-save"
                    >
                      <Check className="h-3.5 w-3.5 mr-1" />
                      {tHousehold("saveButton")}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="h-8 px-2"
                      onClick={() => {
                        setLocationDraft(item.physical_location ?? "");
                        setEditingLocation(false);
                      }}
                    >
                      <X className="h-3.5 w-3.5" />
                    </Button>
                  </form>
                ) : (
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-xs text-foreground">
                      {item.physical_location || tHousehold("locationUnset")}
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      data-testid="household-location-edit-btn"
                      onClick={() => {
                        setLocationDraft(item.physical_location ?? "");
                        setEditingLocation(true);
                      }}
                      className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
                    >
                      <Pencil className="h-3 w-3 mr-1" />
                      {tHousehold("editLocationButton")}
                    </Button>
                  </div>
                )}
              </div>
            )}
            {identifier && (
              <div className="space-y-1">
                <span className="text-muted-foreground block text-[10px] uppercase font-bold tracking-widest">
                  Identifier
                </span>
                <span className="font-mono text-xs">{identifier}</span>
              </div>
            )}
            {publisher && (
              <div className="space-y-1">
                <span className="text-muted-foreground block text-[10px] uppercase font-bold tracking-widest">
                  {isAudio ? "Label" : "Publisher"}
                </span>
                <DiscoveryPivot type="publishers" value={publisher} variant="link" className="font-semibold" />
              </div>
            )}
            {year && (
              <div className="space-y-1">
                <span className="text-muted-foreground block text-[10px] uppercase font-bold tracking-widest flex items-center gap-1">
                  <Calendar className="h-2.5 w-2.5" />
                  Released
                </span>
                <span className="font-semibold">{year}</span>
              </div>
            )}
            {Boolean(hasMeta(meta, "pages") || hasMeta(meta, "tracks")) && (
              <div className="space-y-1">
                <span className="text-muted-foreground block text-[10px] uppercase font-bold tracking-widest">
                  {isAudio ? "Tracks" : "Pages"}
                </span>
                <span className="font-semibold">
                  {(() => {
                    const val = readMeta(meta, "tracks") ?? readMeta(meta, "pages");
                    if (val === null || val === undefined) return "";
                    if (typeof val === "object") return JSON.stringify(val).slice(0, 50);
                    return String(val).slice(0, 50);
                  })()}
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
