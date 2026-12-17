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
//
import Link from "next/link";
import { useMemo, useState } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  Users,
  Search,
  UserPlus,
  Check,
  X,
  UserX,
  Globe,
  BookOpen,
  ExternalLink,
  RefreshCw,
  ArrowLeft,
  Loader2,
  Compass,
  Clock,
} from "lucide-react";
import { toast } from "sonner";

import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { Footer } from "@/components/dashboard/footer";
import { Button } from "@/components/ui/button";
import { Avatar } from "@/components/ui/avatar";
import { EmptyState } from "@/components/ui/empty-state";
import { useProfile } from "@/lib/api/hooks";
import { useDebounce } from "@/lib/hooks/use-debounce";
import {
  getFriendsList,
  getPublicCollectorsDirectory,
  getRemoteFriendItems,
  removeFriend,
  respondFriendRequest,
  searchDiscoverableFriends,
  sendFriendRequest,
  type DiscoverableCollector,
  type FriendEntry,
  type RelationshipStatus,
} from "@/lib/api/friends";

type HubTab = "find" | "friends" | "requests" | "directory";

/**
 * Validate an external outbox URL strictly to HTTP(S) schemes.
 *
 * @param rawUrl - Candidate external URL string from a remote ActivityPub peer.
 * @returns Normalized HTTP(S) URL string or null if unsafe/invalid.
 */
