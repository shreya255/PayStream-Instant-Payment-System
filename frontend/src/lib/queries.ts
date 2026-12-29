import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { HELD_STATUSES } from "@/components/Status";
import type { Beneficiary, NotificationPage, RecentPayee, Summary, TimelineEntry, Txn, TxnPage, Wallet } from "./types";

export const keys = {
  wallet: ["wallet"] as const,
  summary: ["summary"] as const,
  transactions: (params: string) => ["transactions", params] as const,
  transaction: (id: number) => ["transaction", id] as const,
  beneficiaries: ["beneficiaries"] as const,
  recentPayees: ["recent-payees"] as const,
  review: ["admin-review"] as const,
  timeline: (id: number) => ["timeline", id] as const,
  notifications: (filter: string) => ["notifications", filter] as const,
  unread: ["notifications-unread"] as const,
  admin: ["admin"] as const,
};

export const useWallet = () =>
  useQuery({ queryKey: keys.wallet, queryFn: () => api<Wallet>("/api/v1/wallet") });

export const useSummary = () =>
  useQuery({ queryKey: keys.summary, queryFn: () => api<Summary>("/api/v1/wallet/summary") });

export const useTransactions = (params: string) =>
  useQuery({
    queryKey: keys.transactions(params),
    queryFn: () => api<TxnPage>(`/api/v1/transactions?${params}`),
    placeholderData: (previous) => previous, // keep the table while the next page loads
  });

export const useTransaction = (id: number) =>
  useQuery({
    queryKey: keys.transaction(id),
    queryFn: () => api<Txn>(`/api/v1/transactions/${id}`),
    // A payment waiting on the bank may be finished by reconciliation: keep checking.
    refetchInterval: (q) => (q.state.data && HELD_STATUSES.has(q.state.data.status) ? 5000 : false),
  });

export const useTimeline = (id: number, status?: string) =>
  useQuery({
    // Keyed by status too, so a status change (seen through the poll above) refetches it.
    queryKey: [...keys.timeline(id), status],
    queryFn: () => api<TimelineEntry[]>(`/api/v1/transactions/${id}/timeline`),
    enabled: id > 0,
  });

export const useUnreadCount = () =>
  useQuery({
    queryKey: keys.unread,
    queryFn: () => api<{ unread: number }>("/api/v1/notifications/unread-count"),
    select: (d) => d.unread,
    refetchInterval: 60_000, // the live socket normally updates it sooner
  });

export const useNotifications = (unreadOnly: boolean) =>
  useQuery({
    queryKey: keys.notifications(unreadOnly ? "unread" : "all"),
    queryFn: () => api<NotificationPage>(`/api/v1/notifications?limit=50${unreadOnly ? "&unread_only=true" : ""}`),
  });

export const useBeneficiaries = () =>
  useQuery({
    queryKey: keys.beneficiaries,
    queryFn: () => api<Beneficiary[]>("/api/v1/beneficiaries"),
  });

export const useRecentPayees = () =>
  useQuery({
    queryKey: keys.recentPayees,
    queryFn: () => api<RecentPayee[]>("/api/v1/payees/recent"),
  });

/** After money moves, everything that shows a balance or a list is stale. */
export function invalidateMoney(client: QueryClient) {
  return Promise.all(
    [keys.wallet, keys.summary, ["transactions"], ["transaction"], ["timeline"], keys.recentPayees, keys.beneficiaries, keys.unread, ["notifications"]].map(
      (queryKey) => client.invalidateQueries({ queryKey }),
    ),
  );
}

export function useInvalidateMoney() {
  const client = useQueryClient();
  return () => invalidateMoney(client);
}
