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
/**
 * Manual entry form component for adding items when lookup fails.
 *
 * @module components/scanner/manual-entry-form
 */
"use client";

import React from "react";
import { Save, X, ImagePlus, Loader2, Search, Camera, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { toast } from "sonner";
import { apiFetch } from "@/lib/api/client";

import { ScanFormat, SCAN_FORMATS } from "@/types/frbr";
import { MEDIA_REGISTRY } from "@/lib/media";
import { RequestNewTypeModal } from "@/components/social/request-new-type-modal";

export interface ManualEntryData {
  title: string;
  authors: string;
  identifier: string;
  publisher: string;
  year: string;
  format: ScanFormat;
  coverFile?: File | null;
  issn?: string;
  issueNumber?: string;
  cumulativeIssueNumber?: string;
  publicationMonth?: string;
  eanAddon?: string;
  coverHeadline?: string;
}

export interface ManualEntryFormProps {
  onSubmit: (data: ManualEntryData) => Promise<void>;
  onCancel: () => void;
  initialIdentifier?: string;
  initialFormat?: ScanFormat;
  initialTitle?: string;
  initialAuthors?: string;
  initialPublisher?: string;
  initialYear?: string;
  initialIssn?: string;
  initialIssueNumber?: string;
  initialCumulativeIssueNumber?: string;
  initialPublicationMonth?: string;
  initialEanAddon?: string;
  initialCoverHeadline?: string;
  initialCoverFile?: File | null;
}

/**
 * A form component for manually entering item metadata.
 *
 * @param props - Component props
 * @param props.onSubmit - Callback for form submission
 * @param props.onCancel - Callback for cancellation
 * @param props.initialIdentifier - Initial identifier (ISBN/UPC/EAN)
 * @param props.initialFormat - Initial media format
 * @param props.initialTitle - Initial title if already partially known
 * @param props.initialAuthors - Initial authors if already partially known
 * @returns {JSX.Element} The rendered form element
 */
export function ManualEntryForm({
  onSubmit,
  onCancel,
  initialIdentifier = "",
  initialFormat = "book",
  initialTitle = "",
  initialAuthors = "",
  initialPublisher = "",
  initialYear = "",
  initialIssn = "",
  initialIssueNumber = "",
  initialCumulativeIssueNumber = "",
  initialPublicationMonth = "",
  initialEanAddon = "",
  initialCoverHeadline = "",
  initialCoverFile = null,
}: ManualEntryFormProps) {
  const t = useTranslations("scanner");
  const [formData, setFormData] = React.useState<ManualEntryData>({
    title: initialTitle,
    authors: initialAuthors,
    identifier: initialIdentifier,
    publisher: initialPublisher,
    year: initialYear,
    format: initialFormat,
    coverFile: initialCoverFile,
    issn: initialIssn,
    issueNumber: initialIssueNumber,
    cumulativeIssueNumber: initialCumulativeIssueNumber,
    publicationMonth: initialPublicationMonth,
    eanAddon: initialEanAddon,
    coverHeadline: initialCoverHeadline,
  });
  const [previewUrl, setPreviewUrl] = React.useState<string | null>(null);
  const galleryInputRef = React.useRef<HTMLInputElement | null>(null);
  const cameraInputRef = React.useRef<HTMLInputElement | null>(null);
  const [coverDialogOpen, setCoverDialogOpen] = React.useState(false);

  const [isSubmitting, setIsSubmitting] = React.useState(false);
  /** Phase 4 UX Polish: tracks in-flight metadata lookup to prevent double-click */
  const [isLookingUp, setIsLookingUp] = React.useState(false);

  // Manage preview object URL lifecycle
  React.useEffect(() => {
    if (formData.coverFile) {
      const url = URL.createObjectURL(formData.coverFile);
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setPreviewUrl(url);
      return () => {
        URL.revokeObjectURL(url);
      };
    } else {
      setPreviewUrl(null);
    }
  }, [formData.coverFile]);

  // Sync state with props if they change (e.g. from a new scan or extraction)
  React.useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setFormData(prev => ({
      ...prev,
      title: initialTitle,
      authors: initialAuthors,
      identifier: initialIdentifier,
      publisher: initialPublisher || prev.publisher,
      year: initialYear || prev.year,
      format: initialFormat,
      issn: initialIssn || prev.issn,
      issueNumber: initialIssueNumber || prev.issueNumber,
      cumulativeIssueNumber: initialCumulativeIssueNumber || prev.cumulativeIssueNumber,
      publicationMonth: initialPublicationMonth || prev.publicationMonth,
      eanAddon: initialEanAddon || prev.eanAddon,
      coverHeadline: initialCoverHeadline || prev.coverHeadline,
      ...(initialCoverFile !== undefined ? { coverFile: initialCoverFile } : {}),
    }));
  }, [
    initialTitle,
    initialAuthors,
    initialIdentifier,
    initialPublisher,
    initialYear,
    initialFormat,
    initialIssn,
    initialIssueNumber,
    initialCumulativeIssueNumber,
    initialPublicationMonth,
    initialEanAddon,
    initialCoverHeadline,
    initialCoverFile,
  ]);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value } = e.target;
    if (name === "format") {
      setFormData(prev => ({ ...prev, format: value as ScanFormat }));
      return;
    }
    setFormData(prev => ({ ...prev, [name]: value }));
  };

  /**
   * Phase 4 UX Polish: Perform an inline metadata lookup for the current
   * identifier/ISBN so users can pre-populate form fields without re-scanning.
   *
   * The button is disabled and a spinner is shown while the request is in-flight
   * to prevent redundant requests and communicate that work is happening.
   */
  const handleLookup = async () => {
    if (!formData.identifier) return;
    setIsLookingUp(true);
    try {
      const formatQuery = formData.format ? `?format=${encodeURIComponent(formData.format)}` : "";
      const res = await apiFetch<{
        title?: string;
        authors?: string | string[];
        publisher?: string;
        year?: string;
        issn?: string;
        issue_number?: string;
        ean_addon?: string;
        publication_year?: number;
        publication_month?: number;
        cover_headline?: string;
        format?: string;
        category?: string;
        set_number?: string;
      }>(`/lookup/${encodeURIComponent(formData.identifier)}${formatQuery}`);
      if (res && res.title) {
        const authorsStr = Array.isArray(res.authors) ? res.authors.join(", ") : res.authors;
        const rawResFormat = (res.format || "").trim().toLowerCase();
        const isResLego =
          res.category === "lego" ||
          (rawResFormat in MEDIA_REGISTRY &&
            MEDIA_REGISTRY[rawResFormat as keyof typeof MEDIA_REGISTRY]?.apiCategory === "lego");
        setFormData(prev => {
          let nextFormat: ScanFormat = prev.format;
          if (rawResFormat === "magazine") {
            nextFormat = "magazine" as ScanFormat;
          } else if (isResLego) {
            const prevIsLegoSub =
              prev.format !== "lego" &&
              prev.format in MEDIA_REGISTRY &&
              MEDIA_REGISTRY[prev.format as keyof typeof MEDIA_REGISTRY]?.apiCategory === "lego";
            if (prevIsLegoSub && (!rawResFormat || rawResFormat === "lego" || rawResFormat === "standard_set")) {
              nextFormat = prev.format;
            } else if (rawResFormat && rawResFormat in MEDIA_REGISTRY) {
              nextFormat = rawResFormat as ScanFormat;
            } else {
              nextFormat = "standard_set" as ScanFormat;
            }
          }
          return {
            ...prev,
            title: res.title || prev.title,
            authors: authorsStr || prev.authors,
            publisher: res.publisher || prev.publisher,
            year: res.year || (res.publication_year ? String(res.publication_year) : prev.year),
            issn: res.issn || prev.issn,
            issueNumber: res.issue_number || prev.issueNumber,
            eanAddon: res.ean_addon || prev.eanAddon,
            publicationMonth: res.publication_month ? String(res.publication_month) : prev.publicationMonth,
            coverHeadline: res.cover_headline || prev.coverHeadline,
            format: nextFormat,
          };
        });
        toast.success("Metadata found and populated.");
      } else {
        toast.error("No metadata found for this identifier.");
      }
    } catch {
      toast.error("Lookup failed. Please enter details manually.");
    } finally {
      setIsLookingUp(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    if (file) {
      setFormData(prev => ({ ...prev, coverFile: file }));
    }
  };

  const handleRemoveCover = () => {
    setFormData(prev => ({ ...prev, coverFile: null }));
    if (galleryInputRef.current) galleryInputRef.current.value = "";
    if (cameraInputRef.current) cameraInputRef.current.value = "";
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      const submission: ManualEntryData = {
        title: formData.title,
        authors: formData.authors,
        identifier: formData.identifier,
        publisher: formData.publisher,
        year: formData.year,
        format: formData.format,
        coverFile: formData.coverFile,
        ...(formData.issn ? { issn: formData.issn } : {}),
        ...(formData.issueNumber ? { issueNumber: formData.issueNumber } : {}),
        ...(formData.cumulativeIssueNumber ? { cumulativeIssueNumber: formData.cumulativeIssueNumber } : {}),
        ...(formData.publicationMonth ? { publicationMonth: formData.publicationMonth } : {}),
        ...(formData.eanAddon ? { eanAddon: formData.eanAddon } : {}),
        ...(formData.coverHeadline ? { coverHeadline: formData.coverHeadline } : {}),
      };
      await onSubmit(submission);
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex w-full flex-col bg-card px-6 py-4">
      <div className="mb-4 flex items-center justify-between border-b border-border pb-4">
        <h3 className="text-lg font-semibold tracking-tight text-foreground">Manual Item Entry</h3>
        <Button variant="ghost" size="icon" onClick={onCancel} aria-label="Close manual entry" className="rounded-full">
          <X className="h-5 w-5" />
        </Button>
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <label htmlFor="manual-format" className="text-sm font-medium text-foreground">
            Format
          </label>
          <select
            id="manual-format"
            name="format"
            value={formData.format}
            onChange={handleChange}
            className="h-10 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus:ring-2 focus:ring-ring"
          >
            {SCAN_FORMATS.map(groupId => (
              <optgroup key={groupId} label={MEDIA_REGISTRY[groupId].label}>
                <option value={groupId}>{MEDIA_REGISTRY[groupId].label} (Generic)</option>
                {Object.entries(MEDIA_REGISTRY)
                  .filter(([id, meta]) => meta.parent === groupId && id !== groupId)
                  .map(([id, meta]) => (
                    <option key={id} value={id}>
                      {meta.label}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
          <div className="flex items-center justify-between text-[11px] text-muted-foreground mt-0.5">
            <span>{t("manualEntry.cantFindFormat") || "Can't find your format?"}</span>
            <RequestNewTypeModal
              defaultSampleIdentifier={formData.identifier}
              trigger={
                <button
                  type="button"
                  className="font-medium text-primary hover:underline"
                  data-testid="scanner-request-new-type-link"
                >
                  {t("manualEntry.requestNewType") || "Request new media type"}
                </button>
              }
            />
          </div>
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="manual-title" className="text-sm font-medium text-foreground">
            Title *
          </label>
          <input
            id="manual-title"
            required
            type="text"
            name="title"
            value={formData.title}
            onChange={handleChange}
            placeholder="e.g. The Lord of the Rings"
            className="h-10 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="manual-authors" className="text-sm font-medium text-foreground">
            Creator(s)
          </label>
          <input
            id="manual-authors"
            type="text"
            name="authors"
            value={formData.authors}
            onChange={handleChange}
            placeholder="Comma separated (e.g. Director, Author)"
            className="h-10 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor="manual-identifier" className="text-sm font-medium text-foreground">
            Identifier (ISBN/UPC)
          </label>
          {/* Phase 4: inline Lookup button + spinner for UX feedback */}
          <div className="flex gap-2">
            <input
              id="manual-identifier"
              type="text"
              name="identifier"
              value={formData.identifier}
              onChange={handleChange}
              disabled={isSubmitting || isLookingUp}
              placeholder="e.g. 9780261102385"
              className="h-10 flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
            />
            <Button
              id="lookup-identifier-button"
              type="button"
              variant="secondary"
              onClick={handleLookup}
              disabled={!formData.identifier || isLookingUp || isSubmitting}
              aria-label="Look up metadata for identifier"
            >
              {isLookingUp ? (
                <Loader2 className="h-4 w-4 aspect-square shrink-0 animate-spin" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              <span className="ml-2">{isLookingUp ? "Searching..." : "Lookup"}</span>
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-4">
          <div className="flex flex-col gap-1">
            <label htmlFor="manual-publisher" className="text-sm font-medium text-foreground">
              Publisher/Label
            </label>
            <input
              id="manual-publisher"
              type="text"
              name="publisher"
              value={formData.publisher}
              onChange={handleChange}
              className="h-10 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="manual-year" className="text-sm font-medium text-foreground">
              Year
            </label>
            <input
              id="manual-year"
              type="text"
              name="year"
              value={formData.year}
              onChange={handleChange}
              className="h-10 rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus:outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
        </div>

        {(formData.format === "magazine" || formData.issn) && (
          <div
            data-testid="serial-manual-fields"
            className="grid grid-cols-2 gap-3 rounded-lg border border-border/60 bg-muted/20 p-3"
          >
            <div className="flex flex-col gap-1">
              <label htmlFor="manual-issn" className="text-xs font-medium text-foreground">
                {t("manualEntry.issnLabel")}
              </label>
              <input
                id="manual-issn"
                type="text"
                name="issn"
                value={formData.issn || ""}
                onChange={handleChange}
                placeholder="1507-5966"
                className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="manual-ean-addon" className="text-xs font-medium text-foreground">
                {t("manualEntry.eanAddonLabel")}
              </label>
              <input
                id="manual-ean-addon"
                type="text"
                name="eanAddon"
                value={formData.eanAddon || ""}
                onChange={handleChange}
                placeholder="07"
                className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="manual-issue-number" className="text-xs font-medium text-foreground">
                {t("manualEntry.issueNumberLabel")}
              </label>
              <input
                id="manual-issue-number"
                type="text"
                name="issueNumber"
                value={formData.issueNumber || ""}
                onChange={handleChange}
                placeholder="7"
                className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="manual-cumulative-issue" className="text-xs font-medium text-foreground">
                {t("manualEntry.cumulativeIssueLabel")}
              </label>
              <input
                id="manual-cumulative-issue"
                type="number"
                name="cumulativeIssueNumber"
                value={formData.cumulativeIssueNumber || ""}
                onChange={handleChange}
                placeholder="58"
                className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="manual-publication-month" className="text-xs font-medium text-foreground">
                {t("manualEntry.publicationMonthLabel")}
              </label>
              <input
                id="manual-publication-month"
                type="number"
                min={1}
                max={12}
                name="publicationMonth"
                value={formData.publicationMonth || ""}
                onChange={handleChange}
                placeholder="7"
                className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="manual-cover-headline" className="text-xs font-medium text-foreground">
                {t("manualEntry.coverHeadlineLabel")}
              </label>
              <input
                id="manual-cover-headline"
                type="text"
                name="coverHeadline"
                value={formData.coverHeadline || ""}
                onChange={handleChange}
                placeholder="Skarby pod lodem"
                className="h-9 rounded-md border border-input bg-background px-3 py-1 text-sm"
              />
            </div>
          </div>
        )}

        <div className="flex flex-col gap-2">
          <label htmlFor="manual-cover-gallery" className="text-sm font-medium text-foreground">
            {t("manualEntry.manualCoverUpload")}
          </label>
          <div className="flex flex-col gap-2">
            {formData.coverFile && previewUrl ? (
              <div className="flex items-center gap-3 rounded-lg border border-border p-2.5 bg-muted/20">
                <div className="relative h-16 w-16 overflow-hidden rounded-md border border-border bg-muted shrink-0">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={previewUrl} alt={t("manualEntry.coverPreview")} className="h-full w-full object-cover" />
                </div>
                <div className="flex flex-col gap-1.5 min-w-0 flex-1">
                  <span className="truncate text-xs font-medium text-foreground">{formData.coverFile.name}</span>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setCoverDialogOpen(true)}
                      className="h-7 text-xs"
                    >
                      <ImagePlus className="mr-1 h-3.5 w-3.5 text-primary" />
                      {t("manualEntry.changeImage")}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={handleRemoveCover}
                      className="h-7 text-xs text-destructive hover:text-destructive hover:bg-destructive/10"
                    >
                      <Trash2 className="mr-1 h-3.5 w-3.5" />
                      {t("manualEntry.removeImage")}
                    </Button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setCoverDialogOpen(true)}
                  className="flex h-9 items-center gap-2"
                >
                  <ImagePlus className="h-4 w-4 text-primary" />
                  {t("manualEntry.uploadCover")}
                </Button>
              </div>
            )}
            <AlertDialog open={coverDialogOpen} onOpenChange={setCoverDialogOpen}>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>{t("manualEntry.manualCoverUpload")}</AlertDialogTitle>
                  <AlertDialogDescription>{t("manualEntry.chooseCoverSource")}</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter className="flex-col sm:flex-row gap-2">
                  <AlertDialogCancel>{t("cameraCapture.cancel")}</AlertDialogCancel>
                  <Button
                    type="button"
                    variant="outline"
                    data-testid="manual-take-photo"
                    onClick={() => {
                      setCoverDialogOpen(false);
                      cameraInputRef.current?.click();
                    }}
                    className="flex items-center gap-1.5"
                  >
                    <Camera className="h-4 w-4" />
                    {t("manualEntry.takePhoto")}
                  </Button>
                  <Button
                    type="button"
                    data-testid="manual-choose-gallery"
                    onClick={() => {
                      setCoverDialogOpen(false);
                      galleryInputRef.current?.click();
                    }}
                    className="flex items-center gap-1.5"
                  >
                    <ImagePlus className="h-4 w-4" />
                    {t("manualEntry.chooseFromPhotos")}
                  </Button>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
            <input
              ref={galleryInputRef}
              id="manual-cover-gallery"
              type="file"
              accept="image/*"
              aria-label={t("manualEntry.chooseFromPhotos")}
              onChange={handleFileChange}
              className="sr-only"
            />
            <input
              ref={cameraInputRef}
              id="manual-cover-camera"
              type="file"
              accept="image/*"
              capture="environment"
              aria-label={t("manualEntry.takePhoto")}
              onChange={handleFileChange}
              className="sr-only"
            />
          </div>
        </div>

        <Button type="submit" disabled={isSubmitting || isLookingUp || !formData.title} className="mt-4 w-full">
          {isSubmitting ? (
            <>
              <Save className="mr-2 h-5 w-5 animate-pulse" />
              Saving...
            </>
          ) : (
            <>
              <Save className="mr-2 h-5 w-5" />
              Save Manual Entry
            </>
          )}
        </Button>
      </form>
    </div>
  );
}
