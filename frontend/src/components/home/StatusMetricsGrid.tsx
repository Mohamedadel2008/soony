import { useState } from "react";
import { Activity, AlertTriangle, EyeOff, Monitor, RefreshCw, Sparkles } from "lucide-react";
import { formatArabicNumber } from "../../utils/api";
import { ToggleSwitch } from "../ToggleSwitch";
import type { ConnectionState, SoonySettings, SystemHealth } from "../../types";
import { getConnectionBadge, getHomeErrorMessage } from "./homeHelpers";

interface Props {
  settings: SoonySettings | null;
  health: SystemHealth | null;
  connectionState?: ConnectionState;
  isOnline?: boolean;
  lastUpdatedText: string;
  refreshing: boolean;
  loadError: string | null;
  onManualRefresh: () => void;
  onRetryConnection?: () => void;
  onUpdateSettings: (patch: Partial<SoonySettings>) => Promise<void>;
  onShowToast?: (msg: string) => void;
}

export function StatusMetricsGrid({
  settings,
  health,
  connectionState,
  isOnline,
  lastUpdatedText,
  refreshing,
  loadError,
  onManualRefresh,
  onRetryConnection,
  onUpdateSettings,
  onShowToast,
}: Props) {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const initialLoading = !settings && !health && !loadError;

  const badge = getConnectionBadge(connectionState, isOnline, Boolean(health));

  const privacyToggles = [
    {
      key: "incognito" as const,
      activeVal: Boolean(settings?.incognito),
      title: "الوضع الخفي",
      sub: "لا يحفظ السجل أو اللقطات · Ctrl+Shift+P",
      icon: EyeOff,
    },
    {
      key: "screen_awareness" as const,
      activeVal: Boolean(settings?.screen_awareness),
      title: "إدراك الشاشة",
      sub: "فهم التطبيق المفتوح والرد بناءً عليه",
      icon: Monitor,
    },
    {
      key: "proactive_mode" as const,
      activeVal: Boolean(settings?.proactive_mode),
      title: "اقتراحات استباقية",
      sub: "مساعدة تلقائية هادئة حسب السياق",
      icon: Sparkles,
    },
  ];

  const handleToggle = async (key: "incognito" | "screen_awareness" | "proactive_mode", next: boolean) => {
    if (busyKey) return;
    setBusyKey(key);
    try {
      await onUpdateSettings({ [key]: next } as Partial<SoonySettings>);
    } catch (err) {
      onShowToast?.(getHomeErrorMessage(err, "تعذر تحديث إعداد الخصوصية"));
    } finally {
      setBusyKey(null);
    }
  };

  if (initialLoading) {
    return (
      <section aria-label="جاري تحميل مؤشرات الحالة" className="grid grid-cols-1 md:grid-cols-3 gap-3.5 pb-2">
        {[0, 1, 2].map((idx) => (
          <div key={idx} className="rounded-[22px] glass-card px-4 py-4 animate-pulse space-y-2">
            <div className="h-4 w-1/2 rounded bg-current/10" />
            <div className="h-3 w-3/4 rounded bg-current/10" />
          </div>
        ))}
      </section>
    );
  }

  return (
    <section aria-label="مؤشرات النظام والخصوصية" className="space-y-3 pb-2">
      {loadError && (
        <div className="rounded-2xl border border-rose-500/35 bg-rose-500/10 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="inline-flex items-center gap-2 text-rose-300 font-bold">
            <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
            {loadError}
          </span>
          <button
            type="button"
            onClick={onRetryConnection || onManualRefresh}
            className="px-3 py-1 rounded-full btn-accent font-bold inline-flex items-center gap-1"
          >
            <RefreshCw className="w-3 h-3" aria-hidden="true" />
            إعادة المحاولة
          </button>
        </div>
      )}

      {/* Honest Connection & Telemetry Strip */}
      <div className="rounded-[20px] glass-card px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`px-2.5 py-1 rounded-full border font-bold inline-flex items-center gap-1.5 ${badge.pillCls}`}>
            <span className={`w-1.5 h-1.5 rounded-full ${badge.dotCls}`} aria-hidden="true" />
            {badge.label}
          </span>
          {health && (
            <span className="px-2.5 py-1 rounded-full chip-neutral font-bold inline-flex items-center gap-1.5">
              <Activity className="w-3 h-3 text-accent" aria-hidden="true" />
              الذاكرة: {formatArabicNumber(health.total_soony_ram_mb, 1)} ميجابايت
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 opacity-75">
          <span>آخر تحديث: {lastUpdatedText}</span>
          <button
            type="button"
            onClick={onManualRefresh}
            disabled={refreshing}
            aria-label="تحديث مؤشرات الرئيسية"
            title="تحديث مؤشرات الرئيسية"
            className="px-2.5 py-1 rounded-full chip-neutral font-bold inline-flex items-center gap-1 hover:opacity-100 disabled:opacity-50"
          >
            <RefreshCw className={`w-3 h-3 text-accent ${refreshing ? "animate-spin" : ""}`} aria-hidden="true" />
            تحديث
          </button>
        </div>
      </div>

      {/* 3 Balanced Privacy & Awareness Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        {privacyToggles.map((item) => {
          const CardIcon = item.icon;
          return (
            <div
              key={item.key}
              className="rounded-[22px] glass-card px-4 py-3.5 flex items-center justify-between gap-3"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <span
                  className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 border ${
                    item.activeVal ? "pill-accent" : "chip-neutral opacity-75"
                  }`}
                  aria-hidden="true"
                >
                  <CardIcon className="w-4 h-4" />
                </span>
                <div className="min-w-0">
                  <div className="text-sm font-extrabold truncate">{item.title}</div>
                  <div className="text-[10.5px] opacity-60 truncate">{item.sub}</div>
                </div>
              </div>
              <ToggleSwitch
                checked={item.activeVal}
                onChange={(next) => void handleToggle(item.key, next)}
                label={item.title}
              />
            </div>
          );
        })}
      </div>
    </section>
  );
}
