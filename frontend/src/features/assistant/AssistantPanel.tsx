import { useEffect, useRef, useState } from "react";
import { chatApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import type { ChatMessage } from "../../api/types";
import { Spinner } from "../../components/Loading";
import { DISCLAIMER_TEXT } from "../../components/Disclaimer";
import { VoiceCall } from "../voice/VoiceCall";

const SUGGESTIONS = [
  "When do I take my tablets?",
  "When is my follow-up?",
  "What should I avoid eating?",
  "What warning signs should I watch for?",
  "Why was I in hospital?",
];

/** Text chat with the grounded Patient Assistance Agent, plus voice entry point. */
export function AssistantPanel({ documentId, voiceEnabled }: { documentId: string; voiceEnabled: boolean }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    chatApi
      .history(documentId)
      .then((rows) => setMessages(rows.map((m) => ({ ...m, role: m.role as "user" | "assistant" }))))
      .catch(() => setMessages([]));
  }, [documentId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const send = async (text: string) => {
    const message = text.trim();
    if (!message || busy) return;
    setError(null);
    setBusy(true);
    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: message }]);
    try {
      const answer = await chatApi.ask(documentId, message);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: answer.answer,
          cited_item_ids: answer.cited_item_ids,
          citations: answer.citations,
          refusal_reason: answer.refusal_reason,
        },
      ]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The assistant could not answer right now.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card overflow-hidden" aria-labelledby="assistant-title">
      <header className="flex items-center justify-between gap-3 border-b border-black/5 bg-gradient-to-r from-brand-50 to-white px-5 py-4">
        <div>
          <h2 id="assistant-title" className="text-base font-extrabold text-ink-900">
            Ask about your discharge
          </h2>
          <p className="text-xs text-ink-500">
            Answers are grounded in your verified document. {DISCLAIMER_TEXT}
          </p>
        </div>
        {voiceEnabled && (
          <button className="btn-primary shrink-0 !py-2 text-xs" onClick={() => setVoiceOpen(true)}>
            🎙 Talk
          </button>
        )}
      </header>

      <div className="scroll-thin max-h-[420px] min-h-[240px] space-y-3 overflow-y-auto px-5 py-4">
        {messages.length === 0 && (
          <div className="space-y-3">
            <p className="text-sm text-ink-500">Try one of these:</p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="rounded-full border border-brand-200 bg-white px-3 py-1.5 text-xs font-semibold text-brand-700 hover:bg-brand-50"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((message, index) => (
          <MessageBubble key={message.id || `${index}-${message.role}`} message={message} />
        ))}

        {busy && (
          <div className="flex items-center gap-2 text-xs text-ink-500">
            <Spinner /> Checking your document…
          </div>
        )}
        {error && (
          <p role="alert" className="rounded-xl bg-red-50 px-3 py-2 text-sm font-medium text-red-700">
            {error}
          </p>
        )}
        <div ref={endRef} />
      </div>

      <form
        className="flex items-end gap-2 border-t border-black/5 p-3"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <label htmlFor="assistant-input" className="sr-only">
          Your question
        </label>
        <textarea
          id="assistant-input"
          className="input max-h-32 min-h-[44px] resize-none"
          rows={1}
          placeholder="Ask about medicines, food, follow-ups or warning signs…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(input);
            }
          }}
        />
        <button className="btn-primary !py-2.5" disabled={busy || !input.trim()} aria-label="Send question">
          Send
        </button>
      </form>

      {voiceOpen && (
        <VoiceCall documentId={documentId} onClose={() => setVoiceOpen(false)} />
      )}
    </section>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === "user";
  const refused = message.refusal_reason && message.refusal_reason !== "not_in_document";
  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
          isUser
            ? "rounded-br-md bg-brand-700 text-white"
            : refused
              ? "rounded-bl-md bg-amber-50 text-amber-900 ring-1 ring-amber-200"
              : "rounded-bl-md bg-sand-100 text-ink-900"
        }`}
      >
        <p className="whitespace-pre-wrap">{message.content}</p>
        {!isUser && message.citations && message.citations.length > 0 && (
          <div className="mt-2 border-t border-black/5 pt-2">
            <p className="text-[10px] font-bold uppercase tracking-wide text-ink-500">From your document</p>
            <ul className="mt-1 space-y-0.5">
              {message.citations.map((citation) => (
                <li key={citation.item_id} className="truncate text-[11px] text-brand-700">
                  • {citation.label}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
