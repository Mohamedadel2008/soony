import { Fragment, useEffect, useRef, useState } from "react";
import {
  Bell,
  BookmarkPlus,
  Camera,
  Check,
  CheckSquare,
  Copy,
  FileDown,
  History,
  MessageSquare,
  Monitor,
  Paperclip,
  Plus,
  Search,
  Send,
  Sparkles,
  Trash2,
  Upload,
  Volume2,
  X,
} from "lucide-react";
import { API_BASE } from "../store/useSoonyStore";
import soonyOrbImg from "../../assets/soony-icon.png";
import { HyperSpeedLoader } from "./HyperSpeedLoader";
import { SoonyAvatar3D } from "./SoonyAvatar3D";
import { isDarkTheme, isVoidTheme } from "./Sidebar";
import type {
  AgentClarification,
  ChatMessage,
  ChatSession,
  SoonyPhase,
  SoonySettings,
  SpeedMode,
  TtsLipState,
} from "../types";

// Lazy loader for Mermaid so startup heap & Vitest stay lean
let mermaidPromise: Promise<typeof import("mermaid").default> | null = null;
async function getMermaid(dark: boolean) {
  if (!mermaidPromise) {
    mermaidPromise = import("mermaid").then((m) => m.default);
  }
  const mermaid = await mermaidPromise;
  mermaid.initialize({
    startOnLoad: false,
    theme: dark ? "dark" : "default",
    securityLevel: "loose",
    fontFamily: "inherit",
  });
  return mermaid;
}

function MermaidBlock({ code, isDark }: { code: string; isDark: boolean }) {
  const [svg, setSvg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setSvg(null);
    setErr(null);
    const id = `mermaid-${Math.random().toString(36).slice(2)}`;
    getMermaid(isDark)
      .then((m) => m.render(id, code))
      .then((r) => {
        if (alive) setSvg(r.svg);
      })
      .catch((e: unknown) => {
        if (alive) setErr(String(e));
      });
    return () => {
      alive = false;
    };
  }, [code, isDark]);

  if (err) {
    return (
      <pre className="text-rose-400 text-xs p-2.5 rounded-xl bg-rose-500/10 border border-rose-400/30 whitespace-pre-wrap overflow-x-auto">
        {code}
      </pre>
    );
  }
  if (!svg) {
    return <div className="h-14 flex items-center justify-center text-xs opacity-60">جاري رسم المخطط...</div>;
  }
  return (
    <div className="space-y-1.5 p-2.5">
      <div className="flex items-center justify-between text-[10.5px] opacity-70 px-1">
        <span>مخطط Mermaid تفاعلي</span>
        <button
          type="button"
          onClick={() => navigator.clipboard?.writeText(code)}
          className="inline-flex items-center gap-1 hover:opacity-100"
        >
          <Copy className="w-3 h-3" aria-hidden="true" />
          نسخ الكود
        </button>
      </div>
      <div className="rounded-xl overflow-auto max-h-80" dangerouslySetInnerHTML={{ __html: svg }} />
    </div>
  );
}

type Segment =
  | { type: "text"; text: string }
  | { type: "code"; lang: string; code: string }
  | { type: "mermaid"; code: string };

function parseSegments(content: string): Segment[] {
  const parts = content.split(/(```[a-zA-Z0-9_-]*[^\S\r\n]*\r?\n[\s\S]*?```)/g);
  return parts.filter(Boolean).map((p) => {
    const m = p.match(/^```([a-zA-Z0-9_-]*)[^\S\r\n]*\r?\n([\s\S]*?)```$/);
    if (m) {
      const lang = (m[1] || "").toLowerCase();
      const body = m[2].trim();
      if (lang === "mermaid") return { type: "mermaid" as const, code: body };
      return { type: "code" as const, lang, code: body };
    }
    return { type: "text" as const, text: p };
  });
}

function renderInlineMarkdown(text: string) {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return <strong key={i}>{tok.slice(2, -2)}</strong>;
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code key={i} className="px-1.5 py-0.5 rounded bg-current/10 font-mono text-[0.9em]">
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <Fragment key={i}>{tok}</Fragment>;
  });
}

