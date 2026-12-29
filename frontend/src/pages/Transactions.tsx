import { ChevronLeft, ChevronRight, Download, Inbox, SearchX, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { StatusBadge } from "@/components/Status";
import { TxnAmount, TxnIcon, TxnRow, txnTitle } from "@/components/TxnRow";
import { Button } from "@/components/ui/button";
import { Input, Label, Select } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { download } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { centsToInput, parseAmount } from "@/lib/money";
import { useTransactions } from "@/lib/queries";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;
const FILTER_KEYS = ["q", "direction", "status", "kind", "date_from", "date_to", "min_cents", "max_cents"] as const;
const SORTS = {
  "date-desc": "Newest first",
  "date-asc": "Oldest first",
  "amount-desc": "Largest amount",
  "amount-asc": "Smallest amount",
} as const;

/** The API query for the current filters, without paging. */
function filterQuery(params: URLSearchParams): URLSearchParams {
  const query = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const value = params.get(key);
    if (value) query.set(key, value);
  }
  const [sort, order] = (params.get("sort") ?? "date-desc").split("-");
  query.set("sort", sort === "amount" ? "amount" : "date");
  query.set("order", order === "asc" ? "asc" : "desc");
  return query;
}

function AmountFilter({ label, value, onCommit }: { label: string; value: string | null; onCommit: (cents: string | null) => void }) {
  const [text, setText] = useState(value ? centsToInput(Number(value)) : "");
  useEffect(() => setText(value ? centsToInput(Number(value)) : ""), [value]);
  const invalid = text !== "" && parseAmount(text) === null;
  const commit = () => {
    if (invalid) return;
    const cents = text ? parseAmount(text) : null;
    onCommit(cents === null ? null : String(cents));
  };
  const id = `amount-${label}`;
  return (
    <div className="grid gap-1">
      <Label htmlFor={id} className="text-[13px] text-muted">
        {label}
      </Label>
      <div className="relative">
        <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted">$</span>
        <Input
          id={id}
          inputMode="decimal"
          className="w-28 pl-6"
          value={text}
          aria-invalid={invalid || undefined}
          onChange={(e) => setText(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
          placeholder="Any"
        />
      </div>
    </div>
  );
}

export default function Transactions() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const filters = useMemo(() => filterQuery(params), [params]);
  const apiQuery = useMemo(() => {
    const q = new URLSearchParams(filters);
    q.set("page", String(page));
    q.set("page_size", String(PAGE_SIZE));
    return q.toString();
  }, [filters, page]);
  const list = useTransactions(apiQuery);
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [exporting, setExporting] = useState(false);

  const update = (changes: Record<string, string | null>) => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(changes)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        if (!("page" in changes)) next.delete("page"); // new filters start at page one
        return next;
      },
      { replace: true },
    );
  };

  // Search as you type, after a short pause.
  useEffect(() => {
    const current = params.get("q") ?? "";
    if (search.trim() === current) return;
    const timer = setTimeout(() => update({ q: search.trim() || null }), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const filtered = FILTER_KEYS.some((k) => params.get(k));
  const clear = () => {
    setSearch("");
    setParams({}, { replace: true });
  };

  const exportCsv = async () => {
    setExporting(true);
    try {
      await download(`/api/v1/transactions/export.csv?${filters}`, "paystream-transactions.csv");
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setExporting(false);
    }
  };

  const data = list.data;
  const from = data && data.total ? (data.page - 1) * data.page_size + 1 : 0;
  const to = data ? Math.min(data.page * data.page_size, data.total) : 0;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div>
      <PageHeader
        title="Transactions"
        description="Every payment in and out of your wallet."
        actions={
          <Button variant="secondary" onClick={exportCsv} loading={exporting} disabled={!data?.total}>
            <Download /> Export CSV
          </Button>
        }
      />

      <div className="mb-4 grid gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <div className="grid min-w-56 flex-1 gap-1">
            <Label htmlFor="txn-search" className="text-[13px] text-muted">
              Search
            </Label>
            <Input
              id="txn-search"
              type="search"
              placeholder="Name, @handle, description or PS- reference"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="txn-sort" className="text-[13px] text-muted">
              Sort
            </Label>
            <Select id="txn-sort" className="w-44" value={params.get("sort") ?? "date-desc"} onChange={(e) => update({ sort: e.target.value === "date-desc" ? null : e.target.value })}>
              {Object.entries(SORTS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          </div>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <div className="grid gap-1">
            <Label htmlFor="txn-direction" className="text-[13px] text-muted">
              Direction
            </Label>
            <Select id="txn-direction" className="w-32" value={params.get("direction") ?? ""} onChange={(e) => update({ direction: e.target.value || null })}>
              <option value="">All</option>
              <option value="out">Sent</option>
              <option value="in">Received</option>
            </Select>
          </div>
          <div className="grid gap-1">
            <Label htmlFor="txn-status" className="text-[13px] text-muted">
              Status
            </Label>
            <Select id="txn-status" className="w-44" value={params.get("status") ?? ""} onChange={(e) => update({ status: e.target.value || null })}>
              <option value="">All statuses</option>
              <option value="COMPLETED">Completed</option>
              <option value="UNKNOWN">Awaiting bank</option>
              <option value="PENDING">Processing</option>
              <option value="FAILED">Failed or returned</option>
              <option value="REFUNDED">Refunded</option>
            </Select>
          </div>
          <div className="grid gap-1">
            <Label htmlFor="txn-kind" className="text-[13px] text-muted">
              Type
            </Label>
            <Select id="txn-kind" className="w-36" value={params.get("kind") ?? ""} onChange={(e) => update({ kind: e.target.value || null })}>
              <option value="">All types</option>
              <option value="TRANSFER">Payments</option>
              <option value="TOP_UP">Demo funds</option>
            </Select>
          </div>
          <div className="grid gap-1">
            <Label htmlFor="txn-from" className="text-[13px] text-muted">
              From date
            </Label>
            <Input id="txn-from" type="date" className="w-40" value={params.get("date_from") ?? ""} max={params.get("date_to") ?? undefined} onChange={(e) => update({ date_from: e.target.value || null })} />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="txn-to" className="text-[13px] text-muted">
              To date
            </Label>
            <Input id="txn-to" type="date" className="w-40" value={params.get("date_to") ?? ""} min={params.get("date_from") ?? undefined} onChange={(e) => update({ date_to: e.target.value || null })} />
          </div>
          <AmountFilter label="Min amount" value={params.get("min_cents")} onCommit={(v) => update({ min_cents: v })} />
          <AmountFilter label="Max amount" value={params.get("max_cents")} onCommit={(v) => update({ max_cents: v })} />
          {filtered && (
            <Button variant="quiet" onClick={clear}>
              <X /> Clear filters
            </Button>
          )}
        </div>
      </div>

      <Panel className={cn("overflow-hidden transition-opacity", list.isPlaceholderData && "opacity-60")}>
        {list.isPending ? (
          <div className="grid gap-2 p-4" role="status" aria-label="Loading transactions">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-12" />
            ))}
          </div>
        ) : list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} />
        ) : data && data.items.length === 0 ? (
          filtered ? (
            <EmptyState icon={SearchX} title="No transactions match these filters" action={<Button variant="secondary" onClick={clear}>Clear filters</Button>}>
              Try a wider date range or a different status.
            </EmptyState>
          ) : (
            <EmptyState icon={Inbox} title="No transactions yet" action={<Button asChild><Link to="/send">Send money</Link></Button>}>
              Payments you send and receive will appear here.
            </EmptyState>
          )
        ) : (
          data && (
            <>
              <ul className="p-2 md:hidden">
                {data.items.map((txn) => (
                  <TxnRow key={txn.id} txn={txn} />
                ))}
              </ul>
              <table className="hidden w-full text-[15px] md:table">
                <thead className="border-b border-line text-left text-[13px] text-muted">
                  <tr>
                    <th scope="col" className="py-3 pl-5 font-medium">Transaction</th>
                    <th scope="col" className="py-3 font-medium">Date</th>
                    <th scope="col" className="py-3 font-medium">Reference</th>
                    <th scope="col" className="py-3 font-medium">Status</th>
                    <th scope="col" className="py-3 pr-5 text-right font-medium">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((txn) => (
                    <tr
                      key={txn.id}
                      onClick={() => navigate(`/transactions/${txn.id}`)}
                      className="cursor-pointer border-b border-line last:border-0 hover:bg-surface-2"
                    >
                      <td className="py-2.5 pl-5">
                        <div className="flex items-center gap-3">
                          <TxnIcon txn={txn} />
                          <div className="min-w-0">
                            <Link to={`/transactions/${txn.id}`} className="block max-w-[22rem] truncate font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                              {txnTitle(txn)}
                            </Link>
                            <span className="block max-w-[22rem] truncate text-[13px] text-muted">
                              {txn.description ?? (txn.counterparty.handle ? `@${txn.counterparty.handle}` : "")}
                            </span>
                          </div>
                        </div>
                      </td>
                      <td className="tabular py-2.5 text-muted">{formatDateTime(txn.created_at)}</td>
                      <td className="tabular py-2.5 text-muted">{txn.reference}</td>
                      <td className="py-2.5">
                        <StatusBadge status={txn.status} />
                      </td>
                      <td className="py-2.5 pr-5 text-right">
                        <TxnAmount txn={txn} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-3 text-sm text-muted">
                <span className="tabular" aria-live="polite">
                  {from}–{to} of {data.total}
                </span>
                <div className="flex items-center gap-2">
                  <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => update({ page: page - 1 > 1 ? String(page - 1) : null })}>
                    <ChevronLeft /> Previous
                  </Button>
                  <span className="tabular">
                    Page {page} of {pages}
                  </span>
                  <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => update({ page: String(page + 1) })}>
                    Next <ChevronRight />
                  </Button>
                </div>
              </div>
            </>
          )
        )}
      </Panel>
    </div>
  );
}
