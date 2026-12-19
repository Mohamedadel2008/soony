import { useState } from "react";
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

const NAV_ITEMS: { id: NavTab; label: string; ariaLabel: string; shortcut: string; icon: any }[] = [
  { id: "home", label: "الرئيسية", ariaLabel: "الرئيسية", shortcut: "Alt+1", icon: AudioWaveform },
  { id: "chat", label: "المحادثة", ariaLabel: "المحادثة الذكية", shortcut: "Alt+2", icon: MessageSquare },
  { id: "workspace", label: "لوحتي", ariaLabel: "مساحة العمل", shortcut: "Alt+3", icon: LayoutGrid },
  { id: "skills", label: "المهارات", ariaLabel: "المهارات (145)", shortcut: "Alt+4", icon: Zap },
  { id: "memory", label: "الذاكرة", ariaLabel: "خريطة الذاكرة", shortcut: "Alt+5", icon: GitFork },
  { id: "guide", label: "الدليل", ariaLabel: "دليل الميزات", shortcut: "Alt+6", icon: BookOpen },
  { id: "logs", label: "الصحة", ariaLabel: "الصحة والسجل", shortcut: "Alt+7", icon: Activity },
  { id: "settings", label: "الإعدادات", ariaLabel: "الإعدادات", shortcut: "Alt+8", icon: SlidersHorizontal },
];

export function isDarkTheme(theme?: string): boolean {
  const t = theme || "superdesign-void";
  return t === "midnight-dark" || t === "emerald-crystal" || t === "grey" || t === "superdesign-void";
}

export function isVoidTheme(theme?: string): boolean {
  return (theme || "superdesign-void") === "superdesign-void";
}

/* Collapsible studio sidebar - wide: 216px, collapsed: 68px */
export function Sidebar({
  activeTab,
  setActiveTab,
  settings,
  phase = "standby",
  agentRunning = false,
}: Props) {
  const isDark = isDarkTheme(settings?.theme);
  const isVoid = isVoidTheme(settings?.theme);
  const [isCollapsed, setIsCollapsed] = useState(false);

  /* Static Tailwind classes only - dynamic interpolation in class names never compiles */
  const sidebarWidthClass = isCollapsed ? "w-[68px]" : "w-[216px]";
  const iconSizeClass = isCollapsed ? "w-7 h-7" : "w-8 h-8";
  const navItemLabelClass = isCollapsed
    ? "text-xs font-bold leading-tight tracking-tight"
    : "text-[9.5px] font-bold leading-tight tracking-tight";

  return (
    <aside
      aria-label="الشريط الجانبي للتنقل"
      className={`shrink-0 ${sidebarWidthClass} rounded-[24px] glass-card flex flex-col items-center py-3 px-1.5 gap-2 self-stretch transition-[width] duration-200 ${
        isVoid ? "border-[#ff9442]/30" : ""
      }`}
    >
      {/* Brand header with soony logo + STUDIO badge - always visible */}
      <div
        aria-hidden="true"
        className={`relative w-full flex flex-col items-center gap-2 mb-3 ${
          isVoid ? "border-b border-[#ff9442]/30 pb-2" : ""
        }`}
      >
        {/* Soony logo - hidden in collapsed state to keep the rail slim */}
        {!isCollapsed && (
          <img
            src={soonyOrbImg}
            alt="شعار سوني"
            draggable={false}
            className={`h-14 w-full object-contain mx-auto select-none ${
              isVoid ? "drop-shadow-[0_0_10px_rgba(255,105,0,0.55)]" : ""
            }`}
          />
        )}

        {/* Studio badge */}
        <div
          className={`flex items-center gap-1 px-2 rounded-full text-[8px] font-bold tracking-widest ${
            isVoid
              ? "border border-[#ff9442]/30 bg-[#231912] text-[#ff9b42]"
              : "bg-white/60 border border-white/80 text-slate-700"
          }`}
        >
          STUDIO
        </div>
      </div>

      {/* Wave divider below brand - only in expanded state */}
      {isVoid && !isCollapsed && (
        <div data-testid="studio-wave-divider" className="studio-wave-divider h-1.5 mb-2">
          <svg viewBox="0 0 200 16" fill="none" stroke="var(--color-accent)" strokeWidth="2">
            <path d="M0,8 Q 40,0 80,24 Q 120,8 160,0 Q 200,8 200,8" />
            <path className="accent-bar" d="M0,14 L200,14" />
          </svg>
        </div>
      )}

      {/* Collapse toggle - only in expanded state */}
      {!isCollapsed && (
        <button
          type="button"
          onClick={() => setIsCollapsed(true)}
          aria-label="طي الشريط الجانبي"
          title="طي الشريط الجانبي"
          className="w-7 h-7 rounded-full border border-white/12 hover:bg-white/10 flex items-center justify-center transition-colors shrink-0 mt-1"
        >
          <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M15 18l-6-6L3 9l6-3 6 6-3 3Z" />
          </svg>
        </button>
      )}

      {/* Nav items - icons only when collapsed */}
      <nav aria-label="التنقل الرئيسي" className="flex flex-col items-center gap-1.5 w-full flex-1 justify-start pt-1">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          const showLiveDot = item.id === "home" && (agentRunning || phase !== "standby");

          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              title={`${item.ariaLabel} (${item.shortcut})`}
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
              {/* Live dot only shows when expanded and home is active */}
              {active && isVoid && !isCollapsed && (
                <span
                  aria-hidden="true"
                  className="absolute right-0 top-1/2 -translate-y-1/2 w-[3px] h-5 rounded-full bg-[#ff7e21] shadow-[0_0_8px_#ff7e21]"
                />
              )}
              <Icon className={`${iconSizeClass} shrink-0`} aria-hidden="true" />
              {!isCollapsed && <span className={navItemLabelClass}>{item.label}</span>}
              {showLiveDot && !isCollapsed && (
                <span
                  aria-hidden="true"
                  className="absolute top-1 left-1.5 w-1.5 h-1.5 rounded-full bg-emerald-400 status-dot-pulse"
                />
              )}
            </button>
          );
        })}
      </nav>

      {/* Expand toggle when collapsed */}
      {isCollapsed && (
        <button
          type="button"
          onClick={() => setIsCollapsed(false)}
          aria-label="توسيع الشريط الجانبي"
          title="توسيع الشريط الجانبي"
          className="w-7 h-7 rounded-full border border-white/12 hover:bg-white/10 flex items-center justify-center transition-colors shrink-0 mb-1"
        >
          <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M9 18l6-6-6-6" />
          </svg>
        </button>
      )}
    </aside>
  );
}
