import { useQueryClient } from "@tanstack/react-query";
import { BotMessageSquare, Check, History, Info, Loader2, Plus, Send, ShieldCheck, Trash2 } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { toast } from "sonner";
import { AssistantCardView } from "@/components/AssistantCards";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/dialog";
import { Select, Textarea } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/misc";
import { api, stream } from "@/lib/api";
import { formatWhen } from "@/lib/format";
import { keys, useConversations, useModels } from "@/lib/queries";
import type { AssistantCard, ChatMessage, Conversation, ConversationDetail } from "@/lib/types";
import { cn, newKey } from "@/lib/utils";

const SUGGESTIONS = [
  "How much money is in my wallet?",
  "How much did I spend this month?",
  "Show my five largest transactions.",
  "Why did my last payment fail?",
  "Compare my expenses for the last two months.",
  "How much did I spend on food?",
  "Am I exceeding my budget?",
  "Show suspicious transactions in my account.",
  "Generate my monthly financial summary.",
];

type StreamEvent =
  | { type: "conversation"; id: number; title: string }
  | { type: "notice"; text: string }
  | { type: "status"; agent: string; text: string }
  | { type: "tool"; tool: string; ok: boolean }
  | { type: "card"; card: AssistantCard }
  | { type: "token"; text: string }
  | { type: "done"; message_id: number; answer: string; model: string | null; corrected: boolean; notice: string | null; tools: string[] }
  | { type: "error"; text: string };

interface Live extends ChatMessage {
  pending: boolean;
  status: string | null;
}

/** The model's words, as Markdown. No HTML and no links: an answer can't send you anywhere. */
function Answer({ text }: { text: string }) {
  return (
    <div className="grid gap-2 text-[15px] leading-relaxed [&_li]:ml-5 [&_ol]:list-decimal [&_strong]:font-semibold [&_ul]:list-disc">
      <Markdown components={{ a: ({ children }) => <span>{children}</span>, img: () => null }}>{text}</Markdown>
    </div>
  );
}

function AssistantMessage({ message }: { message: Live | ChatMessage }) {
  const live = "pending" in message ? message : null;
  return (
    <div className="grid max-w-[46rem] gap-3">
      {message.notice && (
        <p className="flex gap-2 rounded-xl bg-back-soft px-3 py-2 text-[13px] text-back">
          <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {message.notice}
        </p>
      )}
      {message.content ? (
        <div className={cn(live?.pending && "text-ink/80")}>
          <Answer text={message.content} />
        </div>
      ) : null}
      {live?.pending && (
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
          {live.status ?? "Thinking"}
          {message.content && ", then checking the figures against your data"}
        </p>
      )}
      {message.cards.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2">
          {message.cards.map((card, i) => (
            <div key={i} className={cn(card.type === "transactions" || card.type === "budgets" ? "sm:col-span-2" : "")}>
              <AssistantCardView card={card} />
            </div>
          ))}
        </div>
      )}
      {!live?.pending && message.tools.length > 0 && (
        <p className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted">
          {message.corrected ? (
            <>
              <ShieldCheck className="size-3.5 text-wait" aria-hidden />
              The model's draft had figures that aren't in your records, so this answer was written straight from your data.
            </>
          ) : (
            <>
              <Check className="size-3.5 text-ok" aria-hidden />
              {message.model ? `Written by ${message.model.split("/").slice(1).join("/")}, figures checked against your data` : "Written straight from your data"}
            </>
          )}
        </p>
      )}
    </div>
  );
}

function ConversationList({
  conversations,
  activeId,
  onOpen,
  onDelete,
}: {
  conversations: Conversation[];
  activeId: number | null;
  onOpen: (id: number) => void;
  onDelete: (c: Conversation) => void;
}) {
  if (conversations.length === 0) return <p className="px-2 text-sm text-muted">Your conversations will show here.</p>;
  return (
    <ul className="grid grid-cols-[minmax(0,1fr)] gap-0.5">
      {conversations.map((c) => (
        <li key={c.id} className="group flex min-w-0 items-center">
          <button
            type="button"
            onClick={() => onOpen(c.id)}
            aria-current={c.id === activeId ? "true" : undefined}
            className={cn(
              "min-w-0 flex-1 rounded-[10px] px-2.5 py-2 text-left text-sm transition-colors hover:bg-surface-2",
              c.id === activeId && "bg-flow-soft hover:bg-flow-soft",
            )}
          >
            <span className="block truncate font-medium">{c.title}</span>
            <span className="text-[12px] text-muted">{formatWhen(c.updated_at)}</span>
          </button>
          <Button variant="quiet" size="icon-sm" className="opacity-60 group-hover:opacity-100" aria-label={`Delete "${c.title}"`} onClick={() => onDelete(c)}>
            <Trash2 />
          </Button>
        </li>
      ))}
    </ul>
  );
}

