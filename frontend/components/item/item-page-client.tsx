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

import { useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { HeroBanner } from "@/components/item/hero-banner";
import { ItemSidebar } from "@/components/item/item-sidebar";
import { ItemHeader } from "@/components/item/item-header";
import { ItemTabs } from "@/components/item/item-tabs";
import { SeriesNavigationBar } from "@/components/work/series-navigation-bar";
import { useItem, useManifestationWithPolling } from "@/lib/api/hooks";
import { useResolvedRouteParam } from "@/lib/capacitor/route-params";
import { getCoverUrl, getCoverTimestamp } from "@/lib/utils";
import type { Item } from "@/types/frbr";

/** Props for ItemDetail component. */
interface ItemDetailProps {
  item: Item;
}

/**
 * Renders the item detail content (hero, sidebar, tabs, actions).
 *
 * @param {ItemDetailProps} props - Component props.
 * @returns {JSX.Element} Item detail elements.
 */
function ItemDetail(props: ItemDetailProps) {
  const { item: initialItem } = props;
  const { item: polledItem } = useManifestationWithPolling(initialItem);
  const item = polledItem ?? initialItem;
  const router = useRouter();

  const timestamp = getCoverTimestamp(item.manifestation_meta, item.meta);

  const coverUrl =
    getCoverUrl(item.cover_url || undefined, timestamp) ||
    getCoverUrl(item.manifestation_meta?.["cover_url"] as string | undefined, timestamp) ||
    getCoverUrl(item.meta?.["cover_url"] as string | undefined, timestamp);

  return (
    <>
      <HeroBanner coverUrl={coverUrl} title={item.work?.title ?? item.title} />

      <div className="relative z-10 mx-auto -mt-12 max-w-6xl px-4 pb-12 sm:px-6">
        <div
          className="overflow-hidden rounded-xl bg-card shadow-lg ring-1 ring-border/60"
          itemScope
          itemType="https://schema.org/CreativeWork"
          typeof="Item"
          vocab="http://iflastandards.info/ns/frbr/frbrer/"
          prefix="schema: https://schema.org/ frbr: http://iflastandards.info/ns/frbr/frbrer/"
        >
          <div className="flex flex-col lg:flex-row">
            {/* Sidebar – 30% (below summary on mobile, left on desktop) */}
            <aside className="order-2 lg:order-1 w-full border-t border-border bg-card p-6 lg:w-[30%] lg:border-t-0 lg:border-r">
              <ItemSidebar item={item} />
            </aside>

            {/* Main content – 70% (above the fold on mobile, right on desktop) */}
            <div className="order-1 lg:order-2 flex w-full flex-col gap-6 p-6 lg:w-[70%] lg:p-8">
              <ItemHeader item={item} />

              <SeriesNavigationBar workId={item.work?.id ?? item.work_id ?? 0} />

              <ItemTabs item={item} />
            </div>
          </div>
        </div>

        {/* Footer */}
        <footer className="mt-8 flex items-center justify-between px-2">
          <button
            onClick={() => router.back()}
            className="flex items-center gap-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to collection
          </button>
          <p className="text-xs text-muted-foreground">
            <span className="font-serif font-bold text-foreground">iqoqo</span> &middot; The Library of Everything
          </p>
        </footer>
      </div>
    </>
  );
}

/** Props for ItemPageClient. */
export interface ItemPageClientProps {
  itemId: number;
  initialItem?: Item | null;
}

/**
 * Client-side interactive wrapper for the Item page.
 *
 * @param {ItemPageClientProps} props - Component props.
 * @returns {JSX.Element} The rendered item page client view.
 */
export function ItemPageClient({ itemId }: ItemPageClientProps) {
  const router = useRouter();
  const routeId = useResolvedRouteParam("id");
  const effectiveId = itemId && !isNaN(itemId) ? itemId : routeId ? parseInt(routeId, 10) : 0;
  const { data: item, isLoading, isError } = useItem(effectiveId);

  if (isLoading) {
    return (
      <div className="min-h-screen bg-background">
        <Navbar />
        <div className="h-[200px] animate-pulse bg-primary/20" />
        <div className="mx-auto -mt-12 max-w-6xl px-4 pb-12 sm:px-6">
          <div className="h-96 animate-pulse rounded-xl bg-card" />
        </div>
      </div>
    );
  }

  if (isError || !item) {
    return (
      <div className="min-h-screen bg-background">
        <Navbar />
        <div className="flex flex-col items-center justify-center py-32">
          <p className="text-muted-foreground">Item not found.</p>
          <button onClick={() => router.back()} className="mt-4 text-sm font-medium text-accent hover:underline">
            Back to collection
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background">
      <Navbar />
      <ItemDetail item={item} />
    </div>
  );
}
