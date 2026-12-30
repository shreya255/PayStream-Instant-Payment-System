import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUp, Check, CornerDownRight, History, Info, Plus, ShieldCheck, Square, Trash2 } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import { useLocation, useNavigate } from "react-router";
import { toast } from "sonner";
import { AssistantCardView } from "@/components/AssistantCards";
import { FlatOrb, Orb, type OrbState } from "@/components/fx/Orb";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/dialog";
import { Select } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/misc";
import { api, stream } from "@/lib/api";
import { useMe } from "@/lib/auth";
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

/** "monthly_spending" reads as "monthly spending". */
const toolName = (tool: string) => tool.replace(/^get_/, "").replaceAll("_", " ");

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
  /** What the server says it did, in order. Nothing here is made up by the page. */
  steps: string[];
}

/** Questions that follow naturally from the figures an answer just showed. */
const NEXT: Partial<Record<AssistantCard["type"], string[]>> = {
  balance: ["How much did I spend this month?", "Show my five largest transactions."],
  stat: ["Compare my expenses for the last two months.", "Am I exceeding my budget?"],
  compare: ["Generate my monthly financial summary.", "Show my five largest transactions."],
  summary: ["Am I exceeding my budget?", "Compare my expenses for the last two months."],
  categories: ["Am I exceeding my budget?", "Compare my expenses for the last two months."],
  budgets: ["How much did I spend this month?", "Generate my monthly financial summary."],
  transactions: ["Show suspicious transactions in my account.", "How much did I spend this month?"],
};

/** Reveals streamed text at an even pace, however unevenly it arrives. */
function useSmoothText(text: string, streaming: boolean) {
  const [shown, setShown] = useState(streaming ? 0 : text.length);
  useEffect(() => {
    if (!streaming) return;
    const frame = requestAnimationFrame(() => setShown((n) => (n >= text.length ? n : Math.min(text.length, n + Math.max(1, Math.ceil((text.length - n) / 9))))));
    return () => cancelAnimationFrame(frame);
  }, [text, shown, streaming]);
  return streaming ? text.slice(0, shown) : text;
}

/** The model's words, as Markdown. No HTML and no links: an answer can't send you anywhere. */
function Answer({ text }: { text: string }) {
  return (
    <div className="grid gap-2 text-[15px] leading-relaxed [&_li]:ml-5 [&_ol]:list-decimal [&_strong]:font-semibold [&_ul]:list-disc">
      <Markdown components={{ a: ({ children }) => <span>{children}</span>, img: () => null }}>{text}</Markdown>
    </div>
  );
}

function Steps({ steps, pending }: { steps: string[]; pending: boolean }) {
  return (
    <ul className="grid gap-1.5 text-sm" role={pending ? "status" : undefined}>
      <AnimatePresence initial={false}>
        {steps.map((step, i) => {
          const now = pending && i === steps.length - 1;
          return (
            <motion.li key={`${i}-${step}`} initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} className={cn("flex items-center gap-2.5", now ? "text-ink" : "text-muted")}>
              {now ? <span className="mx-1 size-2 animate-pulse rounded-full bg-flow" aria-hidden /> : <Check className="size-4 text-flow" aria-hidden />}
              {step}
            </motion.li>
          );
        })}
      </AnimatePresence>
    </ul>
  );
}

