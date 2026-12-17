"use client";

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

import * as React from "react";
import { BookOpen, Clock } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import type { Item } from "@/types/frbr";
import { useLogMyItemReadingSession, useMyItemReading, useUpdateMyItemReading } from "@/lib/api/hooks";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

interface PersonalReadingCardProps {
  item: Item;
}

const READING_STATUS_OPTIONS = ["want_to_read", "reading", "read", "dnf", "on_hold"] as const;

/**
 * Isolated per-member reading progress & session logger for shared Household items (C190).
 *
 * Reads/writes strictly to `/api/items/<id>/my-reading*` without mutating the copy owner's
 * `Item.status` or sessions.
 *
 * @param props - Component props containing the shared Item
 * @returns {JSX.Element} Personal reading card
 */
export function PersonalReadingCard({ item }: PersonalReadingCardProps) {
  const t = useTranslations("ItemDetail.myReading");
  const tDuration = useTranslations("ItemDetail.readingDuration");

  const { data: liveSummary } = useMyItemReading(item.id, item.id > 0);
  const updateStatus = useUpdateMyItemReading(item.id);
  const logSession = useLogMyItemReadingSession(item.id);

  const summary = liveSummary ?? item.my_reading_summary;
  const activeStatus = String(summary?.status || "want_to_read");
  const totalMinutes = summary?.total_minutes ?? 0;
  const sessionsCount = summary?.sessions_count ?? 0;

  const [isOpen, setIsOpen] = React.useState(false);
  const [durationMinutes, setDurationMinutes] = React.useState("30");
  const [pagesRead, setPagesRead] = React.useState("");
  const [note, setNote] = React.useState("");

  const handleStatusChange = (nextStatus: string) => {
    updateStatus.mutate(nextStatus, {
      onSuccess: () => toast.success(t("statusUpdatedToast")),
      onError: () => toast.error(t("updateErrorToast")),
    });
  };

  const handleQuickLog = (minutes: number) => {
    logSession.mutate(
      { duration_minutes: minutes },
      {
        onSuccess: () => {
          toast.success(t("sessionLoggedToast"));
          setIsOpen(false);
        },
        onError: () => toast.error(t("updateErrorToast")),
      }
    );
  };

  const handleCustomSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsedMinutes = parseInt(durationMinutes, 10);
    if (isNaN(parsedMinutes) || parsedMinutes < 1 || parsedMinutes > 1440) {
      return;
    }
    const parsedPages = pagesRead.trim() ? parseInt(pagesRead, 10) : undefined;
    logSession.mutate(
      {
        duration_minutes: parsedMinutes,
        pages_read: parsedPages && !isNaN(parsedPages) && parsedPages > 0 ? parsedPages : undefined,
        note: note.trim() ? note.trim() : undefined,
      },
      {
        onSuccess: () => {
          toast.success(t("sessionLoggedToast"));
          setPagesRead("");
          setNote("");
          setIsOpen(false);
        },
        onError: () => toast.error(t("updateErrorToast")),
      }
    );
  };

  return (
    <div
      data-testid="personal-reading-card"
      className="w-full rounded-lg border bg-card p-3.5 text-card-foreground shadow-sm space-y-3"
    >
      <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
        <BookOpen className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
        <span>{t("title")}</span>
      </div>

      <div className="space-y-1">
        <label htmlFor={`my-reading-status-${item.id}`} className="text-[11px] text-muted-foreground block">
          {t("statusLabel")}
        </label>
        <select
          id={`my-reading-status-${item.id}`}
          data-testid="my-reading-status-select"
          value={activeStatus}
          disabled={updateStatus.isPending}
          onChange={e => handleStatusChange(e.target.value)}
          className="h-8 w-full rounded-md border border-input bg-background px-2 text-xs font-medium text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
        >
          {READING_STATUS_OPTIONS.map(opt => (
            <option key={opt} value={opt}>
              {t(`statuses.${opt}`)}
            </option>
          ))}
        </select>
      </div>

      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>{t("summary", { minutes: totalMinutes, count: sessionsCount })}</span>
      </div>

      <Button
        type="button"
        variant="outline"
        size="sm"
        className="w-full"
        data-testid="my-reading-log-button"
        onClick={() => setIsOpen(true)}
      >
        {t("logSessionButton")}
      </Button>

      <Dialog open={isOpen} onOpenChange={setIsOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("dialogTitle")}</DialogTitle>
            <DialogDescription>{t("dialogDescription")}</DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-2">
            <div>
              <p className="text-xs font-medium text-muted-foreground mb-2">{tDuration("quickPresets")}</p>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={logSession.isPending}
                  onClick={() => handleQuickLog(15)}
                >
                  +15m
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={logSession.isPending}
                  onClick={() => handleQuickLog(30)}
                >
                  +30m
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={logSession.isPending}
                  onClick={() => handleQuickLog(60)}
                >
                  +1h
                </Button>
              </div>
            </div>

            <form onSubmit={handleCustomSubmit} className="space-y-3">
              <div className="space-y-1">
                <label htmlFor="my-reading-minutes" className="text-sm font-medium leading-none">
                  {tDuration("durationLabel")}
                </label>
                <input
                  id="my-reading-minutes"
                  type="number"
                  min={1}
                  max={1440}
                  required
                  className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  value={durationMinutes}
                  onChange={e => setDurationMinutes(e.target.value)}
                />
              </div>
              <div className="space-y-1">
                <label htmlFor="my-reading-pages" className="text-sm font-medium leading-none">
                  {tDuration("pagesLabel")}
                </label>
                <input
                  id="my-reading-pages"
                  type="number"
                  min={1}
                  max={5000}
                  className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  value={pagesRead}
                  onChange={e => setPagesRead(e.target.value)}
                />
              </div>
              <div className="space-y-1">
                <label htmlFor="my-reading-note" className="text-sm font-medium leading-none">
                  {tDuration("noteLabel")}
                </label>
                <input
                  id="my-reading-note"
                  type="text"
                  maxLength={280}
                  className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                  value={note}
                  onChange={e => setNote(e.target.value)}
                />
              </div>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => setIsOpen(false)}>
                  {tDuration("cancel")}
                </Button>
                <Button type="submit" disabled={logSession.isPending}>
                  {logSession.isPending ? tDuration("saving") : tDuration("submit")}
                </Button>
              </DialogFooter>
            </form>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
