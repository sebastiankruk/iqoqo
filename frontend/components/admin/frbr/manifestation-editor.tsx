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
import { Button } from "@/components/ui/button";
import { Save, Plus, MoreVertical, ArrowUpRight, Trash2 } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { MEDIA_FORMATS, MEDIA_HIERARCHY } from "@/types/taxonomy";
import { transformMetaToFields, type ManifestationFormData, type MetaField } from "./types";
import { MetaFieldsEditor } from "./meta-fields-editor";
import { ContributorRowsEditor } from "./contributor-rows-editor";
import type { FrbrTree, FrbrContribution, FrbrManifestation } from "@/lib/api/admin";

/**
 * Props for the ManifestationEditor component.
 */
interface ManifestationEditorProps {
  tree: FrbrTree;
  onSubmit: (data: ManifestationFormData) => Promise<void>;
  onAddChild?: () => void;
  onEscalate?: () => void;
  onDelete?: () => void;
}

/** Manifestation-level roles (Publication Event). */
const MANIFESTATION_ROLES = ["publisher", "studio", "distributor"];

/** Keys controlled outside the generic Dynamic Metadata table. */
const EXCLUDED_META_KEYS = new Set(["type", "format", "format_type", "mechanics"]);

/**
 * Resolve the initial carrier format from a Manifestation payload.
 *
 * Prefers structural `format_type` and `format` columns before falling back to legacy `meta` keys.
 *
 * @param manif - Serialized Manifestation entity from `getFrbrTree`
 * @returns Resolved format identifier (defaults to `"book"`)
 */
function resolveInitialFormat(manif: FrbrManifestation): string {
  const meta = manif.meta ?? {};
  const metaFormat =
    (typeof meta.format === "string" && meta.format) ||
    (typeof meta.Format === "string" && meta.Format) ||
    (typeof meta.type === "string" && meta.type) ||
    "";
  return manif.format_type || manif.format || metaFormat || "book";
}

/**
 * Filter dynamic metadata entries so structural/carrier keys never leak into Dynamic Metadata.
 *
 * @param meta - Raw Manifestation metadata map
 * @returns Key-value pairs safe to edit as custom metadata
 */
function filterManifestationMetaFields(meta: Record<string, unknown> | undefined): MetaField[] {
  return transformMetaToFields(meta).filter(f => !EXCLUDED_META_KEYS.has(f.key.toLowerCase()));
}

/**
 * A controlled styled input field for admin forms.
 *
 * @param props - Component properties
 * @param props.id - DOM element ID matching its label
 * @param props.name - Input name
 * @param props.value - Current controlled value
 * @param props.onChange - Change callback
 * @param props.placeholder - Placeholder text
 * @param props.required - Whether the field is required
 * @param props.className - Additional CSS classes
 * @returns Input JSX element
 */
function InputField({
  id,
  name,
  value,
  onChange,
  placeholder,
  required,
  className = "",
}: {
  id?: string;
  name: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  required?: boolean;
  className?: string;
}) {
  return (
    <input
      id={id}
      name={name}
      value={value}
      onChange={e => onChange(e.target.value)}
      placeholder={placeholder}
      required={required}
      className={`flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 ${className}`}
    />
  );
}

/**
 * Form for editing Manifestation (F3) entities.
 * Supports media hierarchy selection, ISBN-13/UPC/EAN identifiers,
 * publisher, publication date, and dynamic metadata.
 *
 * @param props - Component properties
 * @param props.tree - The FRBR tree data
 * @param props.onSubmit - Submission handler
 * @param props.onAddChild - Optional callback for adding a child item
 * @param props.onEscalate - Optional callback for escalating
 * @param props.onDelete - Optional callback for deleting
 * @returns Manifestation editor JSX element
 */