function AssistantMessage({ message, state, last, onAsk }: { message: Live | ChatMessage; state: OrbState; last: boolean; onAsk: (q: string) => void }) {
  const live = "pending" in message ? message : null;
  const pending = live?.pending ?? false;
  const text = useSmoothText(message.content, pending);
  const next = !pending && last ? [...new Set(message.cards.flatMap((c) => NEXT[c.type] ?? []))].slice(0, 3) : [];
  return (
    <div className="flex gap-3.5">
      <FlatOrb state={pending ? state : "idle"} className="mt-0.5 size-9 max-sm:hidden" />
      <div className="grid min-w-0 max-w-[46rem] flex-1 gap-4">
        {message.notice && (
          <p className="flex gap-2 rounded-xl bg-back-soft px-3 py-2 text-sm text-back">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
            {message.notice}
          </p>
        )}
        {pending && <Steps steps={live!.steps.length ? live!.steps : ["Thinking"]} pending />}
        {text && (
          <div className={cn("transition-opacity", pending && "opacity-85")}>
            <Answer text={text} />
          </div>
        )}
        {pending && message.content && <p className="text-sm text-muted">The figures are checked against your data before this is final.</p>}
        {message.cards.length > 0 && (
          <div className="grid gap-3 sm:grid-cols-2">
            {message.cards.map((card, i) => (
              <motion.div
                key={i}
                initial={live ? { opacity: 0, y: 16 } : false}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
                className={cn((message.cards.length === 1 || card.type === "transactions" || card.type === "budgets") && "sm:col-span-2")}
              >
                <AssistantCardView card={card} />
              </motion.div>
            ))}
          </div>
        )}
        {!pending && message.tools.length > 0 && (
          <p className="flex items-start gap-1.5 text-[13px] text-muted">
            {message.corrected ? (
              <>
                <ShieldCheck className="mt-0.5 size-4 shrink-0 text-wait" aria-hidden />
                The model's draft had figures that aren't in your records, so this answer was written straight from your data.
              </>
            ) : (
              <>
                <Check className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden />
                {message.model ? `Written by ${message.model.split("/").slice(1).join("/")}, figures checked against your data` : "Written straight from your data"}
              </>
            )}
          </p>
        )}
        {next.length > 0 && (
          <ul className="grid justify-items-start gap-0.5" aria-label="Ask next">
            {next.map((q) => (
              <li key={q}>
                <button type="button" onClick={() => onAsk(q)} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[15px] text-muted transition-colors hover:bg-flow-soft hover:text-ink">
                  <CornerDownRight className="size-4 text-flow" aria-hidden /> {q}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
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
            <span className="text-[13px] text-muted">{formatWhen(c.updated_at)}</span>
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
  const me = useMe();
  const location = useLocation();
  const navigate = useNavigate();
  const conversations = useConversations();
  const models = useModels();
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [messages, setMessages] = useState<(ChatMessage | Live)[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [model, setModel] = useState<string>("");
  const [orb, setOrb] = useState<OrbState>("idle");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [deleting, setDeleting] = useState<Conversation | null>(null);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!model && models.data?.default) setModel(models.data.default);
  }, [models.data, model]);
  useEffect(() => {
    if (messages.length) bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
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
    setOrb("thinking");
    const liveId = newKey();
    const blank: Live = { id: liveId, role: "assistant", content: "", cards: [], model: null, corrected: false, notice: null, tools: [], pending: true, steps: [] };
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
              setOrb("thinking");
              patch((l) => (l.steps.at(-1) === event.text ? l : { ...l, steps: [...l.steps, event.text] }));
              break;
            case "tool":
              setOrb("tools");
              patch((l) => ({ ...l, tools: [...l.tools, event.tool], steps: [...l.steps, `${event.ok ? "Read" : "Couldn't read"} ${toolName(event.tool)}`] }));
              break;
            case "card":
              patch((l) => ({ ...l, cards: [...l.cards, event.card] }));
              break;
            case "token":
              setOrb("responding");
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
      } else {
        patch((l) => ({ ...l, content: l.content || "Stopped." }));
      }
    } finally {
      patch((l) => ({ ...l, pending: false }));
      setBusy(false);
      setOrb("idle");
      void client.invalidateQueries({ queryKey: keys.conversations });
    }
  };

  // Opened with a question (from the command palette or the dashboard): ask it once.
  const asked = (location.state as { ask?: string } | null)?.ask;
  const askNow = useRef(ask);
  askNow.current = ask;
  useEffect(() => {
    if (!asked) return;
    const timer = setTimeout(() => {
      navigate("/assistant", { replace: true, state: null });
      void askNow.current(asked);
    }, 0);
    return () => clearTimeout(timer);
  }, [asked, navigate]);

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
      <Select id="model" className="h-9 w-auto max-w-[min(15rem,55vw)] border-transparent bg-transparent text-sm text-muted" value={model} disabled={!models.data?.models.length} onChange={(e) => setModel(e.target.value)}>
        {models.data?.models.length ? (
          models.data.models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
              {m.provider !== "ollama" ? ` (${m.provider})` : ""}
            </option>
          ))
        ) : (
          <option value="">No model yet</option>
        )}
      </Select>
    </div>
  );

  return (
    <div className="flex h-[calc(100dvh-6.5rem)] min-h-[560px] gap-7 lg:h-[calc(100dvh-5rem)]">
      <aside className="hidden w-60 shrink-0 flex-col lg:flex" aria-label="Conversations">
        <Button variant="secondary" onClick={newChat} className="mb-4">
          <Plus /> New chat
        </Button>
        <div className="min-h-0 flex-1 overflow-y-auto">{list}</div>
      </aside>

      <section className="relative flex min-w-0 flex-1 flex-col" aria-label="Chat">
        <header className="flex items-center justify-between gap-3 pb-3">
          <div className="flex items-center gap-3">
            {messages.length > 0 && <FlatOrb state={orb} className="size-10 min-[1400px]:hidden" />}
            <div>
              <h1 className="text-2xl leading-tight font-semibold">Assistant</h1>
              <p className="text-sm text-muted">Reads your own wallet. Can't move money.</p>
            </div>
          </div>
          <div className="flex items-center gap-2 lg:hidden">
            <Button variant="secondary" size="icon-sm" aria-label="Conversations" onClick={() => setHistoryOpen(true)}>
              <History />
            </Button>
            <Button variant="secondary" size="icon-sm" aria-label="New chat" onClick={newChat}>
              <Plus />
            </Button>
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-1 pt-2 pb-6" aria-live="polite" aria-busy={busy}>
          {loadingConversation ? (
            <div className="grid gap-4" role="status" aria-label="Loading conversation">
              <Skeleton className="ml-auto h-10 w-64" />
              <Skeleton className="h-24 w-full max-w-xl" />
            </div>
          ) : messages.length === 0 ? (
            <div className="mx-auto flex max-w-2xl flex-col items-center text-center">
              <Orb state={orb} className="size-[clamp(170px,30vh,300px)]" />
              <motion.h2 initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8, ease: [0.16, 1, 0.3, 1] }} className="display text-[clamp(1.7rem,3.4vw,2.7rem)] leading-[1.08] font-semibold text-balance">
                What would you like to know, {me.full_name.split(" ")[0]}?
              </motion.h2>
              <motion.ul initial="hide" animate="show" variants={{ show: { transition: { staggerChildren: 0.05, delayChildren: 0.25 } } }} className="mt-7 grid w-full gap-x-5 text-left sm:grid-cols-2">
                {SUGGESTIONS.slice(0, 6).map((q) => (
                  <motion.li key={q} variants={{ hide: { opacity: 0, y: 12 }, show: { opacity: 1, y: 0 } }}>
                    <button type="button" onClick={() => void ask(q)} className="lit group relative flex w-full items-center justify-between gap-3 rounded-xl border border-transparent px-3 py-2.5 text-left text-[15px] transition-colors hover:border-line-strong hover:bg-surface-2">
                      {q}
                      <ArrowUp className="size-4 shrink-0 text-muted transition group-hover:-translate-y-0.5 group-hover:text-flow" aria-hidden />
                    </button>
                  </motion.li>
                ))}
              </motion.ul>
            </div>
          ) : (
            <ol className="grid gap-8">
              {messages.map((m, i) => (
                <motion.li key={m.role === "user" ? m.id : `answer-${i}`} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }} className={cn(m.role === "user" && "flex justify-end")}>
                  {m.role === "user" ? (
                    <p className="max-w-[36rem] rounded-[20px] rounded-br-md border border-flow/40 bg-flow-soft px-4 py-2.5 text-[15px] whitespace-pre-wrap">{m.content}</p>
                  ) : (
                    <AssistantMessage message={m} state={orb} last={i === messages.length - 1} onAsk={(q) => void ask(q)} />
                  )}
                </motion.li>
              ))}
            </ol>
          )}
          <div ref={bottom} className="scroll-mb-6" />
        </div>

        <div className="relative z-10 pt-3">
          {models.data && !models.data.available && (
            <p className="mb-2 flex gap-2 px-2 text-sm text-back" role="status">
              <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span>{models.data.problem ?? "No language model is available."} Until one is, answers are put together straight from your data.</span>
            </p>
          )}
          <form
            className="rounded-[22px] border border-line-strong bg-[rgb(26_25_24/.78)] p-2.5 shadow-[0_24px_60px_-20px_#000,inset_0_1px_0_rgb(255_255_255/.06)] backdrop-blur-xl transition-[border-color,box-shadow] focus-within:border-flow/70 focus-within:shadow-[0_24px_70px_-24px_rgb(255_85_0/.5)]"
            onSubmit={(e) => {
              e.preventDefault();
              void ask(input);
            }}
          >
            <label htmlFor="question" className="sr-only">
              Your question
            </label>
            <textarea
              id="question"
              rows={1}
              maxLength={1000}
              placeholder="Ask about your money"
              className="block max-h-40 min-h-11 w-full resize-none bg-transparent px-3 py-2.5 text-base outline-none placeholder:text-muted [field-sizing:content]"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKey}
            />
            <div className="flex items-center justify-between gap-3">
              {modelPicker}
              {busy ? (
                <Button type="button" variant="secondary" size="icon" aria-label="Stop answering" onClick={() => abort.current?.abort()}>
                  <Square />
                </Button>
              ) : (
                <Button type="submit" size="icon" aria-label="Send question" disabled={!input.trim()}>
                  <ArrowUp />
                </Button>
              )}
            </div>
          </form>
        </div>
      </section>

      {messages.length > 0 && (
        <aside className="hidden w-56 shrink-0 flex-col items-center pt-6 min-[1400px]:flex" aria-label="What the assistant is doing">
          <Orb state={orb} className="size-56" />
          <p className="display mt-1 text-lg font-semibold">{{ idle: "Ready", thinking: "Thinking", tools: "Reading your data", responding: "Answering" }[orb]}</p>
        </aside>
      )}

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
