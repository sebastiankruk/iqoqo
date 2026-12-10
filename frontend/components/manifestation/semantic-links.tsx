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

import { useState } from "react";
import { useTranslations } from "next-intl";
import {
  BookMarked,
  CheckCircle2,
  Database,
  Disc3,
  ExternalLink,
  Globe,
  Link2,
  Loader2,
  MapPin,
  Music,
  Plus,
  RefreshCw,
  Share2,
  Sparkles,
  Trash2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  useCreateSemanticLink,
  useDeleteSemanticLink,
  useDeleteSemanticLinkById,
  useEntitySemanticLinks,
  useSemanticLinks,
  useTriggerRelink,
} from "@/lib/api/hooks";
import type { FormalLodAuthority, SemanticLink, SemanticLinkEntityType } from "@/types/frbr";
import { toast } from "sonner";

export interface SemanticLinksProps {
  manifestationId?: number;
  entityType?: SemanticLinkEntityType;
  entityId?: number;
  workId?: number | null;
  expressionId?: number | null;
  canEdit?: boolean;
  compact?: boolean;
}

const FORMAL_AUTHORITY_OPTIONS: ReadonlyArray<{ value: FormalLodAuthority; labelKey: string }> = [
  { value: "wikidata", labelKey: "authorities.wikidata" },
  { value: "dbpedia", labelKey: "authorities.dbpedia" },
  { value: "viaf", labelKey: "authorities.viaf" },
  { value: "musicbrainz", labelKey: "authorities.musicbrainz" },
  { value: "discogs", labelKey: "authorities.discogs" },
  { value: "geonames", labelKey: "authorities.geonames" },
  { value: "wordnet", labelKey: "authorities.wordnet" },
  { value: "opencollections", labelKey: "authorities.opencollections" },
];

/**
 * Validate that an external URL uses an explicit `http:` or `https:` protocol.
 *
 * @param rawUrl - Candidate URL string.
 * @returns True when the URL is parseable and uses http(s).
 */
