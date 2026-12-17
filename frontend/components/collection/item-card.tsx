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
import Image from "next/image";
import { useRouter } from "next/navigation";
import { BookOpen, Disc, Loader2, Film, Dices, Puzzle, EyeOff, Check, HeartOff } from "lucide-react";
import type { Item, CatalogEntry } from "@/types/frbr";
import { isAudioMedia, getCoverUrl, getCoverTimestamp, classifyCoverType } from "@/lib/utils";
import { isBoardGameFormat, isPuzzleFormat, isVideoFormat } from "@/lib/media-classification";
import { resolveMediaBadge } from "@/lib/media-badge";
import { apiClient } from "@/lib/api/client";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

const statusDotColor: Record<string, string> = {
  available: "bg-chart-3",
  wish_list: "bg-primary",
  lent: "bg-accent",
  lost: "bg-destructive",
  ordered: "bg-amber-400",
  damaged: "bg-orange-600",
  reading: "bg-green-500",
  read: "bg-blue-500",
  unread: "bg-zinc-400",
  want_to_read: "bg-primary",
  listening: "bg-teal-500",
  listened: "bg-cyan-500",
  want_to_listen: "bg-sky-400",
  watching: "bg-indigo-500",
  watched: "bg-violet-500",
  want_to_watch: "bg-purple-500",
  played: "bg-rose-500",
  playing: "bg-pink-500",
};

const statusDotTitle: Record<string, string> = {
  available: "On Shelf",
  wish_list: "On Wish List",
  lent: "Lent Out",
  lost: "Lost",
  ordered: "Ordered",
  damaged: "Damaged",
  reading: "Reading",
  read: "Read",
  unread: "Unread",
  want_to_read: "Want to Read",
  listening: "Listening",
  listened: "Listened",
  want_to_listen: "Want to Listen",
  watching: "Watching",
  watched: "Watched",
  want_to_watch: "Want to Watch",
  played: "Played",
  playing: "Playing",
};

interface ItemCardProps {
  item: Item | CatalogEntry;
  variant?: "vertical" | "horizontal";
  isManifestationView?: boolean;
  /** Whether this card is currently selected for bulk operations. */
  isSelected?: boolean;
  /** Callback to toggle selection of this card (enables selection mode). */
  onToggleSelect?: (id: number) => void;
  /** Callback invoked when the user removes an item from their wishlist. */
  onWishlistRemove?: (itemId: number) => void;
}

/**
 * ItemCard displays an item card with cover art, titles, creators, status dots,
 * and quantity indicators. Supports vertical and horizontal layout variants.
 * Wishlist items show a hover-revealed removal button for instant subtraction.
 *
 * @param props - Component properties.
 * @param props.item - The Item or CatalogEntry to display.
 * @param props.variant - The layout variant ("vertical" or "horizontal").
 * @param props.isManifestationView - Flag indicating if this is grouped manifestation view.
 * @param props.isSelected - Whether this card is currently selected.
 * @param props.onToggleSelect - Callback to toggle selection of this card.
 * @param props.onWishlistRemove - Callback invoked when user removes item from wishlist.
 * @returns An interactive card component linked to detail pages.
 */
