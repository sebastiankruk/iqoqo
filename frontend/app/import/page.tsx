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

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, FileUp, Loader2, Upload } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { NavbarWithSuspense as Navbar } from "@/components/dashboard/navbar-wrapper";
import { Footer } from "@/components/dashboard/footer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { apiClient } from "@/lib/api/client";
import { useAppConfig } from "@/lib/api/hooks";
import type { ApiResponse } from "@/types/frbr";

type ImportSource = "goodreads_csv" | "discogs_csv" | "discogs_api";

interface PreviewCounts {
  total: number;
  matched_existing: number;
  will_create_new: number;
  duplicate_already_owned: number;
  unresolvable: number;
}

interface PreviewRow {
  row_index: number;
  title: string;
  authors: string[];
  identifier?: string | null;
  format?: string | null;
  classification: string;
  exclusive_shelf?: string | null;
}

interface ImportPreviewResponse {
  preview_id: string;
  source: ImportSource;
  counts: PreviewCounts;
  rows: PreviewRow[];
}

interface ImportTaskStatus {
  task_id: string;
  state: string;
  status?: string;
  error?: string | null;
  processed?: number;
  total?: number;
  percentage?: number;
  created_items?: number;
  created_wishlist?: number;
  skipped_owned?: number;
  failed?: number;
}

/**
 * 3-step guided collection importer for Goodreads CSV and Discogs CSV/API exports (C161).
 */
