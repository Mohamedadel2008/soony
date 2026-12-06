import { useEffect, useRef, useState } from "react";
import {
  Activity,
  BookOpen,
  BrainCircuit,
  Briefcase,
  CheckSquare,
  FileText,
  Layers,
  MessageSquare,
  Play,
  Search,
  Settings,
  X,
  Zap,
} from "lucide-react";
import { API_BASE } from "../store/useSoonyStore";
import type { NavTab } from "./Sidebar";
import type { SoonySkill, SoonyWorkflow } from "../types";

interface Props {
  open: boolean;
  theme?: string;
  onClose: () => void;
  onSelectSession: (id: string) => void;
  onJumpTab: (tab: NavTab) => void;
  onShowToast?: (msg: string) => void;
}

const QUICK_DESTINATIONS: { id: NavTab; label: string; icon: any }[] = [
  { id: "chat", label: "المحادثة الذكية", icon: MessageSquare },
  { id: "workspace", label: "مساحة العمل", icon: Briefcase },
  { id: "skills", label: "المهارات (145)", icon: Zap },
  { id: "memory", label: "خريطة الذاكرة", icon: BrainCircuit },
  { id: "guide", label: "دليل الميزات", icon: BookOpen },
  { id: "logs", label: "الصحة والسجل", icon: Activity },
  { id: "settings", label: "الإعدادات", icon: Settings },
];

