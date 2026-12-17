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

import { Fragment, useState, useMemo, useCallback, Suspense, useEffect, useRef } from "react";
import {
  SlidersHorizontal,
  Search,
  Library as LibraryIcon,
  BookOpen,
  Layers,
  Type,
  Home,
  User,
  Users,
  Loader2,
} from "lucide-react";
import { useSearchParams, useRouter, usePathname } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { SidebarFilters } from "@/components/collection/sidebar-filters";
import type { ActiveFilter } from "@/components/collection/filter-bar";
import { FilterBar, chipLabel } from "@/components/collection/filter-bar";
import { buildCollectionUrl, parseCollectionUrl, parseCollectionUrlScalars } from "@/lib/collection-url";
import { CollectionGrid } from "@/components/collection/collection-grid";
import { MobileFilterDrawer } from "@/components/collection/mobile-filter-drawer";
import { ShareCollectionDialog } from "@/components/collection/share-collection-dialog";
import { BulkAddToolbar } from "@/components/collection/bulk-add-toolbar";
import { WorkRollupBadge } from "@/components/work/work-rollup-badge";
import { BulkItemVisibilityToolbar } from "@/components/collection/bulk-item-visibility-toolbar";
import {
  useInfiniteItems,
  useInfiniteManifestations,
  useProfile,
  useInfiniteWorksShelf,
  useInfiniteExpressionsShelf,
  useFacetStats,
} from "@/lib/api/hooks";
import { useWishlist } from "@/lib/api/wishlist";
import { getFriendsList } from "@/lib/api/friends";
import { getHouseholds } from "@/lib/api/households";
import type { Item, CatalogEntry } from "@/types/frbr";
import { WishlistCard } from "@/components/collection/wishlist-card";
import { PermissionName } from "@/lib/permissions";
import { Footer } from "@/components/dashboard/footer";
import { RoadmapView } from "@/components/collection/roadmap-view";
import { useTranslations } from "next-intl";
import { buildCollectionJsonLd } from "@/lib/schema-org";
import { JsonLdScript } from "@/components/json-ld-script";
import {
  saveCollectionSnapshot,
  saveWishlistSnapshot,
  getCachedCollectionSnapshot,
  type OfflineCollectionSnapshot,
} from "@/lib/capacitor/offline-cache";
import { WifiOff } from "lucide-react";

/**
 * A trigger component that uses IntersectionObserver to fetch more items when scrolled into view.
 *
 * @param props - Component props.
 * @param props.hasMore - Whether there are more items to load.
 * @param props.isLoadingMore - Whether items are currently being loaded.
 * @param props.onLoadMore - Callback fired when the trigger is intersected.
 * @returns Trigger component or null if no more items.
 */
function LoadMoreTrigger({
  hasMore,
  isLoadingMore,
  onLoadMore,
}: {
  hasMore: boolean;
  isLoadingMore: boolean;
  onLoadMore: () => void;
}) {
  const loadMoreRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const observer = new IntersectionObserver(
      entries => {
        if (entries[0].isIntersecting && hasMore && !isLoadingMore && onLoadMore) {
          onLoadMore();
        }
      },
      { rootMargin: "200px" }
    );
    if (loadMoreRef.current) observer.observe(loadMoreRef.current);
    return () => observer.disconnect();
  }, [hasMore, isLoadingMore, onLoadMore]);

  if (!hasMore) return null;
  return (
    <div ref={loadMoreRef} className="flex justify-center py-6 w-full col-span-full">
      {isLoadingMore ? <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /> : <div className="h-6" />}
    </div>
  );
}

/**
 * Collection browser page with filtering, sorting and pagination.
 *
 * @returns {JSX.Element} The collection page component
 */