function isSafeExternalHref(rawUrl?: string | null): boolean {
  if (!rawUrl) return false;
  try {
    const parsed = new URL(rawUrl.trim());
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

/**
 * Extract a concise API error message for toast notifications.
 *
 * @param err - Unknown error object from mutation callbacks.
 * @param fallback - Translated fallback message.
 * @returns Human-readable error message.
 */
function getApiErrorMessage(err: unknown, fallback: string): string {
  if (err && typeof err === "object" && "response" in err) {
    const apiError = (err as { response?: { data?: { error?: unknown } } }).response?.data?.error;
    if (typeof apiError === "string" && apiError.trim()) {
      return apiError;
    }
  }
  if (err instanceof Error && err.message.trim()) {
    return err.message;
  }
  return fallback;
}

/**
 * Returns an icon, display name, and badge styling matching the external authority or `custom_url`.
 *
 * @param authority - The authority slug (e.g. `"dbpedia"`, `"wikidata"`, `"custom_url"`).
 * @param customUrlLabel - Translated label for `"custom_url"` links.
 * @returns Object with name, badgeVariant, badgeClass, and icon component.
 */
function getAuthorityConfig(authority: string, customUrlLabel: string) {
  switch (authority.toLowerCase()) {
    case "dbpedia":
      return {
        name: "DBpedia",
        badgeVariant: "default" as const,
        badgeClass: "bg-blue-600/10 text-blue-700 dark:text-blue-400 border-blue-200 dark:border-blue-800",
        icon: Globe,
      };
    case "wikidata":
      return {
        name: "Wikidata",
        badgeVariant: "default" as const,
        badgeClass: "bg-sky-600/10 text-sky-700 dark:text-sky-400 border-sky-200 dark:border-sky-800",
        icon: Database,
      };
    case "viaf":
      return {
        name: "VIAF",
        badgeVariant: "default" as const,
        badgeClass: "bg-indigo-600/10 text-indigo-700 dark:text-indigo-400 border-indigo-200 dark:border-indigo-800",
        icon: Share2,
      };
    case "musicbrainz":
      return {
        name: "MusicBrainz",
        badgeVariant: "default" as const,
        badgeClass: "bg-orange-600/10 text-orange-700 dark:text-orange-400 border-orange-200 dark:border-orange-800",
        icon: Music,
      };
    case "discogs":
      return {
        name: "Discogs",
        badgeVariant: "default" as const,
        badgeClass: "bg-slate-600/10 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700",
        icon: Disc3,
      };
    case "geonames":
      return {
        name: "GeoNames",
        badgeVariant: "default" as const,
        badgeClass:
          "bg-emerald-600/10 text-emerald-700 dark:text-emerald-400 border-emerald-200 dark:border-emerald-800",
        icon: MapPin,
      };
    case "wordnet":
      return {
        name: "WordNet",
        badgeVariant: "default" as const,
        badgeClass: "bg-purple-600/10 text-purple-700 dark:text-purple-400 border-purple-200 dark:border-purple-800",
        icon: BookMarked,
      };
    case "opencollections":
      return {
        name: "OpenCollections",
        badgeVariant: "default" as const,
        badgeClass: "bg-teal-600/10 text-teal-700 dark:text-teal-400 border-teal-200 dark:border-teal-800",
        icon: Globe,
      };
    case "custom_url":
      return {
        name: customUrlLabel,
        badgeVariant: "outline" as const,
        badgeClass: "bg-amber-500/10 text-amber-800 dark:text-amber-300 border-amber-300 dark:border-amber-700",
        icon: Link2,
      };
    default:
      return {
        name: authority,
        badgeVariant: "secondary" as const,
        badgeClass: "",
        icon: Globe,
      };
  }
}

const ENTITY_LEVEL_KEYS: Record<string, string> = {
  work: "levels.work",
  expression: "levels.expression",
  manifestation: "levels.manifestation",
  contributor: "levels.contributor",
};

/**
 * Interactive Linked Open Data panel displaying resolved external links and manual URLs
 * for a Manifestation, Work, Expression, or Contributor hierarchy.
 *
 * @param props - Component props.
 * @returns Rendered SemanticLinks card or compact panel.
 */
export function SemanticLinks({
  manifestationId,
  entityType,
  entityId,
  workId,
  expressionId,
  canEdit = false,
  compact = false,
}: SemanticLinksProps) {
  const t = useTranslations("SemanticLinks");
  const hasManifestationScope = Boolean(manifestationId && manifestationId > 0);
  const directType: SemanticLinkEntityType = entityType ?? (hasManifestationScope ? "manifestation" : "work");
  const directId = entityId ?? manifestationId ?? 0;

  const manifestationQuery = useSemanticLinks(manifestationId ?? 0);
  const entityQuery = useEntitySemanticLinks(directType, directId, !hasManifestationScope && directId > 0);

  const data = hasManifestationScope ? manifestationQuery.data : entityQuery.data;
  const isLoading = hasManifestationScope ? manifestationQuery.isLoading : entityQuery.isLoading;

  const relinkMutation = useTriggerRelink(manifestationId ?? 0);
  const deleteManifestationMutation = useDeleteSemanticLink(manifestationId ?? 0);
  const createMutation = useCreateSemanticLink({
    manifestationId,
    entityType: directType,
    entityId: directId,
  });
  const deleteByIdMutation = useDeleteSemanticLinkById({
    manifestationId,
    entityType: directType,
    entityId: directId,
  });

  const targetOptions: Array<{ type: SemanticLinkEntityType; id: number; labelKey: string }> = [];
  if (hasManifestationScope && manifestationId) {
    targetOptions.push({ type: "manifestation", id: manifestationId, labelKey: "levels.manifestation" });
    if (expressionId && expressionId > 0) {
      targetOptions.push({ type: "expression", id: expressionId, labelKey: "levels.expression" });
    }
    if (workId && workId > 0) {
      targetOptions.push({ type: "work", id: workId, labelKey: "levels.work" });
    }
  } else if (directId > 0) {
    targetOptions.push({ type: directType, id: directId, labelKey: ENTITY_LEVEL_KEYS[directType] || "levels.work" });
  }

  const defaultTargetType: SemanticLinkEntityType = targetOptions[0]?.type ?? directType;

  const [isAddOpen, setIsAddOpen] = useState(false);
  const [selectedTargetType, setSelectedTargetType] = useState<SemanticLinkEntityType>(defaultTargetType);
  const [authority, setAuthority] = useState<string>("wikidata");
  const [externalUri, setExternalUri] = useState("");
  const [prefLabel, setPrefLabel] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const handleRelink = () => {
    if (!hasManifestationScope) return;
    relinkMutation.mutate(undefined, {
      onSuccess: () => {
        toast.success(t("scanStarted"));
      },
      onError: () => {
        toast.error(t("scanFailed"));
      },
    });
  };

  const handleDelete = (link: SemanticLink) => {
    const callbacks = {
      onSuccess: () => {
        toast.success(t("linkDeleted"));
      },
      onError: () => {
        toast.error(t("deleteFailed"));
      },
    };
    if (hasManifestationScope) {
      deleteManifestationMutation.mutate(link.id, callbacks);
    } else {
      deleteByIdMutation.mutate(link.id, callbacks);
    }
  };

  const resetAddForm = () => {
    setIsAddOpen(false);
    setSelectedTargetType(defaultTargetType);
    setAuthority("wikidata");
    setExternalUri("");
    setPrefLabel("");
    setFormError(null);
  };

  const handleAddSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const trimmedUri = externalUri.trim();
    if (!isSafeExternalHref(trimmedUri)) {
      const msg = t("invalidUrl");
      setFormError(msg);
      toast.error(msg);
      return;
    }

    const chosenTarget = targetOptions.find(opt => opt.type === selectedTargetType) ?? targetOptions[0];
    if (!chosenTarget) return;

    setFormError(null);
    try {
      await createMutation.mutateAsync({
        entity_type: chosenTarget.type,
        entity_id: chosenTarget.id,
        authority,
        external_uri: trimmedUri,
        ...(prefLabel.trim() ? { pref_label: prefLabel.trim() } : {}),
      });
      toast.success(t("linkAdded"));
      resetAddForm();
    } catch (err) {
      const msg = getApiErrorMessage(err, t("addFailed"));
      setFormError(msg);
      toast.error(msg);
    }
  };

  const links = data?.links ?? [];
  const isDeleting = deleteManifestationMutation.isPending || deleteByIdMutation.isPending;

  const actionControls = canEdit ? (
    <div className="flex flex-wrap items-center gap-1.5 shrink-0">
      <Button
        type="button"
        variant={isAddOpen ? "secondary" : "outline"}
        size="sm"
        onClick={() => {
          setFormError(null);
          setIsAddOpen(prev => !prev);
        }}
        data-testid="semantic-links-add-button"
        className={
          compact
            ? "text-xs h-7 px-2.5 gap-1.5 shrink-0 whitespace-nowrap"
            : "text-xs h-8 gap-1.5 shrink-0 whitespace-nowrap"
        }
      >
        <Plus className="h-3.5 w-3.5 shrink-0" />
        <span>{t("addButton")}</span>
      </Button>
      {hasManifestationScope && (
        <Button
          variant="outline"
          size="sm"
          onClick={handleRelink}
          disabled={relinkMutation.isPending}
          className={
            compact
              ? "text-xs h-7 px-2.5 gap-1.5 shrink-0 self-start whitespace-nowrap"
              : "text-xs h-8 gap-1.5 shrink-0 self-start sm:self-auto whitespace-nowrap"
          }
          title={t("scanButton")}
        >
          {relinkMutation.isPending ? (
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
          ) : (
            <RefreshCw className="h-3.5 w-3.5 shrink-0" />
          )}
          <span>{relinkMutation.isPending ? t("scanning") : t("scanButton")}</span>
        </Button>
      )}
    </div>
  ) : null;

  const addLinkForm =
    canEdit && isAddOpen ? (
      <form
        noValidate
        onSubmit={handleAddSubmit}
        data-testid="semantic-links-add-form"
        className="mb-3 rounded-lg border border-border/80 bg-muted/20 p-3 space-y-2.5"
      >
        <div className="text-xs font-semibold text-foreground">{t("addFormTitle")}</div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {targetOptions.length > 1 && (
            <div>
              <label
                htmlFor="semantic-link-entity-type"
                className="block text-[11px] font-medium text-muted-foreground mb-1"
              >
                {t("targetLevelLabel")}
              </label>
              <select
                id="semantic-link-entity-type"
                name="entity_type"
                aria-label={t("targetLevelLabel")}
                value={selectedTargetType}
                onChange={e => setSelectedTargetType(e.target.value as SemanticLinkEntityType)}
                className="flex h-8 w-full rounded-md border border-input bg-background px-2.5 py-1 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {targetOptions.map(opt => (
                  <option key={opt.type} value={opt.type}>
                    {t(opt.labelKey)}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className={targetOptions.length > 1 ? "" : "sm:col-span-2"}>
            <label
              htmlFor="semantic-link-authority"
              className="block text-[11px] font-medium text-muted-foreground mb-1"
            >
              {t("authorityLabel")}
            </label>
            <select
              id="semantic-link-authority"
              name="authority"
              aria-label={t("authorityLabel")}
              value={authority}
              onChange={e => setAuthority(e.target.value)}
              className="flex h-8 w-full rounded-md border border-input bg-background px-2.5 py-1 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <optgroup label={t("formalLodGroup")}>
                {FORMAL_AUTHORITY_OPTIONS.map(opt => (
                  <option key={opt.value} value={opt.value}>
                    {t(opt.labelKey)}
                  </option>
                ))}
              </optgroup>
              <optgroup label={t("webReferenceGroup")}>
                <option value="custom_url">{t("authorities.custom_url")}</option>
              </optgroup>
            </select>
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="semantic-link-url" className="block text-[11px] font-medium text-muted-foreground mb-1">
              {t("urlLabel")}
            </label>
            <input
              id="semantic-link-url"
              name="external_uri"
              type="url"
              aria-label={t("urlLabel")}
              placeholder={t("urlPlaceholder")}
              value={externalUri}
              onChange={e => {
                setExternalUri(e.target.value);
                if (formError) setFormError(null);
              }}
              className="flex h-8 w-full rounded-md border border-input bg-background px-2.5 py-1 text-xs placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </div>

          <div className="sm:col-span-2">
            <label htmlFor="semantic-link-label" className="block text-[11px] font-medium text-muted-foreground mb-1">
              {t("labelLabel")}
            </label>
            <input
              id="semantic-link-label"
              name="pref_label"
              type="text"
              maxLength={500}
              aria-label={t("labelLabel")}
              placeholder={t("labelPlaceholder")}
              value={prefLabel}
              onChange={e => setPrefLabel(e.target.value)}
              className="flex h-8 w-full rounded-md border border-input bg-background px-2.5 py-1 text-xs placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </div>
        </div>

        {formError && (
          <p role="alert" data-testid="semantic-link-form-error" className="text-xs text-destructive">
            {formError}
          </p>
        )}

        <div className="flex items-center justify-end gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={resetAddForm} className="h-7 text-xs">
            {t("cancel")}
          </Button>
          <Button
            type="submit"
            size="sm"
            disabled={createMutation.isPending}
            data-testid="semantic-links-submit-button"
            className="h-7 text-xs gap-1.5"
          >
            {createMutation.isPending && <Loader2 className="h-3 w-3 animate-spin" />}
            <span>{createMutation.isPending ? t("saving") : t("saveLink")}</span>
          </Button>
        </div>
      </form>
    ) : null;

  const bodyContent = isLoading ? (
    <div className="space-y-2 py-1">
      <div className="h-8 w-full bg-muted/50 animate-pulse rounded-lg" />
      <div className="h-8 w-3/4 bg-muted/50 animate-pulse rounded-lg" />
    </div>
  ) : links.length === 0 ? (
    compact ? (
      <p className="text-[11px] text-muted-foreground italic">{t("noLinks")}</p>
    ) : (
      <div className="text-center py-5 px-4 border border-dashed rounded-lg bg-muted/10">
        <p className="text-xs font-medium text-muted-foreground">{t("noLinks")}</p>
        <p className="text-[11px] text-muted-foreground/75 mt-1">{t("noLinksHint")}</p>
      </div>
    )
  ) : (
    <div className="divide-y divide-border/60">
      {links.map(link => {
        const normAuthority = link.authority.toLowerCase();
        const config = getAuthorityConfig(normAuthority, t("authorities.custom_url"));
        const Icon = config.icon;
        const confidencePercent = Math.round((link.confidence || 0) * 100);
        const safeHref = isSafeExternalHref(link.external_uri);
        const isCustomUrl = normAuthority === "custom_url";
        const isManual = link.match_strategy === "manual";

        return (
          <div
            key={link.id}
            data-testid={`semantic-link-row-${link.id}`}
            className={`${compact ? "py-1.5" : "py-2.5"} first:pt-0 last:pb-0 flex items-center justify-between gap-3 group`}
          >
            <div className="flex items-center gap-2 min-w-0">
              <Badge
                variant={config.badgeVariant}
                data-testid={`semantic-link-badge-${normAuthority}`}
                className={`text-[11px] font-medium gap-1 px-2 py-0.5 ${config.badgeClass}`}
              >
                <Icon className="h-3 w-3" />
                <span>{config.name}</span>
              </Badge>

              <div className="flex flex-col min-w-0">
                {safeHref ? (
                  <a
                    href={link.external_uri}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-xs font-medium text-foreground hover:text-primary transition-colors flex items-center gap-1 truncate"
                    title={link.external_uri}
                  >
                    <span className="truncate">{link.pref_label || link.external_uri}</span>
                    <ExternalLink className="h-3 w-3 opacity-60 flex-shrink-0" />
                  </a>
                ) : (
                  <span className="text-xs font-medium text-muted-foreground truncate" title={link.external_uri}>
                    {link.pref_label || link.external_uri}
                  </span>
                )}
                <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground mt-0.5 flex-wrap">
                  <span>{isCustomUrl ? t("manual") : t("confidence", { score: confidencePercent })}</span>
                  {isManual && !isCustomUrl && (
                    <>
                      <span>•</span>
                      <span>{t("manual")}</span>
                    </>
                  )}
                  <span>•</span>
                  <span className="capitalize">{t(ENTITY_LEVEL_KEYS[link.entity_type] || "levels.manifestation")}</span>
                  {link.verified && (
                    <>
                      <span>•</span>
                      <span className="inline-flex items-center gap-0.5 text-emerald-600 dark:text-emerald-400 font-medium">
                        <CheckCircle2 className="h-2.5 w-2.5" />
                        {t("verified")}
                      </span>
                    </>
                  )}
                </div>
              </div>
            </div>

            {canEdit && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => handleDelete(link)}
                disabled={isDeleting}
                className="h-7 w-7 p-0 text-muted-foreground hover:text-destructive transition-colors opacity-70 group-hover:opacity-100"
                title={t("deleteLink")}
                aria-label={t("deleteLink")}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        );
      })}
    </div>
  );

  if (compact) {
    return (
      <div className="space-y-2.5" data-testid="semantic-links-compact">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <p className="text-[11px] leading-snug text-muted-foreground">{t("description")}</p>
          {actionControls}
        </div>
        {addLinkForm}
        {bodyContent}
      </div>
    );
  }

  return (
    <Card className="rounded-xl shadow-sm border border-border mt-6">
      <CardHeader className="pb-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 space-y-0">
        <div>
          <CardTitle className="text-base font-semibold flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" />
            {t("title")}
          </CardTitle>
          <CardDescription className="text-xs text-muted-foreground mt-0.5">{t("description")}</CardDescription>
        </div>
        {actionControls}
      </CardHeader>

      <CardContent className="pt-2">
        {addLinkForm}
        {bodyContent}
      </CardContent>
    </Card>
  );
}