export function ManifestationEditor({ tree, onSubmit, onAddChild, onEscalate, onDelete }: ManifestationEditorProps) {
  const t = useTranslations("AdminFrbr");
  const manif = tree.manifestation;

  const manifestationSnapshot = JSON.stringify({
    id: manif.id,
    format_type: manif.format_type ?? null,
    format: manif.format ?? null,
    isbn13: manif.isbn13 ?? "",
    upc: manif.upc ?? "",
    ean: manif.ean ?? "",
    publisher: manif.publisher ?? "",
    publication_date: manif.publication_date ?? "",
    meta: manif.meta ?? null,
    contributions: manif.contributions ?? [],
  });

  const [prevSnapshot, setPrevSnapshot] = useState(manifestationSnapshot);
  const [type, setType] = useState(() => resolveInitialFormat(manif));
  const [isbn13, setIsbn13] = useState(manif.isbn13 ?? "");
  const [upc, setUpc] = useState(manif.upc ?? "");
  const [ean, setEan] = useState(manif.ean ?? "");
  const [publisher, setPublisher] = useState(manif.publisher ?? "");
  const [publicationDate, setPublicationDate] = useState(manif.publication_date ?? "");
  const [metaFields, setMetaFields] = useState<MetaField[]>(() => filterManifestationMetaFields(manif.meta));
  const [contributions, setContributions] = useState<FrbrContribution[]>(() => manif.contributions ?? []);

  if (manifestationSnapshot !== prevSnapshot) {
    setPrevSnapshot(manifestationSnapshot);
    setType(resolveInitialFormat(manif));
    setIsbn13(manif.isbn13 ?? "");
    setUpc(manif.upc ?? "");
    setEan(manif.ean ?? "");
    setPublisher(manif.publisher ?? "");
    setPublicationDate(manif.publication_date ?? "");
    setMetaFields(filterManifestationMetaFields(manif.meta));
    setContributions(manif.contributions ?? []);
  }

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data: ManifestationFormData = {
      type,
      isbn13: isBookLike ? isbn13 : undefined,
      upc,
      ean,
      publisher,
      publication_date: publicationDate,
      metaFields,
      contributions,
    };
    await onSubmit(data);
  };

  const textFormats: string[] = MEDIA_HIERARCHY.text.formats.map(f => f.id);
  const legacyBookLike = ["Book", "Comic Book", "Manga", "Magazine", "Journal", "Newspaper", "Zine"];
  const isBookLike = textFormats.includes(type) || legacyBookLike.includes(type);

  const isValidFormat = (MEDIA_FORMATS as readonly string[]).includes(type);

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-2 gap-4">
        <div className="col-span-2">
          <label htmlFor="manifestation-format-type" className="text-sm font-medium">
            Type
          </label>
          <select
            id="manifestation-format-type"
            name="format_type"
            aria-label="Type"
            value={type}
            onChange={e => setType(e.target.value)}
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            {!isValidFormat && <option value={type}>{t("legacyOption", { value: type })}</option>}
            {Object.entries(MEDIA_HIERARCHY).map(([catId, cat]) => (
              <optgroup key={catId} label={cat.label}>
                {cat.formats.map(f => (
                  <option key={f.id} value={f.id}>
                    {f.label}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>

        {isBookLike && (
          <div>
            <label htmlFor="manifestation-isbn13" className="text-sm font-medium">
              ISBN-13
            </label>
            <InputField id="manifestation-isbn13" name="isbn13" value={isbn13} onChange={setIsbn13} />
          </div>
        )}
        <div>
          <label htmlFor="manifestation-upc" className="text-sm font-medium">
            UPC
          </label>
          <InputField id="manifestation-upc" name="upc" value={upc} onChange={setUpc} />
        </div>
        <div>
          <label htmlFor="manifestation-ean" className="text-sm font-medium">
            EAN
          </label>
          <InputField id="manifestation-ean" name="ean" value={ean} onChange={setEan} />
        </div>
        <div>
          <label htmlFor="manifestation-publisher" className="text-sm font-medium">
            Publisher
          </label>
          <InputField id="manifestation-publisher" name="publisher" value={publisher} onChange={setPublisher} />
        </div>
        <div className="col-span-2">
          <label htmlFor="manifestation-publication-date" className="text-sm font-medium">
            Publication Date
          </label>
          <InputField
            id="manifestation-publication-date"
            name="publication_date"
            value={publicationDate}
            onChange={setPublicationDate}
            placeholder="YYYY-MM-DD"
          />
        </div>
      </div>
      <MetaFieldsEditor fields={metaFields} onChange={setMetaFields} />
      <ContributorRowsEditor roles={MANIFESTATION_ROLES} contributions={contributions} onChange={setContributions} />
      <div className="flex items-center gap-2">
        <Button type="submit">
          <Save className="w-4 h-4 mr-2" />
          Save Manifestation
        </Button>
        <Button type="button" variant="outline" onClick={onAddChild} disabled={!onAddChild}>
          <Plus className="w-4 h-4 mr-2" />
          Add Child
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" type="button">
              <MoreVertical className="w-4 h-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onClick={onEscalate} disabled={!onEscalate}>
              <ArrowUpRight className="w-4 h-4 mr-2" />
              Escalate
            </DropdownMenuItem>
            <DropdownMenuItem onClick={onDelete} disabled={!onDelete} className="text-destructive">
              <Trash2 className="w-4 h-4 mr-2" />
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </form>
  );
}
