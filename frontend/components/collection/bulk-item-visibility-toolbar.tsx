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

import { useEffect, useRef, useState } from "react";
import { Eye, EyeOff, Home, Users, X, Loader2, ChevronDown, MapPin } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { bulkSetItemsHousehold, getHouseholds } from "@/lib/api/households";

type TargetVisibility = "public" | "friends_only" | "private";

interface BulkItemVisibilityToolbarProps {
  /** IDs of currently selected physical items owned by the user. */
  selectedItemIds: number[];
  /** Clear all selected items. */
  onClearSelection: () => void;
  /** Callback invoked after bulk visibility mutation succeeds. */
  onSuccess?: () => void;
}

/**
 * Floating action bar for bulk-updating visibility across selected owned physical items.
 *
 * @param props - Component properties.
 * @returns Floating toolbar element or null when nothing is selected.
 */
export function BulkItemVisibilityToolbar({
  selectedItemIds,
  onClearSelection,
  onSuccess,
}: BulkItemVisibilityToolbarProps) {
  const t = useTranslations("CollectionFilters");
  const queryClient = useQueryClient();
  const [isUpdating, setIsUpdating] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [locationOpen, setLocationOpen] = useState(false);
  const [householdOpen, setHouseholdOpen] = useState(false);
  const [locationInput, setLocationInput] = useState("");
  const menuContainerRef = useRef<HTMLDivElement>(null);

  const { data: userHouseholds = [] } = useQuery({
    queryKey: ["households", "scope-selector"],
    queryFn: getHouseholds,
    enabled: selectedItemIds.length > 0,
    staleTime: 30_000,
  });

  useEffect(() => {
    if (!dropdownOpen && !locationOpen && !householdOpen) return;

    const handleOutsideMouseDown = (event: Event) => {
      if (menuContainerRef.current && !menuContainerRef.current.contains(event.target as Node)) {
        setDropdownOpen(false);
        setLocationOpen(false);
        setHouseholdOpen(false);
      }
    };

    const handleEscapeKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setDropdownOpen(false);
        setLocationOpen(false);
        setHouseholdOpen(false);
      }
    };

    document.addEventListener("pointerdown", handleOutsideMouseDown);
    document.addEventListener("mousedown", handleOutsideMouseDown);
    document.addEventListener("keydown", handleEscapeKey);
    return () => {
      document.removeEventListener("pointerdown", handleOutsideMouseDown);
      document.removeEventListener("mousedown", handleOutsideMouseDown);
      document.removeEventListener("keydown", handleEscapeKey);
    };
  }, [dropdownOpen, locationOpen, householdOpen]);

  if (selectedItemIds.length === 0) return null;

  const options: Array<{ value: TargetVisibility; label: string; Icon: typeof Eye }> = [
    { value: "public", label: t("visibilityPublic"), Icon: Eye },
    { value: "friends_only", label: t("visibilityFriendsOnly"), Icon: Users },
    { value: "private", label: t("visibilityPrivate"), Icon: EyeOff },
  ];

  const handleApply = async (visibility: TargetVisibility) => {
    setDropdownOpen(false);
    setIsUpdating(true);
    try {
      await apiClient.patch("/items/bulk-visibility", {
        item_ids: selectedItemIds,
        visibility,
      });
      toast.success(t("bulkVisibilitySuccess", { count: selectedItemIds.length }));
      queryClient.invalidateQueries({ queryKey: ["items"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["facetStats"] });
      onSuccess?.();
    } catch {
      toast.error(t("bulkVisibilityError"));
    } finally {
      setIsUpdating(false);
    }
  };

  const handleApplyLocation = async (nextLoc: string | null) => {
    setLocationOpen(false);
    setIsUpdating(true);
    try {
      await apiClient.patch("/items/bulk-location", {
        item_ids: selectedItemIds,
        physical_location: nextLoc,
      });
      toast.success(t("bulkLocationSuccess", { count: selectedItemIds.length }));
      setLocationInput("");
      queryClient.invalidateQueries({ queryKey: ["items"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["facetStats"] });
      onSuccess?.();
    } catch {
      toast.error(t("bulkLocationError"));
    } finally {
      setIsUpdating(false);
    }
  };

  const handleApplyHousehold = async (householdId: number | null) => {
    setHouseholdOpen(false);
    setIsUpdating(true);
    try {
      await bulkSetItemsHousehold(selectedItemIds, householdId);
      toast.success(t("bulkHouseholdSuccess", { count: selectedItemIds.length }));
      queryClient.invalidateQueries({ queryKey: ["items"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      queryClient.invalidateQueries({ queryKey: ["facetStats"] });
      queryClient.invalidateQueries({ queryKey: ["households"] });
      onSuccess?.();
    } catch {
      toast.error(t("bulkHouseholdError"));
    } finally {
      setIsUpdating(false);
    }
  };

  return (
    <div
      ref={menuContainerRef}
      data-testid="bulk-item-visibility-toolbar"
      className="fixed bottom-3 sm:bottom-4 left-1/2 -translate-x-1/2 z-50 w-[calc(100vw-1rem)] max-w-lg sm:w-auto sm:max-w-[95vw] flex flex-wrap sm:flex-nowrap items-center justify-between sm:justify-start gap-2 sm:gap-3 rounded-2xl border border-border bg-card/95 backdrop-blur-md px-3 py-2.5 sm:px-4 shadow-2xl animate-in fade-in slide-in-from-bottom-4 duration-200"
    >
      <div className="order-1 flex items-center gap-2 text-sm font-semibold text-foreground whitespace-nowrap">
        <span className="inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-primary px-2 text-xs font-bold text-primary-foreground">
          {selectedItemIds.length}
        </span>
        <span>{t("bulkVisibilitySelected", { count: selectedItemIds.length })}</span>
      </div>

      <div className="hidden sm:block sm:order-2 h-5 w-px bg-border" />

      <div className="order-3 sm:order-3 w-full sm:w-auto flex flex-wrap sm:flex-nowrap items-center gap-1.5 sm:gap-2">
        <div className="sm:relative">
          <button
            type="button"
            disabled={isUpdating}
            onClick={() => {
              setLocationOpen(false);
              setHouseholdOpen(false);
              setDropdownOpen(prev => !prev);
            }}
            data-testid="bulk-visibility-trigger"
            className="inline-flex items-center gap-1.5 sm:gap-2 rounded-lg bg-primary px-2.5 sm:px-3.5 py-1.5 text-xs font-semibold text-primary-foreground shadow-sm hover:bg-primary/90 disabled:opacity-60 transition-colors cursor-pointer whitespace-nowrap"
          >
            {isUpdating ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>{t("bulkVisibilityUpdating")}</span>
              </>
            ) : (
              <>
                <Eye className="h-3.5 w-3.5" />
                <span>{t("bulkVisibilityLabel")}</span>
                <ChevronDown className="h-3.5 w-3.5" />
              </>
            )}
          </button>

          {dropdownOpen && !isUpdating && (
            <div
              role="menu"
              data-testid="bulk-visibility-menu"
              className="absolute bottom-full mb-2 left-0 right-0 sm:right-auto sm:w-56 rounded-xl border border-border bg-card p-1 shadow-xl z-50"
            >
              {options.map(({ value, label, Icon }) => (
                <button
                  key={value}
                  type="button"
                  role="menuitem"
                  onClick={() => handleApply(value)}
                  className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-foreground hover:bg-accent/10 hover:text-accent transition-colors cursor-pointer"
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{label}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="sm:relative">
          <button
            type="button"
            disabled={isUpdating}
            onClick={() => {
              setDropdownOpen(false);
              setHouseholdOpen(false);
              setLocationOpen(prev => !prev);
            }}
            data-testid="bulk-location-trigger"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 sm:px-3 py-1.5 text-xs font-semibold text-foreground shadow-sm hover:bg-muted disabled:opacity-60 transition-colors cursor-pointer whitespace-nowrap"
          >
            <MapPin className="h-3.5 w-3.5" />
            <span>{t("bulkLocationLabel")}</span>
          </button>

          {locationOpen && !isUpdating && (
            <div
              data-testid="bulk-location-popover"
              className="absolute bottom-full mb-2 left-0 right-0 sm:right-auto sm:w-64 rounded-xl border border-border bg-card p-3 shadow-xl z-50 space-y-2"
            >
              <input
                type="text"
                value={locationInput}
                onChange={e => setLocationInput(e.target.value)}
                placeholder={t("bulkLocationPlaceholder")}
                className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-xs"
              />
              <div className="flex items-center justify-end gap-1.5">
                <button
                  type="button"
                  onClick={() => handleApplyLocation(null)}
                  className="rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted"
                >
                  {t("bulkLocationClear")}
                </button>
                <button
                  type="button"
                  disabled={!locationInput.trim()}
                  onClick={() => handleApplyLocation(locationInput.trim())}
                  className="rounded-md bg-primary px-2.5 py-1 text-xs font-semibold text-primary-foreground disabled:opacity-50"
                >
                  {t("bulkLocationApply")}
                </button>
              </div>
            </div>
          )}
        </div>

        {userHouseholds.length > 0 && (
          <div className="sm:relative">
            <button
              type="button"
              disabled={isUpdating}
              onClick={() => {
                setDropdownOpen(false);
                setLocationOpen(false);
                setHouseholdOpen(prev => !prev);
              }}
              data-testid="bulk-household-trigger"
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-2.5 sm:px-3 py-1.5 text-xs font-semibold text-foreground shadow-sm hover:bg-muted disabled:opacity-60 transition-colors cursor-pointer whitespace-nowrap"
            >
              <Home className="h-3.5 w-3.5" />
              <span>{t("bulkHouseholdLabel")}</span>
              <ChevronDown className="h-3.5 w-3.5" />
            </button>

            {householdOpen && !isUpdating && (
              <div
                role="menu"
                data-testid="bulk-household-menu"
                className="absolute bottom-full mb-2 left-0 right-0 sm:right-auto sm:w-60 rounded-xl border border-border bg-card p-1 shadow-xl z-50"
              >
                {userHouseholds.map(hh => (
                  <button
                    key={hh.id}
                    type="button"
                    role="menuitem"
                    onClick={() => void handleApplyHousehold(hh.id)}
                    className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-foreground hover:bg-accent/10 hover:text-accent transition-colors cursor-pointer"
                  >
                    <Home className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{hh.name}</span>
                  </button>
                ))}
                <div className="my-1 h-px bg-border" />
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void handleApplyHousehold(null)}
                  className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors cursor-pointer"
                >
                  <X className="h-3.5 w-3.5 shrink-0" />
                  <span>{t("bulkHouseholdClear")}</span>
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      <button
        type="button"
        disabled={isUpdating}
        onClick={onClearSelection}
        aria-label={t("bulkVisibilityClear")}
        className="order-2 sm:order-4 shrink-0 inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-muted-foreground hover:text-foreground hover:bg-muted transition-colors cursor-pointer"
      >
        <X className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">{t("bulkVisibilityClear")}</span>
      </button>
    </div>
  );
}
