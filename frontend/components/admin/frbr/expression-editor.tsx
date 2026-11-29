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
import { EXPRESSION_KINDS } from "@/types/frbr";
import { MEDIA_CATEGORIES, MEDIA_HIERARCHY } from "@/types/taxonomy";
import { formatKeyForDisplay, transformMetaToFields, type ExpressionFormData, type MetaField } from "./types";
import { MetaFieldsEditor } from "./meta-fields-editor";
import { ContributorRowsEditor } from "./contributor-rows-editor";
import type { FrbrTree, FrbrContribution } from "@/lib/api/admin";

/**
 * Props for the ExpressionEditor component.
 */
interface ExpressionEditorProps {
  tree: FrbrTree;
  onSubmit: (data: ExpressionFormData) => Promise<void>;
  onAddChild?: () => void;
  onEscalate?: () => void;
  onDelete?: () => void;
}

/** Expression-level roles (Performance Event). */
const EXPRESSION_ROLES = ["performer", "narrator", "conductor", "actor"];

/** Compatibility options retained for legacy Expression.content_type values. */
const LEGACY_CONTENT_TYPES: ReadonlyArray<{ value: string; labelKey: string }> = [
  { value: "audio", labelKey: "legacyAudio" },
  { value: "video", labelKey: "legacyVideo" },
  { value: "sound", labelKey: "legacySound" },
  { value: "image", labelKey: "legacyImage" },
  { value: "software", labelKey: "legacySoftware" },
  { value: "object", labelKey: "legacyObject" },
  { value: "other", labelKey: "legacyOther" },
];

/**
 * Form for editing Expression (F2) entities.
 * Supports content type selection, language, expression kind,
 * dynamic metadata, and action toolbars.
 *
 * @param props - Component properties
 * @param props.tree - The FRBR tree data
 * @param props.onSubmit - Submission handler
 * @param props.onAddChild - Optional callback for adding a child manifestation
 * @param props.onEscalate - Optional callback for escalating
 * @param props.onDelete - Optional callback for deleting
 * @returns Expression editor JSX element
 */
export function ExpressionEditor({ tree, onSubmit, onAddChild, onEscalate, onDelete }: ExpressionEditorProps) {
  const t = useTranslations("AdminFrbr");

  const expressionSnapshot = JSON.stringify({
    id: tree.expression?.id ?? null,
    content_type: tree.expression?.content_type ?? "text",
    language: tree.expression?.language ?? "",
    kind: tree.expression?.kind ?? "",
    meta: tree.expression?.meta ?? null,
    contributions: tree.expression?.contributions ?? [],
  });

  const [prevSnapshot, setPrevSnapshot] = useState(expressionSnapshot);
  const [type, setType] = useState(tree.expression?.content_type ?? "text");
  const [kind, setKind] = useState(tree.expression?.kind ?? "");
  const [language, setLanguage] = useState(tree.expression?.language ?? "");
  const [metaFields, setMetaFields] = useState<MetaField[]>(() => transformMetaToFields(tree.expression?.meta));
  const [contributions, setContributions] = useState<FrbrContribution[]>(() => tree.expression?.contributions ?? []);

  if (expressionSnapshot !== prevSnapshot) {
    setPrevSnapshot(expressionSnapshot);
    setType(tree.expression?.content_type ?? "text");
    setKind(tree.expression?.kind ?? "");
    setLanguage(tree.expression?.language ?? "");
    setMetaFields(transformMetaToFields(tree.expression?.meta));
    setContributions(tree.expression?.contributions ?? []);
  }

  const canonicalTypes = MEDIA_CATEGORIES.map(id => ({
    value: id,
    label: MEDIA_HIERARCHY[id].label,
  }));
  const knownValues = new Set<string>([
    ...canonicalTypes.map(opt => opt.value),
    ...LEGACY_CONTENT_TYPES.map(opt => opt.value),
  ]);
  const hasUnknownType = Boolean(type && !knownValues.has(type));

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data: ExpressionFormData = {
      content_type: type,
      language,
      kind,
      metaFields,
      contributions,
    };
    await onSubmit(data);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-2 gap-4">
        <div>
          <label htmlFor="expression-content-type" className="text-sm font-medium">
            Content Type
          </label>
          <select
            id="expression-content-type"
            name="content_type"
            aria-label="Content Type"
            value={type}
            onChange={e => setType(e.target.value)}
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            <optgroup label={t("mediaCategoriesGroup")}>
              {canonicalTypes.map(opt => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </optgroup>
            <optgroup label={t("legacyTypesGroup")}>
              {hasUnknownType && <option value={type}>{t("legacyOption", { value: type })}</option>}
              {LEGACY_CONTENT_TYPES.map(opt => (
                <option key={opt.value} value={opt.value}>
                  {t(opt.labelKey)}
                </option>
              ))}
            </optgroup>
          </select>
        </div>
        <div>
          <label htmlFor="expression-kind" className="text-sm font-medium">
            Kind
          </label>
          <select
            id="expression-kind"
            name="kind"
            aria-label="Kind"
            value={kind}
            onChange={e => setKind(e.target.value)}
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            <option value="">Studio / Default</option>
            {EXPRESSION_KINDS.map(k => (
              <option key={k} value={k}>
                {formatKeyForDisplay(k)}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="expression-language" className="text-sm font-medium">
            Language
          </label>
          <input
            id="expression-language"
            name="language"
            value={language}
            onChange={e => setLanguage(e.target.value)}
            placeholder="e.g., en, pl"
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          />
        </div>
      </div>
      <MetaFieldsEditor fields={metaFields} onChange={setMetaFields} />
      <ContributorRowsEditor roles={EXPRESSION_ROLES} contributions={contributions} onChange={setContributions} />
      <div className="flex items-center gap-2">
        <Button type="submit">
          <Save className="w-4 h-4 mr-2" />
          Save Expression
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
