/**
 * Voice assistant overlay. Wraps @heykoalaai/client (HeyKoalaCall):
 *   token ← our backend (/voice/calls), never the API key.
 *   status → UI states; transcript → live text; error → friendly fallback.
 * See API_INTEGRATION.md B7.
 */
import { useEffect, useRef, useState } from "react";
import { voiceApi } from "../../api/endpoints";
import { authApi } from "../../api/endpoints";
import { ApiError } from "../../api/client";
import { Spinner } from "../../components/Loading";
import { DISCLAIMER_TEXT } from "../../components/Disclaimer";

type UIState = "idle" | "connecting" | "listening" | "thinking" | "speaking" | "ended" | "error";

interface TranscriptLine {
  speaker: string;
  text: string;
  final: boolean;
}

// Minimal structural typing for the SDK so the build never depends on its internal types.
interface HeyKoalaCallLike {
  on: (event: string, handler: (payload: unknown) => void) => void;
  start: (options: { token: string }) => Promise<void>;
  end: () => Promise<void>;
  toggleMute?: () => Promise<void>;
}

const STATUS_MAP: Record<string, UIState> = {
  connecting: "connecting",
  started: "connecting",
  listening: "listening",
  thinking: "thinking",
  speaking: "speaking",
  ended: "ended",
  disconnected: "ended",
};

const STATE_COPY: Record<UIState, { label: string; hint: string }> = {
  idle: { label: "Ready", hint: "Start a call to talk to your discharge assistant." },
  connecting: { label: "Connecting", hint: "Setting up a secure voice room…" },
  listening: { label: "Listening", hint: "Speak naturally — I only answer from your document." },
  thinking: { label: "Thinking", hint: "Checking your verified items…" },
  speaking: { label: "Speaking", hint: "You can interrupt at any time." },
  ended: { label: "Call ended", hint: "You can close this panel, or start again." },
  error: { label: "Unavailable", hint: "The voice assistant could not be reached. Text chat still works." },
};

