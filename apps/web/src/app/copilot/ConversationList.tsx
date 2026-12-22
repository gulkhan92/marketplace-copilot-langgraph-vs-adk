import { useQuery } from "@tanstack/react-query";
import { MessageSquarePlus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { formatDateTime } from "../format";
import type { ConversationSummary } from "./api";

export function ConversationList({ activeId, onOpen, onNew, refreshKey }: { activeId: string | null; onOpen: (id: string) => void; onNew: () => void; refreshKey: number }) {
  const { api, user } = useAuth();
  const list = useQuery({
    queryKey: ["conversations", user?.user_id, refreshKey],
    queryFn: () => api<{ conversations: ConversationSummary[] }>("/api/v1/copilot/conversations"),
    staleTime: 0,
  });
  return (
    <nav aria-label="Conversations" className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-2">
      <Button variant="outline" onClick={onNew} className="justify-start"><MessageSquarePlus /> New conversation</Button>
      {list.isPending ? <Skeleton className="h-24 w-full" /> : null}
      {list.isError ? <p role="alert" className="text-sm text-danger">Conversations could not be loaded.</p> : null}
      {list.data && list.data.conversations.length === 0 ? <p className="px-1 text-sm text-muted-foreground">Your conversations will appear here.</p> : null}
      <ul className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-1">
        {list.data?.conversations.map((c) => (
          <li key={c.conversation_id} className="min-w-0">
            <button
              type="button"
              onClick={() => onOpen(c.conversation_id)}
              aria-current={c.conversation_id === activeId ? "true" : undefined}
              className={cn("w-full rounded-md px-3 py-2 text-left text-sm hover:bg-muted", c.conversation_id === activeId && "bg-accent-soft text-accent-soft-foreground")}
            >
              <span className="block truncate font-medium">{c.title ?? "Untitled"}</span>
              <span className="block text-caption text-muted-foreground">{formatDateTime(c.created_at)}</span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