function CollectionContent() {
  const t = useTranslations("Collection");
  const searchParams = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  // Read initial state from the URL in one place (lib/collection-url.ts), which
  // the tests exercise directly rather than re-implementing.
  const urlSearch = searchParams?.toString() ?? "";
  const initialFilters = useMemo(() => parseCollectionUrl(urlSearch), [urlSearch]);
  const {
    sortBy: initialSort,
    viewMode: parsedViewMode,
    appliedQuery: initialQuery,
    missingCoverOnly: initialMissingCover,
    missingIdOnly: initialMissingId,
    ownerUsername: selectedFriendUsername,
    householdId: selectedHouseholdId,
  } = useMemo(() => parseCollectionUrlScalars(urlSearch), [urlSearch]);

  const initialViewMode = parsedViewMode as "items" | "manifestations" | "works" | "expressions" | "roadmap";

  const rawScope = searchParams?.get("scope");
  const currentScope: "personal" | "friends" | "household" | "global" =
    rawScope === "global" || rawScope === "all"
      ? "global"
      : rawScope === "friends"
        ? "friends"
        : rawScope === "household"
          ? "household"
          : "personal";

  const [viewMode, setViewMode] = useState<"items" | "manifestations" | "works" | "expressions" | "roadmap">(
    initialViewMode
  );
  const [activeFilters, setActiveFilters] = useState<ActiveFilter[]>(initialFilters);
  const [sortBy, setSortBy] = useState(initialSort);
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false);
  /** Manifestations selected for bulk-add (id → CatalogEntry) in Global Library view. */
  const [selectedManifestations, setSelectedManifestations] = useState<Map<number, CatalogEntry>>(new Map());
  /** Owned physical item IDs selected for bulk visibility updates in My Items view. */
  const [selectedItemIds, setSelectedItemIds] = useState<Set<number>>(new Set());

  const [searchQuery, setSearchQuery] = useState(initialQuery);
  const [appliedQuery, setAppliedQuery] = useState(initialQuery);
  const [missingCoverOnly, setMissingCoverOnly] = useState(initialMissingCover);
  const [missingIdOnly, setMissingIdOnly] = useState(initialMissingId);

  // Keep search queries in sync if URL changes externally (e.g. from Navbar)
  const [lastUrlQuery, setLastUrlQuery] = useState(initialQuery);
  if (initialQuery !== lastUrlQuery) {
    setLastUrlQuery(initialQuery);
    setSearchQuery(initialQuery);
    setAppliedQuery(initialQuery);
  }

  // Sync viewMode when searchParams becomes available after Suspense hydration
  const [lastUrlViewMode, setLastUrlViewMode] = useState(initialViewMode);
  if (initialViewMode !== lastUrlViewMode) {
    setLastUrlViewMode(initialViewMode);
    setViewMode(initialViewMode);
  }

  // Sync filters when searchParams becomes available after Suspense hydration
  const initialFilterKey = JSON.stringify(initialFilters);
  const [lastFilterKey, setLastFilterKey] = useState(initialFilterKey);
  if (initialFilterKey !== lastFilterKey) {
    setLastFilterKey(initialFilterKey);
    setActiveFilters(initialFilters);
  }

  const limit = 20;

  const { data: profile, isLoading: isProfileLoading } = useProfile();
  const isLoggedIn = !!profile;
  const isCurator = isLoggedIn && !!profile?.permissions?.includes(PermissionName.WRITE_METADATA);

  const { data: friendsListData } = useQuery({
    queryKey: ["friends", "scope-selector"],
    queryFn: getFriendsList,
    enabled: isLoggedIn && currentScope === "friends",
    staleTime: 30_000,
  });
  const acceptedLocalFriends = useMemo(
    () => (friendsListData?.accepted ?? []).filter(f => !f.is_federated && Boolean(f.username)),
    [friendsListData]
  );

  const { data: userHouseholds = [] } = useQuery({
    queryKey: ["households", "scope-selector"],
    queryFn: getHouseholds,
    enabled: isLoggedIn && currentScope === "household",
    staleTime: 30_000,
  });

  const [mounted, setMounted] = useState(false);
  const [isOffline, setIsOffline] = useState(false);
  const [offlineSnapshot, setOfflineSnapshot] = useState<OfflineCollectionSnapshot | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMounted(true);
    if (typeof navigator !== "undefined") {
      setIsOffline(!navigator.onLine);
    }
    // Always load cached snapshot in background so it's ready if connection drops or network fails
    getCachedCollectionSnapshot().then(snapshot => {
      if (snapshot) setOfflineSnapshot(snapshot);
    });

    const handleOnline = () => setIsOffline(false);
    const handleOffline = () => {
      setIsOffline(true);
      getCachedCollectionSnapshot().then(snapshot => {
        if (snapshot) setOfflineSnapshot(snapshot);
      });
    };
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);

    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);
  const showClientContent = mounted && isLoggedIn;
  const showCuratorContent = mounted && isCurator;

  // Track profile state to adjust viewMode dynamically
  const [prevIsLoggedIn, setPrevIsLoggedIn] = useState<boolean | null>(null);
  if (!isProfileLoading && isLoggedIn !== prevIsLoggedIn) {
    setPrevIsLoggedIn(isLoggedIn);
    if (
      !isLoggedIn &&
      (viewMode === "items" || viewMode === "works" || viewMode === "expressions" || viewMode === "roadmap")
    ) {
      setViewMode("manifestations");
    }
  }

  const statusFilters = useMemo(() => {
    const statuses = activeFilters.filter(f => f.type === "status").map(f => f.value);
    // Separate 'borrowed' virtual status from DB statuses
    return statuses.filter(s => s !== "borrowed");
  }, [activeFilters]);

  const isWishlistFilterActive = useMemo(() => statusFilters.includes("wish_list"), [statusFilters]);

  // Fetch wishlist items separately when wish_list filter is active
  const { data: wishlistData } = useWishlist(
    isWishlistFilterActive && viewMode === "items" && isLoggedIn ? { limit: 100 } : undefined,
    isWishlistFilterActive && viewMode === "items" && isLoggedIn
  );

  const isBorrowedFilterActive = useMemo(
    () => activeFilters.some(f => f.type === "status" && f.value === "borrowed"),
    [activeFilters]
  );

  const categoryFilters = useMemo(
    () => activeFilters.filter(f => f.type === "category").map(f => f.value),
    [activeFilters]
  );

  const expressionKindFilters = useMemo(
    () => activeFilters.filter(f => f.type === "expression_kind").map(f => f.value),
    [activeFilters]
  );

  const formatFilters = useMemo(
    () => activeFilters.filter(f => f.type === "format").map(f => f.value),
    [activeFilters]
  );

  const tagFilters = useMemo(() => activeFilters.filter(f => f.type === "tag").map(f => f.value), [activeFilters]);
  const collectionFilters = useMemo(
    () => activeFilters.filter(f => f.type === "collection").map(f => f.value),
    [activeFilters]
  );
  const genreFilters = useMemo(() => activeFilters.filter(f => f.type === "genre").map(f => f.value), [activeFilters]);
  const publisherFilters = useMemo(
    () => activeFilters.filter(f => f.type === "publisher").map(f => f.value),
    [activeFilters]
  );
  const ownershipFilters = useMemo(
    () => activeFilters.filter(f => f.type === "ownership").map(f => f.value),
    [activeFilters]
  );
  const lodAuthorityFilter = useMemo(() => activeFilters.find(f => f.type === "lod_authority")?.value, [activeFilters]);
  const lodStatusFilter = useMemo(() => activeFilters.find(f => f.type === "lod_status")?.value, [activeFilters]);

  // Automatically sync all states robustly back to the URL as they change
  useEffect(() => {
    // `activeFilters` alone is the dependency: the per-type slices below are all
    // derived from it, so listing them re-ran this effect several times per
    // single filter change.
    const qs = buildCollectionUrl({
      sortBy,
      activeFilters,
      appliedQuery,
      viewMode,
      missingCoverOnly,
      missingIdOnly,
      scope: currentScope,
      ownerUsername: currentScope === "friends" ? selectedFriendUsername : undefined,
      householdId: currentScope === "household" ? selectedHouseholdId : undefined,
    });

    // Replace state blocks messy rapid history buildup while keeping deep link persistency active
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [
    sortBy,
    activeFilters,
    appliedQuery,
    viewMode,
    missingCoverOnly,
    missingIdOnly,
    currentScope,
    selectedFriendUsername,
    selectedHouseholdId,
    pathname,
    router,
  ]);

  const physicalStatusFilters = useMemo(() => statusFilters.filter(status => status !== "wish_list"), [statusFilters]);
  const visibilityFilters = useMemo(
    () => activeFilters.filter(f => f.type === "visibility").map(f => f.value),
    [activeFilters]
  );
  const locationFilters = useMemo(
    () => activeFilters.filter(f => f.type === "location").map(f => f.value),
    [activeFilters]
  );
  const hasMapActive = useMemo(() => activeFilters.some(f => f.type === "has_map"), [activeFilters]);

  const {
    data: itemsData,
    isLoading: itemsLoading,
    isError: itemsError,
    fetchNextPage: fetchNextItems,
    hasNextPage: hasMoreItems,
    isFetchingNextPage: isFetchingMoreItems,
  } = useInfiniteItems(
    limit,
    physicalStatusFilters.length > 0 ? physicalStatusFilters : undefined,
    appliedQuery,
    sortBy,
    viewMode === "items" && isLoggedIn && !isWishlistFilterActive,
    categoryFilters.length > 0 ? categoryFilters.join(",") : undefined,
    formatFilters.length > 0 ? formatFilters.join(",") : undefined,
    isBorrowedFilterActive,
    missingCoverOnly,
    missingIdOnly,
    tagFilters,
    collectionFilters,
    genreFilters,
    publisherFilters,
    false,
    lodAuthorityFilter,
    lodStatusFilter,
    currentScope,
    hasMapActive,
    visibilityFilters.length > 0 ? visibilityFilters : undefined,
    expressionKindFilters.length > 0 ? expressionKindFilters.join(",") : undefined,
    locationFilters.length > 0 ? locationFilters : undefined,
    currentScope === "friends" && selectedFriendUsername ? selectedFriendUsername : undefined,
    currentScope === "household" && selectedHouseholdId ? selectedHouseholdId : undefined
  );

  const {
    data: manifestationsData,
    isLoading: manifestationsLoading,
    fetchNextPage: fetchNextManifestations,
    hasNextPage: hasMoreManifestations,
    isFetchingNextPage: isFetchingMoreManifestations,
  } = useInfiniteManifestations(
    limit,
    appliedQuery,
    viewMode === "manifestations",
    categoryFilters.length > 0 ? categoryFilters.join(",") : undefined,
    formatFilters.length > 0 ? formatFilters.join(",") : undefined,
    missingCoverOnly,
    missingIdOnly,
    tagFilters,
    collectionFilters,
    genreFilters,
    publisherFilters,
    statusFilters,
    ownershipFilters,
    lodAuthorityFilter,
    lodStatusFilter,
    hasMapActive,
    expressionKindFilters.length > 0 ? expressionKindFilters.join(",") : undefined,
    sortBy
  );

  const {
    data: worksData,
    isLoading: worksLoading,
    fetchNextPage: fetchNextWorks,
    hasNextPage: hasMoreWorks,
    isFetchingNextPage: isFetchingMoreWorks,
  } = useInfiniteWorksShelf(
    limit,
    viewMode === "works" && isLoggedIn,
    appliedQuery,
    categoryFilters.length > 0 ? categoryFilters.join(",") : undefined,
    tagFilters,
    collectionFilters,
    genreFilters,
    publisherFilters,
    statusFilters.length > 0 ? statusFilters : undefined,
    formatFilters.length > 0 ? formatFilters : undefined,
    ownershipFilters.length > 0 ? ownershipFilters : undefined
  );
  const {
    data: exprsData,
    isLoading: exprsLoading,
    fetchNextPage: fetchNextExprs,
    hasNextPage: hasMoreExprs,
    isFetchingNextPage: isFetchingMoreExprs,
  } = useInfiniteExpressionsShelf(
    limit,
    viewMode === "expressions" && isLoggedIn,
    appliedQuery,
    categoryFilters.length > 0 ? categoryFilters.join(",") : undefined,
    tagFilters,
    collectionFilters,
    genreFilters,
    publisherFilters,
    statusFilters.length > 0 ? statusFilters : undefined,
    formatFilters.length > 0 ? formatFilters : undefined,
    ownershipFilters.length > 0 ? ownershipFilters : undefined
  );

  const filtersForFacets = useMemo(() => {
    const f: Record<string, string> = {};
    if (categoryFilters.length > 0) f.category = categoryFilters.join(",");
    if (expressionKindFilters.length > 0) f.expression_kind = expressionKindFilters.join(",");
    if (formatFilters.length > 0) f.format = formatFilters.join(",");
    if (tagFilters.length > 0) f.tags = tagFilters.join(",");
    if (collectionFilters.length > 0) f.collections = collectionFilters.join(",");
    if (genreFilters.length > 0) f.genres = genreFilters.join(",");
    if (publisherFilters.length > 0) f.publishers = publisherFilters.join(",");
    if (ownershipFilters.length > 0) f.ownership = ownershipFilters.join(",");
    if (statusFilters.length > 0) f.statuses = statusFilters.join(",");
    if (visibilityFilters.length > 0) f.visibility = visibilityFilters.join(",");
    if (locationFilters.length > 0) f.location = locationFilters.join(",");
    if (lodAuthorityFilter) f.lod_authority = lodAuthorityFilter;
    if (lodStatusFilter) f.lod_status = lodStatusFilter;
    if (isBorrowedFilterActive) f.borrowed = "true";
    if (missingCoverOnly) f.missing_cover = "true";
    if (missingIdOnly) f.missing_id = "true";
    if (hasMapActive) f.has_map = "true";
    f.scope = isLoggedIn
      ? currentScope === "global"
        ? "global"
        : currentScope === "friends"
          ? "friends"
          : currentScope === "household"
            ? "household"
            : "user"
      : "global";
    if (isLoggedIn && currentScope === "friends" && selectedFriendUsername) {
      f.owner_username = selectedFriendUsername;
    }
    if (isLoggedIn && currentScope === "household" && selectedHouseholdId) {
      f.household_id = String(selectedHouseholdId);
    }
    f.view = viewMode;
    return f;
  }, [
    categoryFilters,
    expressionKindFilters,
    formatFilters,
    tagFilters,
    collectionFilters,
    genreFilters,
    publisherFilters,
    ownershipFilters,
    statusFilters,
    visibilityFilters,
    locationFilters,
    lodAuthorityFilter,
    lodStatusFilter,
    isBorrowedFilterActive,
    missingCoverOnly,
    missingIdOnly,
    hasMapActive,
    viewMode,
    isLoggedIn,
    currentScope,
    selectedFriendUsername,
    selectedHouseholdId,
  ]);

  const facetStatsScope = isLoggedIn
    ? currentScope === "global"
      ? "global"
      : currentScope === "friends"
        ? "friends"
        : currentScope === "household"
          ? "household"
          : "user"
    : "global";
  const {
    data: facetStatsData,
    isError: facetStatsError,
    refetch: refetchFacetStats,
  } = useFacetStats(facetStatsScope, filtersForFacets, true);

  const isLoading =
    viewMode === "roadmap"
      ? false
      : viewMode === "items"
        ? itemsLoading
        : viewMode === "manifestations"
          ? manifestationsLoading
          : viewMode === "works"
            ? worksLoading
            : exprsLoading;

  const effectiveOffline = isOffline || (Boolean(itemsError) && Boolean(offlineSnapshot?.items?.length));

  const allItems = useMemo<Array<Item | CatalogEntry>>(() => {
    if (viewMode === "items") {
      const liveItems = itemsData?.pages.flatMap(page => page.data || []) ?? [];
      if (effectiveOffline && offlineSnapshot?.items?.length) {
        return offlineSnapshot.items;
      }
      return liveItems;
    }
    if (viewMode === "manifestations") {
      return manifestationsData?.pages.flatMap(page => page.data || []) ?? [];
    }
    return [];
  }, [itemsData, manifestationsData, viewMode, effectiveOffline, offlineSnapshot]);

  // Save collection snapshot only on unfiltered, default personal collection view while online
  useEffect(() => {
    if (
      viewMode === "items" &&
      !effectiveOffline &&
      !appliedQuery &&
      !searchQuery &&
      activeFilters.length === 0 &&
      !missingCoverOnly &&
      !missingIdOnly &&
      (currentScope === "personal" || !currentScope)
    ) {
      const liveItems = itemsData?.pages.flatMap(page => page.data || []) ?? [];
      if (liveItems.length > 0) {
        saveCollectionSnapshot(liveItems as Item[]).catch(() => {});
      }
    }
  }, [
    itemsData,
    viewMode,
    effectiveOffline,
    appliedQuery,
    searchQuery,
    activeFilters,
    missingCoverOnly,
    missingIdOnly,
    currentScope,
  ]);

  // Save wishlist snapshot when online wishlist items are loaded
  useEffect(() => {
    if (isWishlistFilterActive && !effectiveOffline && wishlistData?.data && wishlistData.data.length > 0) {
      saveWishlistSnapshot(wishlistData.data).catch(() => {});
    }
  }, [isWishlistFilterActive, effectiveOffline, wishlistData]);

  const allWorks = useMemo(() => {
    return worksData?.pages.flatMap(page => page.data || []) ?? [];
  }, [worksData]);

  const allExprs = useMemo(() => {
    return exprsData?.pages.flatMap(page => page.data || []) ?? [];
  }, [exprsData]);

  const total =
    effectiveOffline && viewMode === "items"
      ? (offlineSnapshot?.items?.length ?? 0)
      : viewMode === "works"
        ? (worksData?.pages?.[0]?.pagination?.total ?? 0)
        : viewMode === "expressions"
          ? (exprsData?.pages?.[0]?.pagination?.total ?? 0)
          : viewMode === "items"
            ? isWishlistFilterActive
              ? (wishlistData?.total ?? 0)
              : (itemsData?.pages?.[0]?.meta?.total ?? 0)
            : viewMode === "manifestations"
              ? (manifestationsData?.pages?.[0]?.meta?.total ?? 0)
              : 0;

  // Schema.org CollectionPage structured data for SEO
  const collectionJsonLd = useMemo(() => {
    if (!profile) return null;
    const authorName = profile.display_name || profile.public_username;
    const collectionName = `${authorName}'s Collection`;
    const itemRefs = allItems.slice(0, 50).map(item => {
      const title = item.title || "Untitled";
      const contentType = "content_type" in item ? (item.content_type as string | undefined) : undefined;
      const format = "format" in item ? (item.format as string | undefined) : undefined;
      const id = item.id;
      const url = `/manifestation/${id}`;
      return { id, title, url, contentType, format };
    });

    return buildCollectionJsonLd({
      name: collectionName,
      description: `Personal library collection with ${total} items`,
      totalCount: total,
      authorName,
      items: itemRefs,
    });
  }, [profile, total, allItems]);

  /** Clears all selected manifestations (e.g. after switching view mode). */
  const clearManifestationSelection = useCallback(() => {
    setSelectedManifestations(new Map());
  }, []);

  /** Clears all selected owned physical items. */
  const clearItemSelection = useCallback(() => {
    setSelectedItemIds(new Set());
  }, []);

  const selectionContextKey = `${currentScope}|${selectedHouseholdId ?? ""}|${viewMode}|${appliedQuery}|${JSON.stringify(activeFilters)}`;
  const [lastSelectionContextKey, setLastSelectionContextKey] = useState(selectionContextKey);
  if (selectionContextKey !== lastSelectionContextKey) {
    setLastSelectionContextKey(selectionContextKey);
    if (selectedItemIds.size > 0) {
      setSelectedItemIds(new Set());
    }
  }

  /** Toggles selection of a single owned physical item in My Items view. */
  const toggleItemSelection = useCallback(
    (id: number) => {
      const entry = allItems.find(item => item.id === id) as Item | undefined;
      if (entry && entry.is_owner === false) return;
      setSelectedItemIds(prev => {
        const next = new Set(prev);
        if (next.has(id)) {
          next.delete(id);
        } else if (entry) {
          next.add(id);
        }
        return next;
      });
    },
    [allItems]
  );

  /** Toggles selection of a single manifestation, storing the full CatalogEntry. */
  const toggleManifestationSelection = useCallback(
    (id: number) => {
      // Find the CatalogEntry from the current pages of loaded manifestations
      const entry = allItems.find(item => item.id === id) as CatalogEntry | undefined;
      setSelectedManifestations(prev => {
        const next = new Map(prev);
        if (next.has(id)) {
          next.delete(id);
        } else if (entry) {
          next.set(id, entry);
        }
        return next;
      });
    },
    [allItems]
  );

  const toggleFilter = useCallback((filter: ActiveFilter) => {
    setActiveFilters(prev => {
      const exists = prev.some(f => f.type === filter.type && f.value === filter.value);
      if (exists) {
        let next = prev.filter(f => !(f.type === filter.type && f.value === filter.value));
        if (filter.type === "category") {
          const remainingCategories = next.filter(f => f.type === "category");
          if (remainingCategories.length === 0) {
            next = next.filter(f => f.type !== "format");
          }
        }
        return next;
      } else {
        return [...prev, filter];
      }
    });
  }, []);

  const removeFilter = useCallback((filter: ActiveFilter) => {
    setActiveFilters(prev => {
      let next = prev.filter(f => !(f.type === filter.type && f.value === filter.value));
      if (filter.type === "category") {
        const remainingCategories = next.filter(f => f.type === "category");
        if (remainingCategories.length === 0) {
          next = next.filter(f => f.type !== "format");
        }
      }
      return next;
    });
  }, []);

  const clearAll = useCallback(() => {
    setActiveFilters([]);
  }, []);

  const formatCounts = useMemo(() => facetStatsData?.format_counts, [facetStatsData]);

  const categoryCounts = useMemo(() => facetStatsData?.category_counts, [facetStatsData]);

  const statusCounts = useMemo(() => facetStatsData?.status_counts, [facetStatsData]);

  const filteredItems = useMemo(() => {
    let items = [...allItems];

    // When offline, filter by appliedQuery / searchQuery and activeFilters locally
    if (effectiveOffline) {
      const activeQuery = (appliedQuery || searchQuery || "").trim().toLowerCase();
      if (activeQuery) {
        items = items.filter(it => {
          const title = (it.title || "").toLowerCase();
          const author = (it.authors?.[0] || "").toLowerCase();
          const isbn = ((it as Item).isbn || "").toLowerCase();
          const barcode = ((it as Item).local_barcode || "").toLowerCase();
          return (
            title.includes(activeQuery) ||
            author.includes(activeQuery) ||
            isbn.includes(activeQuery) ||
            barcode.includes(activeQuery)
          );
        });
      }

      // Filter by category (including mixed-media cd_dvd_combo)
      if (categoryFilters.length > 0) {
        items = items.filter(it => {
          const itemCat = (it as Item).content_type || (it as Item).manifestation_meta?.content_type;
          const itemFmt = String(
            (it as Item).manifestation_meta?.format ||
              (it as CatalogEntry).format ||
              (it as CatalogEntry).format_type ||
              ""
          )
            .trim()
            .toLowerCase();
          const isMixedCdDvd =
            itemFmt === "cd_dvd_combo" && (categoryFilters.includes("music") || categoryFilters.includes("movie"));
          return isMixedCdDvd || (Boolean(itemCat) && categoryFilters.includes(String(itemCat)));
        });
      }

      // Filter by expression kind (live_performance vs studio)
      if (expressionKindFilters.length > 0) {
        items = items.filter(it => {
          const itemKind = (it as Item & { expression_kind?: string | null }).expression_kind || "studio";
          return expressionKindFilters.includes(itemKind);
        });
      }

      // Filter by format
      if (formatFilters.length > 0) {
        items = items.filter(it => {
          const itemFmt =
            (it as Item).manifestation_meta?.format || (it as CatalogEntry).format || (it as CatalogEntry).format_type;
          return itemFmt && formatFilters.includes(String(itemFmt));
        });
      }

      // Filter by status (e.g. own, wish_list, reading, completed)
      if (statusFilters.length > 0) {
        items = items.filter(it => {
          const itemStatus = (it as Item).status;
          const collStatus = (it as Item).collection_status;
          return statusFilters.includes(itemStatus) || statusFilters.includes(collStatus);
        });
      }

      // Filter by borrowed
      if (isBorrowedFilterActive) {
        items = items.filter(it => Boolean((it as Item).is_borrowed || (it as Item).lent_to_user_id));
      }

      // Filter by tag
      if (tagFilters.length > 0) {
        items = items.filter(it => {
          const tags = (it as Item).tags || [];
          return tagFilters.some(tf => tags.includes(tf));
        });
      }

      // Filter by genre
      if (genreFilters.length > 0) {
        items = items.filter(it => {
          const genres = (it as Item).genres || [];
          return genreFilters.some(gf => genres.includes(gf));
        });
      }

      // Filter by publisher
      if (publisherFilters.length > 0) {
        items = items.filter(it => {
          const pub = (it as Item).publisher;
          return pub && publisherFilters.includes(pub);
        });
      }

      // Filter by collection (only when cached item exposes collections / collection_ids)
      if (collectionFilters.length > 0) {
        items = items.filter(it => {
          const itemRecord = it as Item & {
            collections?: string[];
            collection_ids?: Array<string | number>;
          };
          const rawCollections = Array.isArray(itemRecord.collections)
            ? itemRecord.collections
            : Array.isArray(itemRecord.collection_ids)
              ? itemRecord.collection_ids.map(String)
              : null;
          if (!rawCollections) return true;
          return collectionFilters.some(cf => rawCollections.includes(cf));
        });
      }
    }

    items.sort((a, b) => {
      const ta = a.title ?? "";
      const tb = b.title ?? "";
      const aa = a.authors?.[0] ?? "";
      const ab = b.authors?.[0] ?? "";
      switch (sortBy) {
        case "title":
          return ta.localeCompare(tb);
        case "title-desc":
          return tb.localeCompare(ta);
        case "author":
          return aa.localeCompare(ab);
        case "updated": {
          const uA = (a as Item).updated_at ? new Date((a as Item).updated_at!).getTime() : 0;
          const uB = (b as Item).updated_at ? new Date((b as Item).updated_at!).getTime() : 0;
          return uB - uA;
        }
        case "added": {
          const aA = (a as Item).added_at ? new Date((a as Item).added_at!).getTime() : 0;
          const aB = (b as Item).added_at ? new Date((b as Item).added_at!).getTime() : 0;
          return aB - aA;
        }
        default:
          return 0;
      }
    });
    return items;
  }, [
    allItems,
    sortBy,
    effectiveOffline,
    appliedQuery,
    searchQuery,
    categoryFilters,
    expressionKindFilters,
    formatFilters,
    statusFilters,
    isBorrowedFilterActive,
    tagFilters,
    collectionFilters,
    genreFilters,
    publisherFilters,
  ]);

  const ariaLiveText = useMemo(() => {
    if (activeFilters.length === 0) return `All filters cleared. ${total} results found.`;
    const filterLabels = activeFilters.map(f => chipLabel(f)).join(", ");
    return `Filtered to ${filterLabels}. ${total} results found.`;
  }, [activeFilters, total]);

  return (
    <div className="min-h-screen bg-background">
      {mounted && collectionJsonLd && <JsonLdScript data={collectionJsonLd} />}
      <div aria-live="polite" className="sr-only">
        {ariaLiveText}
      </div>
      <Navbar />

      {effectiveOffline && (
        <div
          data-testid="offline-mode-banner"
          className="bg-amber-500/15 border-b border-amber-500/30 text-amber-900 dark:text-amber-200 px-4 py-2 text-sm flex items-center justify-center gap-2"
        >
          <WifiOff className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
          <span>
            {t("offlineModeBanner", {
              lastSynced: offlineSnapshot
                ? new Date(offlineSnapshot.timestamp).toLocaleDateString(undefined, {
                    month: "short",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                  })
                : t("offlineUnknownSync"),
            })}
          </span>
        </div>
      )}

      <div className="mx-auto max-w-7xl px-6 py-8">
        <div className="mb-6 flex flex-col xl:flex-row xl:items-end justify-between gap-4">
          <div>
            <h1 className="font-serif text-2xl font-bold text-foreground">
              {appliedQuery ? t("searchResults", { query: appliedQuery }) : t("title")}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {appliedQuery ? (total === 1 ? t("foundOne") : t("foundMultiple", { count: total })) : t("browseManage")}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            {showClientContent && (
              <div className="flex flex-wrap items-center gap-4">
                <div role="tablist" className="flex rounded-lg border border-border bg-card p-1 shadow-sm">
                  <button
                    role="tab"
                    aria-selected={viewMode === "items"}
                    aria-label={t("tabMyItems")}
                    onClick={() => {
                      setViewMode("items");
                    }}
                    className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                      viewMode === "items"
                        ? "bg-primary text-primary-foreground shadow"
                        : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                    }`}
                  >
                    <BookOpen className="h-4 w-4" />
                    <span className="hidden sm:inline">{t("tabMyItems")}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={viewMode === "manifestations"}
                    aria-label={t("tabGlobalLibrary")}
                    onClick={() => {
                      setViewMode("manifestations");
                    }}
                    className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                      viewMode === "manifestations"
                        ? "bg-primary text-primary-foreground shadow"
                        : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                    }`}
                  >
                    <LibraryIcon className="h-4 w-4" />
                    <span className="hidden sm:inline">{t("tabGlobalLibrary")}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={viewMode === "expressions"}
                    aria-label={t("tabExpressions")}
                    onClick={() => {
                      setViewMode("expressions");
                    }}
                    className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                      viewMode === "expressions"
                        ? "bg-primary text-primary-foreground shadow"
                        : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                    }`}
                  >
                    <Type className="h-4 w-4" />
                    <span className="hidden sm:inline">{t("tabExpressions")}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={viewMode === "works"}
                    aria-label={t("tabWorks")}
                    onClick={() => {
                      setViewMode("works");
                    }}
                    className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                      viewMode === "works"
                        ? "bg-primary text-primary-foreground shadow"
                        : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                    }`}
                  >
                    <Layers className="h-4 w-4" />
                    <span className="hidden sm:inline">{t("tabWorks")}</span>
                  </button>
                  <button
                    role="tab"
                    aria-selected={viewMode === "roadmap"}
                    aria-label={t("tabRoadmaps")}
                    onClick={() => {
                      setViewMode("roadmap");
                    }}
                    className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                      viewMode === "roadmap"
                        ? "bg-primary text-primary-foreground shadow"
                        : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                    }`}
                  >
                    <SlidersHorizontal className="h-4 w-4" />
                    <span className="hidden sm:inline">{t("tabRoadmaps")}</span>
                  </button>
                </div>

                {viewMode === "items" && isLoggedIn && (
                  <div className="flex flex-wrap items-center gap-2">
                    <div
                      role="group"
                      aria-label="Items scope"
                      className="flex rounded-lg border border-border bg-card p-1 shadow-sm text-xs font-medium"
                    >
                      <button
                        type="button"
                        onClick={() => {
                          const params = new URLSearchParams(searchParams?.toString() ?? "");
                          params.delete("scope");
                          params.delete("owner_username");
                          params.delete("household_id");
                          router.replace(params.toString() ? `${pathname}?${params.toString()}` : pathname, {
                            scroll: false,
                          });
                        }}
                        className={`flex items-center gap-1.5 rounded-md px-2.5 py-1.5 transition-colors ${
                          currentScope !== "friends" && currentScope !== "household"
                            ? "bg-primary text-primary-foreground shadow-xs font-semibold"
                            : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                        }`}
                      >
                        <User className="h-3.5 w-3.5" />
                        <span className="hidden sm:inline">{t("tabMyItems")}</span>
                      </button>
                      <button
                        type="button"
                        data-testid="scope-household-tab"
                        onClick={() => {
                          const params = new URLSearchParams(searchParams?.toString() ?? "");
                          params.set("scope", "household");
                          params.delete("owner_username");
                          router.replace(`${pathname}?${params.toString()}`, { scroll: false });
                        }}
                        className={`flex items-center gap-1.5 rounded-md px-2.5 py-1.5 transition-colors ${
                          currentScope === "household"
                            ? "bg-primary text-primary-foreground shadow-xs font-semibold"
                            : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                        }`}
                      >
                        <Home className="h-3.5 w-3.5" />
                        <span className="hidden sm:inline">{t("scopeHousehold") || "Home / Family"}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          const params = new URLSearchParams(searchParams?.toString() ?? "");
                          params.set("scope", "friends");
                          params.delete("household_id");
                          router.replace(`${pathname}?${params.toString()}`, { scroll: false });
                        }}
                        className={`flex items-center gap-1.5 rounded-md px-2.5 py-1.5 transition-colors ${
                          currentScope === "friends"
                            ? "bg-primary text-primary-foreground shadow-xs font-semibold"
                            : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                        }`}
                      >
                        <Users className="h-3.5 w-3.5" />
                        <span className="hidden sm:inline">{t("scopeFriends") || "Friends"}</span>
                      </button>
                    </div>

                    {currentScope === "friends" && (
                      <select
                        data-testid="friend-owner-select"
                        aria-label={t("filterByFriend") || "Filter by friend"}
                        value={selectedFriendUsername}
                        onChange={e => {
                          const nextFriend = e.target.value.trim();
                          const params = new URLSearchParams(searchParams?.toString() ?? "");
                          params.set("scope", "friends");
                          if (nextFriend) {
                            params.set("owner_username", nextFriend);
                          } else {
                            params.delete("owner_username");
                          }
                          router.replace(`${pathname}?${params.toString()}`, { scroll: false });
                        }}
                        className="h-9 rounded-lg border border-border bg-card px-2.5 text-xs font-medium text-foreground shadow-sm focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                      >
                        <option value="">{t("allFriendsOption") || "All Friends"}</option>
                        {acceptedLocalFriends.map(friend => (
                          <option key={friend.user_id} value={friend.username}>
                            {friend.display_name || friend.username} (@{friend.username})
                          </option>
                        ))}
                      </select>
                    )}

                    {currentScope === "household" && (
                      <select
                        data-testid="household-filter-select"
                        aria-label={t("filterByHousehold") || "Filter by household"}
                        value={selectedHouseholdId ? String(selectedHouseholdId) : ""}
                        onChange={e => {
                          const nextHh = e.target.value.trim();
                          const params = new URLSearchParams(searchParams?.toString() ?? "");
                          params.set("scope", "household");
                          params.delete("owner_username");
                          if (nextHh) {
                            params.set("household_id", nextHh);
                          } else {
                            params.delete("household_id");
                          }
                          router.replace(`${pathname}?${params.toString()}`, { scroll: false });
                        }}
                        className="h-9 rounded-lg border border-border bg-card px-2.5 text-xs font-medium text-foreground shadow-sm focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                      >
                        <option value="">{t("allHouseholdsOption") || "All Households"}</option>
                        {userHouseholds.map(hh => (
                          <option key={hh.id} value={String(hh.id)}>
                            {hh.name}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                )}

                {/* Curation filters moved to sidebar curation facet */}
              </div>
            )}

            <form
              onSubmit={e => {
                e.preventDefault();
                setAppliedQuery(searchQuery);
              }}
              className="relative w-full sm:w-64 md:w-80"
            >
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
              <input
                type="text"
                value={searchQuery}
                onChange={e => setSearchQuery(e.target.value)}
                placeholder={t("searchPlaceholder")}
                className="w-full rounded-lg border border-border bg-card py-2 pl-9 pr-4 text-sm focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </form>

            <button
              onClick={() => setMobileFiltersOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-2 text-sm font-medium text-foreground transition-colors hover:bg-secondary lg:hidden"
            >
              <SlidersHorizontal className="h-4 w-4" />
              {t("filters")}
              {activeFilters.length > 0 && (
                <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent text-[10px] font-bold text-accent-foreground">
                  {activeFilters.length}
                </span>
              )}
            </button>

            {showClientContent && (activeFilters.length > 0 || appliedQuery) && (
              <ShareCollectionDialog activeFilters={activeFilters} appliedQuery={appliedQuery} />
            )}
          </div>
        </div>

        <div className="mb-6 rounded-lg border border-border bg-card px-4 py-3 shadow-sm">
          <FilterBar
            activeFilters={activeFilters}
            onRemoveFilter={removeFilter}
            onClearAll={clearAll}
            sortBy={sortBy}
            onSortChange={setSortBy}
            resultCount={total}
          />
        </div>

        {facetStatsError && (
          <div
            role="alert"
            className="mb-4 flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm"
          >
            <span>Filter counts are unavailable. Filters remain usable without counts.</span>
            <button
              type="button"
              onClick={() => void refetchFacetStats()}
              className="shrink-0 font-medium text-primary hover:underline"
            >
              Retry
            </button>
          </div>
        )}

        <div className="flex gap-8">
          <div className="hidden w-56 shrink-0 lg:block">
            <div className="sticky top-24 rounded-lg border border-border bg-card p-4 shadow-sm">
              <SidebarFilters
                activeFilters={activeFilters}
                onToggleFilter={toggleFilter}
                statusCounts={statusCounts}
                formatCounts={formatCounts}
                categoryCounts={categoryCounts}
                expressionKindCounts={facetStatsData?.expression_kind_counts}
                viewMode={viewMode}
                isLoggedIn={showClientContent}
                isCurator={showCuratorContent}
                missingCover={missingCoverOnly}
                onChangeMissingCover={setMissingCoverOnly}
                missingId={missingIdOnly}
                onChangeMissingId={setMissingIdOnly}
                tagCounts={facetStatsData?.tag_counts}
                locationCounts={facetStatsData?.location_counts}
                collectionCounts={facetStatsData?.collection_counts}
                genreCounts={facetStatsData?.genre_counts}
                publisherCounts={facetStatsData?.publisher_counts}
                borrowedCount={facetStatsData?.borrowed_count}
                lodCounts={facetStatsData?.lod_counts}
              />
            </div>
          </div>

          <div className="min-w-0 flex-1">
            {mounted && isLoading ? (
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
                {Array.from({ length: 12 }).map((_, i) => (
                  <div key={i} className="overflow-hidden rounded-lg bg-card shadow-sm">
                    <div className="aspect-[2/3] animate-pulse bg-muted" />
                    <div className="p-3">
                      <div className="h-3 animate-pulse rounded bg-muted" />
                      <div className="mt-1.5 h-2.5 w-2/3 animate-pulse rounded bg-muted" />
                    </div>
                  </div>
                ))}
              </div>
            ) : viewMode === "works" && worksData ? (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {allWorks.length === 0 ? (
                  <div className="col-span-full flex flex-col items-center justify-center py-20 text-center">
                    <div className="flex h-16 w-16 items-center justify-center rounded-full bg-muted">
                      <Layers className="h-7 w-7 text-muted-foreground" />
                    </div>
                    <h3 className="mt-4 font-serif text-lg font-bold text-foreground">
                      {appliedQuery ? t("noWorksMatching", { query: appliedQuery }) : t("noWorksInCollection")}
                    </h3>
                    <p className="mt-1 max-w-xs text-sm text-muted-foreground">{t("tryAdjusting")}</p>
                  </div>
                ) : (
                  allWorks.map(work => (
                    <div
                      key={work.work_id}
                      className="group flex flex-col rounded-xl border border-border bg-card shadow-sm hover:shadow-md hover:border-primary/30 transition-all overflow-hidden"
                    >
                      {/* Cover thumbnails strip – each clickable to its manifestation */}
                      <div className="flex gap-1 p-3 bg-muted/30 border-b border-border/50">
                        {work.owned_manifestations.slice(0, 4).map(m => (
                          <button
                            key={m.manifestation_id}
                            type="button"
                            onClick={() => router.push(`/manifestation/${m.manifestation_id}`)}
                            className="relative h-16 w-12 shrink-0 overflow-hidden rounded-md bg-muted shadow-sm hover:ring-2 hover:ring-primary transition-all cursor-pointer"
                            style={{
                              backgroundImage: m.cover_url ? `url(${m.cover_url})` : undefined,
                              backgroundSize: "cover",
                              backgroundPosition: "center",
                            }}
                            title={`View ${m.format} edition`}
                          >
                            {!m.cover_url && (
                              <div className="flex h-full items-center justify-center">
                                <BookOpen className="h-4 w-4 text-muted-foreground/40" />
                              </div>
                            )}
                          </button>
                        ))}
                        {work.owned_manifestations.length > 4 && (
                          <div className="flex h-16 w-12 shrink-0 items-center justify-center rounded-md bg-muted text-xs font-bold text-muted-foreground">
                            +{work.owned_manifestations.length - 4}
                          </div>
                        )}
                      </div>
                      {/* Content */}
                      <div className="flex flex-1 flex-col p-4">
                        <div className="flex items-center justify-between gap-2">
                          <h3 className="font-serif font-bold text-base leading-snug text-foreground truncate group-hover:text-primary transition-colors">
                            {work.title}
                          </h3>
                          <WorkRollupBadge status={work.work_reading_status} />
                        </div>
                        {work.creators.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {work.creators.map(c => (
                              <button
                                key={c}
                                type="button"
                                onClick={() => {
                                  setSearchQuery(c);
                                  setAppliedQuery(c);
                                  setViewMode("items");
                                }}
                                className="text-xs text-primary hover:underline font-medium"
                                title={t("browseAuthor", { author: c })}
                              >
                                {c}
                              </button>
                            ))}
                          </div>
                        )}
                        <div className="mt-3 flex items-center justify-between">
                          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                            <Users className="h-3 w-3" />
                            <span>
                              {work.total_items === 1
                                ? t("itemsCountOne")
                                : t("itemsCountMultiple", { count: work.total_items })}
                            </span>
                          </div>
                          <div className="flex items-center gap-1">
                            {work.owned_manifestations.slice(0, 1).map(m => (
                              <Fragment key={`man-${m.manifestation_id}`}>
                                <button
                                  type="button"
                                  onClick={() => router.push(`/manifestation/${m.manifestation_id}`)}
                                  className="flex items-center gap-1 rounded-md bg-muted/60 px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                                  title={t("viewManifestation")}
                                >
                                  <Layers className="h-3 w-3" />
                                  {t("edition")}
                                </button>
                                {m.item_id && (
                                  <button
                                    type="button"
                                    onClick={() => router.push(`/item/${m.item_id}`)}
                                    className="flex items-center gap-1 rounded-md bg-primary/10 px-2 py-1 text-xs font-medium text-primary hover:bg-primary/20 transition-colors"
                                    title={t("viewMyItem")}
                                  >
                                    <BookOpen className="h-3 w-3" />
                                    {t("myItem")}
                                  </button>
                                )}
                              </Fragment>
                            ))}
                          </div>
                        </div>
                      </div>
                    </div>
                  ))
                )}
                <LoadMoreTrigger
                  hasMore={!!hasMoreWorks}
                  isLoadingMore={isFetchingMoreWorks}
                  onLoadMore={() => hasMoreWorks && fetchNextWorks()}
                />
              </div>
            ) : viewMode === "expressions" && exprsData ? (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {allExprs.length === 0 ? (
                  <div className="col-span-full flex flex-col items-center justify-center py-20 text-center">
                    <div className="flex h-16 w-16 items-center justify-center rounded-full bg-muted">
                      <Type className="h-7 w-7 text-muted-foreground" />
                    </div>
                    <h3 className="mt-4 font-serif text-lg font-bold text-foreground">
                      {appliedQuery
                        ? t("noExpressionsMatching", { query: appliedQuery })
                        : t("noExpressionsInCollection")}
                    </h3>
                    <p className="mt-1 max-w-xs text-sm text-muted-foreground">{t("tryAdjusting")}</p>
                  </div>
                ) : (
                  allExprs.map(expr => (
                    <div
                      key={expr.expression_id}
                      className="group flex flex-col rounded-xl border border-border bg-card shadow-sm hover:shadow-md hover:border-primary/30 transition-all overflow-hidden"
                    >
                      {/* Cover thumbnails strip */}
                      <div className="flex gap-1 p-3 bg-muted/30 border-b border-border/50">
                        {expr.owned_manifestations.slice(0, 4).map(m => (
                          <button
                            key={m.manifestation_id}
                            type="button"
                            onClick={() => router.push(`/manifestation/${m.manifestation_id}`)}
                            className="relative h-16 w-12 shrink-0 overflow-hidden rounded-md bg-muted shadow-sm hover:ring-2 hover:ring-primary transition-all cursor-pointer"
                            style={{
                              backgroundImage: m.cover_url ? `url(${m.cover_url})` : undefined,
                              backgroundSize: "cover",
                              backgroundPosition: "center",
                            }}
                            title={`${m.format} edition`}
                          >
                            {!m.cover_url && (
                              <div className="flex h-full items-center justify-center">
                                <BookOpen className="h-4 w-4 text-muted-foreground/40" />
                              </div>
                            )}
                          </button>
                        ))}
                        {expr.owned_manifestations.length > 4 && (
                          <div className="flex h-16 w-12 shrink-0 items-center justify-center rounded-md bg-muted text-xs font-bold text-muted-foreground">
                            +{expr.owned_manifestations.length - 4}
                          </div>
                        )}
                      </div>
                      {/* Content */}
                      <div className="flex flex-1 flex-col p-4">
                        <h3 className="font-serif font-bold text-base leading-snug text-foreground truncate group-hover:text-primary transition-colors">
                          {expr.work_title}
                        </h3>
                        {expr.creators.length > 0 && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {expr.creators.map(c => (
                              <button
                                key={c}
                                type="button"
                                onClick={() => {
                                  setSearchQuery(c);
                                  setAppliedQuery(c);
                                  setViewMode("items");
                                }}
                                className="text-xs text-primary hover:underline font-medium"
                                title={t("browseAuthor", { author: c })}
                              >
                                {c}
                              </button>
                            ))}
                          </div>
                        )}
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          <span className="inline-flex items-center rounded-full bg-secondary/60 px-2.5 py-0.5 text-xs font-medium text-secondary-foreground capitalize">
                            {expr.content_type}
                          </span>
                          {expr.language && (
                            <span className="inline-flex items-center rounded-full bg-accent/10 px-2.5 py-0.5 text-xs font-medium text-accent uppercase">
                              {expr.language}
                            </span>
                          )}
                        </div>
                        <div className="mt-3 flex items-center justify-between">
                          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                            <Users className="h-3 w-3" />
                            <span>
                              {expr.total_items === 1
                                ? t("itemsCountOne")
                                : t("itemsCountMultiple", { count: expr.total_items })}
                            </span>
                          </div>
                          <div className="flex items-center gap-1">
                            {expr.owned_manifestations.slice(0, 1).map(m => (
                              <Fragment key={`man-${m.manifestation_id}`}>
                                <button
                                  type="button"
                                  onClick={() => router.push(`/manifestation/${m.manifestation_id}`)}
                                  className="flex items-center gap-1 rounded-md bg-muted/60 px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                                  title={t("viewManifestation")}
                                >
                                  <Layers className="h-3 w-3" />
                                  {t("edition")}
                                </button>
                                {m.item_id && (
                                  <button
                                    type="button"
                                    onClick={() => router.push(`/item/${m.item_id}`)}
                                    className="flex items-center gap-1 rounded-md bg-primary/10 px-2 py-1 text-xs font-medium text-primary hover:bg-primary/20 transition-colors"
                                    title={t("viewMyItem")}
                                  >
                                    <BookOpen className="h-3 w-3" />
                                    {t("myItem")}
                                  </button>
                                )}
                              </Fragment>
                            ))}
                          </div>
                        </div>
                      </div>
                    </div>
                  ))
                )}
                <LoadMoreTrigger
                  hasMore={!!hasMoreExprs}
                  isLoadingMore={isFetchingMoreExprs}
                  onLoadMore={() => hasMoreExprs && fetchNextExprs()}
                />
              </div>
            ) : viewMode === "roadmap" ? (
              <RoadmapView />
            ) : isWishlistFilterActive ? (
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
                {(wishlistData?.data ?? []).length === 0 ? (
                  <div className="col-span-full flex flex-col items-center justify-center py-20 text-center">
                    <h3 className="font-serif text-lg font-bold text-foreground">No wishlist items found</h3>
                    <p className="mt-1 max-w-xs text-sm text-muted-foreground">Try adjusting your filters.</p>
                  </div>
                ) : (
                  (wishlistData?.data ?? []).map(item => <WishlistCard key={item.id} item={item} />)
                )}
              </div>
            ) : (
              <CollectionGrid
                items={filteredItems}
                isManifestationView={viewMode === "manifestations"}
                hasMore={
                  viewMode === "items" ? hasMoreItems : viewMode === "manifestations" ? hasMoreManifestations : false
                }
                isLoadingMore={
                  viewMode === "items"
                    ? isFetchingMoreItems
                    : viewMode === "manifestations"
                      ? isFetchingMoreManifestations
                      : false
                }
                onLoadMore={() => {
                  if (viewMode === "items" && hasMoreItems) fetchNextItems();
                  if (viewMode === "manifestations" && hasMoreManifestations) fetchNextManifestations();
                }}
                selectedIds={
                  viewMode === "manifestations"
                    ? new Set(selectedManifestations.keys())
                    : viewMode === "items" &&
                        isLoggedIn &&
                        (currentScope === "personal" || currentScope === "household") &&
                        !effectiveOffline
                      ? selectedItemIds
                      : undefined
                }
                onToggleSelect={
                  viewMode === "manifestations" && isLoggedIn
                    ? toggleManifestationSelection
                    : viewMode === "items" &&
                        isLoggedIn &&
                        (currentScope === "personal" || currentScope === "household") &&
                        !effectiveOffline
                      ? toggleItemSelection
                      : undefined
                }
              />
            )}
          </div>
        </div>
      </div>
      <Footer />

      {/* Floating Filter Pill */}
      {!mobileFiltersOpen && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[45] lg:hidden">
          <button
            onClick={() => setMobileFiltersOpen(true)}
            className="flex items-center gap-2 rounded-full bg-black/80 backdrop-blur-md border border-white/10 text-zinc-300 px-5 py-2.5 shadow-2xl hover:bg-black hover:text-white font-medium text-sm transition-transform active:scale-95"
            aria-label={t("filters")}
          >
            <SlidersHorizontal className="h-4 w-4" />
            <span>{t("filters")}</span>
            {activeFilters.length > 0 && (
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-white text-[10px] font-bold text-black ml-1">
                {activeFilters.length}
              </span>
            )}
          </button>
        </div>
      )}

      {/* Bulk-add toolbar – floats above footer when manifestations are selected */}
      {showClientContent && viewMode === "manifestations" && (
        <BulkAddToolbar
          selectedItems={Array.from(selectedManifestations.values())}
          onClearSelection={clearManifestationSelection}
          onSuccess={clearManifestationSelection}
        />
      )}
      {/* Bulk-visibility toolbar – floats above footer when owned items are selected */}
      {showClientContent &&
        viewMode === "items" &&
        (currentScope === "personal" || currentScope === "household") &&
        !effectiveOffline && (
          <BulkItemVisibilityToolbar
            selectedItemIds={Array.from(selectedItemIds)}
            onClearSelection={clearItemSelection}
            onSuccess={clearItemSelection}
          />
        )}
      <MobileFilterDrawer
        open={mobileFiltersOpen}
        onClose={() => setMobileFiltersOpen(false)}
        activeFilters={activeFilters}
        onToggleFilter={toggleFilter}
        statusCounts={statusCounts}
        formatCounts={formatCounts}
        categoryCounts={categoryCounts}
        expressionKindCounts={facetStatsData?.expression_kind_counts}
        viewMode={viewMode}
        isLoggedIn={showClientContent}
        isCurator={showCuratorContent}
        missingCover={missingCoverOnly}
        onChangeMissingCover={setMissingCoverOnly}
        missingId={missingIdOnly}
        onChangeMissingId={setMissingIdOnly}
        tagCounts={facetStatsData?.tag_counts}
        locationCounts={facetStatsData?.location_counts}
        collectionCounts={facetStatsData?.collection_counts}
        genreCounts={facetStatsData?.genre_counts}
        publisherCounts={facetStatsData?.publisher_counts}
        borrowedCount={facetStatsData?.borrowed_count}
        lodCounts={facetStatsData?.lod_counts}
      />
    </div>
  );
}

/**
 * Collection page wrapper with Suspense.
 *
 * @returns {JSX.Element} The collection page component
 */
export default function CollectionPage() {
  const t = useTranslations("Collection");
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-background flex items-center justify-center">
          <p className="text-muted-foreground">{t("loading")}</p>
        </div>
      }
    >
      <CollectionContent />
    </Suspense>
  );
}
