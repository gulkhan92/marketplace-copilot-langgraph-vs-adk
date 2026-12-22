import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useMemo, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useAuth } from "@/lib/auth";
import { ApiError } from "@/lib/api";
import { parseFilters, resolveRange, serializeFilters, toApiParams, withQuery, type Filters, type QueryValue, type Range } from "./filters";
import type { FilterOptions } from "./types";

type Dashboard = {
  filters: Filters;
  setFilters: (next: Filters | ((current: Filters) => Filters)) => void;
  /** Dates the filters resolve to. Null until the filter options (date bounds) have loaded. */
  range: Range | null;
  options: FilterOptions | undefined;
  optionsError: Error | null;
  optionsLoading: boolean;
};

const DashboardContext = createContext<Dashboard | null>(null);

export function useDashboard(): Dashboard {
  const ctx = useContext(DashboardContext);
  if (!ctx) throw new Error("useDashboard must be used inside DashboardProvider");
  return ctx;
}

/** Fetches with the user's token. The key carries the account, so cached data never crosses sessions. */
export function useApiQuery<T>(path: string, params: Record<string, QueryValue>, options: { enabled?: boolean; staleTime?: number } = {}): UseQueryResult<T, Error> {
  const { api, user } = useAuth();
  const url = withQuery(path, params);
  return useQuery<T, Error>({
    queryKey: ["api", user?.user_id ?? "anonymous", url],
    queryFn: ({ signal }) => api<T>(url, { signal }),
    enabled: !!user && (options.enabled ?? true),
    staleTime: options.staleTime ?? 60_000,
    // A 4xx answer is final, so only network and server errors are retried.
    retry: (count, error) => !(error instanceof ApiError && error.status < 500 && error.status !== 0) && count < 1,
  });
}

/** The filter state, the filter options and the resolved dates, shared by every page of the app. */
export function DashboardProvider({ children }: { children: ReactNode }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);
  const meta = useApiQuery<FilterOptions>("/api/v1/meta/filters", {}, { staleTime: 5 * 60_000 });
  const range = useMemo(
    () => (meta.data ? resolveRange(filters, { bounds: meta.data.date_bounds, dense: meta.data.default_range }) : null),
    [filters, meta.data],
  );
  const setFilters = useCallback(
    (next: Filters | ((current: Filters) => Filters)) => {
      setSearchParams(
        (current) => serializeFilters(typeof next === "function" ? next(parseFilters(current)) : next, current),
        { replace: false },
      );
    },
    [setSearchParams],
  );
  const value = useMemo<Dashboard>(
    () => ({ filters, setFilters, range, options: meta.data, optionsError: meta.error, optionsLoading: meta.isPending }),
    [filters, setFilters, range, meta.data, meta.error, meta.isPending],
  );
  return <DashboardContext.Provider value={value}>{children}</DashboardContext.Provider>;
}

/**
 * A dashboard query: the global filters and the resolved dates are added to the parameters, and the
 * request waits until the dates are known. Changing a filter changes the key, and TanStack Query aborts
 * the request that is no longer wanted through the abort signal.
 */
export function useMetricQuery<T>(
  path: string,
  extra: Record<string, QueryValue> = {},
  options: { compare?: boolean; enabled?: boolean; skip?: ("state" | "category" | "seller_id")[] } = {},
): UseQueryResult<T, Error> {
  const { filters, range } = useDashboard();
  const params = toApiParams(filters, range, { compare: options.compare });
  for (const key of options.skip ?? []) delete params[key];
  return useApiQuery<T>(path, { ...params, ...extra }, { enabled: !!range && (options.enabled ?? true) });
}

/** Marks every dashboard query stale, for the refresh button. */
export function useRefreshAll() {
  const client = useQueryClient();
  return useCallback(() => client.invalidateQueries({ queryKey: ["api"] }), [client]);
}
