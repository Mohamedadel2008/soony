import { Fragment, useEffect, useRef, useState } from "react";
import {
  BookmarkPlus,
  Bot,
  CheckSquare,
  Copy,
  Crop,
  Crosshair,
  Monitor,
  Send,
  Sparkles,
  Volume2,
  X,
} from "lucide-react";
import { apiFetch, copyTextToClipboard } from "../utils/api";

type AskMode = "screen" | "hover" | "general" | "agent" | "crop";

const MODES: { id: AskMode; label: string; hint: string }[] = [
  { id: "screen", label: "الشاشة", hint: "سؤال عن اللي قدامك على الشاشة الآن" },
  { id: "hover", label: "تحت الماوس", hint: "ترجم أو اشرح الكلمة/العنصر اللي عند مؤشر الماوس" },
  { id: "general", label: "عام", hint: "سؤال سريع بدون إرسال لقطة شاشة" },
  { id: "agent", label: "وكيل", hint: "اكتب أمر تنفذه سوني على جهازك (مثلاً: افتحي Excel واكتبي...)" },
  { id: "crop", label: "قص منطقة", hint: "تحديد منطقة بالماوس على الشاشة" },
];

const MODE_SUGGESTIONS: Record<AskMode, string[]> = {
  screen: ["لخصيلي اللي قدامي", "طلع مهام من الشاشة"],
  hover: ["ترجم الكلمة دي", "يعني إيه المصطلح ده؟"],
  general: ["ارسم مخطط Mermaid للفكرة", "اكتبلي رسالة مهنية مختصرة"],
  agent: ["رتب النوافذ جنباً إلى جنب", "مواصفات جهازي"],
  crop: [],
};

function renderSilentText(text: string) {
  if (!text.includes("**") && !text.includes("`")) return text;
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) {
      return <strong key={i}>{p.slice(2, -2)}</strong>;
    }
    if (p.startsWith("`") && p.endsWith("`") && p.length > 2) {
      return (
        <code key={i} className="px-1 rounded bg-white/10 font-mono">
          {p.slice(1, -1)}
        </code>
      );
    }
    return <Fragment key={i}>{p}</Fragment>;
  });
}

interface Props {
  onSend: (
    prompt: string,
    opts?: { forceScreen?: boolean; disableScreen?: boolean; speakReply?: boolean }
  ) => Promise<unknown>;
}