const CHAT_MEDIA_PATH_RE = /([A-Za-z]:\\[^\n\r"'<>|*?]+\.(?:png|jpg|jpeg|webp|mp4|webm))/gi;

function extractInlineMediaPaths(content: string): { path: string; kind: "image" | "video" }[] {
  const seen = new Set<string>();
  const out: { path: string; kind: "image" | "video" }[] = [];
  let m: RegExpExecArray | null;
  CHAT_MEDIA_PATH_RE.lastIndex = 0;
  while ((m = CHAT_MEDIA_PATH_RE.exec(content)) !== null) {
    const raw = (m[1] || "").trim().replace(/[.,;]+$/, "");
    const low = raw.toLowerCase();
    if (!raw || seen.has(low)) continue;
    if (!low.includes("\\outputs\\")) continue;
    seen.add(low);
    const kind: "image" | "video" = low.endsWith(".mp4") || low.endsWith(".webm") ? "video" : "image";
    out.push({ path: raw, kind });
  }
  return out;
}

function MessageContent({ content, isDark }: { content: string; isDark: boolean }) {
  const segments = parseSegments(content);
  const mediaItems = extractInlineMediaPaths(content);
  return (
    <div className="space-y-2">
      {segments.map((seg, i) => {
        if (seg.type === "mermaid") {
          return (
            <div
              key={i}
              className={`my-1.5 rounded-xl border ${
                isDark ? "bg-slate-950/60 border-white/15" : "bg-white/90 border-sky-200"
              }`}
            >
              <MermaidBlock code={seg.code} isDark={isDark} />
            </div>
          );
        }
        if (seg.type === "code") {
          return (
            <div key={i} className="my-1.5 rounded-xl overflow-hidden border border-white/10">
              <div className="flex items-center justify-between px-3 py-1 bg-slate-950/90 text-[10px] font-mono text-slate-400 border-b border-white/10">
                <span>{seg.lang || "code"}</span>
                <button
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(seg.code)}
                  className="inline-flex items-center gap-1 hover:text-white transition-colors"
                >
                  <Copy className="w-3 h-3" aria-hidden="true" />
                  نسخ
                </button>
              </div>
              <pre
                dir="ltr"
                className={`p-3 text-xs font-mono overflow-x-auto ${
                  isDark ? "bg-slate-950/80 text-sky-200" : "bg-slate-900 text-sky-100"
                }`}
              >
                {seg.code}
              </pre>
            </div>
          );
        }
        return (
          <div key={i} className="whitespace-pre-wrap">
            {renderInlineMarkdown(seg.text)}
          </div>
        );
      })}
      {mediaItems.length > 0 && (
        <div className="pt-1 space-y-2">
          {mediaItems.map((m) => {
            const url = `${API_BASE}/media/file?path=${encodeURIComponent(m.path)}`;
            if (m.kind === "video") {
              return (
                <div
                  key={m.path}
                  className={`rounded-xl overflow-hidden border p-1.5 ${
                    isDark ? "bg-slate-950/70 border-white/15" : "bg-white/90 border-slate-200"
                  }`}
                >
                  <video
                    src={url}
                    controls
                    preload="metadata"
                    className="w-full max-w-md rounded-lg bg-black/80 max-h-72"
                  />
                  <div className="px-1.5 pt-1 text-[10px] opacity-65 truncate" dir="ltr">
                    {m.path}
                  </div>
                </div>
              );
            }
            return (
              <div
                key={m.path}
                className={`rounded-xl overflow-hidden border p-1.5 inline-block max-w-md ${
                  isDark ? "bg-slate-950/70 border-white/15" : "bg-white/90 border-slate-200"
                }`}
              >
                <img
                  src={url}
                  alt="صورة من سوني"
                  loading="lazy"
                  className="max-h-72 w-auto rounded-lg object-contain"
                />
                <div className="px-1.5 pt-1 text-[10px] opacity-65 truncate max-w-xs" dir="ltr">
                  {m.path}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

interface Props {
  settings: SoonySettings | null;
  phase?: SoonyPhase;
  micLevel?: number;
  lipSync?: TtsLipState;
  sessions: ChatSession[];
  activeSessionId: string | null;
  setActiveSessionId: (id: string) => void;
  messages: ChatMessage[];
  agentClarification?: AgentClarification | null;
  onRespondClarification?: (reply: string) => void;
  onCreateSession: () => Promise<void>;
  onSendChat: (
    prompt: string,
    opts?: {
      speedOverride?: string;
      forceScreen?: boolean;
      disableScreen?: boolean;
      speakReply?: boolean;
      attachmentName?: string;
      attachmentBase64?: string;
    }
  ) => Promise<unknown>;
  onRefresh: () => Promise<void>;
  onShowToast: (msg: string) => void;
}

const SPEED_OPTIONS: { id: SpeedMode; label: string }[] = [
  { id: "auto", label: "Auto" },
  { id: "fast", label: "سريع" },
  { id: "balanced", label: "متوازن" },
  { id: "deep", label: "عميق" },
];

const CHAT_STARTER_CARDS = [
  {
    title: "توليد صورة AI",
    prompt: "اعملي صورة لمكتب مستقبلي مضاء باللون البرتقالي",
  },
  {
    title: "قراءة وتحليل الأكواد",
    prompt: "افهمي الكود ده واشرحيه أو صححيه: ",
  },
  {
    title: "تحليل الشاشة والكاميرا",
    prompt: "إيه اللي قدامي على الشاشة؟",
  },
  {
    title: "مخطط Mermaid تفاعلي",
    prompt: "ارسم مخطط Mermaid لمراحل إطلاق مشروع برمجي",
  },
];

export function ChatView({
  settings,
  phase = "standby",
  micLevel = 0,
  lipSync,
  sessions,
  activeSessionId,
  setActiveSessionId,
  messages,
  agentClarification = null,
  onRespondClarification,
  onCreateSession,
  onSendChat,
  onRefresh,
  onShowToast,
}: Props) {
  const [input, setInput] = useState("");
  const [speed, setSpeed] = useState<SpeedMode>(settings?.speed_mode || "auto");
  const [useScreen, setUseScreen] = useState<boolean>(false);
  const [speakReply, setSpeakReply] = useState<boolean>(false);
  const [sending, setSending] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [historyQuery, setHistoryQuery] = useState("");
  const [showPersonaHint, setShowPersonaHint] = useState(true);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [attachment, setAttachment] = useState<{ name: string; base64: string } | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const isDark = isDarkTheme(settings?.theme);
  const isVoid = isVoidTheme(settings?.theme);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const attachFile = (file: File) => {
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || "");
      const b64 = res.includes(",") ? res.split(",", 2)[1] : res;
      setAttachment({ name: file.name, base64: b64 });
    };
    reader.readAsDataURL(file);
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
    const pasted = e.clipboardData?.getData("text") || "";
    if (pasted.length >= 1200) {
      e.preventDefault();
      const b64 = btoa(unescape(encodeURIComponent(pasted)));
      setAttachment({ name: `pasted_${pasted.length}ch.txt`, base64: b64 });
      onShowToast("تم تحويل النص الطويل تلقائياً إلى ملف .txt مرفق");
    }
  };

  const sendDirect = async (rawPrompt: string) => {
    const q = rawPrompt.trim();
    if ((!q && !attachment) || sending) return;
    setSending(true);
    const curAtt = attachment;
    setInput("");
    setAttachment(null);
    try {
      const mentionsScreen = /(شاش|شايف|قدام|screen)/i.test(q);
      const sendScreen = useScreen || mentionsScreen;
      await onSendChat(q || `لخص الملف المرفق: ${curAtt?.name}`, {
        speedOverride: speed,
        forceScreen: sendScreen,
        disableScreen: !sendScreen,
        speakReply,
        attachmentName: curAtt?.name,
        attachmentBase64: curAtt?.base64,
      });
    } finally {
      setSending(false);
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    await sendDirect(input);
  };

  const handleDeleteSession = async (id: string) => {
    await fetch(`${API_BASE}/sessions/${id}`, { method: "DELETE" });
    await onRefresh();
  };

  const handleReadAloud = async (text: string) => {
    await fetch(`${API_BASE}/voice/speak`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
  };

  const quickAction = async (kind: "note" | "task" | "reminder" | "memory" | "docx", text: string) => {
    const title = text.split("\n")[0].slice(0, 48) || "مخرج سوني";
    if (kind === "note" || kind === "docx") {
      await fetch(`${API_BASE}/outputs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, kind, content: text }),
      });
      onShowToast(kind === "docx" ? "تم حفظ الرد كملف Word (.docx) في مساحة العمل" : "تم الحفظ في الملاحظات");
    } else if (kind === "task") {
      await fetch(`${API_BASE}/tasks`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, priority: "medium", source: "chat" }),
      });
      onShowToast("تمت الإضافة لقائمة المهام");
    } else if (kind === "reminder") {
      await fetch(`${API_BASE}/reminders`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, due_text: "بعد 30 دقيقة" }),
      });
      onShowToast("تم جدولة تذكير صوتي بعد 30 دقيقة");
    } else if (kind === "memory") {
      await fetch(`${API_BASE}/memories`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: text.slice(0, 180), tier: "core", category: "chat" }),
      });
      onShowToast("تم الحفظ في خريطة الذاكرة");
    }
  };

  const handleExportSession = async (kind: "note" | "docx" | "pdf") => {
    if (messages.length === 0) return;
    const title = activeSess?.title || "محادثة سوني";
    const body = messages
      .map((m) => `## ${m.role === "user" ? "أنت" : "سوني"}\n${m.content}`)
      .join("\n\n---\n\n");
    const res = await fetch(`${API_BASE}/outputs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, kind, content: body }),
    });
    if (res.ok) {
      onShowToast(`تم تصدير المحادثة بصيغة ${kind.toUpperCase()} في مساحة العمل`);
    }
  };

  const activeSess = sessions.find((s) => s.id === activeSessionId);
  const filteredSessions = historyQuery.trim()
    ? sessions.filter((s) => s.title.toLowerCase().includes(historyQuery.trim().toLowerCase()))
    : sessions;

  return (
    <div
      className="relative h-full flex flex-col gap-3 px-4 py-2 overflow-hidden view-enter"
      onDragOver={(e) => {
        e.preventDefault();
        setIsDraggingFile(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node)) {
          setIsDraggingFile(false);
        }
      }}
      onDrop={(e) => {
        e.preventDefault();
        setIsDraggingFile(false);
        const f = e.dataTransfer.files?.[0];
        if (f) attachFile(f);
      }}
    >
      {/* Visual Drag & Drop Overlay */}
      {isDraggingFile && (
        <div className="absolute inset-3 z-30 rounded-[24px] border-2 border-dashed border-accent surface-modal flex flex-col items-center justify-center gap-2 pointer-events-none">
          <Upload className="w-8 h-8 text-accent animate-bounce" aria-hidden="true" />
          <div className="text-sm font-extrabold">اسحب الملف هنا لإرفاقه بالمحادثة</div>
          <div className="text-xs opacity-70">PDF · Word · Excel · صور · نصوص</div>
        </div>
      )}

      {/* Top Bar matching PDF Pages 2 & 3 */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <SoonyAvatar3D
            compact
            sizeClass="w-9 h-9"
            phase={phase}
            micLevel={micLevel}
            lipSync={lipSync}
            theme={settings?.theme}
            modelUrl={settings?.avatar_model_url ?? ""}
          />
          <div className="min-w-0">
            <div className="font-black text-lg md:text-2xl opacity-95 truncate max-w-[320px] leading-tight">
              {activeSess?.title || "محادثة جديدة"}
            </div>
            {showPersonaHint && !showHistory && (
              <div className="flex items-center gap-2 text-[11px] opacity-70 mt-0.5">
                <span className="truncate">
                  أنت الآن على أسلوب <strong className="opacity-95">{settings?.persona || "friendly-egyptian"}</strong> — يمكنك تغيير شخصية سوني من الإعدادات في أي وقت.
                </span>
                <button
                  onClick={() => setShowPersonaHint(false)}
                  aria-label="إغلاق تنبيه الأسلوب"
                  className="p-0.5 rounded hover:bg-current/10 shrink-0"
                >
                  <X className="w-3 h-3" aria-hidden="true" />
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            onClick={() => {
              setShowHistory(false);
              onCreateSession();
            }}
            className="px-4 py-1.5 rounded-full btn-accent font-extrabold inline-flex items-center gap-1.5"
          >
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
            + جديد
          </button>
          <button
            onClick={() => setShowHistory((v) => !v)}
            aria-pressed={showHistory}
            className={`px-4 py-1.5 rounded-full border font-bold inline-flex items-center gap-1.5 transition-colors ${
              showHistory ? "btn-accent" : "chip-neutral"
            }`}
          >
            <History className="w-3.5 h-3.5" aria-hidden="true" />
            السجل ({sessions.length})
          </button>
          {!showHistory && messages.length > 0 && (
            <div className="flex items-center gap-1.5">
              {(
                [
                  { kind: "docx", label: "Word" },
                  { kind: "pdf", label: "PDF" },
                  { kind: "note", label: "MD" },
                ] as const
              ).map((ex) => (
                <button
                  key={ex.kind}
                  type="button"
                  onClick={() => handleExportSession(ex.kind)}
                  title={`تصدير المحادثة إلى ${ex.label}`}
                  className="px-3.5 py-1.5 rounded-full chip-neutral text-[11px] font-bold inline-flex items-center gap-1.5"
                >
                  <FileDown className="w-3 h-3 text-accent opacity-80" aria-hidden="true" />
                  {ex.label}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* PAGE 3: 2-Column Session History Grid when السجل is toggled */}
      {showHistory ? (
        <div className="flex-1 flex flex-col gap-3.5 overflow-y-auto px-1 py-1 view-enter">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-xl font-black flex items-center gap-2">
                <History className="w-5 h-5 text-accent" aria-hidden="true" />
                كل محادثاتك محفوظة محلياً على جهازك
              </div>
            </div>
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-2 px-4 py-2 rounded-full field-modern text-xs w-72 max-w-full">
                <Search className="w-3.5 h-3.5 opacity-55 shrink-0" aria-hidden="true" />
                <input
                  value={historyQuery}
                  onChange={(e) => setHistoryQuery(e.target.value)}
                  placeholder="بحث في المحادثات..."
                  className="w-full bg-transparent focus:outline-none text-xs"
                />
              </div>
              <button
                onClick={() => setShowHistory(false)}
                aria-label="إغلاق السجل"
                className="px-3.5 py-1.5 rounded-full chip-neutral text-xs font-bold inline-flex items-center gap-1"
              >
                <X className="w-3.5 h-3.5" aria-hidden="true" />
                عودة للمحادثة
              </button>
            </div>
          </div>

          {filteredSessions.length === 0 ? (
            <div className="flex-1 flex items-center justify-center text-xs opacity-60">لا توجد محادثات مطابقة</div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {filteredSessions.map((s, idx) => {
                const isActive = s.id === activeSessionId;
                const num = String(idx + 1).padStart(2, "0");
                return (
                  <div
                    key={s.id}
                    onClick={() => {
                      setActiveSessionId(s.id);
                      setShowHistory(false);
                    }}
                    className={`group flex items-center justify-between gap-3 px-4 py-3.5 rounded-[18px] border text-xs cursor-pointer transition-all ${
                      isActive
                        ? "bg-gradient-to-l from-[#ff7a18]/20 to-transparent border-[#ff7a18]/45 text-white font-extrabold"
                        : "glass-card opacity-90 hover:opacity-100"
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0 flex-1">
                      <span className="w-7 h-7 rounded-full pill-accent border flex items-center justify-center shrink-0">
                        <MessageSquare className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                      </span>
                      <span className="truncate">{s.title}</span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <span className="text-[11px] font-mono opacity-45">{num}</span>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteSession(s.id);
                        }}
                        aria-label={`حذف محادثة ${s.title}`}
                        className="opacity-0 group-hover:opacity-90 hover:text-rose-400 p-1 rounded-full transition-opacity"
                      >
                        <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : (
        <>
          {/* PAGE 2: Messages Canvas */}
          <div className="flex-1 rounded-[26px] glass-card overflow-y-auto p-5 md:p-6 space-y-5">
            {messages.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center space-y-4 py-6">
                <div className="w-12 h-12 rounded-full pill-accent border flex items-center justify-center">
                  <Sparkles className="w-6 h-6 text-accent" aria-hidden="true" />
                </div>
                <div className="space-y-1.5">
                  <div className="text-2xl font-extrabold tracking-tight">ماذا ننجز اليوم؟</div>
                  <p className="text-xs opacity-70 max-w-md leading-relaxed">
                    اسأل عن شغلك أو اطلب أي مهمة (بحث، برزنتيشن، Word، تصميم) أو اسحب ملف مباشرة هنا.
                  </p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-w-lg w-full pt-2">
                  {CHAT_STARTER_CARDS.map((card) => (
                    <button
                      key={card.prompt}
                      type="button"
                      onClick={() => {
                        if (card.prompt.endsWith(": ")) {
                          setInput(card.prompt);
                        } else {
                          void sendDirect(card.prompt);
                        }
                      }}
                      className="p-3.5 rounded-2xl glass-interactive text-right space-y-1"
                    >
                      <div className="text-xs font-extrabold text-accent">{card.title}</div>
                      <div className="text-[11.5px] opacity-80 truncate">{card.prompt}</div>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex items-start gap-2.5 ${m.role === "user" ? "justify-start" : "justify-end"}`}
                >
                  {m.role === "assistant" && (
                    <img
                      src={soonyOrbImg}
                      alt=""
                      aria-hidden="true"
                      className="w-6 h-6 object-contain shrink-0 mt-1 drop-shadow-[0_0_8px_rgba(255,105,0,0.45)]"
                    />
                  )}

                  <div
                    className={`max-w-[82%] rounded-[22px] px-4 py-3 text-[13.5px] leading-[1.7] border ${
                      m.role === "user"
                        ? "btn-accent shadow-md"
                        : isVoid
                        ? "bg-[#1a1613]/90 border-white/10 text-slate-100"
                        : isDark
                        ? "bg-slate-900/85 border-white/12 text-slate-100"
                        : "bg-white/95 border-white text-slate-900"
                    }`}
                  >
                    <div className="whitespace-pre-wrap">
                      <MessageContent content={m.content} isDark={isDark} />
                    </div>
                    {m.role === "assistant" && (
                      <div className="mt-3 pt-2.5 border-t border-current/10 space-y-2">
                        <div className="flex flex-wrap gap-1.5 text-[11px] opacity-90">
                          <button
                            onClick={() => quickAction("note", m.content)}
                            className="px-2.5 py-1 rounded-full chip-neutral hover:text-accent inline-flex items-center gap-1"
                          >
                            <BookmarkPlus className="w-3 h-3 text-accent" aria-hidden="true" /> ملاحظة
                          </button>
                          <button
                            onClick={() => quickAction("task", m.content)}
                            className="px-2.5 py-1 rounded-full chip-neutral hover:text-accent inline-flex items-center gap-1"
                          >
                            <CheckSquare className="w-3 h-3 text-accent" aria-hidden="true" /> مهمة
                          </button>
                          <button
                            onClick={() => quickAction("reminder", m.content)}
                            className="px-2.5 py-1 rounded-full chip-neutral hover:text-accent inline-flex items-center gap-1"
                          >
                            <Bell className="w-3 h-3 text-accent" aria-hidden="true" /> تذكير
                          </button>
                          <button
                            onClick={() => quickAction("docx", m.content)}
                            className="px-2.5 py-1 rounded-full chip-neutral hover:text-accent inline-flex items-center gap-1"
                          >
                            <FileDown className="w-3 h-3 text-accent" aria-hidden="true" /> Word
                          </button>
                          <button
                            onClick={() => quickAction("memory", m.content)}
                            className="px-2.5 py-1 rounded-full chip-neutral hover:text-accent"
                          >
                            ذاكرة
                          </button>
                          <button
                            onClick={() => handleReadAloud(m.content)}
                            aria-label="قراءة الرد بصوت سوني"
                            className="px-2.5 py-1 rounded-full chip-neutral hover:text-accent inline-flex items-center gap-1"
                          >
                            <Volume2 className="w-3 h-3 text-accent" aria-hidden="true" /> اسمع
                          </button>
                        </div>

                        <div className="flex items-center justify-between gap-3 text-[10.5px] opacity-60">
                          <span className="inline-flex items-center gap-1.5 flex-wrap font-mono">
                            <span>
                              {m.provider} · {m.speed_tier} {m.latency_ms ? `· ${Math.round(m.latency_ms)}ms` : ""}
                            </span>
                            {m.has_screen && (
                              <span className="inline-flex items-center gap-1 font-sans">
                                · <Monitor className="w-3 h-3" aria-hidden="true" /> شاشة
                              </span>
                            )}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard?.writeText(m.content);
                              setCopiedId(m.id);
                              setTimeout(() => setCopiedId((cur) => (cur === m.id ? null : cur)), 1800);
                            }}
                            aria-label="نسخ الرد"
                            className="inline-flex items-center gap-1 font-semibold hover:text-accent transition-colors"
                          >
                            {copiedId === m.id ? (
                              <Check className="w-3 h-3 text-emerald-400" aria-hidden="true" />
                            ) : (
                              <Copy className="w-3 h-3" aria-hidden="true" />
                            )}
                            {copiedId === m.id ? "تم النسخ" : "نسخ"}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}

            {/* Inline Clarification Options inside Chat */}
            {agentClarification && (
              <div className="rounded-2xl border border-accent bg-amber-500/10 p-4 space-y-2.5 text-xs view-enter">
                <div className="font-extrabold text-accent">اختر طريقة التنفيذ اللي تناسبك:</div>
                <div className="opacity-90 leading-relaxed">{agentClarification.question}</div>
                <div className="flex flex-wrap gap-2 pt-1">
                  {agentClarification.options.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => onRespondClarification?.(opt.id)}
                      className="px-3.5 py-1.5 rounded-full btn-accent font-bold text-xs"
                    >
                      {opt.label}
                    </button>
                  ))}
                  <button
                    type="button"
                    onClick={() => onRespondClarification?.("لا خلاص")}
                    className="px-3.5 py-1.5 rounded-full chip-neutral text-xs font-semibold"
                  >
                    إلغاء
                  </button>
                </div>
              </div>
            )}

            {(sending || phase === "thinking") && (
              <div className="flex items-start gap-2.5 justify-end">
                <img
                  src={soonyOrbImg}
                  alt=""
                  aria-hidden="true"
                  className="w-6 h-6 object-contain shrink-0 mt-1 animate-pulse"
                />
                <HyperSpeedLoader
                  compact
                  title="سوني بتجهز الرد دلوقتي..."
                  subtitle="تحليل السياق وبناء الرد"
                  isDark={isDark}
                  isVoid={isVoid}
                />
              </div>
            )}
            <div ref={endRef} />
          </div>

          {/* PAGE 2: Sticky Floating Pill Composer */}
          <form onSubmit={handleSend} className="p-3.5 rounded-[24px] glass-card space-y-2.5 shrink-0">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div
                role="group"
                aria-label="وضع السرعة"
                className={`inline-flex rounded-full p-0.5 border ${
                  isDark ? "bg-black/35 border-white/10" : "bg-sky-50/80 border-sky-200"
                }`}
              >
                {SPEED_OPTIONS.map((o) => (
                  <button
                    key={o.id}
                    type="button"
                    aria-pressed={speed === o.id}
                    onClick={() => setSpeed(o.id)}
                    className={`px-3 py-1 rounded-full font-bold transition-colors ${
                      speed === o.id
                        ? "btn-accent shadow-sm"
                        : isDark
                        ? "text-slate-300 hover:text-white"
                        : "text-slate-700 hover:text-slate-950"
                    }`}
                  >
                    {o.label}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  aria-pressed={useScreen}
                  onClick={() => setUseScreen((v) => !v)}
                  className={`px-3 py-1 rounded-full font-semibold inline-flex items-center gap-1 transition-colors ${
                    useScreen ? "pill-accent" : "opacity-70 hover:opacity-100"
                  }`}
                >
                  <Monitor className="w-3.5 h-3.5" aria-hidden="true" />
                  {useScreen ? "Context · شاشة" : "نص فقط"}
                </button>

                <button
                  type="button"
                  aria-pressed={speakReply}
                  onClick={() => setSpeakReply((v) => !v)}
                  className={`px-3 py-1 rounded-full font-semibold inline-flex items-center gap-1 transition-colors ${
                    speakReply ? "btn-accent" : "opacity-75 hover:opacity-100"
                  }`}
                >
                  <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                  رد صوتي
                </button>

                <input
                  ref={fileRef}
                  type="file"
                  className="hidden"
                  accept=".txt,.md,.csv,.json,.pdf,.docx,.xlsx,.png,.jpg,.jpeg,.webp"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) attachFile(f);
                  }}
                />
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  className="px-3 py-1 rounded-full font-semibold inline-flex items-center gap-1 opacity-80 hover:opacity-100"
                >
                  <Paperclip className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                  إرفاق
                </button>

                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const r = await fetch(`${API_BASE}/camera/capture`, { method: "POST" });
                      const d = await r.json();
                      if (d?.ok && d?.image_base64) {
                        setAttachment({ name: "camera_snap.jpg", base64: d.image_base64 });
                        if (!input.trim()) setInput("إيه اللي في صورة الكاميرا دي؟");
                        onShowToast("تم التقاط صورة من الكاميرا! اضغطي إرسال أو اسألي عنها.");
                      } else {
                        onShowToast(d?.error || "تعذر التقاط صورة من الكاميرا");
                      }
                    } catch {
                      onShowToast("تعذر الاتصال بالكاميرا");
                    }
                  }}
                  className="px-3 py-1 rounded-full font-semibold inline-flex items-center gap-1 opacity-80 hover:opacity-100"
                >
                  <Camera className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                  كاميرا
                </button>

                {attachment && (
                  <span className="px-2.5 py-1 rounded-full border pill-accent font-bold inline-flex items-center gap-1.5 max-w-[200px] min-w-0">
                    <Paperclip className="w-3 h-3 shrink-0" aria-hidden="true" />
                    <span className="truncate">{attachment.name}</span>
                    <button
                      type="button"
                      onClick={() => setAttachment(null)}
                      aria-label="إزالة الملف المرفق"
                      className="shrink-0 p-0.5 rounded hover:bg-current/10"
                    >
                      <X className="w-3 h-3" aria-hidden="true" />
                    </button>
                  </span>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2">
              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onPaste={handlePaste}
                placeholder="اسأل سوني أو اتكلم معاها بحرية بأي لغة في أي موضوع، كود، صورة، أو مهمة..."
                className={`flex-1 px-4 py-2.5 rounded-full border text-sm outline-none ${
                  isDark
                    ? "bg-black/40 border-white/10 text-white placeholder-slate-400"
                    : "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-500"
                }`}
              />
              <button
                type="submit"
                disabled={sending}
                className="px-6 py-2.5 rounded-full btn-accent text-sm font-bold flex items-center gap-1.5 shadow-md disabled:opacity-50"
              >
                <Send className="w-4 h-4" aria-hidden="true" />
                {sending ? "..." : "إرسال"}
              </button>
            </div>
          </form>
        </>
      )}
    </div>
  );
}
