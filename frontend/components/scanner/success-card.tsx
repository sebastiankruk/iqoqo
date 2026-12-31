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
import Image from "next/image";
import axios from "axios";
import {
  AlertTriangle,
  Check,
  X,
  Plus,
  Disc,
  BookOpen,
  Film,
  Gamepad2,
  BookmarkPlus,
  Boxes,
  Puzzle,
  Newspaper,
  Headphones,
} from "lucide-react";
import { toast } from "sonner";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import type { IsbnMeta, ApiResponse, HouseholdScanMatch } from "@/types/frbr";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "@/lib/api/hooks";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { isAudioMedia, getCoverUrl } from "@/lib/utils";
import { MEDIA_REGISTRY, getMediaMetadata } from "@/lib/media";
import { triggerSuccessHaptic, triggerErrorHaptic } from "@/lib/capacitor/haptics";

const LEGO_FORMATS = [
  "lego",
  "standard_set",
  "ucs_collector_set",
  "technic_set",
  "minifigure_series",
  "polybag",
  "modular_building",
  "unknown_lego",
] as const;

const LEGO_ALIAS_SET = new Set<string>([...LEGO_FORMATS, "construction_set", "brick_set", "brick"]);
const LEGO_SET_NUMBER_RE = /^\d{3,7}(?:-\d{1,2})?$/;

interface SuccessCardProps {
  isbn: string;
  meta: IsbnMeta;
  policy?: "inventory" | "wishlist" | "catalog";
  onDismiss: () => void;
  onScanAnother?: () => void;
  snappedCover?: File | null;
  onShowManualForm?: (isbn?: string) => void;
}

interface DuplicatePromptState {
  status: "duplicate_item_confirmation_required" | "household_duplicate_confirmation_required";
  matchLevel: "manifestation" | "work";
  existingItems: Array<{
    id: number;
    manifestation_id: number;
    title?: string | null;
    format?: string | null;
    physical_location?: string | null;
  }>;
  householdMatches: HouseholdScanMatch[];
}

/**
 * SuccessCard component shown after a successful scan.
 * Displays item metadata and provides options to add it to Library or Wishlist.
 *
 * @param {SuccessCardProps} props - The component props.
 * @param {string} props.isbn - The barcode/identifier.
 * @param {IsbnMeta} props.meta - The metadata for the scanned item.
 * @param {Function} props.onDismiss - Callback to dismiss the card.
 * @param {Function} [props.onScanAnother] - Callback to start a new scan.
 * @param {File | null} [props.snappedCover] - The captured cover image.
 * @param {Function} [props.onShowManualForm] - Callback to show the manual entry form.
 * @returns {JSX.Element} The rendered success card.
 */