function isSafeHttpUrl(rawUrl: string | null | undefined): string | null {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!/^https?:\/\//i.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

/**
 * Parse a valid HubTab identifier from URL search params.
 *
 * @param raw - Raw tab query string value.
 * @returns Normalized HubTab or null.
 */
function parseHubTab(raw: string | null | undefined): HubTab | null {
  if (raw === "find" || raw === "friends" || raw === "requests" || raw === "directory") {
    return raw;
  }
  return null;
}

/**
 * Top-level People & Collections Hub (`/friends`).
 *
 * Hosts live privacy-safe Find Friends lookup (local & @user@domain WebFinger),
 * clickable Friends & Collections cards, pending Requests, remote outbox previews,
 * and the paginated Community Collectors Directory.
 */
export function FriendsHubClient() {
  const t = useTranslations("FriendsHub");
  const tProfile = useTranslations("Profile");
  const searchParams = useSearchParams();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { data: profile, isLoading: isProfileLoading } = useProfile();
  const isLoggedIn = !!profile;

  const remoteActorId = searchParams?.get("remote")?.trim() || "";
  const urlTabParam = parseHubTab(searchParams?.get("tab"));

  const [activeTab, setActiveTab] = useState<HubTab>(urlTabParam ?? "find");
  const [lastUrlTab, setLastUrlTab] = useState<HubTab | null>(urlTabParam);
  if (urlTabParam !== lastUrlTab) {
    setLastUrlTab(urlTabParam);
    if (urlTabParam) {
      setActiveTab(urlTabParam);
    }
  }

  // Find Friends search state
  const [searchQuery, setSearchQuery] = useState("");
  const debouncedQuery = useDebounce(searchQuery.trim(), 250);
  const [directIdentifier, setDirectIdentifier] = useState("");
  const [directSubmitting, setDirectSubmitting] = useState(false);

  // Public Collectors Directory state
  const [directoryQuery, setDirectoryQuery] = useState("");
  const debouncedDirectoryQuery = useDebounce(directoryQuery.trim(), 250);
  const [directoryOffset, setDirectoryOffset] = useState(0);

  // Remote outbox viewer state (?remote=<actor_id>)
  const [remoteOffset, setRemoteOffset] = useState(0);
  const [remoteRefreshTick, setRemoteRefreshTick] = useState(0);

  // Optimistic relationship status overrides keyed by collector user_id
  const [statusOverrides, setStatusOverrides] = useState<Record<string, RelationshipStatus>>({});
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const { data: friendsList, isLoading: friendsLoading } = useQuery({
    queryKey: ["friends", "hub", "list"],
    queryFn: getFriendsList,
    enabled: isLoggedIn,
    staleTime: 10_000,
  });

  const friendsData = useMemo(
    () =>
      friendsList ?? {
        accepted: [],
        incoming: [],
        outgoing: [],
      },
    [friendsList]
  );

  const {
    data: searchData,
    isLoading: searchLoading,
    error: searchQueryError,
  } = useQuery({
    queryKey: ["friends", "hub", "search", debouncedQuery],
    queryFn: () => searchDiscoverableFriends(debouncedQuery, 20, 0),
    enabled: isLoggedIn && debouncedQuery.length >= 2,
    staleTime: 10_000,
  });

  const searchResults = useMemo(() => {
    if (!searchData) return [];
    const merged = [...searchData.local, ...searchData.remote];
    return merged.length > 0 ? merged : searchData.items;
  }, [searchData]);

  const searchError = searchQueryError
    ? searchQueryError instanceof Error
      ? searchQueryError.message
      : t("searchError")
    : null;

  const { data: directoryResp, isLoading: directoryLoading } = useQuery({
    queryKey: ["friends", "hub", "directory", debouncedDirectoryQuery, directoryOffset],
    queryFn: () => getPublicCollectorsDirectory(debouncedDirectoryQuery || undefined, 12, directoryOffset),
    staleTime: 15_000,
  });

  const directoryData = useMemo(
    () =>
      directoryResp ?? {
        items: [],
        total: 0,
      },
    [directoryResp]
  );

  const {
    data: remoteData,
    isLoading: remoteLoading,
    error: remoteQueryError,
  } = useQuery({
    queryKey: ["friends", "hub", "remote", remoteActorId, remoteOffset, remoteRefreshTick],
    queryFn: () => getRemoteFriendItems(remoteActorId, 20, remoteOffset, remoteRefreshTick > 0),
    enabled: Boolean(remoteActorId) && isLoggedIn,
    staleTime: 15_000,
  });

  const remoteError = remoteQueryError
    ? remoteQueryError instanceof Error
      ? remoteQueryError.message
      : t("remoteLoadError")
    : null;

  const refreshFriendsQueries = async () => {
    await queryClient.invalidateQueries({ queryKey: ["friends"] });
  };

  const handleSendRequest = async (collector: DiscoverableCollector) => {
    const identifier = collector.is_federated
      ? collector.handle || collector.actor_uri || ""
      : collector.username || collector.user_id || "";
    if (!identifier) return;

    const key = collector.user_id || identifier;
    setBusyKey(key);
    try {
      await sendFriendRequest(identifier);
      toast.success(tProfile("requestSent") || "Friend request sent!");
      setStatusOverrides(prev => ({ ...prev, [collector.user_id]: "outgoing_pending" }));
      await refreshFriendsQueries();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("actionFailed"));
    } finally {
      setBusyKey(null);
    }
  };

  const handleDirectInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = directIdentifier.trim();
    if (!cleaned || directSubmitting) return;
    setDirectSubmitting(true);
    try {
      await sendFriendRequest(cleaned);
      toast.success(tProfile("requestSent") || "Friend request sent!");
      setDirectIdentifier("");
      await refreshFriendsQueries();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("actionFailed"));
    } finally {
      setDirectSubmitting(false);
    }
  };

  const handleRespond = async (friendshipId: number | string, action: "accept" | "reject", targetUserId?: string) => {
    setBusyKey(String(friendshipId));
    try {
      await respondFriendRequest(friendshipId, action);
      toast.success(
        action === "accept"
          ? tProfile("friendAccepted") || "Friend request accepted"
          : tProfile("friendRejected") || "Friend request rejected"
      );
      if (targetUserId) {
        const nextStatus: RelationshipStatus = action === "accept" ? "accepted" : "none";
        setStatusOverrides(prev => ({ ...prev, [targetUserId]: nextStatus }));
      }
      await refreshFriendsQueries();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("actionFailed"));
    } finally {
      setBusyKey(null);
    }
  };

  const handleRemove = async (friendshipId: number | string, targetUserId?: string) => {
    setBusyKey(String(friendshipId));
    try {
      await removeFriend(friendshipId);
      if (targetUserId) {
        setStatusOverrides(prev => {
          const next = { ...prev };
          delete next[targetUserId];
          return next;
        });
      }
      toast.success(tProfile("friendRemoved") || "Friendship removed");
      await refreshFriendsQueries();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("actionFailed"));
    } finally {
      setBusyKey(null);
    }
  };

  const switchTab = (next: HubTab) => {
    setActiveTab(next);
    const params = new URLSearchParams(searchParams?.toString() ?? "");
    params.delete("remote");
    params.set("tab", next);
    router.replace(`/friends?${params.toString()}`, { scroll: false });
  };

  const renderCollectorAction = (collector: DiscoverableCollector) => {
    const effectiveStatus = statusOverrides[collector.user_id] ?? collector.relationship_status;
    const isBusy = busyKey === collector.user_id || busyKey === String(collector.friendship_id);
    if (!isLoggedIn) {
      return (
        <Button asChild size="sm" variant="outline">
          <Link href="/login">{t("signInToConnect")}</Link>
        </Button>
      );
    }
    if (effectiveStatus === "self") {
      return <span className="text-xs font-medium text-muted-foreground">{t("youBadge")}</span>;
    }
    if (effectiveStatus === "accepted") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-1 text-xs font-medium text-emerald-600 dark:text-emerald-400">
          <Check className="h-3.5 w-3.5" />
          {t("friendsBadge")}
        </span>
      );
    }
    if (effectiveStatus === "outgoing_pending") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2.5 py-1 text-xs font-medium text-muted-foreground">
          <Clock className="h-3.5 w-3.5" />
          {t("requestSentBadge")}
        </span>
      );
    }
    if (effectiveStatus === "incoming_pending" && collector.friendship_id != null) {
      return (
        <div className="flex items-center gap-1.5">
          <Button
            size="sm"
            disabled={isBusy}
            onClick={() => void handleRespond(collector.friendship_id!, "accept", collector.user_id)}
            className="h-8 gap-1 text-xs"
          >
            <Check className="h-3.5 w-3.5" />
            {tProfile("accept") || "Accept"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={isBusy}
            onClick={() => void handleRespond(collector.friendship_id!, "reject", collector.user_id)}
            className="h-8 gap-1 text-xs text-destructive"
          >
            <X className="h-3.5 w-3.5" />
            {tProfile("reject") || "Reject"}
          </Button>
        </div>
      );
    }
    return (
      <Button
        size="sm"
        disabled={isBusy}
        onClick={() => void handleSendRequest(collector)}
        className="h-8 gap-1.5 text-xs"
      >
        {isBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <UserPlus className="h-3.5 w-3.5" />}
        {t("addFriend")}
      </Button>
    );
  };

  const renderCollectorCard = (collector: DiscoverableCollector) => {
    const profileHref = collector.collection_url;
    const label = collector.display_name || collector.username || collector.handle || "Collector";
    const subHandle = collector.is_federated
      ? collector.handle || collector.actor_uri
      : collector.username
        ? `@${collector.username}`
        : "";

    return (
      <div
        key={`${collector.is_federated ? "fed" : "loc"}-${collector.user_id}`}
        data-testid={`collector-card-${collector.username || collector.user_id}`}
        className="flex flex-col justify-between gap-4 rounded-xl border border-border/80 bg-card p-4 shadow-sm transition-colors hover:border-primary/40"
      >
        <div className="flex items-start gap-3">
          <Avatar
            src={collector.avatar_url || undefined}
            alt={label}
            fallback={label.charAt(0).toUpperCase()}
            size={44}
            className="shrink-0"
          />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              {profileHref ? (
                <Link href={profileHref} className="truncate font-semibold text-sm hover:text-primary hover:underline">
                  {label}
                </Link>
              ) : (
                <span className="truncate font-semibold text-sm">{label}</span>
              )}
              {collector.is_federated && (
                <span className="inline-flex items-center gap-0.5 rounded bg-secondary px-1.5 py-0.5 text-[10px] font-medium text-secondary-foreground">
                  <Globe className="h-2.5 w-2.5" /> {tProfile("fediverse") || "Fediverse"}
                </span>
              )}
              {collector.visibility === "friends_only" && (
                <span className="inline-flex items-center rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                  {tProfile("friendsOnly") || "Friends Only"}
                </span>
              )}
            </div>
            {subHandle && <p className="truncate font-mono text-xs text-muted-foreground mt-0.5">{subHandle}</p>}
            {collector.bio && <p className="mt-1.5 line-clamp-2 text-xs text-muted-foreground">{collector.bio}</p>}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-3">
          <div className="flex items-center gap-3 text-xs text-muted-foreground">
            {collector.visible_item_count !== null && collector.visible_item_count !== undefined && (
              <span className="inline-flex items-center gap-1 font-medium text-foreground">
                <BookOpen className="h-3.5 w-3.5 text-primary" />
                {t("itemsCount", { count: collector.visible_item_count })}
              </span>
            )}
            {profileHref && (
              <Link href={profileHref} className="inline-flex items-center gap-1 text-primary hover:underline">
                {t("viewCollection")} <ExternalLink className="h-3 w-3" />
              </Link>
            )}
          </div>
          {renderCollectorAction(collector)}
        </div>
      </div>
    );
  };

  if (remoteActorId) {
    return (
      <div className="min-h-screen bg-background flex flex-col">
        <Navbar />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
          <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <Button
                variant="outline"
                size="sm"
                onClick={() => router.push("/friends?tab=friends")}
                className="gap-1.5"
              >
                <ArrowLeft className="h-4 w-4" /> {t("backToFriends")}
              </Button>
              <div>
                <h1 className="font-serif text-2xl font-bold">
                  {remoteData?.actor?.display_name || remoteData?.actor?.handle || t("remoteCollectionTitle")}
                </h1>
                {remoteData?.actor?.handle && (
                  <p className="font-mono text-xs text-muted-foreground">{remoteData.actor.handle}</p>
                )}
              </div>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setRemoteRefreshTick(prev => prev + 1)}
              disabled={remoteLoading}
              className="gap-1.5"
            >
              <RefreshCw className={`h-4 w-4 ${remoteLoading ? "animate-spin" : ""}`} />
              {t("refreshRemote")}
            </Button>
          </div>

          {!isLoggedIn && !isProfileLoading ? (
            <EmptyState title={t("signInRequiredTitle")} description={t("signInRequiredDesc")} icon={Users} />
          ) : remoteLoading && !remoteData ? (
            <div className="flex justify-center py-16">
              <Loader2 className="h-7 w-7 animate-spin text-primary" />
            </div>
          ) : remoteError ? (
            <EmptyState title={t("remoteLoadError")} description={remoteError} icon={Globe} />
          ) : !remoteData || remoteData.items.length === 0 ? (
            <EmptyState title={t("remoteEmptyTitle")} description={t("remoteEmptyDesc")} icon={BookOpen} />
          ) : (
            <div className="space-y-6">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {remoteData.items.map((item, idx) => (
                  <div
                    key={String(item.id ?? idx)}
                    className="rounded-xl border border-border bg-card p-4 shadow-sm flex flex-col justify-between gap-2"
                  >
                    <div>
                      <h3 className="font-serif text-base font-semibold leading-snug">
                        {item.name || item.title || "Untitled item"}
                      </h3>
                      {item.content_type && (
                        <p className="mt-1 text-xs uppercase tracking-wide text-muted-foreground">
                          {item.content_type}
                        </p>
                      )}
                      {item.summary && (
                        <p className="mt-2 line-clamp-3 text-xs text-muted-foreground">{item.summary}</p>
                      )}
                    </div>
                    {(() => {
                      const safeUrl = isSafeHttpUrl(item.url);
                      if (!safeUrl) return null;
                      return (
                        <a
                          href={safeUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline pt-2"
                        >
                          {t("openSource")} <ExternalLink className="h-3 w-3" />
                        </a>
                      );
                    })()}
                  </div>
                ))}
              </div>
              {remoteData.total > 20 && (
                <div className="flex items-center justify-between pt-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={remoteOffset === 0}
                    onClick={() => setRemoteOffset(prev => Math.max(0, prev - 20))}
                  >
                    {t("previous")}
                  </Button>
                  <span className="text-xs text-muted-foreground">
                    {remoteOffset + 1}–{Math.min(remoteOffset + remoteData.items.length, remoteData.total)} /{" "}
                    {remoteData.total}
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={remoteOffset + remoteData.items.length >= remoteData.total}
                    onClick={() => setRemoteOffset(prev => prev + 20)}
                  >
                    {t("next")}
                  </Button>
                </div>
              )}
            </div>
          )}
        </main>
        <Footer />
      </div>
    );
  }

  const pendingCount = friendsData.incoming.length + friendsData.outgoing.length;

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <Navbar />
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">
        <div className="mb-8 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="font-serif text-3xl font-bold tracking-tight flex items-center gap-2.5">
              <Users className="h-7 w-7 text-primary" />
              {t("title")}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">{t("subtitle")}</p>
          </div>
          {isLoggedIn && (
            <Button asChild variant="outline" size="sm" className="self-start sm:self-auto gap-1.5">
              <Link href="/collection?scope=friends">
                <BookOpen className="h-4 w-4" />
                {t("browseAllFriendsItems")}
              </Link>
            </Button>
          )}
        </div>

        {/* Navigation Tabs */}
        <div
          role="tablist"
          aria-label={t("title")}
          className="mb-6 flex flex-wrap gap-1 border-b border-border pb-px text-sm font-medium"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "find"}
            onClick={() => switchTab("find")}
            className={`flex items-center gap-1.5 border-b-2 px-4 py-2.5 transition-colors ${
              activeTab === "find"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <Search className="h-4 w-4" />
            {t("tabFind")}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "friends"}
            onClick={() => switchTab("friends")}
            className={`flex items-center gap-1.5 border-b-2 px-4 py-2.5 transition-colors ${
              activeTab === "friends"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <Users className="h-4 w-4" />
            {t("tabFriends")} ({friendsData.accepted.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "requests"}
            onClick={() => switchTab("requests")}
            className={`flex items-center gap-1.5 border-b-2 px-4 py-2.5 transition-colors ${
              activeTab === "requests"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <UserPlus className="h-4 w-4" />
            {t("tabRequests")} ({pendingCount})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "directory"}
            onClick={() => switchTab("directory")}
            className={`flex items-center gap-1.5 border-b-2 px-4 py-2.5 transition-colors ${
              activeTab === "directory"
                ? "border-primary text-primary font-semibold"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <Compass className="h-4 w-4" />
            {t("tabDirectory")}
          </button>
        </div>

        {/* Tab 1: Find Friends */}
        {activeTab === "find" && (
          <section className="space-y-6">
            {!isLoggedIn && !isProfileLoading ? (
              <div className="rounded-xl border border-border bg-card p-6 text-center space-y-3">
                <p className="text-sm text-muted-foreground">{t("signInToSearchHint")}</p>
                <Button asChild size="sm">
                  <Link href="/login">{t("signInToConnect")}</Link>
                </Button>
              </div>
            ) : (
              <>
                <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                  <label htmlFor="find-friends-input" className="block text-sm font-medium mb-2">
                    {t("searchLabel")}
                  </label>
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <input
                      id="find-friends-input"
                      type="text"
                      value={searchQuery}
                      onChange={e => setSearchQuery(e.target.value)}
                      placeholder={t("searchPlaceholder")}
                      className="h-10 w-full rounded-lg border border-input bg-background pl-9 pr-4 text-sm focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                  </div>
                  <p className="mt-2 text-xs text-muted-foreground">{t("privacySearchNote")}</p>
                </div>

                {searchError && (
                  <div
                    role="alert"
                    className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive"
                  >
                    {searchError}
                  </div>
                )}

                {searchLoading ? (
                  <div className="flex justify-center py-10">
                    <Loader2 className="h-6 w-6 animate-spin text-primary" />
                  </div>
                ) : debouncedQuery.length >= 2 ? (
                  searchResults.length > 0 ? (
                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                      {searchResults.map(renderCollectorCard)}
                    </div>
                  ) : (
                    <EmptyState
                      title={t("noSearchResultsTitle")}
                      description={t("noSearchResultsDesc")}
                      icon={Search}
                    />
                  )
                ) : (
                  <div className="text-center py-8 text-sm text-muted-foreground">{t("typeTwoCharsHint")}</div>
                )}

                <form
                  onSubmit={e => void handleDirectInvite(e)}
                  className="rounded-xl border border-border bg-card p-5 shadow-sm"
                >
                  <label htmlFor="direct-invite-input" className="block text-sm font-medium mb-2">
                    {t("directInviteLabel")}
                  </label>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                      id="direct-invite-input"
                      type="text"
                      value={directIdentifier}
                      onChange={e => setDirectIdentifier(e.target.value)}
                      placeholder={t("directInvitePlaceholder")}
                      className="h-10 flex-1 rounded-lg border border-input bg-background px-3.5 text-sm focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                    <Button
                      type="submit"
                      disabled={directSubmitting || !directIdentifier.trim()}
                      className="h-10 gap-1.5"
                    >
                      {directSubmitting ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <UserPlus className="h-4 w-4" />
                      )}
                      {t("directInviteSubmit")}
                    </Button>
                  </div>
                  <p className="mt-2 text-xs text-muted-foreground">{t("directInviteNote")}</p>
                </form>
              </>
            )}
          </section>
        )}

        {/* Tab 2: Friends & Collections */}
        {activeTab === "friends" && (
          <section className="space-y-4">
            {friendsLoading ? (
              <div className="flex justify-center py-10">
                <Loader2 className="h-6 w-6 animate-spin text-primary" />
              </div>
            ) : friendsData.accepted.length === 0 ? (
              <EmptyState
                title={tProfile("noFriends") || "No friends connected yet."}
                description={t("noFriendsDesc")}
                icon={Users}
              />
            ) : (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                {friendsData.accepted.map((friend: FriendEntry) => {
                  const targetUrl =
                    friend.collection_url ||
                    (friend.is_federated ? `/friends?remote=${friend.user_id}` : `/u/${friend.username}`);
                  return (
                    <div
                      key={friend.friendship_id}
                      data-testid={`accepted-friend-${friend.username}`}
                      className="flex flex-col justify-between gap-4 rounded-xl border border-border/80 bg-card p-4 shadow-sm"
                    >
                      <div className="flex items-start gap-3">
                        <Avatar
                          src={friend.avatar_url || undefined}
                          alt={friend.display_name || friend.username}
                          fallback={(friend.display_name || friend.username || "U").charAt(0).toUpperCase()}
                          size={44}
                        />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Link
                              href={targetUrl}
                              className="truncate font-semibold text-sm hover:text-primary hover:underline"
                            >
                              {friend.display_name || friend.username}
                            </Link>
                            {friend.is_federated && (
                              <span className="inline-flex items-center gap-0.5 rounded bg-secondary px-1.5 py-0.5 text-[10px] font-medium text-secondary-foreground">
                                <Globe className="h-2.5 w-2.5" /> {tProfile("fediverse") || "Fediverse"}
                              </span>
                            )}
                          </div>
                          <p className="truncate font-mono text-xs text-muted-foreground mt-0.5">
                            {friend.handle || `@${friend.username}`}
                          </p>
                          {typeof friend.visible_item_count === "number" && (
                            <p className="mt-1 text-xs text-muted-foreground">
                              {t("itemsCount", { count: friend.visible_item_count })}
                            </p>
                          )}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <Button asChild size="sm" variant="outline" className="h-8 text-xs">
                            <Link href={targetUrl}>{t("viewCollection")}</Link>
                          </Button>
                          {!friend.is_federated && friend.username && (
                            <Button asChild size="sm" variant="secondary" className="h-8 text-xs">
                              <Link
                                href={`/collection?scope=friends&owner_username=${encodeURIComponent(friend.username)}`}
                              >
                                {t("filterInCollection")}
                              </Link>
                            </Button>
                          )}
                        </div>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busyKey === String(friend.friendship_id)}
                          onClick={() => void handleRemove(friend.friendship_id, friend.user_id)}
                          className="h-8 text-xs text-muted-foreground hover:text-destructive gap-1"
                        >
                          <UserX className="h-3.5 w-3.5" />
                          {tProfile("remove") || "Remove"}
                        </Button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        )}

        {/* Tab 3: Pending Requests */}
        {activeTab === "requests" && (
          <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
              <h2 className="font-serif text-lg font-semibold mb-4">
                {tProfile("incomingRequests") || "Incoming"} ({friendsData.incoming.length})
              </h2>
              {friendsData.incoming.length === 0 ? (
                <p className="py-6 text-center text-xs text-muted-foreground">
                  {tProfile("noRequests") || "No pending incoming requests."}
                </p>
              ) : (
                <ul className="space-y-3">
                  {friendsData.incoming.map(req => (
                    <li
                      key={req.friendship_id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/30 p-3"
                    >
                      <div className="min-w-0">
                        {req.collection_url ? (
                          <Link
                            href={req.collection_url}
                            className="font-medium text-sm hover:text-primary hover:underline"
                          >
                            {req.display_name || req.username}
                          </Link>
                        ) : (
                          <p className="font-medium text-sm">{req.display_name || req.username}</p>
                        )}
                        <p className="truncate font-mono text-xs text-muted-foreground">@{req.username}</p>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Button
                          size="sm"
                          disabled={busyKey === String(req.friendship_id)}
                          onClick={() => void handleRespond(req.friendship_id, "accept", req.user_id)}
                          className="h-8 text-xs gap-1"
                        >
                          <Check className="h-3.5 w-3.5" />
                          {tProfile("accept") || "Accept"}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busyKey === String(req.friendship_id)}
                          onClick={() => void handleRespond(req.friendship_id, "reject", req.user_id)}
                          className="h-8 text-xs text-destructive gap-1"
                        >
                          <X className="h-3.5 w-3.5" />
                          {tProfile("reject") || "Reject"}
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
              <h2 className="font-serif text-lg font-semibold mb-4">
                {tProfile("outgoingRequests") || "Outgoing"} ({friendsData.outgoing.length})
              </h2>
              {friendsData.outgoing.length === 0 ? (
                <p className="py-6 text-center text-xs text-muted-foreground">
                  {tProfile("noOutgoingRequests") || "No outgoing requests."}
                </p>
              ) : (
                <ul className="space-y-3">
                  {friendsData.outgoing.map(req => (
                    <li
                      key={req.friendship_id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/30 p-3"
                    >
                      <div className="min-w-0">
                        {req.collection_url ? (
                          <Link
                            href={req.collection_url}
                            className="font-medium text-sm hover:text-primary hover:underline"
                          >
                            {req.display_name || req.username}
                          </Link>
                        ) : (
                          <p className="font-medium text-sm">{req.display_name || req.username}</p>
                        )}
                        <p className="truncate font-mono text-xs text-muted-foreground">@{req.username}</p>
                      </div>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={busyKey === String(req.friendship_id)}
                        onClick={() => void handleRemove(req.friendship_id, req.user_id)}
                        className="h-8 text-xs text-muted-foreground hover:text-destructive gap-1 shrink-0"
                      >
                        <X className="h-3.5 w-3.5" />
                        {t("cancel")}
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        )}

        {/* Tab 4: Community Collectors Directory */}
        {activeTab === "directory" && (
          <section className="space-y-5">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-sm text-muted-foreground">{t("directoryDesc")}</p>
              <div className="relative w-full sm:w-72">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <input
                  type="text"
                  value={directoryQuery}
                  onChange={e => {
                    setDirectoryOffset(0);
                    setDirectoryQuery(e.target.value);
                  }}
                  placeholder={t("directoryFilterPlaceholder")}
                  className="h-9 w-full rounded-lg border border-input bg-background pl-9 pr-3 text-sm focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary"
                />
              </div>
            </div>

            {directoryLoading ? (
              <div className="flex justify-center py-10">
                <Loader2 className="h-6 w-6 animate-spin text-primary" />
              </div>
            ) : directoryData.items.length === 0 ? (
              <EmptyState title={t("directoryEmptyTitle")} description={t("directoryEmptyDesc")} icon={Compass} />
            ) : (
              <>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                  {directoryData.items.map(renderCollectorCard)}
                </div>
                {directoryData.total > 12 && (
                  <div className="flex items-center justify-between pt-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={directoryOffset === 0}
                      onClick={() => setDirectoryOffset(prev => Math.max(0, prev - 12))}
                    >
                      {t("previous")}
                    </Button>
                    <span className="text-xs text-muted-foreground">
                      {directoryOffset + 1}–
                      {Math.min(directoryOffset + directoryData.items.length, directoryData.total)} /{" "}
                      {directoryData.total}
                    </span>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={directoryOffset + directoryData.items.length >= directoryData.total}
                      onClick={() => setDirectoryOffset(prev => prev + 12)}
                    >
                      {t("next")}
                    </Button>
                  </div>
                )}
              </>
            )}
          </section>
        )}
      </main>
      <Footer />
    </div>
  );
}
