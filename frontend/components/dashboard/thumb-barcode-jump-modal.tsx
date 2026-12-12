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

import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, MapPin, ScanBarcode, Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { apiClient } from "@/lib/api/client";
import { findOfflineDuplicate } from "@/lib/capacitor/offline-cache";
import type { ApiResponse } from "@/types/frbr";

export interface BarcodeJumpItemSummary {
  id: number;
  manifestation_id: number;
  title?: string | null;
  physical_location?: string | null;
  status?: string | null;
  local_barcode?: string | null;
}

export interface BarcodeJumpResult {
  found: boolean;
  barcode: string;
  item_id: number | null;
  manifestation_id: number | null;
  route: string | null;
  owned_count: number;
  items: BarcodeJumpItemSummary[];
}

export interface ThumbBarcodeJumpModalProps {
  open: boolean;
  isFederationHead?: boolean;
  onClose: () => void;
  onNavigate: (url: string) => void;
}

/**
 * Lightweight mobile camera + manual barcode jump dialog launched from the
 * bottom-bar thumb search popup (`C174`). Resolves barcodes via
 * `GET /api/items/by-barcode/<barcode>` with `findOfflineDuplicate` fallback.
 */
export function ThumbBarcodeJumpModal({
  open,
  isFederationHead = false,
  onClose,
  onNavigate,
}: ThumbBarcodeJumpModalProps) {
  const t = useTranslations("Navbar");
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number | null>(null);
  const activeRef = useRef(false);

  const [manualBarcode, setManualBarcode] = useState("");
  const [isResolving, setIsResolving] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [multiCopies, setMultiCopies] = useState<{ barcode: string; items: BarcodeJumpItemSummary[] } | null>(null);
  const [notFoundBarcode, setNotFoundBarcode] = useState<string | null>(null);

  const stopCamera = useCallback(() => {
    activeRef.current = false;
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  const resolveBarcode = useCallback(
    async (rawCode: string) => {
      const clean = rawCode.trim();
      if (!clean || isResolving) return;

      stopCamera();
      setIsResolving(true);
      setMultiCopies(null);
      setNotFoundBarcode(null);

      try {
        const res = await apiClient.get<ApiResponse<BarcodeJumpResult>>(
          `/items/by-barcode/${encodeURIComponent(clean)}`
        );
        const payload = res.data?.data;
        if (payload?.found) {
          if (payload.items && payload.items.length > 1) {
            setMultiCopies({ barcode: clean, items: payload.items });
            return;
          }
          if (payload.route) {
            onClose();
            onNavigate(payload.route);
            return;
          }
        }
        setNotFoundBarcode(clean);
      } catch {
        const offlineMatch = await findOfflineDuplicate(clean);
        if (offlineMatch) {
          onClose();
          if (offlineMatch.matchType === "collection" && "id" in offlineMatch.item && offlineMatch.item.id) {
            onNavigate(`/item/${offlineMatch.item.id}`);
          } else {
            onNavigate(`/collection?q=${encodeURIComponent(clean)}`);
          }
          return;
        }
        toast.info(t("barcodeNotFound"));
        setNotFoundBarcode(clean);
      } finally {
        setIsResolving(false);
      }
    },
    [isResolving, onClose, onNavigate, stopCamera, t]
  );

  useEffect(() => {
    if (!open) {
      stopCamera();
      return;
    }

    let cancelled = false;
    activeRef.current = true;

    /** Start the mobile rear camera and decode barcodes from video frames. */
    async function startCamera() {
      if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
        setCameraError(t("barcodeCameraUnavailable"));
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" } },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach(track => track.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play().catch(() => undefined);
        }

        const { BrowserMultiFormatReader } = await import("@zxing/browser");
        const { BarcodeFormat, DecodeHintType } = await import("@zxing/library");
        const hints = new Map<number, unknown>();
        hints.set(DecodeHintType.POSSIBLE_FORMATS, [
          BarcodeFormat.EAN_13,
          BarcodeFormat.EAN_8,
          BarcodeFormat.UPC_A,
          BarcodeFormat.UPC_E,
          BarcodeFormat.CODE_128,
        ]);
        const reader = new BrowserMultiFormatReader(hints);
        const canvas = document.createElement("canvas");
        const ctx = canvas.getContext("2d");
        let lastDecodeAt = 0;

        const tick = () => {
          if (cancelled || !activeRef.current || !videoRef.current || !ctx) return;
          const now = typeof performance !== "undefined" ? performance.now() : Date.now();
          const video = videoRef.current;
          if (now - lastDecodeAt >= 100 && video.videoWidth > 0 && video.videoHeight > 0) {
            lastDecodeAt = now;
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            try {
              const decoded = reader.decodeFromCanvas(canvas);
              const text = decoded?.getText();
              if (text) {
                void resolveBarcode(text);
                return;
              }
            } catch {
              // No barcode in this frame
            }
          }
          rafRef.current = requestAnimationFrame(tick);
        };
        rafRef.current = requestAnimationFrame(tick);
      } catch {
        if (!cancelled) {
          setCameraError(t("barcodeCameraUnavailable"));
        }
      }
    }

    void startCamera();

    return () => {
      cancelled = true;
      stopCamera();
    };
  }, [open, resolveBarcode, stopCamera, t]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        stopCamera();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose, stopCamera]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t("barcodeScan")}
      data-testid="thumb-barcode-modal"
      className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/70 p-3 sm:hidden"
    >
      <div className="w-full max-w-md rounded-2xl border bg-card p-4 text-card-foreground shadow-2xl space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 font-semibold text-sm">
            <ScanBarcode className="h-4 w-4 text-accent" />
            <span>{t("barcodeScan")}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              stopCamera();
              onClose();
            }}
            aria-label="Close barcode scanner"
            className="rounded-lg p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {!multiCopies && !notFoundBarcode && (
          <div className="relative overflow-hidden rounded-xl bg-black aspect-video flex items-center justify-center">
            <video ref={videoRef} playsInline muted autoPlay className="h-full w-full object-cover" />
            {cameraError && (
              <p className="absolute inset-0 flex items-center justify-center bg-black/80 px-4 text-center text-xs text-white/80">
                {cameraError}
              </p>
            )}
            {isResolving && (
              <div className="absolute inset-0 flex items-center justify-center bg-black/60">
                <Loader2 className="h-6 w-6 animate-spin text-accent" />
              </div>
            )}
          </div>
        )}

        {multiCopies && (
          <div className="space-y-2" data-testid="thumb-barcode-multi-copy-picker">
            <p className="text-xs text-muted-foreground">{t("barcodeMultipleCopies")}</p>
            <div className="max-h-48 overflow-y-auto space-y-1.5">
              {multiCopies.items.map(item => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onClose();
                    onNavigate(`/item/${item.id}`);
                  }}
                  className="flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left text-xs hover:bg-muted"
                >
                  <span className="font-medium truncate">{item.title || `#${item.id}`}</span>
                  {item.physical_location && (
                    <span className="ml-2 inline-flex items-center gap-1 text-muted-foreground shrink-0">
                      <MapPin className="h-3 w-3" />
                      {item.physical_location}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="w-full"
              onClick={() => {
                onClose();
                onNavigate(`/collection?q=${encodeURIComponent(multiCopies.barcode)}`);
              }}
            >
              {t("barcodeViewAllCopies")}
            </Button>
          </div>
        )}

        {notFoundBarcode && (
          <div
            className="rounded-xl border border-dashed p-3 text-center space-y-2"
            data-testid="thumb-barcode-not-found"
          >
            <p className="text-xs text-muted-foreground">{t("barcodeNotFound")}</p>
            {!isFederationHead && (
              <Button
                type="button"
                size="sm"
                className="w-full"
                onClick={() => {
                  onClose();
                  onNavigate(`/scan?q=${encodeURIComponent(notFoundBarcode)}`);
                }}
              >
                {t("barcodeAddOnScan")}
              </Button>
            )}
          </div>
        )}

        <form
          onSubmit={e => {
            e.preventDefault();
            void resolveBarcode(manualBarcode);
          }}
          className="flex items-center gap-2"
        >
          <input
            type="text"
            value={manualBarcode}
            onChange={e => setManualBarcode(e.target.value)}
            placeholder={t("barcodeManualPlaceholder")}
            data-testid="thumb-barcode-manual-input"
            className="h-9 flex-1 rounded-xl border border-input bg-background px-3 text-xs text-foreground placeholder-muted-foreground outline-none focus:border-accent"
          />
          <Button type="submit" size="sm" disabled={!manualBarcode.trim() || isResolving}>
            <Search className="h-3.5 w-3.5 mr-1" />
            {t("search")}
          </Button>
        </form>
      </div>
    </div>
  );
}
