import type { ConnectionState, SoonySettings } from "../../types";

export function getUserGreeting(settings: SoonySettings | null): string {
  const name = settings?.user_name?.trim();
  return name ? `أهلاً يا ${name}` : "أهلاً يا باشمهندس محمد";
}

export function getHomeErrorMessage(err: unknown, fallback: string): string {
  return err instanceof Error && err.message.trim() ? err.message.trim() : fallback;
}

export function resolveHomeInputClass(isDark: boolean, isVoid: boolean): string {
  if (isVoid) {
    return "bg-[#161616] border-white/10 text-white placeholder-white/40 focus:border-[var(--accent)]";
  }
  if (isDark) {
    return "bg-slate-950/60 border-white/15 text-white placeholder-slate-400 focus:border-[var(--accent)]";
  }
  return "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-400 focus:border-[var(--accent)]";
}

export function getConnectionBadge(
  connectionState?: ConnectionState,
  isOnline?: boolean,
  hasHealth?: boolean
): { label: string; dotCls: string; pillCls: string } {
  const effective: ConnectionState =
    connectionState ||
    (typeof isOnline === "boolean"
      ? isOnline
        ? "connected"
        : "offline"
      : hasHealth
      ? "connected"
      : "offline");

  if (effective === "connected") {
    return {
      label: "متصل بالمحرك المحلي",
      dotCls: "bg-emerald-400",
      pillCls: "bg-emerald-500/15 border-emerald-400/30 text-emerald-400",
    };
  }
  if (effective === "connecting" || effective === "reconnecting") {
    return {
      label: "جاري الاتصال بالمحرك...",
      dotCls: "bg-amber-400 animate-pulse",
      pillCls: "bg-amber-500/15 border-amber-400/30 text-amber-300",
    };
  }
  return {
    label: "غير متصل بالخادم",
    dotCls: "bg-rose-400",
    pillCls: "bg-rose-500/15 border-rose-400/30 text-rose-300",
  };
}
