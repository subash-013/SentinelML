import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { CriticalAlert } from "./types";

export const ALERTS_QUERY_KEY = ["critical-alerts"];

export interface AlertDestination {
  projectId: number;
  batchNumber: number | null;
  alertId: number;
}

export function alertHref(alert: CriticalAlert): string {
  const params = new URLSearchParams({ project: String(alert.project_id), alert: String(alert.id) });
  if (alert.batch_number !== null) params.set("batch", String(alert.batch_number));
  return `/?${params}`;
}

export function useCriticalAlerts() {
  return useInfiniteQuery({
    queryKey: ALERTS_QUERY_KEY,
    queryFn: ({ pageParam }) => api.criticalAlerts(pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length > 0 ? loaded : undefined;
    },
    refetchInterval: 10_000,
    refetchIntervalInBackground: true,
  });
}
