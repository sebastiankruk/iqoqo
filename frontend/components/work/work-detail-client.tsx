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

import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import {
  ArrowLeft,
  BookmarkCheck,
  BookmarkPlus,
  BookOpen,
  Disc,
  Film,
  Gamepad2,
  GitBranch,
  Layers,
  Loader2,
  Music,
  Newspaper,
  Plus,
  Sparkles,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { Footer } from "@/components/dashboard/footer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { WorkRollupBadge } from "@/components/work/work-rollup-badge";
import { SemanticLinks } from "@/components/manifestation/semantic-links";
import { PermissionName } from "@/lib/permissions";
import { resolveSchemaType } from "@/lib/schema-org";
import { getCoverTimestamp, getCoverUrl } from "@/lib/utils";
import { queryKeys, useProfile, useWork } from "@/lib/api/hooks";
import { useCreateWishlistItem, useDeleteWishlistItem, useWishlist, wishlistQueryKeys } from "@/lib/api/wishlist";
import { useResolvedRouteParam } from "@/lib/capacitor/route-params";
import type { WorkDetail, WorkDetailManifestation } from "@/types/frbr";

export interface WorkDetailClientProps {
  workId: number;
  initialWork?: WorkDetail | null;
}

/**
 * Normalizes authors to always be an array.
 * Handles cases where authors might be stored as a string instead of an array.
 *
 * @param authors - The authors value (string, array, or null/undefined)
 * @returns An array of author strings
 */
function normalizeAuthors(authors: unknown): string[] {
  const isReal = (value: string) => {
    const cleaned = value.trim().toLowerCase();
    return Boolean(cleaned) && cleaned !== "unknown" && cleaned !== "n/a" && cleaned !== "none";
  };
  if (!authors) return [];
  if (Array.isArray(authors)) return authors.filter((a): a is string => typeof a === "string" && isReal(a));
  if (typeof authors === "string" && isReal(authors)) return [authors.trim()];
  return [];
}

/**
 * Resolves an icon representing the physical format or content type.
 *
 * @param {string | null} [format] - Physical media format.
 * @param {string | null} [contentType] - FRBR content type.
 * @returns {JSX.Element} Lucide icon.
 */
function getFormatIcon(format?: string | null, contentType?: string | null) {
  const norm = (format || contentType || "").toLowerCase();
  if (norm.includes("audio") || norm.includes("music") || norm.includes("cd") || norm.includes("vinyl")) {
    return <Disc className="h-4 w-4" />;
  }
  if (
    norm.includes("movie") ||
    norm.includes("film") ||
    norm.includes("video") ||
    norm.includes("dvd") ||
    norm.includes("bluray")
  ) {
    return <Film className="h-4 w-4" />;
  }
  if (norm.includes("game")) {
    return <Gamepad2 className="h-4 w-4" />;
  }
  return <BookOpen className="h-4 w-4" />;
}

/**
 * Client component for rendering the detailed FRBR Work view.
 *
 * @param {WorkDetailClientProps} props - Component properties.
 * @returns {JSX.Element} Interactive Work detail UI.
 */
export function WorkDetailClient({ workId, initialWork }: WorkDetailClientProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const tWishlist = useTranslations("Wishlist");
  const tSerial = useTranslations("SerialIssues");
  const tGraph = useTranslations("graph");
  const routeId = useResolvedRouteParam("id");
  const effectiveId = workId && !isNaN(workId) && workId > 0 ? workId : routeId ? parseInt(routeId, 10) : 0;
  const { data: clientWork, isLoading } = useWork(effectiveId, initialWork);
  const work = clientWork ?? initialWork;
  const { data: profile } = useProfile();
  const { data: wishlistData } = useWishlist({ limit: 100 }, Boolean(profile && effectiveId > 0));
  const createWishlistMutation = useCreateWishlistItem();
  const deleteWishlistMutation = useDeleteWishlistItem();
  const existingWishlistEntry = (wishlistData?.data ?? []).find(entry => entry.work_id === work?.id);
  const isWishlistMutating = createWishlistMutation.isPending || deleteWishlistMutation.isPending;

  const handleToggleWishlist = async () => {
    if (!work?.id) return;
    try {
      if (existingWishlistEntry) {
        await deleteWishlistMutation.mutateAsync(existingWishlistEntry.id);
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: wishlistQueryKeys.all }),
          queryClient.invalidateQueries({ queryKey: ["manifestations"] }),
          queryClient.invalidateQueries({ queryKey: ["manifestation"] }),
          queryClient.invalidateQueries({ queryKey: queryKeys.work(work.id) }),
        ]);
        toast.success(tWishlist("removedFromWishlist"));
      } else {
        await createWishlistMutation.mutateAsync({ work_id: work.id });
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: wishlistQueryKeys.all }),
          queryClient.invalidateQueries({ queryKey: ["manifestations"] }),
          queryClient.invalidateQueries({ queryKey: ["manifestation"] }),
          queryClient.invalidateQueries({ queryKey: queryKeys.work(work.id) }),
        ]);
        toast.success(tWishlist("addedToWishlist"));
      }
    } catch {
      toast.error(existingWishlistEntry ? tWishlist("removeFromWishlistFailed") : "Failed to add to wishlist");
    }
  };

  if (isLoading || !work || !work.id) {
    return (
      <div className="flex min-h-screen flex-col bg-background text-foreground">
        <Navbar />
        <div className="flex-1 flex items-center justify-center">
          <Loader2 className="h-8 w-8 aspect-square shrink-0 animate-spin text-primary" />
        </div>
      </div>
    );
  }

  // Flatten all manifestations to find the primary cover
  const allManifestations: WorkDetailManifestation[] = [];
  for (const expr of work.expressions || []) {
    for (const m of expr.manifestations || []) {
      allManifestations.push(m);
    }
  }

  const resolveManifestationCover = (m: WorkDetailManifestation) =>
    getCoverUrl(m.cover_url || (m.meta?.cover_url as string | undefined) || undefined, getCoverTimestamp(m.meta));
  const primaryCoverUrl = allManifestations.map(resolveManifestationCover).find(Boolean);

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <Navbar />

      <main
        className="flex-1 pb-16"
        itemScope
        itemType="https://schema.org/CreativeWork"
        vocab="http://iflastandards.info/ns/frbr/frbrer/"
        typeof="Work"
        resource={`#work-${work.id}`}
        prefix="schema: https://schema.org/ frbr: http://iflastandards.info/ns/frbr/frbrer/"
      >
        {/* Top bar navigation */}
        <div className="border-b border-border/60 bg-muted/20">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => router.back()}
              className="gap-2 text-muted-foreground hover:text-foreground"
            >
              <ArrowLeft className="h-4 w-4" />
              <span>Back</span>
            </Button>
            <div className="flex items-center gap-2">
              <Button asChild size="sm" variant="outline" data-testid="explore-graph-link" className="gap-1.5">
                <Link href={`/graph?type=work&id=${work.id}`}>
                  <GitBranch className="h-3.5 w-3.5" />
                  <span>{tGraph("exploreGraph")}</span>
                </Link>
              </Button>
              <Badge
                variant="outline"
                className="hidden sm:inline-flex gap-1.5 px-3 py-1 font-mono text-xs uppercase tracking-wider"
              >
                <Layers className="h-3 w-3 text-primary" />
                FRBR Work #{work.id}
              </Badge>
            </div>
          </div>
        </div>

        {/* Hero Section */}
        <div className="border-b border-border/40 bg-gradient-to-b from-muted/30 to-background py-10 sm:py-14">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <div className="flex flex-col gap-8 md:flex-row md:items-start">
              {/* Cover Artwork */}
              <div className="relative mx-auto h-64 w-48 shrink-0 overflow-hidden rounded-xl border border-border/60 bg-muted/40 shadow-md md:mx-0">
                {primaryCoverUrl ? (
                  <Image
                    src={primaryCoverUrl}
                    alt={work.title}
                    fill
                    sizes="(max-width: 768px) 192px, 240px"
                    unoptimized
                    className="object-cover"
                    priority
                  />
                ) : (
                  <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-muted-foreground/60">
                    <Sparkles className="h-10 w-10 stroke-[1.5]" />
                    <span className="text-xs font-medium">Conceptual Work</span>
                  </div>
                )}
              </div>

              {/* Work Metadata Header */}
              <div className="flex flex-1 flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge
                      variant="secondary"
                      className="gap-1.5 px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wider"
                    >
                      {work.work_kind === "serial" ? (
                        <Newspaper className="h-3 w-3" />
                      ) : (
                        <Sparkles className="h-3 w-3" />
                      )}
                      {work.work_kind === "serial" ? "F18 Serial Work" : "Conceptual Work"}
                    </Badge>
                    {work.issn && (
                      <Badge variant="outline" data-testid="work-issn-badge" className="font-mono text-xs">
                        {tSerial("issnLabel", { issn: work.issn })}
                      </Badge>
                    )}
                    <WorkRollupBadge status={work.work_reading_status} />
                    <span className="text-xs text-muted-foreground">
                      {allManifestations.length} {allManifestations.length === 1 ? "edition" : "editions"}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    {work.work_kind === "serial" && (
                      <Button asChild size="sm" variant="default" data-testid="work-add-issue-cta" className="gap-1.5">
                        <Link
                          href={`/scan?format=magazine&manual=1&issn=${encodeURIComponent(work.issn || "")}&title=${encodeURIComponent(work.title)}`}
                        >
                          <Plus className="h-4 w-4" />
                          <span>{tSerial("addIssueCta")}</span>
                        </Link>
                      </Button>
                    )}
                    {profile && (
                      <Button
                        type="button"
                        variant={existingWishlistEntry ? "secondary" : "outline"}
                        size="sm"
                        disabled={isWishlistMutating}
                        onClick={handleToggleWishlist}
                        className="gap-1.5"
                      >
                        {isWishlistMutating ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : existingWishlistEntry ? (
                          <BookmarkCheck className="h-4 w-4 text-primary" />
                        ) : (
                          <BookmarkPlus className="h-4 w-4" />
                        )}
                        <span>
                          {existingWishlistEntry ? tWishlist("onWishlistRemove") : tWishlist("addToWishlist")}
                        </span>
                      </Button>
                    )}
                  </div>
                </div>

                <h1
                  className="font-serif text-3xl font-bold tracking-tight text-foreground sm:text-4xl"
                  property="schema:name"
                  itemProp="name"
                >
                  {work.title}
                </h1>

                {normalizeAuthors(work.authors).length > 0 && (
                  <div
                    className="flex flex-wrap items-center gap-1.5 text-lg font-medium text-muted-foreground"
                    property="schema:author"
                    typeof="Person"
                    itemProp="author"
                    itemScope
                    itemType="https://schema.org/Person"
                  >
                    <span>By</span>
                    {normalizeAuthors(work.authors).map((author, idx) => (
                      <span key={author} property="schema:name" itemProp="name">
                        <Link
                          href={`/collection?q=${encodeURIComponent(author)}`}
                          className="text-foreground transition-colors hover:text-primary hover:underline"
                        >
                          {author}
                        </Link>
                        {idx < work.authors.length - 1 && <span className="text-muted-foreground/60">, </span>}
                      </span>
                    ))}
                  </div>
                )}
                {/* Series Badges */}
                {work.series_memberships && work.series_memberships.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
                      Series:
                    </span>
                    {work.series_memberships.map(sm => (
                      <Link key={sm.series_work_id} href={`/work/${sm.series_work_id}`}>
                        <Badge
                          variant="outline"
                          className="bg-primary/5 hover:bg-primary/10 text-primary border-primary/20 transition-colors cursor-pointer gap-1.5 py-1 px-2.5 text-xs font-medium"
                        >
                          <Layers className="h-3 w-3" />
                          <span>{sm.title || `Series #${sm.series_work_id}`}</span>
                          <span className="text-muted-foreground font-normal">#{sm.sequence}</span>
                        </Badge>
                      </Link>
                    ))}
                  </div>
                )}

                {/* FRBR Hierarchy description */}
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  This page represents the conceptual FRBR Work entity. All expressions (translations, performances,
                  revisions) and physical manifestations (books, records, audiobooks) are linked below.
                </p>
              </div>
            </div>
          </div>
        </div>

        {/* Serial Issues Chronological Browser (F18_Serial_Work) */}
        {work.work_kind === "serial" && (
          <section data-testid="serial-issues-section" className="mx-auto max-w-6xl px-4 pt-8 sm:px-6">
            <div className="flex items-center justify-between border-b border-border/60 pb-3 mb-5">
              <h2 className="font-serif text-xl font-bold text-foreground">{tSerial("issuesInSerial")}</h2>
            </div>
            {allManifestations.length === 0 ? (
              <p className="text-sm text-muted-foreground">{tSerial("noIssuesRecorded")}</p>
            ) : (
              (() => {
                const sorted = [...allManifestations].sort((a, b) => {
                  const yDiff = (a.publication_year ?? 9999) - (b.publication_year ?? 9999);
                  if (yDiff !== 0) return yDiff;
                  const mDiff = (a.publication_month ?? 99) - (b.publication_month ?? 99);
                  if (mDiff !== 0) return mDiff;
                  return String(a.issue_number ?? "").localeCompare(String(b.issue_number ?? ""), undefined, {
                    numeric: true,
                  });
                });
                const groups = new Map<string, WorkDetailManifestation[]>();
                for (const m of sorted) {
                  const yrKey = m.publication_year ? String(m.publication_year) : tSerial("yearUnknown");
                  const list = groups.get(yrKey) ?? [];
                  list.push(m);
                  groups.set(yrKey, list);
                }
                return (
                  <div className="space-y-6">
                    {Array.from(groups.entries()).map(([yr, issues]) => (
                      <div key={yr} className="space-y-2.5">
                        <h3 className="text-sm font-bold uppercase tracking-wider text-muted-foreground">{yr}</h3>
                        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                          {issues.map(issue => {
                            const issueLabel =
                              issue.cumulative_issue_number != null
                                ? tSerial("cumulativeIssueBadge", {
                                    issue: issue.issue_number || "?",
                                    cumulative: String(issue.cumulative_issue_number),
                                  })
                                : issue.issue_number
                                  ? tSerial("issueBadge", { issue: issue.issue_number })
                                  : issue.full_barcode || `#${issue.id}`;
                            const coverHeadline =
                              typeof issue.meta?.cover_headline === "string" ? issue.meta.cover_headline : null;
                            return (
                              <Link
                                key={issue.id}
                                href={`/manifestation/${issue.id}`}
                                data-testid={`serial-issue-card-${issue.id}`}
                                className="flex items-center justify-between gap-3 rounded-lg border border-border/60 bg-card px-4 py-3 text-sm transition-colors hover:border-primary/40 hover:bg-muted/40"
                              >
                                <div className="min-w-0 space-y-1">
                                  <div className="flex items-center gap-2">
                                    <Badge variant="secondary" className="font-mono text-xs">
                                      {issueLabel}
                                    </Badge>
                                    {issue.publication_month && (
                                      <span className="text-xs text-muted-foreground">
                                        {String(issue.publication_month).padStart(2, "0")}/{yr}
                                      </span>
                                    )}
                                  </div>
                                  {coverHeadline && (
                                    <p className="truncate text-xs text-foreground font-medium">{coverHeadline}</p>
                                  )}
                                  {issue.full_barcode && (
                                    <p className="font-mono text-[11px] text-muted-foreground">{issue.full_barcode}</p>
                                  )}
                                </div>
                                {issue.user_owns && (
                                  <Badge variant="default" className="shrink-0 text-[10px]">
                                    Owned
                                  </Badge>
                                )}
                              </Link>
                            );
                          })}
                        </div>
                      </div>
                    ))}
                  </div>
                );
              })()
            )}
          </section>
        )}

        {/* Expressions & Manifestations Section */}
        <div className="mx-auto max-w-6xl px-4 pt-10 sm:px-6">
          <div className="space-y-10">
            {work.expressions && work.expressions.length > 0 ? (
              work.expressions.map((expr, exprIdx) => {
                const exprTitle = `${expr.language ? expr.language.toUpperCase() + " " : ""}${expr.content_type || "Realization"}`;
                return (
                  <div
                    key={expr.id || exprIdx}
                    className="space-y-4 rounded-xl border border-border/60 bg-card p-6 shadow-sm"
                    itemProp="hasExpression"
                    vocab="http://iflastandards.info/ns/frbr/frbrer/"
                    typeof="Expression"
                    resource={`#expression-${expr.id}`}
                  >
                    {/* Expression Subheading */}
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/50 pb-3">
                      <div className="flex items-center gap-2">
                        <Badge variant="outline" className="font-semibold capitalize">
                          {exprTitle}
                        </Badge>
                        {expr.is_live_performance && (
                          <Badge variant="secondary" className="gap-1 text-xs">
                            <Music className="h-3 w-3" />
                            Live Performance
                          </Badge>
                        )}
                      </div>
                      <Link
                        href={`/expression/${expr.id}`}
                        className="text-xs text-muted-foreground transition-colors hover:text-primary hover:underline"
                      >
                        Expression #{expr.id} Details &rarr;
                      </Link>
                    </div>

                    {/* Manifestations Grid */}
                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                      {expr.manifestations && expr.manifestations.length > 0 ? (
                        expr.manifestations.map(m => {
                          const mSchemaType = resolveSchemaType(expr.content_type, expr.kind, m.format);
                          const cover = resolveManifestationCover(m);
                          return (
                            <Link
                              key={m.id}
                              href={`/manifestation/${m.id}`}
                              className="group flex gap-4 rounded-lg border border-border/40 bg-background/60 p-3 transition-all hover:border-primary/40 hover:bg-muted/40 hover:shadow-sm"
                              itemProp="workExample"
                              itemScope
                              itemType={`https://schema.org/${mSchemaType}`}
                              typeof="Manifestation"
                              resource={`#manifestation-${m.id}`}
                            >
                              {/* Manifestation thumbnail */}
                              <div className="relative h-24 w-18 shrink-0 overflow-hidden rounded-md border border-border/60 bg-muted/40">
                                {cover ? (
                                  <Image
                                    src={cover}
                                    alt={m.title || work.title}
                                    fill
                                    sizes="72px"
                                    unoptimized
                                    className="object-cover transition-transform group-hover:scale-105"
                                  />
                                ) : (
                                  <div className="flex h-full w-full items-center justify-center text-muted-foreground/50">
                                    {getFormatIcon(m.format, expr.content_type)}
                                  </div>
                                )}
                              </div>

                              {/* Manifestation details */}
                              <div className="flex flex-1 flex-col justify-between overflow-hidden">
                                <div>
                                  <div className="flex items-center gap-1.5">
                                    <span className="text-muted-foreground">
                                      {getFormatIcon(m.format, expr.content_type)}
                                    </span>
                                    <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                                      {m.format || expr.content_type || "Edition"}
                                    </span>
                                    {m.user_owns && (
                                      <Badge variant="default" className="ml-auto px-1.5 py-0 text-[10px]">
                                        Owned
                                      </Badge>
                                    )}
                                  </div>
                                  <h3
                                    className="mt-1 line-clamp-2 text-sm font-semibold text-foreground group-hover:text-primary"
                                    itemProp="name"
                                  >
                                    {m.title || work.title}
                                  </h3>
                                </div>

                                <div className="mt-2 text-xs text-muted-foreground">
                                  {m.publisher && <div>{m.publisher}</div>}
                                  <div className="flex items-center gap-2">
                                    {m.year && <span itemProp="datePublished">{m.year}</span>}
                                    {(m.isbn13 || m.ean) && (
                                      <span className="font-mono text-[11px] text-muted-foreground/80">
                                        {m.isbn13 || m.ean}
                                      </span>
                                    )}
                                  </div>
                                </div>
                              </div>
                            </Link>
                          );
                        })
                      ) : (
                        <p className="col-span-full py-4 text-center text-sm text-muted-foreground">
                          No manifestations recorded for this expression.
                        </p>
                      )}
                    </div>
                  </div>
                );
              })
            ) : (
              <div className="rounded-xl border border-dashed border-border/80 p-8 text-center text-muted-foreground">
                <Layers className="mx-auto mb-3 h-8 w-8 text-muted-foreground/60" />
                <p>No expressions or editions found for this work.</p>
              </div>
            )}
          </div>
        </div>

        {/* Work Linked Open Data & Reference Links */}
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <SemanticLinks
            entityType="work"
            entityId={work.id}
            canEdit={Boolean(profile?.permissions?.includes(PermissionName.WRITE_METADATA))}
          />
        </div>
      </main>

      <Footer />
    </div>
  );
}