export function CommandPalette({ open, onClose, onSelectSession, onJumpTab, onShowToast }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<{
    sessions: any[];
    memories: any[];
    tasks: any[];
    outputs: any[];
    workflows: SoonyWorkflow[];
  }>({ sessions: [], memories: [], tasks: [], outputs: [], workflows: [] });
  const [matchedSkills, setMatchedSkills] = useState<SoonySkill[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setMatchedSkills([]);
    setTimeout(() => inputRef.current?.focus(), 40);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(async () => {
      if (!query.trim()) {
        setResults({ sessions: [], memories: [], tasks: [], outputs: [], workflows: [] });
        setMatchedSkills([]);
        return;
      }
      try {
        const [searchRes, skillRes] = await Promise.all([
          fetch(`${API_BASE}/search?q=${encodeURIComponent(query)}`),
          fetch(`${API_BASE}/skills?q=${encodeURIComponent(query)}`).catch(() => null),
        ]);
        if (searchRes?.ok) {
          const d = await searchRes.json();
          setResults({
            sessions: d.sessions || [],
            memories: d.memories || [],
            tasks: d.tasks || [],
            outputs: d.outputs || [],
            workflows: d.workflows || [],
          });
        }
        if (skillRes && skillRes.ok) {
          const sd = await skillRes.json();
          setMatchedSkills(Array.isArray(sd?.skills) ? sd.skills.slice(0, 4) : []);
        }
      } catch {
        // ignore
      }
    }, 150);
    return () => clearTimeout(t);
  }, [query, open]);

  const runQuickSkill = async (skill: SoonySkill) => {
    if (skill.args_hint && !skill.requires_confirm) {
      onJumpTab("skills");
      onClose();
      return;
    }
    try {
      const r = await fetch(`${API_BASE}/skills/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skill_id: skill.id, args: {} }),
      });
      if (r.ok) {
        const d = await r.json();
        onShowToast?.(d?.text ? `${skill.title_ar}: ${String(d.text).slice(0, 90)}` : skill.title_ar);
      }
    } catch {
      // ignore
    }
    onClose();
  };

  const runQuickWorkflow = async (wf: SoonyWorkflow) => {
    try {
      const r = await fetch(`${API_BASE}/workflows/${wf.id}/run`, { method: "POST" });
      if (r.ok) {
        const d = await r.json();
        onShowToast?.(`تم تشغيل سلسلة «${wf.name}» (${d.count ?? 0} خطوات)`);
      }
    } catch {
      // ignore
    }
    onClose();
  };

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="البحث الشامل في سوني"
      className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-start justify-center pt-20 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-[22px] surface-modal border-accent overflow-hidden view-enter"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 px-4 py-3.5 border-b border-current/10">
          <Search className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="ابحث في المحادثات، المهارات، الذاكرة، المهام، والمخرجات... (Esc للإغلاق)"
            className="flex-1 bg-transparent text-sm focus:outline-none placeholder:opacity-55"
          />
          <button
            onClick={onClose}
            aria-label="إغلاق نافذة البحث"
            className="p-1.5 rounded-xl hover:bg-current/10 opacity-75 hover:opacity-100 transition-colors"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-96 overflow-y-auto p-3.5 space-y-3 text-xs">
          {!query.trim() ? (
            <div className="space-y-3 py-2">
              <div className="text-[11px] font-bold opacity-60 px-1">الانتقال السريع</div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                {QUICK_DESTINATIONS.map((dest) => {
                  const Icon = dest.icon;
                  return (
                    <button
                      key={dest.id}
                      type="button"
                      onClick={() => {
                        onJumpTab(dest.id);
                        onClose();
                      }}
                      className="px-3 py-2.5 rounded-xl chip-neutral flex items-center gap-2 text-right font-bold"
                    >
                      <Icon className="w-3.5 h-3.5 text-accent shrink-0" aria-hidden="true" />
                      <span className="truncate">{dest.label}</span>
                    </button>
                  );
                })}
              </div>
              <div className="text-center text-[11px] opacity-55 pt-1">
                أو اكتب أي كلمة للبحث الفوري في المهارات وكل مساحة عمل سوني
              </div>
            </div>
          ) : (
            <>
              {matchedSkills.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 pb-0.5 text-[11px] font-bold text-amber-400">مهارات سوني الفورية</div>
                  {matchedSkills.map((sk) => (
                    <button
                      key={sk.id}
                      onClick={() => runQuickSkill(sk)}
                      className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl hover:bg-current/10 text-right transition-colors"
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <Zap className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                        <span className="font-bold truncate">{sk.title_ar}</span>
                        <span className="opacity-65 truncate">{sk.description_ar}</span>
                      </span>
                      <span className="shrink-0 inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full btn-accent text-[10px] font-bold">
                        <Play className="w-2.5 h-2.5" />
                        {sk.args_hint ? "فتح" : "تشغيل"}
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {results.workflows.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 pb-0.5 text-[11px] font-bold text-accent">سلاسل الأتمتة (Workflows)</div>
                  {results.workflows.map((wf) => (
                    <button
                      key={wf.id}
                      onClick={() => runQuickWorkflow(wf)}
                      className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl hover:bg-current/10 text-right transition-colors"
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <Layers className="w-3.5 h-3.5 text-accent shrink-0" />
                        <span className="font-bold truncate">{wf.name}</span>
                        <span className="opacity-65 truncate">{wf.description}</span>
                      </span>
                      <span className="shrink-0 inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full btn-accent text-[10px] font-bold">
                        <Play className="w-2.5 h-2.5" />
                        تشغيل
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {results.sessions.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 pb-0.5 text-[11px] font-bold text-sky-400">المحادثات</div>
                  {results.sessions.map((s) => (
                    <button
                      key={s.id}
                      onClick={() => {
                        onSelectSession(s.id);
                        onJumpTab("chat");
                        onClose();
                      }}
                      className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-current/10 text-right transition-colors"
                    >
                      <MessageSquare className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                      <span className="truncate">{s.title}</span>
                    </button>
                  ))}
                </div>
              )}

              {results.memories.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 pb-0.5 text-[11px] font-bold text-violet-400">الذاكرة</div>
                  {results.memories.map((m) => (
                    <button
                      key={m.id}
                      onClick={() => {
                        onJumpTab("memory");
                        onClose();
                      }}
                      className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-current/10 text-right transition-colors"
                    >
                      <BrainCircuit className="w-3.5 h-3.5 text-violet-400 shrink-0" />
                      <span className="truncate">{m.content}</span>
                    </button>
                  ))}
                </div>
              )}

              {results.tasks.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 pb-0.5 text-[11px] font-bold text-emerald-400">المهام</div>
                  {results.tasks.map((t) => (
                    <button
                      key={t.id}
                      onClick={() => {
                        onJumpTab("workspace");
                        onClose();
                      }}
                      className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-current/10 text-right transition-colors"
                    >
                      <CheckSquare className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                      <span className="truncate">{t.title}</span>
                    </button>
                  ))}
                </div>
              )}

              {results.outputs.length > 0 && (
                <div className="space-y-1">
                  <div className="px-2 pb-0.5 text-[11px] font-bold text-amber-400">المخرجات</div>
                  {results.outputs.map((o) => (
                    <button
                      key={o.id}
                      onClick={() => {
                        onJumpTab("workspace");
                        onClose();
                      }}
                      className="w-full flex items-center gap-2 px-3 py-2 rounded-xl hover:bg-current/10 text-right transition-colors"
                    >
                      <FileText className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      <span className="truncate">{o.title}</span>
                    </button>
                  ))}
                </div>
              )}

              {matchedSkills.length === 0 &&
                results.workflows.length === 0 &&
                results.sessions.length === 0 &&
                results.memories.length === 0 &&
                results.tasks.length === 0 &&
                results.outputs.length === 0 && (
                  <div className="py-8 text-center opacity-60">لا توجد نتائج مطابقة</div>
                )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
