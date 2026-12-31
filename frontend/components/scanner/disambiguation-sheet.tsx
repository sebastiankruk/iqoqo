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

import Image from "next/image";
import { X, ChevronRight, Disc, BookOpen, Film, Gamepad2, Boxes, Puzzle, Newspaper, Headphones } from "lucide-react";
import { useTranslations } from "next-intl";
import type { IsbnMeta } from "@/types/frbr";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { isAudioMedia } from "@/lib/utils";
import { MEDIA_REGISTRY, getMediaMetadata } from "@/lib/media";

const LEGO_DISAMBIG_ALIASES = new Set([
  "lego",
  "standard_set",
  "ucs_collector_set",
  "technic_set",
  "minifigure_series",
  "polybag",
  "modular_building",
  "unknown_lego",
  "construction_set",
  "brick_set",
  "brick",
]);

interface DisambiguationSheetProps {
  candidates: IsbnMeta[];
  onSelect: (choice: IsbnMeta) => void;
  onDismiss: () => void;
}

/**
 * DisambiguationSheet component shown when multiple potential matches are found.
 *
 * @param props - Component props
 * @param props.candidates - List of metadata candidates to choose from
 * @param props.onSelect - Function to call when a candidate is selected
 * @param props.onDismiss - Function to call when the sheet is dismissed
 * @returns {JSX.Element} The component
 */
export function DisambiguationSheet({ candidates, onSelect, onDismiss }: DisambiguationSheetProps) {
  const t = useTranslations("scanner");

  return (
    <div className="absolute inset-x-0 bottom-0 z-40 animate-[slide-up_0.4s_cubic-bezier(0.16,1,0.3,1)_forwards] p-4 sm:p-6 lg:p-8">
      <Card className="w-full max-w-xl mx-auto overflow-hidden shadow-2xl border-primary/30 bg-card/95 backdrop-blur-md">
        <div className="flex items-center justify-between border-b border-border bg-muted/50 px-6 py-4">
          <h2 className="text-lg font-bold font-serif text-foreground">{t("disambiguation.title")}</h2>
          <Button
            variant="ghost"
            size="icon"
            onClick={onDismiss}
            className="rounded-full"
            aria-label={t("disambiguation.closeAria")}
          >
            <X className="h-5 w-5" />
          </Button>
        </div>

        <CardContent className="p-0 max-h-[60vh] overflow-y-auto">
          <div className="divide-y divide-border">
            {candidates.map((cand, idx) => {
              const rawFormat = (cand.format || cand.Format || "book").toLowerCase();
              const isLego =
                cand.category === "lego" ||
                LEGO_DISAMBIG_ALIASES.has(rawFormat) ||
                getMediaMetadata(rawFormat).apiCategory === "lego";
              const isAudio = isAudioMedia(rawFormat);
              const isVideo = ["video", "dvd", "bluray", "4k_uhd", "movie"].includes(rawFormat);
              const isGame = ["boardgame", "board_game", "game"].includes(rawFormat);
              const isPuzzle =
                ["puzzle", "jigsaw", "jigsaw_puzzle", "mechanical_puzzle", "unknown_puzzle"].includes(rawFormat) ||
                getMediaMetadata(rawFormat).apiCategory === "puzzle";
              const isMagazine = rawFormat === "magazine";
              const isAudiobook = rawFormat === "audiobook" || getMediaMetadata(rawFormat).apiCategory === "audiobook";

              const regMeta = MEDIA_REGISTRY[rawFormat as keyof typeof MEDIA_REGISTRY];
              const formatLabel = isLego
                ? rawFormat === "lego" || rawFormat === "standard_set"
                  ? "LEGO Set"
                  : `LEGO ${regMeta?.label || "Set"}`
                : isPuzzle
                  ? regMeta?.label || "Puzzle"
                  : regMeta?.label || rawFormat;

              const title = cand.title || cand.Title || "Unknown Title";
              const author = (cand.authors || cand.Authors || [cand.author])[0] || "Unknown";
              const coverUrl = cand.cover_url || "/file.svg";

              return (
                <button
                  key={cand.manifestation_id || idx}
                  onClick={() => onSelect(cand)}
                  className="w-full flex items-center gap-4 p-4 text-left hover:bg-accent transition-colors group"
                >
                  <div
                    className={`relative h-16 w-12 shrink-0 rounded bg-muted overflow-hidden ${isAudio || isAudiobook || isLego ? "aspect-square h-12 w-12" : "aspect-[2/3]"}`}
                  >
                    {coverUrl && coverUrl !== "/file.svg" ? (
                      <Image
                        src={
                          coverUrl.startsWith("/static")
                            ? `${process.env.NEXT_PUBLIC_API_URL || ""}${coverUrl}`
                            : coverUrl
                        }
                        alt={title}
                        fill
                        className="object-cover"
                        unoptimized
                      />
                    ) : (
                      <div className="flex h-full items-center justify-center text-muted-foreground/30">
                        {isAudio ? (
                          <Disc className="h-6 w-6" />
                        ) : isVideo ? (
                          <Film className="h-6 w-6" />
                        ) : isGame ? (
                          <Gamepad2 className="h-6 w-6" />
                        ) : isLego ? (
                          <Boxes className="h-6 w-6" />
                        ) : isPuzzle ? (
                          <Puzzle className="h-6 w-6" />
                        ) : isMagazine ? (
                          <Newspaper className="h-6 w-6" />
                        ) : isAudiobook ? (
                          <Headphones className="h-6 w-6" />
                        ) : (
                          <BookOpen className="h-6 w-6" />
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <Badge variant="outline" className="text-[10px] h-4 uppercase px-1">
                        {formatLabel}
                      </Badge>
                      {cand.already_in_collection && (
                        <Badge
                          variant="secondary"
                          className="text-[10px] h-4 bg-green-500/10 text-green-600 dark:text-green-400 border-none px-1"
                        >
                          {t("disambiguation.inCollection")}
                        </Badge>
                      )}
                    </div>
                    <h4 className="font-bold text-foreground truncate">{title}</h4>
                    <p className="text-xs text-muted-foreground truncate">{author}</p>
                  </div>

                  <ChevronRight className="h-5 w-5 text-muted-foreground group-hover:text-primary transition-colors" />
                </button>
              );
            })}
          </div>
        </CardContent>

        <div className="bg-muted/30 p-4 border-t border-border">
          <p className="text-[10px] text-center text-muted-foreground">{t("disambiguation.footerHint")}</p>
        </div>
      </Card>
    </div>
  );
}