export function SuccessCard({
  isbn,
  meta,
  policy = "inventory",
  onDismiss,
  onScanAnother,
  snappedCover,
  onShowManualForm,
}: SuccessCardProps) {
  const normalizeFormat = (f: string): string => {
    const low = (f || "").trim().toLowerCase();
    const hasLegoHint = meta.category === "lego" || Boolean(meta.set_number || meta.set_num);

    if (LEGO_ALIAS_SET.has(low)) {
      return low in MEDIA_REGISTRY ? low : "standard_set";
    }
    if (hasLegoHint && (!low || low === "book" || low === "text" || low === "standard")) {
      return "standard_set";
    }
    if (["magazine", "journal", "periodical", "serial"].includes(low)) return "magazine";
    if (["audiobook", "audiobook_cd", "audiobook_cassette", "audiobook_digital", "unknown_audiobook"].includes(low)) {
      return low in MEDIA_REGISTRY ? low : "audiobook";
    }
    if (["book", "text", "standard"].includes(low)) return "book";
    if (["video", "dvd", "bluray", "4k_uhd", "vcd", "vhs", "laserdisc", "movie", "moving image"].includes(low)) {
      return "video";
    }
    if (["audio", "cd", "vinyl", "sound", "lp", "music", "sacd", "cassette", "minidisc"].includes(low)) {
      if (low === "vinyl" || low === "lp") return "vinyl";
      if (low === "cd") return "cd";
      return "audio";
    }
    if (["game", "boardgame", "board_game"].includes(low)) return "boardgame";
    if (["puzzle", "jigsaw", "jigsaw_puzzle", "mechanical_puzzle", "unknown_puzzle"].includes(low)) {
      return low in MEDIA_REGISTRY ? low : "puzzle";
    }
    return low in MEDIA_REGISTRY ? low : "book";
  };

  const t = useTranslations("scanner");
  const [adding, setAdding] = useState(false);
  const [duplicateWarning, setDuplicateWarning] = useState<DuplicatePromptState | null>(null);
  const [selectedFormat, setSelectedFormat] = useState(normalizeFormat(meta.format || meta.Format || "book"));
  const router = useRouter();
  const queryClient = useQueryClient();

  const title = meta.title || meta.Title || meta.format || "Unknown Title";
  const authors = meta.authors || meta.Authors || (meta.author ? [meta.author] : []);
  const normalizedAuthors = authors.map((a: unknown) =>
    a && typeof a === "object" && "name" in a ? (a as { name: string }).name : String(a)
  );
  const authorDisplay = normalizedAuthors.length > 0 ? normalizedAuthors.join(", ") : "Unknown Artist/Author";
  const rawCover = Array.isArray(meta.cover_url) ? meta.cover_url[0] : meta.cover_url;
  const coverUrl = typeof rawCover === "string" && rawCover ? rawCover : "/file.svg";

  const format = selectedFormat;
  const formatMeta = getMediaMetadata(format);
  const isAudio = isAudioMedia(format);
  const isVideo = ["video", "dvd", "bluray", "moving image"].includes(format);
  const isGame = ["boardgame", "game", "board_game"].includes(format);
  const isLego = format === "lego" || LEGO_ALIAS_SET.has(format) || formatMeta.apiCategory === "lego";
  const isPuzzle = format === "puzzle" || formatMeta.apiCategory === "puzzle";
  const isMagazine = format === "magazine";
  const isAudiobook = format === "audiobook" || formatMeta.apiCategory === "audiobook";

  const isLegoMeta = isLego || meta.category === "lego" || Boolean(meta.set_number || meta.set_num);
  const rawSetNumber =
    typeof meta.set_number === "string" || typeof meta.set_number === "number"
      ? String(meta.set_number).trim()
      : typeof meta.set_num === "string" || typeof meta.set_num === "number"
        ? String(meta.set_num).trim()
        : "";
  const canonicalIdentifier = isLegoMeta
    ? rawSetNumber || meta.identifier || meta.barcode || meta.isbn
    : meta.identifier || meta.barcode || meta.isbn;
  const rawIdentifier = canonicalIdentifier || isbn || "";
  const trimmedRawIdentifier = typeof rawIdentifier === "string" ? rawIdentifier.trim() : "";
  const isLegoSetNumber = isLegoMeta && LEGO_SET_NUMBER_RE.test(trimmedRawIdentifier);
  const cleanIdentifier = typeof rawIdentifier === "string" ? rawIdentifier.replace(/[-\s]/g, "").trim() : "";
  const isBarcodelike = /^[\dX]{8,14}$/i.test(cleanIdentifier);
  const identifier = isLegoSetNumber
    ? trimmedRawIdentifier
    : isBarcodelike
      ? cleanIdentifier
      : meta.discogs_id
        ? `Discogs #${meta.discogs_id}`
        : "";
  const machineIdentifier = isLegoSetNumber
    ? trimmedRawIdentifier
    : isBarcodelike
      ? cleanIdentifier
      : meta.discogs_id
        ? String(meta.discogs_id)
        : "";
  const isMissingID = !machineIdentifier && !meta.manifestation_id && !meta.data_source;

  const extendedMeta = (meta.meta as Record<string, unknown>) || {};
  const directors: string[] = Array.isArray(meta.directors)
    ? meta.directors
    : Array.isArray(extendedMeta.directors)
      ? extendedMeta.directors
      : [];
  const cast: string[] = Array.isArray(meta.cast)
    ? meta.cast
    : Array.isArray(extendedMeta.cast)
      ? extendedMeta.cast
      : [];
  const mechanics: string[] = Array.isArray(meta.game_mechanics)
    ? meta.game_mechanics
    : Array.isArray(extendedMeta.game_mechanics)
      ? extendedMeta.game_mechanics
      : Array.isArray(extendedMeta.mechanics)
        ? extendedMeta.mechanics
        : [];

  const minPlayers =
    meta.min_players ??
    (extendedMeta.min_players as number | undefined) ??
    (extendedMeta.minPlayers as number | undefined);
  const maxPlayers =
    meta.max_players ??
    (extendedMeta.max_players as number | undefined) ??
    (extendedMeta.maxPlayers as number | undefined);
  const playerCountDisplay =
    minPlayers && maxPlayers ? `${minPlayers}-${maxPlayers} players` : minPlayers ? `${minPlayers}+ players` : null;

  const runtime =
    meta.runtime ?? (extendedMeta.runtime as number | undefined) ?? (extendedMeta.Runtime as number | undefined);

  let formatDisplay = "Book / Text";
  if (isVideo) formatDisplay = "Video Media";
  if (isAudio) formatDisplay = "Audio Media";
  if (isGame) formatDisplay = "Board Game";
  if (isPuzzle) formatDisplay = format === "puzzle" ? "Puzzle" : formatMeta.label;
  if (isMagazine) formatDisplay = "Magazine";
  if (isAudiobook) formatDisplay = format === "audiobook" ? "Audiobook" : formatMeta.label;
  if (isLego) {
    formatDisplay = format === "lego" || format === "standard_set" ? "LEGO Set" : `LEGO ${formatMeta.label || "Set"}`;
  }

  const handleAdd = async (collectionStatus: "available" | "wish_list" | "catalog", confirmDuplicate = false) => {
    if (isMissingID) {
      toast.error("Standard barcode required to add to collection.");
      return;
    }
    setAdding(true);
    try {
      const payload_collection_status = collectionStatus === "catalog" ? "available" : collectionStatus;
      const res = await apiClient.post<
        ApiResponse<{ item_id?: number | null; intent_id?: number; manifestation_id: number; action?: string }>
      >("/scan", {
        barcode: machineIdentifier,
        manifestation_id: meta.manifestation_id,
        format: format,
        collection_status: payload_collection_status,
        policy: policy,
        meta: meta.data_source ? meta : undefined,
        ...(confirmDuplicate ? { confirm_duplicate: true } : {}),
      });

      const responseData = res.data;
      if (!responseData.success || !responseData.data) {
        throw new Error(responseData.error || "Failed to ingest item");
      }

      const data = responseData.data;

      if (snappedCover && data.manifestation_id) {
        const coverFormData = new FormData();
        coverFormData.append("cover", snappedCover);
        coverFormData.append("source", "scanner_camera");
        try {
          await apiClient.post(`/manifestations/${data.manifestation_id}/cover`, coverFormData, {
            headers: { "Content-Type": "multipart/form-data" },
          });
          toast.success(`"${title}" added with your custom cover!`);
        } catch (e) {
          console.error("Failed to upload snapped cover:", e);
          toast.warning(`"${title}" added, but cover upload failed.`);
        }
      } else {
        if (data.action === "cataloged" || collectionStatus === "catalog") {
          toast.success(t("successCard.addedToCatalog", { title }));
        } else if (data.action === "added_to_wishlist" || collectionStatus === "wish_list") {
          toast.success(t("successCard.addedToWishlist", { title }));
        } else {
          toast.success(t("successCard.addedToShelf", { title }));
        }
      }

      await triggerSuccessHaptic();

      // Arm scanner auto-start for batch scanning continuity when navigating back to /scan
      try {
        if (typeof window !== "undefined" && window.sessionStorage) {
          window.sessionStorage.setItem("iqoqo_auto_start_camera", "true");
        }
      } catch {
        // Ignore session storage errors in restricted contexts
      }

      // Invalidate cached queries BEFORE navigating so the UI has fresh statistics
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["items"] }),
        queryClient.invalidateQueries({ queryKey: ["wishlist"] }),
        queryClient.invalidateQueries({ queryKey: ["works", "shelf"] }),
        queryClient.invalidateQueries({ queryKey: ["expressions", "shelf"] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.stats() }),
      ]);

      if (collectionStatus === "wish_list" && data.manifestation_id) {
        router.push(`/manifestation/${data.manifestation_id}`);
      } else if (data.item_id) {
        router.push(`/item/${data.item_id}`);
      } else {
        onDismiss();
      }
    } catch (e) {
      await triggerErrorHaptic();
      if (axios.isAxiosError(e) && e.response?.status === 409) {
        const errPayload = e.response.data?.data as
          | {
              status?: string;
              match_level?: "manifestation" | "work";
              existing_items?: DuplicatePromptState["existingItems"];
              household_matches?: HouseholdScanMatch[];
            }
          | undefined;
        if (
          errPayload?.status === "duplicate_item_confirmation_required" ||
          errPayload?.status === "household_duplicate_confirmation_required"
        ) {
          setDuplicateWarning({
            status: errPayload.status,
            matchLevel: errPayload.match_level === "work" ? "work" : "manifestation",
            existingItems: errPayload.existing_items ?? [],
            householdMatches: errPayload.household_matches ?? [],
          });
          return;
        }
      }
      toast.error((e as Error).message ?? "Failed to add item");
    } finally {
      setAdding(false);
    }
  };

  return (
    <div className="absolute inset-x-0 bottom-0 z-30 animate-[slide-up_0.4s_cubic-bezier(0.16,1,0.3,1)_forwards] p-4 sm:p-6 lg:p-8">
      <Card className="w-full max-w-2xl mx-auto overflow-hidden shadow-2xl border-green-500/30 bg-card/95 backdrop-blur-md">
        <CardHeader className="bg-green-500/10 py-3 flex flex-row items-center justify-between">
          <div className="flex items-center gap-2 text-green-600 dark:text-green-400">
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-green-500/20">
              <Check className="h-5 w-5" />
            </div>
            <h2 className="text-xl font-bold font-serif">{t("successCard.found")}</h2>
          </div>
          <Button variant="ghost" size="icon" onClick={onDismiss} className="rounded-full" aria-label="Close">
            <X className="h-5 w-5" />
          </Button>
        </CardHeader>

        <CardContent className="p-6">
          <div className="flex flex-col md:flex-row gap-6">
            <div
              className={`relative w-full md:w-1/3 shrink-0 rounded-xl overflow-hidden shadow-xl bg-muted ${isAudio || isAudiobook || isLego ? "aspect-square" : "aspect-[2/3]"}`}
            >
              {coverUrl && coverUrl !== "/file.svg" ? (
                <Image
                  src={getCoverUrl(coverUrl) || coverUrl}
                  alt={title}
                  fill
                  className="object-cover"
                  sizes="(max-width: 768px) 100vw, 33vw"
                  unoptimized
                />
              ) : (
                <div className="flex h-full items-center justify-center">
                  <div className="flex flex-col items-center gap-2 text-muted-foreground/40">
                    {isAudio ? (
                      <Disc className="h-12 w-12" />
                    ) : isVideo ? (
                      <Film className="h-12 w-12" />
                    ) : isGame ? (
                      <Gamepad2 className="h-12 w-12" />
                    ) : isLego ? (
                      <Boxes className="h-12 w-12" />
                    ) : isPuzzle ? (
                      <Puzzle className="h-12 w-12" />
                    ) : isMagazine ? (
                      <Newspaper className="h-12 w-12" />
                    ) : isAudiobook ? (
                      <Headphones className="h-12 w-12" />
                    ) : (
                      <BookOpen className="h-12 w-12" />
                    )}
                    <span className="text-xs font-bold uppercase tracking-widest font-serif">iQoQo</span>
                  </div>
                </div>
              )}
            </div>

            <div className="flex flex-col flex-1 gap-4">
              <div className="space-y-2">
                <Badge variant="secondary" className="w-fit mb-2">
                  {formatDisplay}
                  <span className="sr-only">{format.toUpperCase()}</span>
                </Badge>
                <h3 className="text-2xl font-bold leading-tight font-serif text-foreground">{title}</h3>

                {authors.length > 0 && <p className="text-lg text-muted-foreground">{authorDisplay}</p>}

                {playerCountDisplay && (
                  <p className="text-sm text-muted-foreground">
                    <span className="font-semibold text-foreground">Players:</span> {playerCountDisplay}
                  </p>
                )}
                {runtime && (
                  <p className="text-sm text-muted-foreground">
                    <span className="font-semibold text-foreground">Runtime:</span> {runtime} min
                  </p>
                )}
                {directors.length > 0 && (
                  <p className="text-sm text-muted-foreground">
                    <span className="font-semibold text-foreground">Director:</span> {directors.join(", ")}
                  </p>
                )}
                {cast.length > 0 && (
                  <p className="text-sm text-muted-foreground line-clamp-2">
                    <span className="font-semibold text-foreground">Cast:</span> {cast.join(", ")}
                  </p>
                )}
                {mechanics.length > 0 && (
                  <p className="text-sm text-muted-foreground line-clamp-2">
                    <span className="font-semibold text-foreground">Mechanics:</span> {mechanics.join(", ")}
                  </p>
                )}
              </div>

              {isMissingID && (
                <div className="bg-amber-500/10 border border-amber-500/30 rounded-lg p-3 text-xs text-amber-600 dark:text-amber-400">
                  <strong>Warning:</strong> No standard ISBN/Barcode found. You can still add this to your collection,
                  but manual cleanup may be required.
                </div>
              )}

              <div className="grid grid-cols-2 gap-y-3 text-sm mt-2 p-4 bg-muted/30 rounded-xl border border-border/50">
                {identifier && (
                  <>
                    <div className="text-muted-foreground font-semibold flex items-center gap-2">Identifier</div>
                    <div className="font-mono text-xs break-all">{identifier}</div>
                  </>
                )}
                <div className="text-muted-foreground font-semibold flex items-center">Format</div>
                <div>
                  <select
                    value={format}
                    onChange={e => setSelectedFormat(e.target.value)}
                    aria-label="Format"
                    className="h-8 w-full bg-transparent text-sm font-normal focus:outline-none cursor-pointer hover:text-primary transition-colors appearance-none"
                  >
                    <option value="book">Book / Text</option>
                    <option value="magazine">Magazine</option>
                    <option value="audiobook">Audiobook</option>
                    <option value="cd">Audio CD</option>
                    <option value="vinyl">Vinyl Record</option>
                    <option value="audio">Generic Audio</option>
                    <option value="video">Video / Movie</option>
                    <option value="boardgame">Board Game</option>
                    <option value="puzzle">Jigsaw Puzzle</option>
                    <optgroup label="LEGO">
                      {LEGO_FORMATS.map(legoFmt => (
                        <option key={legoFmt} value={legoFmt}>
                          {legoFmt === "lego"
                            ? "LEGO (Generic)"
                            : (MEDIA_REGISTRY[legoFmt as keyof typeof MEDIA_REGISTRY]?.label ?? legoFmt)}
                        </option>
                      ))}
                    </optgroup>
                    {!(
                      [
                        "book",
                        "magazine",
                        "audiobook",
                        "cd",
                        "vinyl",
                        "audio",
                        "video",
                        "boardgame",
                        "puzzle",
                        ...LEGO_FORMATS,
                      ] as string[]
                    ).includes(format) && <option value={format}>{formatMeta.label}</option>}
                  </select>
                </div>
              </div>

              {meta.already_in_collection && (
                <div className="bg-green-500/10 border border-green-500/30 rounded-lg p-3 text-xs text-green-600 dark:text-green-400 font-semibold flex items-center gap-2">
                  <Check className="h-4 w-4" />
                  Already in your collection
                </div>
              )}

              <div className="flex flex-col sm:flex-row gap-3 mt-auto pt-6 flex-wrap">
                {duplicateWarning ? (
                  <div
                    data-testid="scan-duplicate-warning"
                    className="w-full rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 space-y-3"
                  >
                    <div className="flex items-start gap-2.5 text-amber-800 dark:text-amber-300">
                      <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5" />
                      <div className="text-xs space-y-1">
                        <p className="font-semibold">
                          {duplicateWarning.status === "household_duplicate_confirmation_required" &&
                          duplicateWarning.existingItems.length === 0
                            ? t("successCard.householdDuplicateWarning", {
                                owner: duplicateWarning.householdMatches[0]?.owner_display_name ?? "",
                              })
                            : duplicateWarning.matchLevel === "work"
                              ? t("successCard.duplicateWorkWarning")
                              : t("successCard.duplicateManifestationWarning")}
                        </p>
                        {duplicateWarning.existingItems[0] && (
                          <p className="text-muted-foreground">
                            {duplicateWarning.existingItems[0].title || title}
                            {duplicateWarning.existingItems[0].physical_location
                              ? ` · ${duplicateWarning.existingItems[0].physical_location}`
                              : ""}
                          </p>
                        )}
                        {duplicateWarning.householdMatches.map(match => (
                          <p
                            key={match.item_id}
                            data-testid="household-duplicate-match-info"
                            className="text-muted-foreground"
                          >
                            {match.owner_display_name}
                            {match.physical_location ? ` · ${match.physical_location}` : ""}
                          </p>
                        ))}
                      </div>
                    </div>
                    <div className="flex flex-col sm:flex-row gap-2 flex-wrap">
                      {duplicateWarning.existingItems[0] && (
                        <Button
                          type="button"
                          variant="default"
                          className="flex-1 h-10 rounded-xl"
                          data-testid="duplicate-open-existing"
                          onClick={() => router.push(`/item/${duplicateWarning.existingItems[0].id}`)}
                        >
                          {t("successCard.openExistingItem")}
                        </Button>
                      )}
                      {duplicateWarning.householdMatches[0] && (
                        <Button
                          type="button"
                          variant={duplicateWarning.existingItems[0] ? "outline" : "default"}
                          className="flex-1 h-10 rounded-xl"
                          data-testid="duplicate-open-household"
                          onClick={() => router.push(`/item/${duplicateWarning.householdMatches[0].item_id}`)}
                        >
                          {t("successCard.openHouseholdCopy")}
                        </Button>
                      )}
                      <Button
                        type="button"
                        variant="outline"
                        className="flex-1 h-10 rounded-xl"
                        disabled={adding}
                        data-testid="duplicate-confirm-add"
                        onClick={() => handleAdd("available", true)}
                      >
                        {adding ? t("successCard.adding") : t("successCard.addAnotherCopy")}
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        className="h-10 rounded-xl"
                        data-testid="duplicate-skip"
                        onClick={onScanAnother ?? onDismiss}
                      >
                        {t("successCard.skipDuplicate")}
                      </Button>
                    </div>
                  </div>
                ) : meta.already_in_collection ? (
                  <>
                    <Button
                      className="flex-1 min-w-[140px] h-12 rounded-xl shadow-lg shadow-primary/20"
                      variant="default"
                      onClick={() => {
                        try {
                          if (typeof window !== "undefined" && window.sessionStorage) {
                            window.sessionStorage.setItem("iqoqo_auto_start_camera", "true");
                          }
                        } catch {
                          // Ignore session storage errors in restricted contexts
                        }
                        if (meta.item_id) {
                          router.push(`/item/${meta.item_id}`);
                        }
                      }}
                    >
                      View in Collection
                    </Button>
                    {policy !== "wishlist" && (
                      <Button
                        type="button"
                        variant="outline"
                        className="flex-1 min-w-[140px] h-12 rounded-xl"
                        disabled={adding}
                        data-testid="duplicate-confirm-add"
                        onClick={() => handleAdd(policy === "catalog" ? "catalog" : "available", true)}
                      >
                        {adding ? t("successCard.adding") : t("successCard.addAnotherCopy")}
                      </Button>
                    )}
                    <Button
                      variant="outline"
                      className="flex-1 min-w-[140px] h-12 rounded-xl"
                      onClick={onScanAnother ?? onDismiss}
                      aria-label={t("successCard.scanAnother")}
                    >
                      {t("successCard.scanAnother")}
                    </Button>
                  </>
                ) : (
                  <>
                    {policy === "catalog" ? (
                      <Button
                        className="flex-1 min-w-[140px] h-12 rounded-xl shadow-lg shadow-primary/20"
                        variant="default"
                        disabled={adding}
                        onClick={() => handleAdd("catalog")}
                      >
                        {adding ? t("successCard.adding") : t("successCard.addToCatalog")}
                      </Button>
                    ) : policy === "wishlist" ? (
                      <Button
                        className="flex-1 min-w-[140px] h-12 rounded-xl shadow-lg shadow-primary/20"
                        variant="default"
                        disabled={adding}
                        onClick={() => handleAdd("wish_list")}
                      >
                        {adding ? t("successCard.adding") : t("successCard.addToWishlist")}
                      </Button>
                    ) : (
                      <>
                        <Button
                          className="flex-1 min-w-[140px] h-12 rounded-xl shadow-lg shadow-primary/20"
                          variant="default"
                          disabled={adding}
                          onClick={() => handleAdd("available")}
                        >
                          {adding ? (
                            t("successCard.adding")
                          ) : (
                            <>
                              <Plus className="w-4 h-4 mr-2" strokeWidth={3} />
                              {t("successCard.addToShelf")}
                            </>
                          )}
                        </Button>
                        <Button
                          className="flex-1 min-w-[140px] h-12 rounded-xl shadow-md border-primary/20 hover:bg-primary/5"
                          variant="outline"
                          disabled={adding}
                          onClick={() => handleAdd("wish_list")}
                        >
                          {adding ? (
                            t("successCard.adding")
                          ) : (
                            <>
                              <BookmarkPlus className="w-4 h-4 mr-2" strokeWidth={2.5} />
                              {t("successCard.addToWishlist")}
                            </>
                          )}
                        </Button>
                      </>
                    )}

                    <Button
                      variant="outline"
                      className="flex-1 min-w-[140px] h-12 rounded-xl"
                      onClick={onScanAnother ?? onDismiss}
                      aria-label={t("successCard.scanAnother")}
                    >
                      {t("successCard.scanAnother")}
                    </Button>
                  </>
                )}

                <div className="w-full flex justify-center">
                  <Button
                    variant="ghost"
                    className="w-full sm:w-auto h-12 rounded-xl text-muted-foreground hover:text-foreground"
                    onClick={() => onShowManualForm?.(identifier || rawIdentifier)}
                  >
                    {t("successCard.wrongItemEnterManually")}
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