export default function ImportPage() {
  const t = useTranslations("Import");
  const { data: config } = useAppConfig();
  const isFederationHead = config?.federation_head_mode === true;

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [source, setSource] = useState<ImportSource>("goodreads_csv");
  const [file, setFile] = useState<File | null>(null);
  const [discogsUsername, setDiscogsUsername] = useState("");
  const [discogsToken, setDiscogsToken] = useState("");
  const [skipOwned, setSkipOwned] = useState(true);
  const [importWishlist, setImportWishlist] = useState(true);
  const [visibility, setVisibility] = useState<"private" | "friends_only" | "public">("private");

  const [isPreviewing, setIsPreviewing] = useState(false);
  const [preview, setPreview] = useState<ImportPreviewResponse | null>(null);
  const [isCommitting, setIsCommitting] = useState(false);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [taskStatus, setTaskStatus] = useState<ImportTaskStatus | null>(null);

  const handlePreview = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsPreviewing(true);
    try {
      let res;
      if (source === "discogs_api") {
        res = await apiClient.post<ApiResponse<ImportPreviewResponse>>("/imports/preview", {
          source,
          username: discogsUsername.trim(),
          ...(discogsToken.trim() ? { token: discogsToken.trim() } : {}),
          skip_owned: skipOwned,
          import_to_read_as_wishlist: importWishlist,
        });
      } else {
        if (!file) {
          toast.error(t("fileRequired"));
          return;
        }
        const formData = new FormData();
        formData.append("file", file);
        formData.append("source", source);
        formData.append("skip_owned", String(skipOwned));
        formData.append("import_to_read_as_wishlist", String(importWishlist));
        res = await apiClient.post<ApiResponse<ImportPreviewResponse>>("/imports/preview", formData, {
          headers: { "Content-Type": "multipart/form-data" },
        });
      }

      if (res.data?.success && res.data.data) {
        setPreview(res.data.data);
        setStep(2);
      } else {
        toast.error(res.data?.error || t("previewFailed"));
      }
    } catch (err) {
      toast.error((err as Error).message || t("previewFailed"));
    } finally {
      setIsPreviewing(false);
    }
  };

  const handleCommit = async () => {
    if (!preview || isFederationHead) return;
    setIsCommitting(true);
    try {
      const res = await apiClient.post<ApiResponse<{ task_id: string }>>("/imports/commit", {
        preview_id: preview.preview_id,
        visibility,
        skip_owned: skipOwned,
        import_to_read_as_wishlist: importWishlist,
      });
      if (res.data?.success && res.data.data?.task_id) {
        setTaskId(res.data.data.task_id);
        setTaskStatus({ task_id: res.data.data.task_id, state: "PENDING", percentage: 0 });
        setStep(3);
      } else {
        toast.error(res.data?.error || t("commitFailed"));
      }
    } catch (err) {
      toast.error((err as Error).message || t("commitFailed"));
    } finally {
      setIsCommitting(false);
    }
  };

  useEffect(() => {
    if (step !== 3 || !taskId) return;
    if (
      taskStatus?.state === "SUCCESS" ||
      taskStatus?.state === "FAILURE" ||
      taskStatus?.status === "completed" ||
      taskStatus?.status === "expired" ||
      Boolean(taskStatus?.error)
    ) {
      return;
    }

    const pollStatus = async () => {
      try {
        const res = await apiClient.get<ApiResponse<ImportTaskStatus>>(`/imports/tasks/${taskId}`);
        if (res.data?.data) {
          setTaskStatus({
            ...res.data.data,
            error: res.data.data.error || res.data.error || null,
          });
        } else if (res.data?.success === false && res.data.error) {
          setTaskStatus(prev => ({
            task_id: taskId,
            state: prev?.state || "FAILURE",
            status: "expired",
            error: res.data.error,
          }));
        }
      } catch {
        // Retry on next poll
      }
    };

    const timer = setInterval(pollStatus, 1500);
    return () => clearInterval(timer);
  }, [step, taskId, taskStatus?.error, taskStatus?.state, taskStatus?.status]);

  return (
    <div className="min-h-screen flex flex-col bg-background text-foreground">
      <Navbar />
      <main className="flex-1 mx-auto w-full max-w-4xl px-4 py-8 space-y-6">
        <div className="space-y-1">
          <h1 className="text-3xl font-serif font-bold tracking-tight">{t("title")}</h1>
          <p className="text-sm text-muted-foreground">{t("subtitle")}</p>
        </div>

        {isFederationHead && (
          <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 flex items-center gap-3 text-xs text-amber-800 dark:text-amber-300">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{t("federationHeadNotice")}</span>
          </div>
        )}

        {step === 1 && (
          <Card>
            <CardHeader>
              <CardTitle>{t("step1Title")}</CardTitle>
              <CardDescription>{t("step1Description")}</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handlePreview} className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  {(["goodreads_csv", "discogs_csv", "discogs_api"] as ImportSource[]).map(opt => (
                    <button
                      key={opt}
                      type="button"
                      data-testid={`import-source-${opt}`}
                      onClick={() => setSource(opt)}
                      className={`rounded-xl border p-3 text-left text-xs transition-colors ${
                        source === opt
                          ? "border-foreground bg-muted text-foreground font-semibold ring-1 ring-foreground/20"
                          : "font-medium text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                      }`}
                    >
                      {t(`sources.${opt}`)}
                    </button>
                  ))}
                </div>

                {source === "discogs_api" ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="space-y-1">
                      <label className="text-xs font-medium">{t("discogsUsername")}</label>
                      <input
                        type="text"
                        value={discogsUsername}
                        onChange={e => setDiscogsUsername(e.target.value)}
                        className="h-9 w-full rounded-lg border bg-background px-3 text-sm"
                        required
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="text-xs font-medium">{t("discogsToken")}</label>
                      <input
                        type="password"
                        value={discogsToken}
                        onChange={e => setDiscogsToken(e.target.value)}
                        className="h-9 w-full rounded-lg border bg-background px-3 text-sm"
                      />
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <label className="text-xs font-medium flex items-center gap-2">
                      <FileUp className="h-4 w-4" />
                      {t("csvFileLabel")}
                    </label>
                    <input
                      type="file"
                      accept=".csv,text/csv"
                      data-testid="import-csv-input"
                      onChange={e => setFile(e.target.files?.[0] ?? null)}
                      className="block w-full text-xs file:mr-3 file:rounded-lg file:border file:bg-muted file:px-3 file:py-1.5 file:text-xs file:font-medium"
                    />
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
                  <label className="flex items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={skipOwned}
                      onChange={e => setSkipOwned(e.target.checked)}
                      className="rounded"
                    />
                    {t("skipOwned")}
                  </label>
                  <label className="flex items-center gap-2 text-xs">
                    <input
                      type="checkbox"
                      checked={importWishlist}
                      onChange={e => setImportWishlist(e.target.checked)}
                      className="rounded"
                    />
                    {t("importToReadAsWishlist")}
                  </label>
                  <div className="flex items-center gap-2 text-xs">
                    <span>{t("visibilityLabel")}</span>
                    <select
                      value={visibility}
                      onChange={e => setVisibility(e.target.value as "private" | "friends_only" | "public")}
                      className="h-8 rounded-lg border bg-background px-2 text-xs"
                    >
                      <option value="private">{t("visibility.private")}</option>
                      <option value="friends_only">{t("visibility.friends_only")}</option>
                      <option value="public">{t("visibility.public")}</option>
                    </select>
                  </div>
                </div>

                <Button type="submit" disabled={isPreviewing} data-testid="import-preview-button">
                  {isPreviewing ? (
                    <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  ) : (
                    <Upload className="h-4 w-4 mr-2" />
                  )}
                  {t("previewButton")}
                </Button>
              </form>
            </CardContent>
          </Card>
        )}

        {step === 2 && preview && (
          <Card data-testid="import-preview-summary">
            <CardHeader>
              <CardTitle>{t("step2Title")}</CardTitle>
              <CardDescription>{t("step2Description")}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-center">
                <div className="rounded-xl border p-2.5">
                  <div className="text-lg font-bold">{preview.counts.total}</div>
                  <div className="text-[11px] text-muted-foreground">{t("counts.total")}</div>
                </div>
                <div className="rounded-xl border p-2.5">
                  <div className="text-lg font-bold text-emerald-600">{preview.counts.matched_existing}</div>
                  <div className="text-[11px] text-muted-foreground">{t("counts.matched")}</div>
                </div>
                <div className="rounded-xl border p-2.5">
                  <div className="text-lg font-bold text-sky-600">{preview.counts.will_create_new}</div>
                  <div className="text-[11px] text-muted-foreground">{t("counts.new")}</div>
                </div>
                <div className="rounded-xl border p-2.5">
                  <div className="text-lg font-bold text-amber-600">{preview.counts.duplicate_already_owned}</div>
                  <div className="text-[11px] text-muted-foreground">{t("counts.owned")}</div>
                </div>
                <div className="rounded-xl border p-2.5">
                  <div className="text-lg font-bold text-muted-foreground">{preview.counts.unresolvable}</div>
                  <div className="text-[11px] text-muted-foreground">{t("counts.unresolvable")}</div>
                </div>
              </div>

              <div className="max-h-64 overflow-y-auto rounded-xl border">
                <table className="w-full text-xs">
                  <thead className="bg-muted/50 text-left">
                    <tr>
                      <th className="p-2">#</th>
                      <th className="p-2">{t("table.title")}</th>
                      <th className="p-2">{t("table.identifier")}</th>
                      <th className="p-2">{t("table.status")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.rows.map(row => (
                      <tr key={row.row_index} className="border-t">
                        <td className="p-2 text-muted-foreground">{row.row_index}</td>
                        <td className="p-2 font-medium">{row.title || "—"}</td>
                        <td className="p-2 text-muted-foreground">{row.identifier || "—"}</td>
                        <td className="p-2">
                          <Badge variant="outline">{row.classification}</Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="flex items-center gap-3">
                <Button type="button" variant="outline" onClick={() => setStep(1)}>
                  {t("backButton")}
                </Button>
                <Button
                  type="button"
                  disabled={isCommitting || isFederationHead}
                  onClick={handleCommit}
                  data-testid="import-commit-button"
                >
                  {isCommitting && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}
                  {t("commitButton")}
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {step === 3 && taskStatus && (
          <Card data-testid="import-progress-card">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                {taskStatus.status === "expired" || taskStatus.state === "FAILURE" || Boolean(taskStatus.error) ? (
                  <AlertTriangle className="h-5 w-5 text-destructive" />
                ) : taskStatus.state === "SUCCESS" || taskStatus.status === "completed" ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-500" />
                ) : (
                  <Loader2 className="h-5 w-5 animate-spin text-foreground" />
                )}
                {t("step3Title")}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {taskStatus.status === "expired" || taskStatus.state === "FAILURE" || Boolean(taskStatus.error) ? (
                <div
                  data-testid="import-error-alert"
                  className="rounded-xl border border-destructive/40 bg-destructive/10 p-4 space-y-3 text-sm"
                >
                  <p className="text-destructive font-medium">{taskStatus.error || t("commitFailed")}</p>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      setTaskId(null);
                      setTaskStatus(null);
                      setStep(1);
                    }}
                  >
                    {t("backButton")}
                  </Button>
                </div>
              ) : (
                <>
                  <div className="h-2.5 w-full rounded-full bg-muted overflow-hidden">
                    <div
                      className="h-full bg-primary transition-all"
                      style={{
                        width: `${taskStatus.state === "SUCCESS" || taskStatus.status === "completed" ? 100 : (taskStatus.percentage ?? 10)}%`,
                      }}
                    />
                  </div>

                  {(taskStatus.state === "SUCCESS" || taskStatus.status === "completed") && (
                    <div className="space-y-3">
                      <p className="text-sm">
                        {t("completedSummary", {
                          items: taskStatus.created_items ?? 0,
                          wishlist: taskStatus.created_wishlist ?? 0,
                          skipped: taskStatus.skipped_owned ?? 0,
                        })}
                      </p>
                      <Button asChild>
                        <Link href="/collection">{t("viewCollection")}</Link>
                      </Button>
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        )}
      </main>
      <Footer />
    </div>
  );
}
