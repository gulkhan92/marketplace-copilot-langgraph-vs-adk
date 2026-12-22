import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useDashboard } from "../dashboard";
import { filtersFromSaved, filtersToSaved } from "../filters";
import type { SavedView } from "../types";

/** Named filter sets stored in `app.saved_views`, per user and page. */
export function SavedViews({ page }: { page: string }) {
  const { api, user } = useAuth();
  const { filters, setFilters } = useDashboard();
  const client = useQueryClient();
  const [name, setName] = useState("");
  const key = ["saved-views", user?.user_id, page];
  const list = useQuery({ queryKey: key, queryFn: () => api<{ views: SavedView[] }>(`/api/v1/me/saved-views?page=${page}`), enabled: !!user });
  const save = useMutation({
    mutationFn: () => api<SavedView>("/api/v1/me/saved-views", { method: "POST", body: JSON.stringify({ name, page, filters: filtersToSaved(filters) }) }),
    onSuccess: () => {
      setName("");
      toast.success("View saved");
      return client.invalidateQueries({ queryKey: key });
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "The view could not be saved."),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api<void>(`/api/v1/me/saved-views/${id}`, { method: "DELETE" }),
    // Safe to apply at once: deleting a view of one's own cannot conflict with anything.
    onMutate: async (id) => {
      await client.cancelQueries({ queryKey: key });
      const before = client.getQueryData<{ views: SavedView[] }>(key);
      client.setQueryData<{ views: SavedView[] }>(key, (d) => (d ? { views: d.views.filter((v) => v.view_id !== id) } : d));
      return { before };
    },
    onError: (_e, _id, ctx) => {
      if (ctx?.before) client.setQueryData(key, ctx.before);
      toast.error("The view could not be deleted.");
    },
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  });
  const views = list.data?.views ?? [];
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm">
          <Bookmark /> Saved views{views.length ? ` (${views.length})` : ""}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) save.mutate();
          }}
        >
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="Name the current filters" aria-label="Name for the saved view" className="h-9 min-w-0 flex-1 rounded-md border border-border bg-card px-2 text-sm" />
          <Button type="submit" size="sm" disabled={!name.trim() || save.isPending}>
            Save
          </Button>
        </form>
        <ul className="mt-3 grid gap-1" aria-label="Saved views">
          {list.isPending ? <li className="text-sm text-muted-foreground">Loading...</li> : null}
          {list.isError ? <li className="text-sm text-danger">Saved views could not be loaded.</li> : null}
          {!list.isPending && !list.isError && views.length === 0 ? <li className="text-sm text-muted-foreground">No saved views for this page yet.</li> : null}
          {views.map((v) => (
            <li key={v.view_id} className="flex items-center gap-1">
              <button type="button" className="min-h-9 flex-1 truncate rounded-md px-2 text-left text-sm font-medium hover:bg-muted" onClick={() => setFilters(filtersFromSaved(v.filters))}>
                {v.name}
              </button>
              <button type="button" aria-label={`Delete saved view ${v.name}`} className="grid size-9 place-items-center rounded-md text-muted-foreground hover:bg-muted hover:text-danger" onClick={() => remove.mutate(v.view_id)}>
                <Trash2 aria-hidden="true" className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}