export function VoiceCall({ documentId, onClose }: { documentId: string; onClose: () => void }) {
  const [state, setState] = useState<UIState>("idle");
  const [transcript, setTranscript] = useState<TranscriptLine[]>([]);
  const [muted, setMuted] = useState(false);
  const [needsConsent, setNeedsConsent] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const callRef = useRef<HeyKoalaCallLike | null>(null);
  const callIdRef = useRef<string | null>(null);
  const finalLines = useRef<TranscriptLine[]>([]);

  useEffect(() => {
    return () => {
      // Best-effort cleanup if the panel unmounts mid-call.
      callRef.current?.end?.().catch(() => undefined);
    };
  }, []);

  useEffect(() => {
    if (state !== "listening" && state !== "thinking" && state !== "speaking") return;
    const timer = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [state]);

  const start = async () => {
    setErrorText(null);
    setState("connecting");
    try {
      const session = await voiceApi.start(documentId);
      callIdRef.current = session.voice_call_id;
      const mod = (await import("@heykoalaai/client")) as unknown as {
        HeyKoalaCall?: new () => HeyKoalaCallLike;
        default?: { HeyKoalaCall?: new () => HeyKoalaCallLike };
      };
      const Ctor = mod.HeyKoalaCall || mod.default?.HeyKoalaCall;
      if (!Ctor) throw new Error("client_sdk_missing");
      const call = new Ctor();
      callRef.current = call;
      call.on("status", (status) => {
        const mapped = STATUS_MAP[String(status)] || "listening";
        setState(mapped);
        if (mapped === "ended") void finish();
      });
      call.on("transcript", (payload) => {
        const t = payload as { speaker?: string; text?: string; final?: boolean };
        if (!t?.text) return;
        const line = { speaker: t.speaker || "assistant", text: t.text, final: Boolean(t.final) };
        setTranscript((prev) => [...prev.filter((p) => p.final || !line.final), line]);
        if (line.final) finalLines.current = [...finalLines.current, line];
      });
      call.on("error", (payload) => {
        const err = payload as { code?: string; message?: string };
        setErrorText(err?.message ? "The voice assistant hit a problem. You can try again or use text chat." : null);
        setState("error");
      });
      await call.start({ token: session.token });
    } catch (err) {
      if (err instanceof ApiError && err.code === "consent_required") {
        setNeedsConsent(true);
        setState("idle");
        return;
      }
      setErrorText(err instanceof ApiError ? err.message : "The voice assistant is unavailable right now.");
      setState("error");
    }
  };

  const finish = async () => {
    const id = callIdRef.current;
    if (id) {
      if (finalLines.current.length) {
        voiceApi.saveTranscript(id, finalLines.current.map((l) => ({ speaker: l.speaker, text: l.text }))).catch(() => undefined);
      }
      voiceApi.end(id).catch(() => undefined);
    }
  };

  const hangUp = async () => {
    try {
      await callRef.current?.end?.();
    } catch {
      /* ignore */
    }
    await finish();
    setState("ended");
  };

  const toggleMute = async () => {
    try {
      await callRef.current?.toggleMute?.();
      setMuted((v) => !v);
    } catch {
      /* ignore */
    }
  };

  const grantConsent = async () => {
    await authApi.grantConsent("voice_assistant");
    setNeedsConsent(false);
    await start();
  };

  const copy = STATE_COPY[state];
  const live = ["connecting", "listening", "thinking", "speaking"].includes(state);

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Voice assistant">
      <div className="w-full max-w-md rounded-3xl bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between">
          <div>
            <p className="eyebrow">Voice assistant</p>
            <h2 className="mt-1 text-xl font-extrabold text-ink-900">{copy.label}</h2>
            <p className="text-xs text-ink-500">{copy.hint}</p>
          </div>
          <button className="btn-ghost !px-2 !py-1" onClick={onClose} aria-label="Close voice assistant">
            ✕
          </button>
        </div>

        <div className="mt-6 flex flex-col items-center gap-3">
          <div
            className={`relative grid h-28 w-28 place-items-center rounded-full ${
              live ? "bg-brand-100" : "bg-sand-100"
            }`}
          >
            {live && (
              <>
                <span className="absolute inset-0 animate-ping rounded-full bg-brand-200/60" />
                <span className="absolute inset-4 rounded-full bg-brand-200/70" />
              </>
            )}
            <span className="relative text-3xl" aria-hidden="true">
              {state === "speaking" ? "🔊" : state === "thinking" ? "…" : "🎙"}
            </span>
          </div>
          {live && (
            <p className="text-xs font-semibold text-ink-500" aria-live="polite">
              {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")} · {muted ? "Muted" : "Mic on"}
            </p>
          )}
        </div>

        {needsConsent && (
          <div className="mt-5 rounded-xl bg-brand-50 p-4">
            <p className="text-sm font-semibold text-brand-900">Before we start</p>
            <p className="mt-1 text-xs leading-relaxed text-brand-800">
              Your speech is processed by HeyKoala and its configured speech providers to answer questions
              about your discharge document. The assistant does not replace your doctor.
            </p>
            <div className="mt-3 flex gap-2">
              <button className="btn-primary !py-2 text-xs" onClick={grantConsent}>
                I agree, start the call
              </button>
              <button className="btn-ghost !py-2 text-xs" onClick={() => setNeedsConsent(false)}>
                Not now
              </button>
            </div>
          </div>
        )}

        {transcript.length > 0 && (
          <div className="scroll-thin mt-5 max-h-40 space-y-2 overflow-y-auto rounded-xl bg-sand-50 p-3">
            {transcript.map((line, index) => (
              <p key={index} className={`text-sm ${line.speaker === "user" ? "text-ink-700" : "text-brand-800"}`}>
                <span className="mr-1.5 text-[10px] font-bold uppercase tracking-wide text-ink-500">
                  {line.speaker === "user" ? "You" : "Assistant"}
                </span>
                {line.text}
              </p>
            ))}
          </div>
        )}

        {errorText && (
          <p role="alert" className="mt-4 rounded-xl bg-red-50 px-3 py-2 text-sm text-red-700">
            {errorText}
          </p>
        )}

        <div className="mt-6 flex items-center justify-center gap-2">
          {state === "idle" && (
            <button className="btn-primary !px-5 !py-3" onClick={start}>
              Start call
            </button>
          )}
          {live && (
            <>
              <button className="btn-outline !py-3" onClick={toggleMute}>
                {muted ? "Unmute" : "Mute"}
              </button>
              <button className="btn-danger !py-3" onClick={hangUp}>
                End call
              </button>
            </>
          )}
          {(state === "ended" || state === "error") && (
            <>
              <button className="btn-primary !py-3" onClick={start}>
                Try again
              </button>
              <button className="btn-outline !py-3" onClick={onClose}>
                Use text instead
              </button>
            </>
          )}
          {state === "connecting" && (
            <p className="flex items-center gap-2 text-xs text-ink-500">
              <Spinner /> Connecting…
            </p>
          )}
        </div>

        <p className="mt-4 text-center text-[11px] leading-relaxed text-ink-500">{DISCLAIMER_TEXT}</p>
      </div>
    </div>
  );
}
