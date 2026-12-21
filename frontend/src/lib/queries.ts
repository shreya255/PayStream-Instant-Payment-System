import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { Beneficiary, RecentPayee, Summary, Txn, TxnPage, Wallet } from "./types";

export const keys = {
  wallet: ["wallet"] as const,
  summary: ["summary"] as const,
  transactions: (params: string) => ["transactions", params] as const,
  transaction: (id: number) => ["transaction", id] as const,
  beneficiaries: ["beneficiaries"] as const,
  recentPayees: ["recent-payees"] as const,
  review: ["admin-review"] as const,
};

const HELD = new Set(["PENDING", "UNKNOWN"]);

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
    refetchInterval: (q) => (q.state.data && HELD.has(q.state.data.status) ? 5000 : false),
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
export function useInvalidateMoney() {
  const client = useQueryClient();
  return () =>
    Promise.all(
      [keys.wallet, keys.summary, ["transactions"], ["transaction"], keys.recentPayees, keys.beneficiaries].map(
        (queryKey) => client.invalidateQueries({ queryKey }),
      ),
    );
}