export function SilentAskOverlay({ onSend }: Props) {
  const [modeIdx, setModeIdx] = useState(0);
  const [text, setText] = useState("");
  const [replyPreview, setReplyPreview] = useState("");
  const [loading, setLoading] = useState(false);
  const [contextSuggestions, setContextSuggestions] = useState<string[]>([]);
  const [savedNotice, setSavedNotice] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        window.soonyDesktop?.hideSilentAsk();
      } else if (e.key === "Tab") {
        e.preventDefault();
        setModeIdx((i) => (e.shiftKey ? (i - 1 + MODES.length) % MODES.length : (i + 1) % MODES.length));
      }
    };
    window.addEventListener("keydown", onKey);
    apiFetch("/affordances/current")
      .then((r) => (r && r.ok ? r.json() : null))
      .then((d) => {
        if (Array.isArray(d?.suggestions)) {
          setContextSuggestions(d.suggestions.slice(0, 2));
        }
      })
      .catch(() => {});
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const currentMode = MODES[modeIdx];

  const runPrompt = async (promptText: string) => {
    if (currentMode.id === "crop") {
      window.soonyDesktop?.openCrop();
      return;
    }
    const q = promptText.trim();
    if (loading) return;
    if (!q) {
      inputRef.current?.focus();
      setSavedNotice("اكتب سؤالك أولاً");
      return;
    }
    setLoading(true);
    setReplyPreview("");
    setSavedNotice("");
    try {
      if (currentMode.id === "agent") {
        const res = await apiFetch("/agent/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ goal: q }),
        });
        if (res.ok) {
          setText("");
          window.soonyDesktop?.hideSilentAsk();
        } else {
          setSavedNotice(`تعذر تشغيل المهمة (رمز ${res.status})`);
        }
        return;
      }

      if (currentMode.id === "hover") {
        const res = await apiFetch("/vision/ask-cursor", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt: q }),
        });
        if (res.ok) {
          const data = await res.json();
          if (data?.answer) {
            setReplyPreview(data.answer);
            setText("");
          } else {
            setSavedNotice("لم يرد نص من أداة القراءة عند المؤشر");
          }
        } else {
          setSavedNotice(`تعذر قراءة المنطقة عند المؤشر (رمز ${res.status})`);
        }
        return;
      }

      const res: any = await onSend(q, {
        forceScreen: currentMode.id === "screen",
        disableScreen: currentMode.id === "general",
      });
      if (res?.message?.content) {
        setReplyPreview(res.message.content);
        setText("");
      } else if (res?.error) {
        setSavedNotice(String(res.error));
      }
    } catch {
      setSavedNotice("تعذر الاتصال بالخادم المحلي");
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await runPrompt(text);
  };

  const quickSave = async (kind: "note" | "task") => {
    if (!replyPreview) return;
    const title = replyPreview.split("\n")[0].slice(0, 48) || "ملاحظة صامتة";
    try {
      if (kind === "note") {
        const res = await apiFetch("/outputs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title, kind: "note", content: replyPreview }),
        });
        setSavedNotice(res.ok ? "حُفظ كملاحظة ✓" : "تعذر الحفظ كملاحظة");
      } else {
        const res = await apiFetch("/tasks", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title, priority: "medium", source: "silent-ask" }),
        });
        setSavedNotice(res.ok ? "أُضيف للمهام ✓" : "تعذر الإضافة للمهام");
      }
    } catch {
      setSavedNotice("تعذر الاتصال بالخادم للحفظ");
    }
  };

  const chips =
    currentMode.id === "screen" && contextSuggestions.length > 0
      ? contextSuggestions
      : MODE_SUGGESTIONS[currentMode.id];

  return (
    <div className="w-screen h-screen p-2 flex flex-col justify-start bg-transparent">
      <div className="rounded-2xl bg-slate-900/90 border border-sky-400/40 backdrop-blur-2xl shadow-[0_18px_42px_rgba(2,6,23,0.65),inset_0_1px_0_rgba(255,255,255,0.14)] p-4 text-white">
        <div className="flex items-center justify-between mb-2">
          <div className="flex items-center gap-1.5">
            <Sparkles className="w-4 h-4 text-cyan-300 shrink-0" aria-hidden="true" />
            <span className="text-xs font-bold text-sky-200">السؤال الصامت · Soony</span>
            <span className="text-[11px] text-slate-300 mr-2">(Tab للتبديل · Esc للإغلاق)</span>
          </div>
          <div className="flex items-center gap-1">
            {MODES.map((m, idx) => (
              <button
                key={m.id}
                type="button"
                aria-pressed={idx === modeIdx}
                onClick={() => {
                  if (m.id === "crop") {
                    window.soonyDesktop?.openCrop();
                  } else {
                    setModeIdx(idx);
                  }
                }}
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold transition-colors ${
                  idx === modeIdx
                    ? "bg-gradient-to-r from-cyan-600 to-indigo-600 text-white shadow"
                    : "bg-white/10 text-slate-200 hover:bg-white/15"
                }`}
              >
                {m.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => window.soonyDesktop?.hideSilentAsk()}
              aria-label="إغلاق السؤال الصامت"
              className="p-1 mr-1 rounded-full hover:bg-white/10 text-slate-300 transition-colors"
            >
              <X className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <div className="flex items-center gap-2 flex-1 bg-slate-800/80 border border-white/10 rounded-xl px-3 py-2">
            {currentMode.id === "screen" && <Monitor className="w-4 h-4 text-cyan-400 shrink-0" />}
            {currentMode.id === "hover" && <Crosshair className="w-4 h-4 text-amber-400 shrink-0" />}
            {currentMode.id === "agent" && <Bot className="w-4 h-4 text-violet-400 shrink-0" />}
            {currentMode.id === "crop" && <Crop className="w-4 h-4 text-emerald-400 shrink-0" />}
            <input
              ref={inputRef}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={currentMode.hint}
              className="w-full bg-transparent text-sm text-white placeholder-slate-400 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="px-4 py-2 rounded-xl btn-accent text-sm font-bold flex items-center gap-1.5 disabled:opacity-50"
          >
            <Send className="w-4 h-4" />
            {loading ? "..." : currentMode.id === "agent" ? "نفّذ" : "اسأل"}
          </button>
        </form>

        {/* Smart Silent Suggestions */}
        {chips.length > 0 && !replyPreview && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {chips.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => runPrompt(c)}
                className="px-2.5 py-0.5 rounded-full text-[11px] chip-neutral"
              >
                {c}
              </button>
            ))}
          </div>
        )}

        {savedNotice && !replyPreview && (
          <div className="mt-2 text-[11px] text-amber-300 font-semibold">{savedNotice}</div>
        )}

        {replyPreview && (
          <div className="mt-2.5 text-xs text-sky-100 bg-white/5 border border-white/10 rounded-xl p-2.5 space-y-2">
            <div className="max-h-24 overflow-y-auto leading-relaxed whitespace-pre-wrap">
              {renderSilentText(replyPreview)}
            </div>
            <div className="flex items-center justify-between gap-2 pt-1 border-t border-white/10 text-[11px]">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => void copyTextToClipboard(replyPreview, setSavedNotice, "تم النسخ ✓", "تعذر النسخ")}
                  className="px-2 py-0.5 rounded-lg bg-white/10 hover:bg-white/20 inline-flex items-center gap-1"
                >
                  <Copy className="w-3 h-3" aria-hidden="true" />
                  نسخ
                </button>
                <button
                  type="button"
                  onClick={() => void quickSave("note")}
                  className="px-2 py-0.5 rounded-lg bg-white/10 hover:bg-sky-500/30 inline-flex items-center gap-1"
                >
                  <BookmarkPlus className="w-3 h-3" aria-hidden="true" />
                  ملاحظة
                </button>
                <button
                  type="button"
                  onClick={() => void quickSave("task")}
                  className="px-2 py-0.5 rounded-lg bg-white/10 hover:bg-emerald-500/30 inline-flex items-center gap-1"
                >
                  <CheckSquare className="w-3 h-3" aria-hidden="true" />
                  مهمة
                </button>
                {savedNotice && <span className="text-emerald-300 font-bold">{savedNotice}</span>}
              </div>
              <button
                type="button"
                onClick={async () => {
                  try {
                    const res = await apiFetch("/voice/speak", {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ text: replyPreview }),
                    });
                    if (!res.ok) setSavedNotice("تعذر تشغيل القراءة الصوتية");
                  } catch {
                    setSavedNotice("تعذر تشغيل القراءة الصوتية");
                  }
                }}
                aria-label="قراءة الرد بالصوت"
                className="p-1.5 rounded-lg bg-white/10 hover:bg-sky-500/30 text-sky-200 shrink-0 transition-colors"
              >
                <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
