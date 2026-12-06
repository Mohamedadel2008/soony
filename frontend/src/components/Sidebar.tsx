import {
  Activity,
  AudioWaveform,
  BookOpen,
  GitFork,
  LayoutGrid,
  MessageSquare,
  SlidersHorizontal,
  Zap,
} from "lucide-react";
import soonyOrbImg from "../../assets/soony-icon.png";
import type { SoonyPhase, SoonySettings } from "../types";

export type NavTab = "home" | "chat" | "workspace" | "memory" | "guide" | "skills" | "settings" | "logs";

interface Props {
  activeTab: NavTab;
  setActiveTab: (t: NavTab) => void;
  settings: SoonySettings | null;
  phase?: SoonyPhase;
  agentRunning?: boolean;
  onToggleMute?: () => void;
  onToggleIncognito?: () => void;
  onToggleGaming?: () => void;
  onOpenCommandPalette?: () => void;
}

const NAV_ITEMS: { id: NavTab; label: string; ariaLabel: string; icon: any }[] = [
  { id: "home", label: "الرئيسية", ariaLabel: "الرئيسية", icon: AudioWaveform },
  { id: "chat", label: "المحادثة", ariaLabel: "المحادثة الذكية", icon: MessageSquare },
  { id: "workspace", label: "لوحتي", ariaLabel: "مساحة العمل", icon: LayoutGrid },
  { id: "skills", label: "المهارات", ariaLabel: "المهارات (145)", icon: Zap },
  { id: "memory", label: "الذاكرة", ariaLabel: "خريطة الذاكرة", icon: GitFork },
  { id: "guide", label: "الدليل", ariaLabel: "دليل الميزات", icon: BookOpen },
  { id: "logs", label: "الصحة", ariaLabel: "الصحة والسجل", icon: Activity },
  { id: "settings", label: "الإعدادات", ariaLabel: "الإعدادات", icon: SlidersHorizontal },
];

export function isDarkTheme(theme?: string): boolean {
  const t = theme || "superdesign-void";
  return t === "midnight-dark" || t === "emerald-crystal" || t === "grey" || t === "superdesign-void";
}

export function isVoidTheme(theme?: string): boolean {
  return (theme || "superdesign-void") === "superdesign-void";
}

export function Sidebar({
  activeTab,
  setActiveTab,
  settings,
  phase = "standby",
  agentRunning = false,
}: Props) {
  const isDark = isDarkTheme(settings?.theme);
  const isVoid = isVoidTheme(settings?.theme);

  return (
    <aside
      aria-label="الشريط الجانبي للتنقل"
      className="shrink-0 w-[64px] rounded-[24px] glass-card flex flex-col items-center py-3 px-1.5 gap-2 self-stretch"
    >
      {/* Top Soony Glowing Orb Mark inside Rail */}
      <button
        type="button"
        onClick={() => setActiveTab("home")}
        aria-label="العودة للرئيسية"
        className="w-9 h-9 rounded-full flex items-center justify-center shrink-0 transition-transform hover:scale-105"
      >
        <img
          src={soonyOrbImg}
          alt=""
          draggable={false}
          className="w-7 h-7 object-contain drop-shadow-[0_0_10px_rgba(255,105,0,0.6)]"
        />
      </button>
      <div className="w-7 h-px bg-white/10 shrink-0" aria-hidden="true" />

      <nav aria-label="التنقل الرئيسي" className="flex flex-col items-center gap-1.5 w-full flex-1 justify-start pt-0.5">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          const showLiveDot = item.id === "home" && (agentRunning || phase !== "standby");
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              title={item.ariaLabel}
              aria-label={item.ariaLabel}
              aria-current={active ? "page" : undefined}
              className={`relative w-full py-2 rounded-[16px] flex flex-col items-center justify-center gap-0.5 transition-all duration-150 border ${
                active
                  ? isVoid
                    ? "bg-gradient-to-b from-[#ff7a18]/24 to-[#ff5500]/12 border-[#ff8224]/40 text-[#ff9b42] shadow-[0_0_16px_rgba(255,102,0,0.22)]"
                    : "btn-accent shadow-md border-transparent"
                  : isDark
                  ? "border-transparent text-white/55 hover:text-white/95 hover:bg-white/5"
                  : "border-transparent text-slate-600 hover:text-slate-900 hover:bg-slate-900/10"
              }`}
            >
              {active && isVoid && (
                <span
                  aria-hidden="true"
                  className="absolute right-0 top-1/2 -translate-y-1/2 w-[3px] h-5 rounded-full bg-[#ff7e21] shadow-[0_0_8px_#ff7e21]"
                />
              )}
              <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span className="text-[9.5px] font-bold leading-tight tracking-tight">{item.label}</span>
              {showLiveDot && (
                <span
                  aria-hidden="true"
                  className="absolute top-1 left-1.5 w-1.5 h-1.5 rounded-full bg-emerald-400 status-dot-pulse"
                />
              )}
            </button>
          );
        })}
      </nav>
    </aside>
  );
}
