import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { keys } from "@/lib/queries";
import type { Txn } from "@/lib/types";
import { Select } from "./ui/field";

/** The category a payment counts under in Insights, and a way to change it. */
export function CategoryPicker({ txn }: { txn: Txn }) {
  const client = useQueryClient();
  const id = useId();
  const [wholePayee, setWholePayee] = useState(false);
  const query = useQuery({
    queryKey: keys.txnCategory(txn.id),
    queryFn: () => api<{ category: string; options: string[] }>(`/api/v1/transactions/${txn.id}/category`),
  });
  const save = useMutation({
    mutationFn: (category: string) =>
      api<{ category: string }>(`/api/v1/transactions/${txn.id}/category`, {
        method: "PUT",
        body: { category, apply_to_payee: wholePayee },
      }),
    onSuccess: ({ category }) => {
      toast.success(wholePayee ? `Filed under ${category}, with later payments to ${txn.recipient.name}` : `Filed under ${category}`);
      void client.invalidateQueries({ queryKey: keys.txnCategory(txn.id) });
      void client.invalidateQueries({ queryKey: ["insights"] });
    },
    onError: (err) => toast.error(err.message),
  });

  if (query.isPending) return <span className="text-muted">Loading…</span>;
  if (query.isError) return <span className="text-muted">Unavailable</span>;
  const { category, options } = query.data;
  // Money in is always Income or Demo funds: nothing to choose.
  if (txn.direction === "in" || txn.kind !== "TRANSFER") return <>{category}</>;
  return (
    <div className="grid max-w-xs gap-2">
      <label htmlFor={id} className="sr-only">
        Category
      </label>
      <Select id={id} value={category} disabled={save.isPending} onChange={(e) => save.mutate(e.target.value)} className="h-9">
        {options
          .filter((o) => o !== "Income" && o !== "Demo funds")
          .map((o) => (
            <option key={o}>{o}</option>
          ))}
      </Select>
      <label className="flex items-center gap-2 text-[13px] text-muted">
        <input type="checkbox" className="size-4 accent-[var(--flow)]" checked={wholePayee} onChange={(e) => setWholePayee(e.target.checked)} />
        Also for later payments to {txn.recipient.name}
      </label>
    </div>
  );
}
