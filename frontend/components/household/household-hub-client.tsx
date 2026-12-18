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

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  Check,
  Copy,
  Home,
  Library,
  Link2,
  Loader2,
  LogOut,
  Plus,
  Share2,
  Trash2,
  UserMinus,
  Users,
} from "lucide-react";
import { toast } from "sonner";

import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { Footer } from "@/components/dashboard/footer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { useAppConfig, useProfile } from "@/lib/api/hooks";
import {
  createHousehold,
  createHouseholdInvite,
  deleteHousehold,
  getHouseholds,
  removeHouseholdMember,
  revokeHouseholdInvite,
  updateHouseholdMembership,
} from "@/lib/api/households";
import type { Household } from "@/types/frbr";

/**
 * Household / Family Shared Library Hub component (`/household`).
 *
 * @returns {JSX.Element} Rendered Household Hub client view
 */
export function HouseholdHubClient() {
  const t = useTranslations("HouseholdHub");
  const queryClient = useQueryClient();
  const { data: profile, isLoading: profileLoading } = useProfile();
  const { data: config } = useAppConfig();
  const isFederationHead = config?.federation_head_mode === true;

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [autoShareNew, setAutoShareNew] = useState(true);
  const [backfillExisting, setBackfillExisting] = useState(true);
  const [latestInviteUrls, setLatestInviteUrls] = useState<Record<number, string>>({});
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<
    | { type: "delete"; householdId: number; name: string }
    | { type: "unshare"; householdId: number; name: string }
    | { type: "remove"; householdId: number; memberUserId: string; isSelf: boolean; memberLabel: string }
    | null
  >(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const {
    data: households = [],
    isLoading,
    isError,
  } = useQuery({
    queryKey: ["households"],
    queryFn: () => getHouseholds(),
    enabled: Boolean(profile),
  });

  const refreshHouseholds = () => {
    void queryClient.invalidateQueries({ queryKey: ["households"] });
    void queryClient.invalidateQueries({ queryKey: ["items"] });
    void queryClient.invalidateQueries({ queryKey: ["stats"] });
  };

  const createMutation = useMutation({
    mutationFn: (payload: Parameters<typeof createHousehold>[0]) => createHousehold(payload),
    onSuccess: created => {
      setName("");
      setDescription("");
      toast.success(t("createdToast", { name: created.name }));
      refreshHouseholds();
    },
    onError: (err: Error) => {
      toast.error(err.message || t("actionFailed"));
    },
  });

  const membershipMutation = useMutation({
    mutationFn: ({
      householdId,
      payload,
    }: {
      householdId: number;
      payload: { auto_share_items?: boolean; backfill_existing_items?: boolean; unshare_existing_items?: boolean };
    }) => updateHouseholdMembership(householdId, payload),
    onSuccess: res => {
      toast.success(
        typeof res.affected_items === "number" && res.affected_items > 0
          ? t("itemsUpdatedToast", { count: res.affected_items })
          : t("preferencesSavedToast")
      );
      refreshHouseholds();
    },
    onError: (err: Error) => toast.error(err.message || t("actionFailed")),
  });

  const inviteMutation = useMutation({
    mutationFn: (householdId: number) => createHouseholdInvite(householdId, { role: "member", max_uses: 5 }),
    onSuccess: inv => {
      const origin = typeof window !== "undefined" ? window.location.origin : "";
      const fullUrl = inv.invite_path ? `${origin}${inv.invite_path}` : (inv.invite_url ?? "");
      if (fullUrl) {
        setLatestInviteUrls(prev => ({ ...prev, [inv.household_id]: fullUrl }));
      }
      toast.success(t("inviteCreatedToast"));
      refreshHouseholds();
    },
    onError: (err: Error) => toast.error(err.message || t("actionFailed")),
  });

  const revokeMutation = useMutation({
    mutationFn: ({ householdId, inviteId }: { householdId: number; inviteId: number }) =>
      revokeHouseholdInvite(householdId, inviteId),
    onSuccess: () => {
      toast.success(t("inviteRevokedToast"));
      refreshHouseholds();
    },
    onError: (err: Error) => toast.error(err.message || t("actionFailed")),
  });

  const removeMemberMutation = useMutation({
    mutationFn: ({ householdId, memberUserId }: { householdId: number; memberUserId: string }) =>
      removeHouseholdMember(householdId, memberUserId),
    onSuccess: () => {
      toast.success(t("memberRemovedToast"));
      refreshHouseholds();
    },
    onError: (err: Error) => toast.error(err.message || t("actionFailed")),
  });

  const deleteMutation = useMutation({
    mutationFn: (householdId: number) => deleteHousehold(householdId),
    onSuccess: () => {
      toast.success(t("deletedToast"));
      refreshHouseholds();
    },
    onError: (err: Error) => toast.error(err.message || t("actionFailed")),
  });

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = name.trim();
    if (!cleaned || createMutation.isPending) return;
    createMutation.mutate({
      name: cleaned,
      description: description.trim() || null,
      auto_share_items: autoShareNew,
      backfill_existing_items: backfillExisting,
    });
  };

  const handleCopyInvite = async (householdId: number, url: string) => {
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard) {
        await navigator.clipboard.writeText(url);
      }
      setCopiedId(householdId);
      toast.success(t("inviteCopiedToast"));
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = setTimeout(() => setCopiedId(null), 2000);
    } catch {
      toast.error(t("actionFailed"));
    }
  };

  const renderHouseholdCard = (hh: Household) => {
    const isOwner = hh.my_role === "owner";
    const latestUrl = latestInviteUrls[hh.id];

    return (
      <section
        key={hh.id}
        data-testid={`household-card-${hh.id}`}
        className="rounded-xl border border-border bg-card p-6 shadow-sm space-y-6"
      >
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-border pb-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5 flex-wrap">
              <Home className="h-5 w-5 text-primary" />
              <h2 className="font-serif text-2xl font-bold text-foreground">{hh.name}</h2>
              <Badge variant={isOwner ? "default" : "secondary"}>{isOwner ? t("ownerBadge") : t("memberBadge")}</Badge>
            </div>
            {hh.description && <p className="text-sm text-muted-foreground">{hh.description}</p>}
            <p className="text-xs text-muted-foreground">
              {t("summaryCounts", { members: hh.member_count, items: hh.shared_item_count })}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button asChild variant="default" size="sm" className="gap-1.5">
              <Link href={`/collection?scope=household&household_id=${hh.id}`}>
                <Library className="h-4 w-4" />
                {t("browseHomeLibrary")}
              </Link>
            </Button>
            {isOwner && !isFederationHead && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="text-destructive hover:text-destructive gap-1.5"
                disabled={deleteMutation.isPending}
                onClick={() => setPendingConfirm({ type: "delete", householdId: hh.id, name: hh.name })}
              >
                <Trash2 className="h-4 w-4" />
                {t("deleteHousehold")}
              </Button>
            )}
          </div>
        </div>

        {/* Sharing preferences */}
        {!isFederationHead && (
          <div className="rounded-lg border border-border bg-muted/30 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-sm font-semibold text-foreground">{t("sharingSettingsTitle")}</p>
                <p className="text-xs text-muted-foreground">{t("sharingSettingsDesc")}</p>
              </div>
              <label className="inline-flex items-center gap-2 text-sm font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={hh.auto_share_items}
                  disabled={membershipMutation.isPending}
                  onChange={e =>
                    membershipMutation.mutate({
                      householdId: hh.id,
                      payload: { auto_share_items: e.target.checked },
                    })
                  }
                  className="h-4 w-4 rounded border-input accent-primary"
                />
                <span>{t("autoShareToggle")}</span>
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={membershipMutation.isPending}
                onClick={() =>
                  membershipMutation.mutate({
                    householdId: hh.id,
                    payload: { backfill_existing_items: true },
                  })
                }
              >
                <Share2 className="h-3.5 w-3.5 mr-1.5" />
                {t("shareExistingButton")}
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={membershipMutation.isPending}
                onClick={() => setPendingConfirm({ type: "unshare", householdId: hh.id, name: hh.name })}
              >
                {t("unshareExistingButton")}
              </Button>
            </div>
          </div>
        )}

        {/* Members roster */}
        <div className="space-y-3">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
            <Users className="h-4 w-4" />
            {t("membersHeading")}
          </h3>
          <div className="divide-y divide-border rounded-lg border border-border">
            {hh.members.map(member => {
              const isSelf = profile?.id === member.user_id;
              const displayLabel =
                member.display_name || member.public_username || member.username || member.user_id.slice(0, 8);
              return (
                <div key={member.id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="font-medium text-foreground truncate">{displayLabel}</span>
                    {member.public_username && (
                      <span className="text-xs text-muted-foreground">@{member.public_username}</span>
                    )}
                    <Badge variant="outline" className="text-[11px]">
                      {member.role}
                    </Badge>
                    {isSelf && <Badge variant="secondary">{t("youBadge")}</Badge>}
                  </div>
                  {!isFederationHead && (isSelf || isOwner) && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      disabled={removeMemberMutation.isPending}
                      onClick={() =>
                        setPendingConfirm({
                          type: "remove",
                          householdId: hh.id,
                          memberUserId: member.user_id,
                          isSelf,
                          memberLabel: displayLabel,
                        })
                      }
                      className="text-xs text-muted-foreground hover:text-destructive"
                    >
                      {isSelf ? (
                        <>
                          <LogOut className="h-3.5 w-3.5 mr-1" />
                          {t("leaveHousehold")}
                        </>
                      ) : (
                        <>
                          <UserMinus className="h-3.5 w-3.5 mr-1" />
                          {t("removeMember")}
                        </>
                      )}
                    </Button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Invite links (owners only) */}
        {isOwner && !isFederationHead && (
          <div className="space-y-3 border-t border-border pt-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-foreground flex items-center gap-1.5">
                  <Link2 className="h-4 w-4 text-primary" />
                  {t("invitesHeading")}
                </h3>
                <p className="text-xs text-muted-foreground">{t("invitesDesc")}</p>
              </div>
              <Button
                type="button"
                size="sm"
                data-testid={`generate-invite-${hh.id}`}
                disabled={inviteMutation.isPending}
                onClick={() => inviteMutation.mutate(hh.id)}
              >
                <Plus className="h-4 w-4 mr-1.5" />
                {t("generateInvite")}
              </Button>
            </div>

            {latestUrl && (
              <div
                data-testid="generated-invite-box"
                className="flex items-center justify-between gap-2 rounded-lg border border-primary/30 bg-primary/5 p-3 text-xs"
              >
                <code className="truncate font-mono text-foreground">{latestUrl}</code>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void handleCopyInvite(hh.id, latestUrl)}
                >
                  {copiedId === hh.id ? <Check className="h-3.5 w-3.5 mr-1" /> : <Copy className="h-3.5 w-3.5 mr-1" />}
                  {copiedId === hh.id ? t("copiedButton") : t("copyButton")}
                </Button>
              </div>
            )}

            {hh.invites.length > 0 && (
              <div className="space-y-1.5 text-xs">
                {hh.invites.map(inv => (
                  <div
                    key={inv.id}
                    className="flex items-center justify-between gap-2 rounded-md border border-border/70 px-3 py-2"
                  >
                    <div className="flex items-center gap-2">
                      <Badge variant={inv.is_active ? "secondary" : "outline"}>
                        {inv.is_active ? t("inviteActive") : t("inviteInactive")}
                      </Badge>
                      <span className="text-muted-foreground">
                        {t("inviteUses", { used: inv.uses_count, max: inv.max_uses })}
                      </span>
                    </div>
                    {inv.is_active && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-xs text-destructive"
                        disabled={revokeMutation.isPending}
                        onClick={() => revokeMutation.mutate({ householdId: hh.id, inviteId: inv.id })}
                      >
                        {t("revokeInvite")}
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    );
  };

  return (
    <div className="min-h-screen flex flex-col bg-background">
      <Navbar />
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-8 sm:px-6 space-y-8">
        <header className="space-y-2">
          <div className="flex items-center gap-2.5">
            <Home className="h-6 w-6 text-primary" />
            <h1 className="font-serif text-3xl font-bold tracking-tight text-foreground">{t("title")}</h1>
          </div>
          <p className="text-sm text-muted-foreground">{t("subtitle")}</p>
        </header>

        {profileLoading || (Boolean(profile) && isLoading) ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : !profile ? (
          <EmptyState
            icon={Home}
            title={t("signInRequiredTitle")}
            description={t("signInRequiredDesc")}
            action={
              <Button asChild>
                <Link href="/login">{t("signInToConnect")}</Link>
              </Button>
            }
          />
        ) : isError ? (
          <EmptyState icon={Home} title={t("loadError")} description={t("actionFailed")} />
        ) : (
          <div className="space-y-8">
            {households.length > 0 && <div className="space-y-6">{households.map(renderHouseholdCard)}</div>}

            {!isFederationHead && (
              <section className="rounded-xl border border-border bg-card p-6 shadow-sm space-y-4">
                <div>
                  <h2 className="font-serif text-xl font-bold text-foreground">{t("createHeading")}</h2>
                  <p className="text-xs text-muted-foreground">{t("createDesc")}</p>
                </div>
                <form onSubmit={handleCreateSubmit} className="space-y-4">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <label htmlFor="household-name-input" className="text-xs font-medium text-foreground">
                        {t("nameLabel")}
                      </label>
                      <input
                        id="household-name-input"
                        type="text"
                        required
                        maxLength={120}
                        value={name}
                        onChange={e => setName(e.target.value)}
                        placeholder={t("namePlaceholder")}
                        className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <label htmlFor="household-desc-input" className="text-xs font-medium text-foreground">
                        {t("descriptionLabel")}
                      </label>
                      <input
                        id="household-desc-input"
                        type="text"
                        maxLength={500}
                        value={description}
                        onChange={e => setDescription(e.target.value)}
                        placeholder={t("descriptionPlaceholder")}
                        className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                      />
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-6 text-xs">
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={autoShareNew}
                        onChange={e => setAutoShareNew(e.target.checked)}
                        className="h-4 w-4 rounded border-input accent-primary"
                      />
                      <span>{t("autoShareToggle")}</span>
                    </label>
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={backfillExisting}
                        onChange={e => setBackfillExisting(e.target.checked)}
                        className="h-4 w-4 rounded border-input accent-primary"
                      />
                      <span>{t("backfillOnCreateLabel")}</span>
                    </label>
                  </div>
                  <Button type="submit" disabled={!name.trim() || createMutation.isPending}>
                    {createMutation.isPending ? (
                      <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
                    ) : (
                      <Plus className="h-4 w-4 mr-1.5" />
                    )}
                    {t("createButton")}
                  </Button>
                </form>
              </section>
            )}
          </div>
        )}
      </main>
      <Footer />
      <AlertDialog open={Boolean(pendingConfirm)} onOpenChange={open => !open && setPendingConfirm(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {pendingConfirm?.type === "delete"
                ? t("confirmDeleteTitle")
                : pendingConfirm?.type === "unshare"
                  ? t("confirmUnshareTitle")
                  : pendingConfirm?.isSelf
                    ? t("confirmLeaveTitle")
                    : t("confirmRemoveMemberTitle")}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {pendingConfirm?.type === "delete"
                ? t("confirmDeleteDesc", { name: pendingConfirm.name })
                : pendingConfirm?.type === "unshare"
                  ? t("confirmUnshareDesc", { name: pendingConfirm.name })
                  : pendingConfirm?.isSelf
                    ? t("confirmLeaveDesc")
                    : t("confirmRemoveMemberDesc", { name: pendingConfirm?.memberLabel ?? "" })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("confirmCancel")}</AlertDialogCancel>
            <AlertDialogAction
              data-testid="household-confirm-action-btn"
              onClick={() => {
                if (!pendingConfirm) return;
                if (pendingConfirm.type === "delete") {
                  deleteMutation.mutate(pendingConfirm.householdId);
                } else if (pendingConfirm.type === "unshare") {
                  membershipMutation.mutate({
                    householdId: pendingConfirm.householdId,
                    payload: { unshare_existing_items: true },
                  });
                } else {
                  removeMemberMutation.mutate({
                    householdId: pendingConfirm.householdId,
                    memberUserId: pendingConfirm.memberUserId,
                  });
                }
                setPendingConfirm(null);
              }}
            >
              {t("confirmProceed")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
