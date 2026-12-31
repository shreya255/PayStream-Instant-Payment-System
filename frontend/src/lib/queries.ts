import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "./api";
import { HELD_STATUSES } from "@/components/Status";
import type { ActivityDay, BalanceHistory, Beneficiary, Categories, Conversation, FraudOverview, Goal, Health, HistoryRange, Insights, Merchant, ModelCard, ModelList, NotificationPage, RecentPayee, Summary, TimelineEntry, Txn, TxnPage, Wallet } from "./types";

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
  insights: (month: string) => ["insights", month] as const,
  categories: ["categories"] as const,
  txnCategory: (id: number) => ["txn-category", id] as const,
  fraud: ["fraud"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: number) => ["conversation", id] as const,
  models: ["assistant-models"] as const,
  history: (range: HistoryRange) => ["balance-history", range] as const,
  activity: ["activity"] as const,
  health: ["health"] as const,
  goals: ["goals"] as const,
  merchant: ["merchant"] as const,
  checkout: (id: string) => ["checkout", id] as const,
  payLink: (id: string) => ["pay-link", id] as const,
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

export const useInsights = (month: string) =>
  useQuery({
    queryKey: keys.insights(month),
    queryFn: () => api<Insights>(`/api/v1/insights${month ? `?month=${month}` : ""}`),
    placeholderData: (previous) => previous,
  });

export const useCategories = () =>
  useQuery({ queryKey: keys.categories, queryFn: () => api<Categories>("/api/v1/categories") });

export const useFraudOverview = (days: number) =>
  useQuery({
    queryKey: [...keys.fraud, "overview", days],
    queryFn: () => api<FraudOverview>(`/api/v1/fraud/overview?days=${days}`),
    refetchInterval: 30_000,
  });

export const useModelCard = () =>
  useQuery({ queryKey: [...keys.fraud, "model"], queryFn: () => api<ModelCard>("/api/v1/fraud/model") });

export const useConversations = () =>
  useQuery({ queryKey: keys.conversations, queryFn: () => api<Conversation[]>("/api/v1/assistant/conversations") });

export const useModels = () =>
  useQuery({ queryKey: keys.models, queryFn: () => api<ModelList>("/api/v1/assistant/models"), staleTime: 60_000 });

export const useBalanceHistory = (range: HistoryRange) =>
  useQuery({
    queryKey: keys.history(range),
    queryFn: () => api<BalanceHistory>(`/api/v1/wallet/history?range=${range}`),
    placeholderData: (previous) => previous, // the old line stays while the new range loads
  });

export const useActivity = () =>
  useQuery({ queryKey: keys.activity, queryFn: () => api<ActivityDay[]>("/api/v1/wallet/activity?weeks=20") });

export const useHealth = () => useQuery({ queryKey: keys.health, queryFn: () => api<Health>("/api/v1/wallet/health") });

export const useGoals = () => useQuery({ queryKey: keys.goals, queryFn: () => api<Goal[]>("/api/v1/goals") });

/** The signed-in user's business, or null when they haven't opened one. */
export const useMerchant = () =>
  useQuery({
    queryKey: [...keys.merchant, "profile"],
    queryFn: async () => {
      try {
        return await api<Merchant>("/api/v1/merchant");
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) return null;
        throw err;
      }
    },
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
    [keys.wallet, keys.summary, ["transactions"], ["transaction"], ["timeline"], keys.recentPayees, keys.beneficiaries, keys.unread, ["notifications"], ["insights"], keys.fraud, ["balance-history"], keys.activity, keys.health, keys.goals, keys.merchant].map(
      (queryKey) => client.invalidateQueries({ queryKey }),
    ),
  );
}

export function useInvalidateMoney() {
  const client = useQueryClient();
  return () => invalidateMoney(client);
}