export function ItemCard({
  item,
  variant = "vertical",
  isManifestationView = false,
  isSelected = false,
  onToggleSelect,
  onWishlistRemove,
}: ItemCardProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const isCatalog = isManifestationView;

  const itemId = isCatalog ? (item as CatalogEntry).id : (item as Item).id;
  const userItemId = isCatalog ? (item as CatalogEntry).item_id : (item as Item).id;
  const manifestationId = isCatalog ? (item as CatalogEntry).id : (item as Item).manifestation_id;

  const progressStatus = isCatalog ? undefined : (item as Item).status;
  const collectionStatus = isCatalog ? undefined : (item as Item).collection_status;
  const isBorrowed = !isCatalog && (item as Item).is_borrowed;
  const userOwns = isCatalog ? (item as CatalogEntry).user_owns : (item as Item).is_owner;
  const status = isBorrowed
    ? progressStatus
    : collectionStatus && collectionStatus !== "available"
      ? collectionStatus
      : progressStatus;

  const quantity = (item as (Item | CatalogEntry) & { _quantity?: number })._quantity || 1;

  const dotColor = status ? (statusDotColor[status] ?? "bg-muted") : "bg-muted";
  const dotTitle = status ? (statusDotTitle[status] ?? status) : "";
  const targetHref = isCatalog ? `/manifestation/${manifestationId}` : `/item/${itemId}`;

  const itemCoverUrl = item.cover_url;
  const coverStatus = item.cover_status;
  const tMeta = isCatalog ? (item as CatalogEntry).meta : (item as Item).manifestation_meta || (item as Item).meta;
  const timestamp = getCoverTimestamp(tMeta);

  const coverUrl =
    getCoverUrl(itemCoverUrl || undefined, timestamp) ||
    (isCatalog
      ? getCoverUrl((item as CatalogEntry).meta?.["cover_url"] as string | undefined, timestamp)
      : (getCoverUrl((item as Item).manifestation_meta?.["cover_url"] as string | undefined, timestamp) ??
        getCoverUrl((item as Item).meta?.["cover_url"] as string | undefined, timestamp)));

  const hasLegacyCoverUrl = isCatalog
    ? Boolean((item as CatalogEntry).meta?.["cover_url"])
    : Boolean((item as Item).manifestation_meta?.["cover_url"]) || Boolean((item as Item).meta?.["cover_url"]);

  const coverType = classifyCoverType(tMeta);
  const isProcessing = coverStatus === "processing";
  const isGenerated = coverStatus === "ready" && !hasLegacyCoverUrl;

  const itemObj = !isCatalog ? (item as Item) : undefined;
  const catalogObj = isCatalog ? (item as CatalogEntry) : undefined;

  const rawContentType = isCatalog
    ? (catalogObj?.content_type ?? (catalogObj?.meta?.type as string | undefined))
    : (itemObj?.content_type ??
      itemObj?.expression?.content_type ??
      (itemObj?.manifestation_meta?.type as string | undefined));

  const rawKind = isCatalog ? catalogObj?.expression_kind : itemObj?.expression?.kind;

  const format = isCatalog
    ? ((catalogObj?.meta?.["format"] as string | undefined) ?? (catalogObj?.meta?.Format as string | undefined))
    : (((itemObj as { format?: string } | undefined)?.format ??
        (itemObj?.manifestation_meta?.["format"] as string | undefined) ??
        (itemObj?.manifestation_meta?.Format as string | undefined) ??
        (itemObj?.meta?.["format"] as string | undefined) ??
        itemObj?.medium_type) as string | undefined);

  const rawWorkType = itemObj
    ? (itemObj.work_type ?? (itemObj.work?.meta?.["work_type"] as string | undefined))
    : undefined;

  const rawMediumType = itemObj
    ? (itemObj.medium_type ?? (itemObj.manifestation_meta?.["medium_type"] as string | undefined))
    : undefined;

  const badge = resolveMediaBadge(rawContentType, rawKind, format, rawWorkType, rawMediumType);

  const isAudio = badge.isAudio || isAudioMedia(format);
  const isVideo = badge.typeKey === "movie" || isVideoFormat(format);
  const isBoardGame = badge.typeKey === "game" || isBoardGameFormat(format);
  const isPuzzle = rawContentType === "puzzle" || isPuzzleFormat(format);

  const MediaIcon = isAudio
    ? Disc
    : isVideo
      ? Film
      : isBoardGame
        ? isPuzzle
          ? Puzzle
          : Dices
        : isPuzzle
          ? Puzzle
          : BookOpen;
  const mediaLabel = isAudio
    ? badge.formatLabel
      ? `Audio (${badge.formatLabel})`
      : "Audio"
    : isVideo
      ? badge.formatLabel
        ? `Video (${badge.formatLabel})`
        : "Video"
      : isBoardGame
        ? isPuzzle
          ? "Puzzle"
          : "Board Game"
        : isPuzzle
          ? "Puzzle"
          : badge.formatLabel || "Book";
  const aspectClass = isAudio || isBoardGame || isPuzzle ? "aspect-square" : "aspect-[2/3]";

  const title = item.title ?? "Untitled";
  // Normalize authors and drop placeholder strings such as "Unknown"
  const rawAuthors: unknown = item.authors;
  const isRealAuthor = (value: string) => {
    const cleaned = value.trim().toLowerCase();
    return Boolean(cleaned) && cleaned !== "unknown" && cleaned !== "n/a" && cleaned !== "none";
  };
  const authorsList: string[] = Array.isArray(rawAuthors)
    ? rawAuthors.filter((a): a is string => typeof a === "string" && isRealAuthor(a))
    : typeof rawAuthors === "string" && isRealAuthor(rawAuthors)
      ? [rawAuthors.trim()]
      : [];

  const issueNumber =
    (item as { issue_number?: string | null }).issue_number || (tMeta?.issue_number as string | undefined) || undefined;
  const cumulativeIssueNumber =
    (item as { cumulative_issue_number?: number | null }).cumulative_issue_number ??
    (tMeta?.cumulative_issue_number as number | undefined);
  const pubMonth =
    (item as { publication_month?: number | null }).publication_month ??
    (tMeta?.publication_month as number | undefined);
  const pubYear =
    (item as { publication_year?: number | null }).publication_year ??
    (tMeta?.publication_year as number | undefined) ??
    (item as { year?: number | null }).year;
  const issuePart = issueNumber
    ? `#${issueNumber}${cumulativeIssueNumber != null ? ` (${cumulativeIssueNumber})` : ""}`
    : cumulativeIssueNumber != null
      ? `#${cumulativeIssueNumber}`
      : null;
  const datePart =
    pubMonth != null && pubYear != null
      ? `${String(pubMonth).padStart(2, "0")}/${pubYear}`
      : pubYear != null
        ? String(pubYear)
        : null;
  const cleanPublisher =
    item.publisher && !["unknown", "n/a", "none", ""].includes(String(item.publisher).trim().toLowerCase())
      ? String(item.publisher).trim()
      : null;
  const editionFallback = [issuePart, datePart].filter(Boolean).join(" · ") || cleanPublisher || null;

  const renderAuthors = () => {
    if (authorsList.length === 0) {
      return editionFallback ? <span>{editionFallback}</span> : null;
    }
    return (
      <span className="relative z-20 inline-flex flex-wrap items-center gap-x-1 gap-y-0.5">
        {authorsList.map((author, idx) => (
          <span key={author} className="inline-flex items-center">
            <button
              type="button"
              onClick={e => {
                e.preventDefault();
                e.stopPropagation();
                router.push(`/collection?q=${encodeURIComponent(author)}`);
              }}
              className="hover:text-primary hover:underline cursor-pointer bg-transparent border-none py-1.5 px-0.5 font-inherit text-inherit text-left min-h-[44px] inline-flex items-center"
            >
              {author}
            </button>
            {idx < authorsList.length - 1 ? <span className="mr-0.5">,</span> : ""}
          </span>
        ))}
      </span>
    );
  };

  const workId = isCatalog
    ? catalogObj?.work_id
    : (itemObj?.work?.id ?? (itemObj as unknown as { work_id?: number })?.work_id);

  const expressionId = isCatalog
    ? catalogObj?.expression_id
    : (itemObj?.expression?.id ?? (itemObj as unknown as { expression_id?: number })?.expression_id);

  const workTitle = isCatalog ? undefined : itemObj?.work?.title;
  const workLabel = workTitle ? `Work: ${workTitle}` : "Work";

  const expLang = isCatalog ? undefined : itemObj?.expression?.language;
  const expType = isCatalog ? catalogObj?.content_type : (itemObj?.expression?.content_type ?? itemObj?.content_type);
  const expressionDetails = expLang && expType ? `${expLang} (${expType})` : expLang || expType || undefined;
  const expressionLabel = expressionDetails ? `Exp: ${expressionDetails}` : "Expression";

  const handleWorkClick = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (workId) {
      router.push(`/work/${workId}`);
    }
  };

  const handleExpressionClick = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (expressionId) {
      router.push(`/expression/${expressionId}`);
    }
  };

  const isWishlist = !isCatalog && collectionStatus === "wish_list";

  const quantityBadge = quantity > 1 && (
    <div
      className={`absolute top-2 z-20 flex h-6 w-6 items-center justify-center rounded-full bg-primary text-[10px] font-bold text-primary-foreground shadow-md ring-2 ring-background ${isWishlist ? "right-10" : "right-2"}`}
    >
      x{quantity}
    </div>
  );

  const handleWishlistRemove = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    try {
      // Wishlist items use positive IDs in the API, convert from negative if needed
      const wishlistId = Math.abs(itemId);
      await apiClient.delete(`/wishlist/${wishlistId}`);
      queryClient.invalidateQueries({ queryKey: ["items"] });
      queryClient.invalidateQueries({ queryKey: ["wishlist"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      toast.success("Removed from wishlist");
      onWishlistRemove?.(itemId);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to remove from wishlist");
    }
  };

  // Wishlist removal button visible on hover for wishlist items.
  const wishlistRemoveBtn = isWishlist && userOwns && (
    <button
      type="button"
      aria-label="Remove from wishlist"
      onClick={handleWishlistRemove}
      className="absolute top-2 right-2 z-20 flex h-7 w-7 items-center justify-center rounded-full bg-background/80 text-destructive opacity-0 group-hover:opacity-100 transition-opacity shadow-sm ring-1 ring-border hover:bg-destructive hover:text-destructive-foreground"
    >
      <HeartOff className="h-3.5 w-3.5" />
    </button>
  );

  // Checkbox overlay shown whenever multi-select mode is active (manifestations or owned items).
  const selectionOverlay = onToggleSelect && (
    <button
      type="button"
      aria-label={isSelected ? "Deselect" : "Select"}
      aria-pressed={isSelected}
      onClick={e => {
        e.preventDefault();
        e.stopPropagation();
        onToggleSelect(item.id);
      }}
      className={`absolute top-2 left-2 z-30 flex h-6 w-6 items-center justify-center rounded-full border-2 shadow transition-colors ${
        isSelected
          ? "border-primary bg-primary text-primary-foreground"
          : "border-border bg-background/80 text-transparent hover:border-primary"
      }`}
    >
      {isSelected && <Check className="h-3.5 w-3.5" strokeWidth={3} />}
    </button>
  );

  if (variant === "horizontal") {
    return (
      <Link
        href={targetHref}
        data-testid="item-card"
        data-item-id={itemId}
        className={`group overflow-hidden rounded-xl bg-card shadow-sm transition-all hover:shadow-md ${!isCatalog && (item as Item).is_hidden ? "opacity-60" : ""}`}
      >
        <div className="flex h-full p-5 gap-4 items-center">
          <div
            className={`relative shrink-0 w-16 sm:w-20 overflow-hidden rounded-md shadow-sm bg-secondary ${aspectClass}`}
          >
            {quantityBadge}
            {wishlistRemoveBtn}
            {(isProcessing || coverStatus === "pending") && (
              <div className="absolute inset-0 z-10 flex items-center justify-center bg-background/60 backdrop-blur-sm">
                <Loader2 className="h-5 w-5 aspect-square shrink-0 animate-spin text-primary" />
              </div>
            )}
            {coverUrl ? (
              <Image
                src={coverUrl}
                alt={`Cover of ${title}`}
                fill
                sizes="80px"
                unoptimized
                data-cover-type={coverType || undefined}
                className={`object-cover transition-transform duration-300 group-hover:scale-105 ${isGenerated ? "sepia-[.15]" : ""}`}
              />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center bg-muted" data-cover-type="placeholder">
                <MediaIcon className="h-6 w-6 text-muted-foreground/30" />
              </div>
            )}
          </div>
          <div className="flex flex-1 flex-col justify-between min-w-0">
            <div>
              <div className="mb-1.5 flex items-center gap-1.5">
                <MediaIcon className="h-3.5 w-3.5 text-muted-foreground" />
                <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground truncate">
                  {mediaLabel}
                </span>
              </div>
              <h3 className="font-serif text-base sm:text-lg font-bold leading-snug text-card-foreground truncate">
                {title}
              </h3>
              <div className="text-xs sm:text-sm text-muted-foreground truncate relative z-10">{renderAuthors()}</div>
              <div className="mt-2.5 flex items-center gap-2">
                {!isCatalog && (
                  <span className="inline-flex items-center rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-semibold text-accent whitespace-nowrap">
                    {dotTitle}
                  </span>
                )}
                {isBorrowed && (
                  <span className="inline-flex items-center rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-semibold text-accent whitespace-nowrap">
                    Borrowed
                  </span>
                )}
                {!isCatalog && !itemObj?.is_owner && (itemObj?.owner_display_name || itemObj?.owner_name) && (
                  <span className="inline-flex items-center rounded-full bg-muted px-2.5 py-0.5 text-[11px] font-medium text-muted-foreground whitespace-nowrap">
                    {itemObj.household_id ? "Home · " : ""}
                    {itemObj.owner_display_name || itemObj.owner_name}
                    {itemObj.physical_location ? ` · ${itemObj.physical_location}` : ""}
                  </span>
                )}
                {isCatalog && userOwns && userItemId && (
                  <button
                    type="button"
                    onClick={e => {
                      e.stopPropagation();
                      router.push(`/item/${userItemId}`);
                    }}
                    className="inline-flex items-center rounded-full bg-primary/10 hover:bg-primary/20 px-2.5 py-0.5 text-xs font-semibold text-primary whitespace-nowrap z-20 transition-colors cursor-pointer"
                  >
                    In Collection →
                  </button>
                )}
                {isCatalog && userOwns && !userItemId && (
                  <span className="inline-flex items-center rounded-full bg-primary/10 px-2.5 py-0.5 text-xs font-semibold text-primary whitespace-nowrap">
                    In Collection
                  </span>
                )}
                {!isCatalog && (item as Item).is_hidden && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-zinc-900 px-2.5 py-0.5 text-[10px] font-bold text-zinc-100 ring-1 ring-zinc-700 dark:bg-zinc-100 dark:text-zinc-900 dark:ring-zinc-300">
                    <EyeOff className="h-2.5 w-2.5" />
                    HIDDEN
                  </span>
                )}
              </div>
              {(workId || expressionId) && (
                <div className="mt-2 flex flex-wrap items-center gap-1.5 relative z-20">
                  {workId && (
                    <button
                      type="button"
                      data-testid="work-pill"
                      onClick={handleWorkClick}
                      title={workTitle ? `Work: ${workTitle}` : "View Work"}
                      aria-label={workTitle ? `View Work: ${workTitle}` : "View Work"}
                      className="inline-flex items-center rounded-full bg-muted/80 hover:bg-muted text-muted-foreground hover:text-foreground px-2 py-0.5 text-[10px] font-medium max-w-[150px] truncate transition-colors cursor-pointer border border-border/40"
                    >
                      <span className="truncate">{workLabel}</span>
                    </button>
                  )}
                  {expressionId && (
                    <button
                      type="button"
                      data-testid="expression-pill"
                      onClick={handleExpressionClick}
                      title={expressionDetails ? `Expression: ${expressionDetails}` : "View Expression"}
                      aria-label={expressionDetails ? `View Expression: ${expressionDetails}` : "View Expression"}
                      className="inline-flex items-center rounded-full bg-muted/80 hover:bg-muted text-muted-foreground hover:text-foreground px-2 py-0.5 text-[10px] font-medium max-w-[150px] truncate transition-colors cursor-pointer border border-border/40"
                    >
                      <span className="truncate">{expressionLabel}</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </Link>
    );
  }

  return (
    <Link
      href={targetHref}
      data-testid="item-card"
      data-item-id={itemId}
      className={`group block transition-all ${!isCatalog && (item as Item).is_hidden ? "opacity-60" : ""} ${
        isSelected ? "ring-2 ring-primary rounded-lg" : ""
      }`}
    >
      <div className="overflow-hidden rounded-lg bg-card shadow-sm ring-1 ring-border/60 transition-all hover:shadow-md hover:ring-border">
        <div className={`relative w-full overflow-hidden bg-secondary ${aspectClass}`}>
          {quantityBadge}
          {wishlistRemoveBtn}
          {selectionOverlay}
          {(isProcessing || coverStatus === "pending") && (
            <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 bg-background/60 backdrop-blur-sm p-4 text-center">
              <Loader2 className="h-8 w-8 aspect-square shrink-0 animate-spin text-primary" />
              <span className="text-xs font-medium text-foreground">
                {coverStatus === "pending" ? "Generating..." : "Processing..."}
              </span>
            </div>
          )}
          {coverUrl ? (
            <Image
              src={coverUrl}
              alt={`Cover of ${title}`}
              fill
              sizes="(max-width: 640px) 50vw, (max-width: 1024px) 33vw, 25vw"
              unoptimized
              data-cover-type={coverType || undefined}
              className={`object-cover transition-transform duration-300 group-hover:scale-105 ${isGenerated ? "sepia-[.15]" : ""}`}
            />
          ) : (
            <div
              className="flex h-full flex-col items-center justify-center bg-muted p-4 text-center"
              data-cover-type="placeholder"
            >
              <span className="mb-2 font-serif text-sm font-bold text-muted-foreground line-clamp-3">{title}</span>
              <MediaIcon className="mt-4 h-6 w-6 text-muted-foreground/30" />
            </div>
          )}
        </div>
        <div className="flex items-start gap-2 px-3 py-2.5">
          {!isCatalog && <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dotColor}`} title={dotTitle} />}
          <div className="min-w-0 flex-1">
            <p data-testid="card-title" className="truncate text-sm font-semibold leading-snug text-foreground">
              {title}
            </p>
            <div className="truncate text-xs text-muted-foreground relative z-10">{renderAuthors()}</div>
            <div className="mt-1 truncate text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
              {mediaLabel}
            </div>
            {(workId || expressionId) && (
              <div className="mt-1.5 flex flex-wrap items-center gap-1 relative z-20">
                {workId && (
                  <button
                    type="button"
                    data-testid="work-pill"
                    onClick={handleWorkClick}
                    title={workTitle ? `Work: ${workTitle}` : "View Work"}
                    aria-label={workTitle ? `View Work: ${workTitle}` : "View Work"}
                    className="inline-flex items-center rounded-full bg-muted/80 hover:bg-muted text-muted-foreground hover:text-foreground px-1.5 py-0.5 text-[9px] font-medium max-w-[120px] truncate transition-colors cursor-pointer border border-border/40"
                  >
                    <span className="truncate">{workLabel}</span>
                  </button>
                )}
                {expressionId && (
                  <button
                    type="button"
                    data-testid="expression-pill"
                    onClick={handleExpressionClick}
                    title={expressionDetails ? `Expression: ${expressionDetails}` : "View Expression"}
                    aria-label={expressionDetails ? `View Expression: ${expressionDetails}` : "View Expression"}
                    className="inline-flex items-center rounded-full bg-muted/80 hover:bg-muted text-muted-foreground hover:text-foreground px-1.5 py-0.5 text-[9px] font-medium max-w-[120px] truncate transition-colors cursor-pointer border border-border/40"
                  >
                    <span className="truncate">{expressionLabel}</span>
                  </button>
                )}
              </div>
            )}
            {isCatalog && userOwns && userItemId && (
              <button
                type="button"
                onClick={e => {
                  e.stopPropagation();
                  router.push(`/item/${userItemId}`);
                }}
                className="mt-1.5 flex items-center gap-1 text-[10px] font-medium text-primary hover:underline z-20 cursor-pointer"
              >
                <span className="inline-block h-3 w-3 rounded-full bg-primary/20" />
                In Collection →
              </button>
            )}
            {isCatalog && userOwns && !userItemId && (
              <div className="mt-1.5 flex items-center gap-1 text-[10px] font-medium text-primary">
                <span className="inline-block h-3 w-3 rounded-full bg-primary/20" />
                In Collection
              </div>
            )}
            {isBorrowed && (
              <div className="mt-1 flex items-center gap-1 text-[10px] font-medium text-accent">
                <span className="inline-block h-3 w-3 rounded-full bg-accent/20" />
                Borrowed
              </div>
            )}
            {!isCatalog && !itemObj?.is_owner && (itemObj?.owner_display_name || itemObj?.owner_name) && (
              <div className="mt-1 truncate text-[10px] font-medium text-muted-foreground">
                {itemObj.household_id ? "Home · " : ""}
                {itemObj.owner_display_name || itemObj.owner_name}
                {itemObj.physical_location ? ` · ${itemObj.physical_location}` : ""}
              </div>
            )}
            {!isCatalog && (item as Item).is_hidden && (
              <div className="mt-1 flex items-center gap-1 text-[10px] font-bold text-zinc-500">
                <EyeOff className="h-2.5 w-2.5" />
                HIDDEN
              </div>
            )}
          </div>
        </div>
      </div>
    </Link>
  );
}
