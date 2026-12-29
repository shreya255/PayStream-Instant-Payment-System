import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BellOff, CheckCheck, Circle, CircleCheck } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/format";
import { keys, useNotifications } from "@/lib/queries";
import type { AppNotification } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function Notifications() {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const query = useNotifications(unreadOnly);
  const client = useQueryClient();
  const refresh = () =>
    Promise.all([client.invalidateQueries({ queryKey: ["notifications"] }), client.invalidateQueries({ queryKey: keys.unread })]);

  const mark = useMutation({
    mutationFn: ({ id, read }: { id: number; read: boolean }) =>
      api<AppNotification>(`/api/v1/notifications/${id}`, { method: "PATCH", body: { read } }),
    onSuccess: refresh,
    onError: (err) => toast.error(err.message),
  });
  const readAll = useMutation({
    mutationFn: () => api("/api/v1/notifications/read-all", { method: "POST" }),
    onSuccess: () => {
      toast.success("All notifications marked as read");
      void refresh();
    },
    onError: (err) => toast.error(err.message),
  });

  const unread = query.data?.unread ?? 0;
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        title="Notifications"
        description="Payments sent and received, payments waiting on the bank, refunds, and security alerts."
        actions={
          <Button variant="secondary" onClick={() => readAll.mutate()} loading={readAll.isPending} disabled={unread === 0}>
            <CheckCheck /> Mark all as read
          </Button>
        }
      />
      <div className="mb-4 inline-flex rounded-[10px] bg-surface-2 p-1" role="group" aria-label="Show">
        {[
          [false, "All"],
          [true, `Unread${unread ? ` (${unread})` : ""}`],
        ].map(([value, label]) => (
          <button
            key={String(value)}
            type="button"
            aria-pressed={unreadOnly === value}
            onClick={() => setUnreadOnly(value as boolean)}
            className={cn(
              "rounded-lg px-3 py-1.5 text-sm font-medium text-muted transition-colors",
              unreadOnly === value && "bg-surface text-ink shadow-sm",
            )}
          >
            {label as string}
          </button>
        ))}
      </div>
      <Panel>
        {query.isPending ? (
          <div className="grid gap-3 p-4" role="status" aria-label="Loading notifications">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-16" />
            ))}
          </div>
        ) : query.isError ? (
          <ErrorState error={query.error} onRetry={() => query.refetch()} />
        ) : query.data.items.length === 0 ? (
          <EmptyState icon={BellOff} title={unreadOnly ? "You're all caught up" : "No notifications yet"}>
            {unreadOnly ? "Nothing unread." : "When money moves in or out of your wallet, it shows up here."}
          </EmptyState>
        ) : (
          <ul>
            {query.data.items.map((n) => (
              <li key={n.id} className={cn("flex gap-3 border-b border-line px-4 py-3 last:border-0", !n.read && "bg-flow-soft/40")}>
                <span className={cn("mt-2 size-2 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-flow")} aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className={cn("text-[15px]", !n.read && "font-semibold")}>
                    {n.title}
                    {!n.read && <span className="sr-only"> (unread)</span>}
                  </p>
                  <p className="text-sm text-muted">{n.body}</p>
                  <p className="mt-1 text-[13px] text-muted">
                    {formatWhen(n.created_at)}
                    {n.transaction_id && (
                      <>
                        {" "}
                        <Link
                          to={`/transactions/${n.transaction_id}`}
                          className="font-medium text-flow hover:underline"
                          onClick={() => !n.read && mark.mutate({ id: n.id, read: true })}
                        >
                          View payment
                        </Link>
                      </>
                    )}
                  </p>
                </div>
                <Button
                  variant="quiet"
                  size="icon-sm"
                  aria-label={n.read ? `Mark "${n.title}" as unread` : `Mark "${n.title}" as read`}
                  onClick={() => mark.mutate({ id: n.id, read: !n.read })}
                >
                  {n.read ? <Circle /> : <CircleCheck />}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
