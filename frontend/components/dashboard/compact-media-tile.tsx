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

import type { ComponentType } from "react";
import Link from "next/link";
import Image from "next/image";
import { BookOpen, Dices, Disc, Film, Loader2, Puzzle } from "lucide-react";
import { resolveMediaBadge } from "@/lib/media-badge";
import { isBoardGameFormat, isPuzzleFormat, isVideoFormat } from "@/lib/media-classification";
import { isAudioMedia } from "@/lib/utils";

/** Input metadata used to derive the concise single-line caption below a dashboard tile title. */
export interface DashboardCaptionInput {
  authors?: string[] | string | null;
  issue_number?: string | null;
  cumulative_issue_number?: number | null;
  publication_month?: number | null;
  publication_year?: number | null;
  year?: number | string | null;
  publisher?: string | null;
  meta?: Record<string, unknown> | null;
}

/** Input metadata used to choose compact cover aspect ratio and fallback icon. */
export interface CompactMediaPresentationInput {
  contentType?: string | null;
  kind?: string | null;
  format?: string | null;
  workType?: string | null;
  mediumType?: string | null;
}

/** Props for rendering a minimalist dashboard shelf tile (cover + title + creator). */
export interface CompactMediaTileProps {
  href: string;
  title: string;
  creator?: string | null;
  coverUrl?: string | null;
  isSquare?: boolean;
  mediaIcon?: ComponentType<{ className?: string }>;
  isGeneratedCover?: boolean;
  isProcessingCover?: boolean;
  isHidden?: boolean;
  testId?: string;
  coverTestId?: string;
}

/** Return true when a candidate string carries real display content rather than a placeholder token. */
function isMeaningfulLabel(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const cleaned = value.trim().toLowerCase();
  return Boolean(cleaned) && cleaned !== "unknown" && cleaned !== "n/a" && cleaned !== "none";
}

/** Return a numeric or string field cleanly from either top-level input or nested metadata. */
function pickMetaString(topLevel: unknown, metaValue: unknown): string | undefined {
  if (typeof topLevel === "string" && topLevel.trim()) return topLevel.trim();
  if (typeof metaValue === "string" && metaValue.trim()) return metaValue.trim();
  return undefined;
}

/** Return a finite integer field cleanly from either top-level input or nested metadata. */
function pickMetaNumber(topLevel: unknown, metaValue: unknown): number | string | undefined {
  if (typeof topLevel === "number" && Number.isFinite(topLevel)) return topLevel;
  if (typeof topLevel === "string" && topLevel.trim()) return topLevel.trim();
  if (typeof metaValue === "number" && Number.isFinite(metaValue)) return metaValue;
  if (typeof metaValue === "string" && metaValue.trim()) return metaValue.trim();
  return undefined;
}

/**
 * Format a clean, placeholder-free creator/serial caption for compact dashboard shelves and FreshArrivals.
 *
 * @param input - Item, wishlist entry, or manifestation metadata fields
 * @returns First valid creator attribution, serial issue/date label, clean publisher, or null
 */
export function formatDashboardCreatorCaption(input: DashboardCaptionInput): string | null {
  const rawAuthors = input.authors;
  const realAuthors: string[] = Array.isArray(rawAuthors)
    ? rawAuthors.filter(isMeaningfulLabel).map(a => a.trim())
    : isMeaningfulLabel(rawAuthors)
      ? [rawAuthors.trim()]
      : [];

  if (realAuthors.length > 0) {
    return realAuthors[0];
  }

  const meta = input.meta ?? undefined;
  const issueNum = pickMetaString(input.issue_number, meta?.["issue_number"]);
  const cumNum = pickMetaNumber(input.cumulative_issue_number, meta?.["cumulative_issue_number"]);
  const pubMonth = pickMetaNumber(input.publication_month, meta?.["publication_month"]);
  const pubYear = pickMetaNumber(input.publication_year ?? input.year, meta?.["publication_year"] ?? meta?.["Year"]);

  const issuePart = issueNum
    ? `#${issueNum}${cumNum != null ? ` (${cumNum})` : ""}`
    : cumNum != null
      ? `#${cumNum}`
      : null;

  const datePart =
    pubMonth != null && pubYear != null
      ? `${String(pubMonth).padStart(2, "0")}/${pubYear}`
      : pubYear != null
        ? String(pubYear)
        : null;

  const serialLabel = [issuePart, datePart].filter(Boolean).join(" · ");
  if (serialLabel) {
    return serialLabel;
  }

  const rawPublisher = input.publisher ?? meta?.["Publisher"] ?? meta?.["publisher"];
  if (isMeaningfulLabel(rawPublisher)) {
    return rawPublisher.trim();
  }

  return null;
}

