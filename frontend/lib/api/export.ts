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
// along with this program.  If not, see <https://www.gnu.org/licenses/>.
//

import axios from "axios";
import { toast } from "sonner";
import { apiClient } from "./client";

export type ExportFormat = "json-ld" | "turtle" | "json";

export interface ExportFormatOption {
  value: ExportFormat;
  label: string;
  description: string;
  extension: string;
}

export const EXPORT_FORMAT_OPTIONS: ExportFormatOption[] = [
  {
    value: "json-ld",
    label: "JSON-LD (Canonical Linked Data)",
    description: "W3C standard JSON format with FRBR & Schema.org semantic context.",
    extension: "jsonld",
  },
  {
    value: "turtle",
    label: "RDF Turtle (.ttl)",
    description: "Concise human-readable RDF graph preserving full ontology triples.",
    extension: "ttl",
  },
  {
    value: "json",
    label: "Hierarchical JSON",
    description: "Standard nested JSON array preserving the Work -> Expression -> Manifestation -> Item hierarchy.",
    extension: "json",
  },
];

/**
 * Downloads the user's personal collection in the specified format.
 * Uses `apiClient` so Capacitor native shells route via `instanceUrl` with Bearer auth.
 *
 * @param format - Export format ('json-ld' | 'turtle' | 'json')
 * @returns {Promise<void>} A promise that resolves when download triggers
 */
export async function downloadCollectionExport(format: ExportFormat = "json-ld"): Promise<void> {
  const ext = format === "json-ld" ? "jsonld" : format === "turtle" ? "ttl" : "json";
  const accept =
    format === "json-ld" ? "application/ld+json" : format === "turtle" ? "text/turtle" : "application/json";
  let fallbackFilename = `iqoqo-export.${ext}`;

  try {
    const response = await apiClient.get<Blob>("/v1/items/export", {
      params: { format },
      headers: {
        Accept: accept,
      },
      responseType: "blob",
    });

    const rawHeaders = response.headers;
    let disposition: string | undefined;
    if (rawHeaders && typeof rawHeaders === "object") {
      if ("get" in rawHeaders && typeof rawHeaders.get === "function") {
        const val = rawHeaders.get("Content-Disposition");
        if (typeof val === "string") disposition = val;
      }
      if (!disposition) {
        const recordHeaders = rawHeaders as Record<string, unknown>;
        const candidate = recordHeaders["content-disposition"] ?? recordHeaders["Content-Disposition"];
        if (typeof candidate === "string") disposition = candidate;
      }
    }
    if (disposition) {
      const filenameMatch = /filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/.exec(disposition);
      if (filenameMatch && filenameMatch[1]) {
        fallbackFilename = filenameMatch[1].replace(/['"]/g, "").trim();
      }
    }

    const blob = response.data instanceof Blob ? response.data : new Blob([response.data], { type: accept });
    const blobUrl = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = fallbackFilename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(blobUrl);

    toast.success(`Export downloaded: ${fallbackFilename}`);
  } catch (error) {
    let errorMessage = "Failed to export collection";
    if (axios.isAxiosError(error)) {
      const status = error.response?.status;
      errorMessage = status ? `Export failed with HTTP ${status}` : error.message || errorMessage;
      const errData = error.response?.data as { error?: string } | Blob | undefined;
      if (errData instanceof Blob && typeof errData.text === "function") {
        try {
          const parsed = JSON.parse(await errData.text()) as { error?: string };
          if (parsed?.error) errorMessage = parsed.error;
        } catch {
          // keep HTTP status fallback
        }
      } else if (errData && typeof errData === "object" && "error" in errData && typeof errData.error === "string") {
        errorMessage = errData.error;
      }
      toast.error(errorMessage);
      throw new Error(errorMessage);
    }
    if (error instanceof Error && error.message) {
      errorMessage = error.message;
    }
    toast.error(errorMessage);
    throw error;
  }
}