export default function Assistant() {
  const client = useQueryClient();
  const conversations = useConversations();
  const models = useModels();
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [messages, setMessages] = useState<(ChatMessage | Live)[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [model, setModel] = useState<string>("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!model && models.data?.default) setModel(models.data.default);
  }, [models.data, model]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);
  useEffect(() => () => abort.current?.abort(), []);

  const newChat = () => {
    abort.current?.abort();
    setConversationId(null);
    setMessages([]);
    setHistoryOpen(false);
  };

  const open = async (id: number) => {
    abort.current?.abort();
    setHistoryOpen(false);
    setLoadingConversation(true);
    try {
      const detail = await api<ConversationDetail>(`/api/v1/assistant/conversations/${id}`);
      setConversationId(detail.id);
      setMessages(detail.messages);
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setLoadingConversation(false);
    }
  };

  const remove = async (c: Conversation) => {
    try {
      await api(`/api/v1/assistant/conversations/${c.id}`, { method: "DELETE" });
      toast.success("Conversation deleted");
      if (c.id === conversationId) newChat();
      void client.invalidateQueries({ queryKey: keys.conversations });
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setDeleting(null);
    }
  };

  const ask = async (question: string) => {
    const text = question.trim();
    if (!text || busy) return;
    setInput("");
    setBusy(true);
    const liveId = newKey();
    const blank: Live = { id: liveId, role: "assistant", content: "", cards: [], model: null, corrected: false, notice: null, tools: [], pending: true, status: null };
    setMessages((m) => [...m, { id: newKey(), role: "user", content: text, cards: [], model: null, corrected: false, notice: null, tools: [] }, blank]);
    const patch = (change: (live: Live) => Live) => setMessages((all) => all.map((m) => (m.id === liveId && "pending" in m ? change(m) : m)));
    abort.current = new AbortController();
    try {
      await stream<StreamEvent>(
        "/api/v1/assistant/chat",
        { message: text, conversation_id: conversationId, model: model || null },
        (event) => {
          switch (event.type) {
            case "conversation":
              setConversationId(event.id);
              break;
            case "notice":
              patch((l) => ({ ...l, notice: event.text }));
              break;
            case "status":
              patch((l) => ({ ...l, status: event.text }));
              break;
            case "tool":
              patch((l) => ({ ...l, tools: [...l.tools, event.tool] }));
              break;
            case "card":
              patch((l) => ({ ...l, cards: [...l.cards, event.card] }));
              break;
            case "token":
              patch((l) => ({ ...l, content: l.content + event.text }));
              break;
            case "done":
              // The checked answer replaces the streamed draft.
              patch((l) => ({ ...l, id: event.message_id, content: event.answer, model: event.model, corrected: event.corrected, notice: event.notice ?? l.notice, tools: event.tools, pending: false }));
              break;
            case "error":
              patch((l) => ({ ...l, content: event.text, pending: false }));
              break;
          }
        },
        abort.current.signal,
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        patch((l) => ({ ...l, content: (err as Error).message, pending: false }));
      }
    } finally {
      patch((l) => ({ ...l, pending: false }));
      setBusy(false);
      void client.invalidateQueries({ queryKey: keys.conversations });
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void ask(input);
    }
  };

  const list = conversations.isPending ? (
    <div className="grid gap-2">
      <Skeleton className="h-11" />
      <Skeleton className="h-11" />
    </div>
  ) : (
    <ConversationList conversations={conversations.data ?? []} activeId={conversationId} onOpen={open} onDelete={setDeleting} />
  );

  const modelPicker = (
    <div className="flex items-center gap-2">
      <label htmlFor="model" className="sr-only">
        Model
      </label>
      <Select id="model" className="h-9 w-auto max-w-56 text-sm" value={model} disabled={!models.data?.models.length} onChange={(e) => setModel(e.target.value)}>
        {models.data?.models.length ? (
          models.data.models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
              {m.provider !== "ollama" ? ` (${m.provider})` : ""}
            </option>
          ))
        ) : (
          <option value="">No model: answers from your data</option>
        )}
      </Select>
    </div>
  );

  return (
    <div className="flex h-[calc(100dvh-6.5rem)] min-h-[520px] gap-6 lg:h-[calc(100dvh-5rem)]">
      <aside className="hidden w-60 shrink-0 flex-col lg:flex" aria-label="Conversations">
        <Button onClick={newChat} className="mb-4">
          <Plus /> New chat
        </Button>
        <div className="min-h-0 flex-1 overflow-y-auto">{list}</div>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col rounded-card border border-line bg-surface" aria-label="Chat">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-6">
          <div>
            <h1 className="text-lg font-semibold">Assistant</h1>
            <p className="text-[13px] text-muted">Answers about your own wallet. It can read, not move money.</p>
          </div>
          <div className="flex items-center gap-2">
            {modelPicker}
            <Button variant="secondary" size="icon-sm" className="lg:hidden" aria-label="Conversations" onClick={() => setHistoryOpen(true)}>
              <History />
            </Button>
            <Button variant="secondary" size="icon-sm" className="lg:hidden" aria-label="New chat" onClick={newChat}>
              <Plus />
            </Button>
          </div>
        </header>

        {models.data && !models.data.available && (
          <p className="flex gap-2 border-b border-line bg-back-soft px-4 py-2 text-[13px] text-back sm:px-6" role="status">
            <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            <span>
              {models.data.problem ?? "No language model is available."}
              <br />
              Until one is, answers are put together straight from your data.
            </span>
          </p>
        )}

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-6" aria-live="polite" aria-busy={busy}>
          {loadingConversation ? (
            <div className="grid gap-4" role="status" aria-label="Loading conversation">
              <Skeleton className="ml-auto h-10 w-64" />
              <Skeleton className="h-24 w-full max-w-xl" />
            </div>
          ) : messages.length === 0 ? (
            <div className="mx-auto flex max-w-xl flex-col items-center pt-6 text-center">
              <span className="mb-3 grid size-12 place-items-center rounded-full bg-flow-soft text-flow" aria-hidden>
                <BotMessageSquare className="size-5" />
              </span>
              <p className="font-semibold">Ask about your money</p>
              <p className="mt-1 text-sm text-muted">Every figure comes from your PayStream records. Try one of these:</p>
              <ul className="mt-5 flex flex-wrap justify-center gap-2">
                {SUGGESTIONS.map((s) => (
                  <li key={s}>
                    <button type="button" onClick={() => void ask(s)} className="rounded-full border border-line-strong px-3 py-1.5 text-sm transition-colors hover:border-flow hover:bg-flow-soft">
                      {s}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <ol className="grid gap-6">
              {messages.map((m) => (
                <li key={m.id} className={cn(m.role === "user" && "flex justify-end")}>
                  {m.role === "user" ? (
                    <p className="max-w-[36rem] rounded-2xl rounded-br-md bg-flow px-4 py-2.5 text-[15px] whitespace-pre-wrap text-flow-ink">{m.content}</p>
                  ) : (
                    <AssistantMessage message={m} />
                  )}
                </li>
              ))}
            </ol>
          )}
          <div ref={bottom} />
        </div>

        <form
          className="flex items-end gap-2 border-t border-line p-3 sm:p-4"
          onSubmit={(e) => {
            e.preventDefault();
            void ask(input);
          }}
        >
          <label htmlFor="question" className="sr-only">
            Your question
          </label>
          <Textarea
            id="question"
            rows={1}
            maxLength={1000}
            placeholder="Ask about your money"
            className="max-h-40 min-h-10 resize-none overflow-y-auto [field-sizing:content]"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKey}
          />
          <Button type="submit" size="icon" aria-label="Send question" loading={busy} disabled={!input.trim()}>
            {!busy && <Send />}
          </Button>
        </form>
      </section>

      <Dialog open={historyOpen} onOpenChange={setHistoryOpen}>
        <DialogContent title="Conversations">
          <div className="max-h-[60vh] overflow-y-auto">{list}</div>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(o) => !o && setDeleting(null)}
        title="Delete this conversation?"
        description={`"${deleting?.title}" and its answers are deleted for good.`}
        confirmLabel="Delete"
        danger
        onConfirm={() => deleting && void remove(deleting)}
      />
    </div>
  );
}