/**
 * Pass through only safe http(s) fallback cover URLs when local `getCoverUrl` returns undefined
 * (for legacy wishlist entries pointing directly at OpenLibrary or Discogs cover images).
 *
 * @param rawUrl - Raw cover string candidate
 * @returns Validated http(s) URL or undefined
 */
export function resolveSafeHttpCoverFallback(rawUrl?: string | null): string | undefined {
  if (!rawUrl || typeof rawUrl !== "string") return undefined;
  const trimmed = rawUrl.trim();
  if (!trimmed) return undefined;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? trimmed : undefined;
  } catch {
    return undefined;
  }
}

/**
 * Resolve compact cover aspect ratio (`aspect-square` vs `aspect-[2/3]`) and placeholder icon
 * matching `ItemCard` and `WishlistCard` media classification.
 *
 * @param input - FRBR media/format descriptors
 * @returns Square flag and Lucide icon component
 */
export function resolveCompactMediaPresentation(input: CompactMediaPresentationInput): {
  isSquare: boolean;
  MediaIcon: ComponentType<{ className?: string }>;
} {
  const badge = resolveMediaBadge({
    contentType: input.contentType,
    kind: input.kind,
    format: input.format,
    workType: input.workType,
    mediumType: input.mediumType,
  });

  const isAudio =
    badge.isAudio || isAudioMedia(input.format ?? undefined) || isAudioMedia(input.contentType ?? undefined);
  const isVideo = badge.typeKey === "movie" || isVideoFormat(input.format, input.contentType);
  const isBoardGame = badge.typeKey === "game" || isBoardGameFormat(input.format, input.contentType);
  const isPuzzle =
    input.contentType === "puzzle" ||
    input.format?.toLowerCase() === "puzzle" ||
    isPuzzleFormat(input.format, input.contentType);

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

  return {
    isSquare: isAudio || isBoardGame || isPuzzle,
    MediaIcon,
  };
}

/**
 * Minimalist cover-first shelf tile for Dashboard Currently Reading and Wishlist horizontal strips.
 * Displays strictly cover art (`w-16 sm:w-20`), a `line-clamp-2` title, and a single-line creator caption.
 *
 * @param props - Component properties
 * @returns Link element containing compact cover thumbnail, title, and creator caption
 */
export function CompactMediaTile({
  href,
  title,
  creator,
  coverUrl,
  isSquare = false,
  mediaIcon: Icon = BookOpen,
  isGeneratedCover = false,
  isProcessingCover = false,
  isHidden = false,
  testId,
  coverTestId,
}: CompactMediaTileProps) {
  return (
    <Link
      href={href}
      data-testid={testId ?? "compact-media-tile"}
      title={title}
      className={`group flex w-16 shrink-0 flex-col sm:w-20 ${isHidden ? "opacity-60" : ""}`}
    >
      <div
        data-testid={coverTestId ?? "compact-media-tile-cover"}
        className={`relative mb-2 w-16 sm:w-20 ${isSquare ? "aspect-square" : "aspect-[2/3]"} overflow-hidden rounded-md bg-secondary shadow-sm transition-all duration-300 group-hover:-translate-y-0.5 group-hover:shadow-md`}
      >
        {isProcessingCover && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-background/60 backdrop-blur-sm">
            <Loader2 className="h-4 w-4 animate-spin text-primary" />
          </div>
        )}
        {coverUrl ? (
          <Image
            src={coverUrl}
            alt={title}
            fill
            sizes="(max-width: 640px) 64px, 80px"
            unoptimized
            className={`object-cover transition-transform duration-300 group-hover:scale-105 ${isGeneratedCover ? "sepia-[.15]" : ""}`}
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center bg-muted" data-cover-type="placeholder">
            <Icon className="h-5 w-5 text-muted-foreground/40" />
          </div>
        )}
      </div>
      <h3 className="line-clamp-2 text-xs font-semibold leading-snug text-card-foreground">{title}</h3>
      {creator && (
        <p className="mt-0.5 truncate text-[11px] text-muted-foreground" title={creator}>
          {creator}
        </p>
      )}
    </Link>
  );
}
