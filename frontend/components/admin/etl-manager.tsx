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

import { useCallback, useEffect, useState } from "react";
import { Loader2, Play, RefreshCw, Save } from "lucide-react";
import { toast } from "sonner";
import { useTranslations } from "next-intl";
import {
  getAdminEtlPlugins,
  getAdminEtlRuns,
  triggerAdminEtlPlugin,
  updateAdminEtlPlugin,
  type EtlPluginConfig,
  type EtlPluginRunItem,
} from "@/lib/api/admin";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

/**
 * Admin panel for configuring per-plugin nightly ETL time boxes and inspecting run history.
 */
export function EtlManager() {
  const t = useTranslations("AdminEtl");
  const [plugins, setPlugins] = useState<EtlPluginConfig[]>([]);
  const [runs, setRuns] = useState<EtlPluginRunItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingPlugin, setSavingPlugin] = useState<string | null>(null);
  const [runningPlugin, setRunningPlugin] = useState<string | null>(null);
  const [draftBudgets, setDraftBudgets] = useState<Record<string, number>>({});
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);

  const fetchEtlData = useCallback(async (targetPage: number) => {
    const [pluginList, runHistory] = await Promise.all([
      getAdminEtlPlugins(),
      getAdminEtlRuns({ page: targetPage, per_page: 10 }),
    ]);
    setPlugins(pluginList);
    setRuns(runHistory.items);
    setTotalPages(runHistory.pages);
    const budgets: Record<string, number> = {};
    for (const p of pluginList) {
      budgets[p.name] = p.budget_minutes;
    }
    setDraftBudgets(budgets);
  }, []);

  const loadData = useCallback(
    async (targetPage: number) => {
      setLoading(true);
      try {
        await fetchEtlData(targetPage);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : t("loadFailed"));
      } finally {
        setLoading(false);
      }
    },
    [fetchEtlData, t]
  );

  useEffect(() => {
    let active = true;
    Promise.all([getAdminEtlPlugins(), getAdminEtlRuns({ page, per_page: 10 })])
      .then(([pluginList, runHistory]) => {
        if (!active) return;
        setPlugins(pluginList);
        setRuns(runHistory.items);
        setTotalPages(runHistory.pages);
        const budgets: Record<string, number> = {};
        for (const p of pluginList) {
          budgets[p.name] = p.budget_minutes;
        }
        setDraftBudgets(budgets);
      })
      .catch(err => {
        if (active) {
          toast.error(err instanceof Error ? err.message : t("loadFailed"));
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [page, t]);

  const handleToggle = async (plugin: EtlPluginConfig, enabled: boolean) => {
    setSavingPlugin(plugin.name);
    try {
      const updated = await updateAdminEtlPlugin(plugin.name, { enabled });
      setPlugins(prev => prev.map(p => (p.name === plugin.name ? { ...p, ...updated } : p)));
      toast.success(t("saved"));
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("saveFailed"));
    } finally {
      setSavingPlugin(null);
    }
  };

  const handleSaveBudget = async (plugin: EtlPluginConfig) => {
    const budget = Number(draftBudgets[plugin.name] ?? plugin.budget_minutes);
    if (!Number.isInteger(budget) || budget < 1 || budget > 240) {
      toast.error(t("budgetBoundsError"));
      return;
    }
    setSavingPlugin(plugin.name);
    try {
      const updated = await updateAdminEtlPlugin(plugin.name, { budget_minutes: budget });
      setPlugins(prev => prev.map(p => (p.name === plugin.name ? { ...p, ...updated } : p)));
      toast.success(t("saved"));
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("saveFailed"));
    } finally {
      setSavingPlugin(null);
    }
  };

  const handleRunNow = async (pluginName: string) => {
    setRunningPlugin(pluginName);
    try {
      await triggerAdminEtlPlugin(pluginName);
      toast.success(t("triggered", { plugin: pluginName }));
      await loadData(page);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("triggerFailed"));
    } finally {
      setRunningPlugin(null);
    }
  };

  if (loading && plugins.length === 0) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <div>
            <CardTitle>{t("pluginsTitle")}</CardTitle>
            <CardDescription>{t("pluginsDescription")}</CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={() => loadData(page)} disabled={loading}>
            <RefreshCw className={`h-4 w-4 mr-2 ${loading ? "animate-spin" : ""}`} />
            {t("refresh")}
          </Button>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {plugins.map(plugin => (
            <div
              key={plugin.name}
              className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 rounded-lg border p-4"
            >
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{plugin.name}</span>
                  <Badge variant={plugin.enabled ? "default" : "secondary"}>
                    {plugin.enabled ? t("enabled") : t("disabled")}
                  </Badge>
                </div>
                <p className="text-sm text-muted-foreground">{plugin.description}</p>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <input
                  type="checkbox"
                  className="h-4 w-4 rounded border-input accent-primary"
                  checked={plugin.enabled}
                  disabled={savingPlugin === plugin.name}
                  onChange={e => handleToggle(plugin, e.target.checked)}
                  aria-label={`Toggle ${plugin.name}`}
                />
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    min={1}
                    max={240}
                    className="flex h-9 w-20 rounded-md border border-input bg-background px-3 py-1 text-sm"
                    aria-label={`${plugin.name} budget minutes`}
                    value={draftBudgets[plugin.name] ?? plugin.budget_minutes}
                    onChange={e =>
                      setDraftBudgets(prev => ({
                        ...prev,
                        [plugin.name]: Number.parseInt(e.target.value, 10) || 1,
                      }))
                    }
                  />
                  <span className="text-xs text-muted-foreground">{t("minutesUnit")}</span>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={savingPlugin === plugin.name}
                    onClick={() => handleSaveBudget(plugin)}
                  >
                    <Save className="h-3.5 w-3.5 mr-1" />
                    {t("save")}
                  </Button>
                </div>
                <Button size="sm" disabled={runningPlugin === plugin.name} onClick={() => handleRunNow(plugin.name)}>
                  {runningPlugin === plugin.name ? (
                    <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5 mr-1" />
                  )}
                  {t("runNow")}
                </Button>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("historyTitle")}</CardTitle>
          <CardDescription>{t("historyDescription")}</CardDescription>
        </CardHeader>
        <CardContent>
          {runs.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("noRuns")}</p>
          ) : (
            <div className="divide-y rounded-lg border">
              {runs.map(run => (
                <div key={run.id} className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{run.plugin_name}</span>
                    <Badge variant={run.status === "failed" ? "destructive" : "outline"}>{run.status}</Badge>
                    <span className="text-xs text-muted-foreground">{run.trigger}</span>
                  </div>
                  <div className="flex items-center gap-4 text-xs text-muted-foreground">
                    <span>
                      {t("metrics", {
                        processed: run.processed_count,
                        updated: run.updated_count,
                        failed: run.failed_count,
                      })}
                    </span>
                    {run.started_at && <span>{new Date(run.started_at).toLocaleString()}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
          {totalPages > 1 && (
            <div className="mt-4 flex items-center justify-end gap-2">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>
                {t("prev")}
              </Button>
              <span className="text-xs text-muted-foreground">
                {page} / {totalPages}
              </span>
              <Button variant="outline" size="sm" disabled={page >= totalPages} onClick={() => setPage(p => p + 1)}>
                {t("next")}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
