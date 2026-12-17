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
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { AlertTriangle, CheckCircle2, Home, Loader2, Users } from "lucide-react";
import { toast } from "sonner";

import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { Footer } from "@/components/dashboard/footer";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAppConfig, useProfile } from "@/lib/api/hooks";
import { acceptHouseholdInvite, previewHouseholdInvite } from "@/lib/api/households";
import { useResolvedRouteParam } from "@/lib/capacitor/route-params";

interface HouseholdJoinClientProps {
  token: string;
}

/**
 * Invite confirmation landing page rendered under Next.js (`/household/join/[token]`).
 *
 * Strictly non-mutating on GET / mount; joins only on explicit user click (POST).
 *
 * @param props - Route props with invite token
 * @returns {JSX.Element} Household invite confirmation view
 */
export function HouseholdJoinClient({ token }: HouseholdJoinClientProps) {
  const t = useTranslations("HouseholdHub");
  const router = useRouter();
  const queryClient = useQueryClient();
  const routeToken = useResolvedRouteParam("token");
  const resolvedToken = token && token !== "_placeholder" ? token : (routeToken ?? "");

  const { data: profile, isLoading: profileLoading } = useProfile();
  const { data: config } = useAppConfig();
  const isFederationHead = config?.federation_head_mode === true;

  const [autoShareItems, setAutoShareItems] = useState(true);
  const [backfillExisting, setBackfillExisting] = useState(false);

  const {
    data: preview,
    isLoading: previewLoading,
    isError: previewError,
  } = useQuery({
    queryKey: ["household-invite-preview", resolvedToken],
    queryFn: () => previewHouseholdInvite(resolvedToken),
    enabled: Boolean(resolvedToken),
    retry: false,
  });

  const acceptMutation = useMutation({
    mutationFn: () =>
      acceptHouseholdInvite(resolvedToken, {
        auto_share_items: autoShareItems,
        backfill_existing_items: backfillExisting,
      }),
    onSuccess: result => {
      void queryClient.invalidateQueries({ queryKey: ["households"] });
      void queryClient.invalidateQueries({ queryKey: ["items"] });
      void queryClient.invalidateQueries({ queryKey: ["stats"] });
      toast.success(t("joinedToast", { name: result.household.name }));
      router.push("/household");
    },
    onError: (err: Error) => {
      toast.error(err.message || t("actionFailed"));
    },
  });

  return (
    <div className="min-h-screen flex flex-col bg-background">
      <Navbar />
      <main className="mx-auto flex w-full max-w-xl flex-1 items-center justify-center px-4 py-12">
        <Card className="w-full shadow-lg">
          <CardHeader className="space-y-2">
            <div className="flex items-center gap-2 text-primary">
              <Home className="h-5 w-5" />
              <span className="text-xs font-semibold uppercase tracking-wider">{t("inviteCardEyebrow")}</span>
            </div>
            <CardTitle className="font-serif text-2xl">
              {preview ? preview.household_name : t("invitePageTitle")}
            </CardTitle>
            <CardDescription>{preview?.household_description || t("invitePageSubtitle")}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            {previewLoading ? (
              <div className="flex items-center justify-center py-8">
                <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
              </div>
            ) : previewError || !preview ? (
              <div
                data-testid="household-invite-invalid"
                className="flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm"
              >
                <AlertTriangle className="h-5 w-5 text-destructive shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <p className="font-semibold text-foreground">{t("inviteInvalidTitle")}</p>
                  <p className="text-xs text-muted-foreground">{t("inviteInvalidDesc")}</p>
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-center justify-between rounded-lg border border-border bg-muted/30 px-4 py-3 text-sm">
                  <span className="flex items-center gap-2 text-muted-foreground">
                    <Users className="h-4 w-4" />
                    {t("inviteMembersCount", { count: preview.member_count })}
                  </span>
                  <span className="text-xs font-medium capitalize text-foreground">
                    {t("inviteRoleLabel", { role: preview.role })}
                  </span>
                </div>

                {preview.already_member ? (
                  <div className="space-y-4">
                    <div className="flex items-center gap-2 text-sm text-green-600 dark:text-green-400">
                      <CheckCircle2 className="h-4 w-4" />
                      <span>{t("alreadyMemberMessage")}</span>
                    </div>
                    <Button asChild className="w-full">
                      <Link href="/household">{t("openHouseholdHub")}</Link>
                    </Button>
                  </div>
                ) : profileLoading ? (
                  <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                ) : !profile ? (
                  <div className="space-y-3">
                    <p className="text-xs text-muted-foreground">{t("signInToAcceptHint")}</p>
                    <Button asChild className="w-full">
                      <Link href={`/login?redirect=${encodeURIComponent(`/household/join/${resolvedToken}`)}`}>
                        {t("signInToConnect")}
                      </Link>
                    </Button>
                  </div>
                ) : isFederationHead ? (
                  <p className="text-xs text-muted-foreground">{t("federationHeadReadOnly")}</p>
                ) : (
                  <div className="space-y-4">
                    <div className="space-y-2 text-xs">
                      <label className="flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={autoShareItems}
                          onChange={e => setAutoShareItems(e.target.checked)}
                          className="h-4 w-4 rounded border-input accent-primary"
                        />
                        <span>{t("autoShareToggle")}</span>
                      </label>
                      <label className="flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={backfillExisting}
                          onChange={e => setBackfillExisting(e.target.checked)}
                          className="h-4 w-4 rounded border-input accent-primary"
                        />
                        <span>{t("backfillOnCreateLabel")}</span>
                      </label>
                    </div>
                    <Button
                      type="button"
                      className="w-full"
                      data-testid="join-household-confirm"
                      disabled={acceptMutation.isPending}
                      onClick={() => acceptMutation.mutate()}
                    >
                      {acceptMutation.isPending && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                      {t("joinHouseholdButton")}
                    </Button>
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>
      </main>
      <Footer />
    </div>
  );
}
