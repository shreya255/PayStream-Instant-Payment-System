import { useQuery } from "@tanstack/react-query";
import { Command } from "cmdk";
import { AtSign, Loader2, MessageSquareText, Plus, Search } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { type ReactNode, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { formatWhen } from "@/lib/format";
import { HANDLE_RE, normaliseHandle } from "@/lib/paylink";
import { useBeneficiaries } from "@/lib/queries";
import type { TxnPage } from "@/lib/types";
import { navFor } from "./nav";
import { TopUpDialog } from "./TopUpDialog";
import { TxnAmount, TxnIcon, txnTitle } from "./TxnRow";

const item =
  "flex cursor-pointer items-center gap-3 rounded-[11px] px-3 py-2.5 text-[15px] outline-none data-[selected=true]:bg-[linear-gradient(90deg,rgb(255_85_0/0.24),rgb(255_85_0/0.06))] [&>svg]:size-[18px] [&>svg]:text-muted data-[selected=true]:[&>svg]:text-flow";

/** `always` keeps a group whose items come from the server, which the local filter knows nothing of. */
function Group({ heading, always, children }: { heading: string; always?: boolean; children: ReactNode }) {
  return (
    <Command.Group forceMount={always} heading={heading} className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pt-3 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-[13px] [&_[cmdk-group-heading]]:text-muted">
      {children}
    </Command.Group>
  );
}

/**
 * Ctrl/Cmd+K. It opens pages and starts payments; it never makes one. "Pay" lands on the
 * send screen, where the amount, review and PIN are asked for as usual.
 */
export default function CommandPalette({ onClose }: { onClose: () => void }) {
  const me = useMe();
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [topUp, setTopUp] = useState(false);
  const beneficiaries = useBeneficiaries();
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text.trim()), 220);
    return () => clearTimeout(timer);
  }, [text]);
  const found = useQuery({
    queryKey: ["transactions", "palette", query],
    queryFn: () => api<TxnPage>(`/api/v1/transactions?page_size=6&q=${encodeURIComponent(query)}`),
    enabled: query.length > 1,
  });
  const go = (to: string, state?: object) => {
    onClose();
    navigate(to, { state });
  };
  const handle = normaliseHandle(text);
  const payees = beneficiaries.data ?? [];

  if (topUp) return <TopUpDialog open onOpenChange={(o) => !o && onClose()} />;
  return (
    <DialogPrimitive.Root open onOpenChange={(o) => !o && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 animate-in bg-black/70 backdrop-blur-[3px] fade-in-0" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="plate fixed top-[12vh] left-1/2 z-50 w-[calc(100%-1.5rem)] max-w-xl -translate-x-1/2 animate-in overflow-hidden rounded-card fade-in-0 zoom-in-95 slide-in-from-top-4"
        >
          <DialogPrimitive.Title className="sr-only">Search and commands</DialogPrimitive.Title>
          <Command loop label="Search and commands" filter={(value, search) => (value.toLowerCase().includes(search.trim().toLowerCase()) ? 1 : 0)}>
            <div className="flex items-center gap-3 border-b border-line px-4">
              {found.isFetching ? <Loader2 className="size-5 animate-spin text-flow" aria-hidden /> : <Search className="size-5 text-flow" aria-hidden />}
              <Command.Input
                autoFocus
                value={text}
                onValueChange={setText}
                placeholder="Find a page, a payment or a person"
                className="h-14 w-full bg-transparent text-base outline-none placeholder:text-muted focus-visible:outline-none"
              />
              <kbd className="rounded border border-line-strong bg-surface-2 px-1.5 text-[13px] text-muted">Esc</kbd>
            </div>
            <Command.List className="max-h-[min(56vh,440px)] overflow-y-auto p-2">
              {text.trim() !== "" && (
                <Group heading="Do" always>
                  {HANDLE_RE.test(handle) && handle !== me.handle && (
                    <Command.Item forceMount value={`pay-handle ${text}`} className={item} onSelect={() => go(`/send?to=${encodeURIComponent(handle)}`)}>
                      <AtSign /> Pay @{handle}
                    </Command.Item>
                  )}
                  <Command.Item forceMount value={`ask ${text}`} className={item} onSelect={() => go("/assistant", { ask: text.trim() })}>
                    <MessageSquareText /> <span className="truncate">Ask the assistant: “{text.trim()}”</span>
                  </Command.Item>
                </Group>
              )}
              {query.length > 1 && found.data && found.data.items.length > 0 && (
                <Group heading="Payments" always>
                  {found.data.items.map((t) => (
                    <Command.Item key={t.id} forceMount value={`txn-${t.id}`} className={item} onSelect={() => go(`/transactions/${t.id}`)}>
                      <TxnIcon txn={t} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{txnTitle(t)}</span>
                        <span className="block truncate text-[13px] text-muted">
                          {formatWhen(t.created_at)}, {t.reference}
                        </span>
                      </span>
                      <TxnAmount txn={t} />
                    </Command.Item>
                  ))}
                </Group>
              )}
              {payees.length > 0 && (
                <Group heading="Pay someone">
                  {payees.slice(0, 6).map((b) => (
                    <Command.Item key={b.id} value={`Pay ${b.nickname} ${b.handle}`} className={item} onSelect={() => go(`/send?to=${encodeURIComponent(b.handle)}`)}>
                      <AtSign /> {b.nickname} <span className="text-[13px] text-muted">@{b.handle}</span>
                    </Command.Item>
                  ))}
                </Group>
              )}
              <Group heading="Go to">
                {navFor(me.role)
                  .flatMap((g) => g.items)
                  .map(({ to, label, icon: Icon }) => (
                    <Command.Item key={to} value={label} className={item} onSelect={() => go(to)}>
                      <Icon /> {label}
                    </Command.Item>
                  ))}
                <Command.Item value="Add demo funds top up" className={item} onSelect={() => setTopUp(true)}>
                  <Plus /> Add demo funds
                </Command.Item>
              </Group>
            </Command.List>
          </Command>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
