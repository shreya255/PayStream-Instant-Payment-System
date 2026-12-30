import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BookmarkPlus, Pencil, Send, Trash2, UserPlus, Users } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { Panel, Skeleton } from "@/components/ui/misc";
import { ApiError, api } from "@/lib/api";
import { formatWhen, initials } from "@/lib/format";
import { HANDLE_RE, normaliseHandle } from "@/lib/paylink";
import { keys, useBeneficiaries, useRecentPayees } from "@/lib/queries";
import type { Beneficiary } from "@/lib/types";

function AddDialog({ open, onOpenChange, initialHandle }: { open: boolean; onOpenChange: (o: boolean) => void; initialHandle: string }) {
  const queryClient = useQueryClient();
  const [handle, setHandle] = useState(initialHandle);
  const [nickname, setNickname] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) {
      setHandle(initialHandle);
      setNickname("");
      setError(null);
    }
  }, [open, initialHandle]);

  const add = useMutation({
    mutationFn: () =>
      api<Beneficiary>("/api/v1/beneficiaries", {
        method: "POST",
        body: { handle: normaliseHandle(handle), ...(nickname.trim() ? { nickname: nickname.trim() } : {}) },
      }),
    onSuccess: (b) => {
      toast.success(`Saved ${b.nickname}`);
      void queryClient.invalidateQueries({ queryKey: keys.beneficiaries });
      onOpenChange(false);
    },
    onError: (err) =>
      setError(err instanceof ApiError && err.status === 404 ? `No PayStream wallet has the handle @${normaliseHandle(handle)}.` : err.message),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!HANDLE_RE.test(normaliseHandle(handle))) {
      setError("Enter a handle like @alice.");
      return;
    }
    setError(null);
    add.mutate();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Add beneficiary" description="Save someone you pay often. You can pick them on the send screen.">
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label="Their handle" error={error ?? undefined}>
            {(a) => (
              <div className="relative">
                <span className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted">@</span>
                <Input {...a} autoFocus className="pl-7" autoCapitalize="none" spellCheck={false} value={handle} onChange={(e) => setHandle(e.target.value)} />
              </div>
            )}
          </Field>
          <Field label="Nickname (optional)" hint="Only you see this. Leave blank to use their name.">
            {(a) => <Input {...a} maxLength={60} value={nickname} onChange={(e) => setNickname(e.target.value)} />}
          </Field>
          <Button type="submit" loading={add.isPending}>
            <UserPlus /> Save beneficiary
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function RenameDialog({ beneficiary, onClose }: { beneficiary: Beneficiary | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [nickname, setNickname] = useState("");
  useEffect(() => setNickname(beneficiary?.nickname ?? ""), [beneficiary]);
  const rename = useMutation({
    mutationFn: () => api<Beneficiary>(`/api/v1/beneficiaries/${beneficiary!.id}`, { method: "PATCH", body: { nickname: nickname.trim() } }),
    onSuccess: () => {
      toast.success("Nickname updated");
      void queryClient.invalidateQueries({ queryKey: keys.beneficiaries });
      onClose();
    },
  });
  return (
    <Dialog open={beneficiary !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Edit beneficiary" description={beneficiary ? `${beneficiary.display_name}, @${beneficiary.handle}` : undefined}>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (nickname.trim()) rename.mutate();
          }}
        >
          <Field label="Nickname" error={rename.error?.message ?? (nickname.trim() ? undefined : "Enter a nickname.")}>
            {(a) => <Input {...a} autoFocus maxLength={60} value={nickname} onChange={(e) => setNickname(e.target.value)} />}
          </Field>
          <Button type="submit" loading={rename.isPending} disabled={!nickname.trim()}>
            Save changes
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function Beneficiaries() {
  const list = useBeneficiaries();
  const recent = useRecentPayees();
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState<string | null>(null);
  const [editing, setEditing] = useState<Beneficiary | null>(null);
  const [removing, setRemoving] = useState<Beneficiary | null>(null);

  const remove = useMutation({
    mutationFn: (b: Beneficiary) => api(`/api/v1/beneficiaries/${b.id}`, { method: "DELETE" }),
    onSuccess: (_, b) => {
      toast.success(`Removed ${b.nickname}`);
      void queryClient.invalidateQueries({ queryKey: keys.beneficiaries });
      setRemoving(null);
    },
    onError: (err) => toast.error(err.message),
  });

  const saved = new Set(list.data?.map((b) => b.handle));
  const unsaved = (recent.data ?? []).filter((p) => !saved.has(p.handle));

  return (
    <div>
      <PageHeader
        title="Beneficiaries"
        description="People and businesses you pay often."
        actions={
          <Button onClick={() => setAdding("")}>
            <UserPlus /> Add beneficiary
          </Button>
        }
      />

      <Panel className="p-2">
        {list.isPending ? (
          <div className="grid gap-2 p-2" role="status" aria-label="Loading beneficiaries">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-14" />
            ))}
          </div>
        ) : list.isError ? (
          <ErrorState error={list.error} onRetry={() => list.refetch()} />
        ) : list.data.length === 0 ? (
          <EmptyState icon={Users} title="No beneficiaries yet" action={<Button onClick={() => setAdding("")}>Add beneficiary</Button>}>
            Save the people you pay often to find them in one tap.
          </EmptyState>
        ) : (
          <ul>
            {list.data.map((b) => (
              <li key={b.id} className="flex flex-wrap items-center gap-3 rounded-xl px-3 py-3 hover:bg-surface-2">
                <span className="grid size-10 shrink-0 place-items-center rounded-[13px] bg-flow-soft text-sm font-semibold text-flow" aria-hidden>
                  {initials(b.nickname)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{b.nickname}</span>
                  <span className="block truncate text-[13px] text-muted">
                    {b.display_name !== b.nickname && `${b.display_name}, `}@{b.handle}
                  </span>
                </span>
                <span className="hidden text-[13px] text-muted sm:block">{b.last_used_at ? `Last paid ${formatWhen(b.last_used_at)}` : "Not paid yet"}</span>
                <span className="flex gap-1">
                  <Button asChild size="sm">
                    <Link to={`/send?to=${encodeURIComponent(b.handle)}`}>
                      <Send /> Pay
                    </Link>
                  </Button>
                  <Button variant="quiet" size="icon-sm" aria-label={`Edit ${b.nickname}`} onClick={() => setEditing(b)}>
                    <Pencil />
                  </Button>
                  <Button variant="quiet" size="icon-sm" aria-label={`Remove ${b.nickname}`} onClick={() => setRemoving(b)}>
                    <Trash2 />
                  </Button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {unsaved.length > 0 && (
        <section className="mt-8">
          <h2 className="mb-3 font-semibold">Recently paid</h2>
          <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {unsaved.map((p) => (
              <li key={p.handle} className="flex items-center gap-3 lit relative rounded-2xl border border-line-strong bg-surface-2 p-3">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{p.display_name}</span>
                  <span className="block truncate text-[13px] text-muted">
                    @{p.handle}, paid {formatWhen(p.last_paid_at)}
                  </span>
                </span>
                <Button variant="secondary" size="sm" onClick={() => setAdding(p.handle)}>
                  <BookmarkPlus /> Save
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <AddDialog open={adding !== null} onOpenChange={(o) => !o && setAdding(null)} initialHandle={adding ?? ""} />
      <RenameDialog beneficiary={editing} onClose={() => setEditing(null)} />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(o) => !o && setRemoving(null)}
        title={`Remove ${removing?.nickname ?? ""}?`}
        description="They'll no longer appear in your beneficiaries. Your past payments to them aren't affected."
        confirmLabel="Remove"
        danger
        loading={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)}
      />
    </div>
  );
}
