import { AlertTriangle, RefreshCw } from "lucide-react";
import type { ConnectionState } from "../../types";

export interface ConfirmDeleteRequest {
  title: string;
  description: string;
  confirmLabel?: string;
  onConfirm: () => Promise<void>;
}

export function getWorkspaceErrorMsg(err: unknown, fallback: string): string {
  return err instanceof Error && err.message.trim() ? err.message.trim() : fallback;
}

export function priorityBadge(p: string): { label: string; cls: string } {
  if (p === "high") {
    return { label: "عالية", cls: "bg-rose-500/15 text-rose-400 border-rose-400/30" };
  }
  if (p === "low") {
    return { label: "بسيطة", cls: "bg-sky-500/15 text-sky-400 border-sky-400/30" };
  }
  return { label: "متوسطة", cls: "bg-amber-500/15 text-amber-400 border-amber-400/30" };
}

export function reminderStatusLabel(status: string): string {
  if (status === "fired") return "تم التنبيه";
  if (status === "done") return "منجز";
  return "في الانتظار";
}

export function getWorkspaceOnlineBadge(
  connectionState?: ConnectionState,
  isOnline?: boolean,
  hasLoaded?: boolean
): { label: string; dotCls: string; pillCls: string } {
  const effective: ConnectionState =
    connectionState ||
    (typeof isOnline === "boolean"
      ? isOnline
        ? "connected"
        : "offline"
      : hasLoaded
      ? "connected"
      : "offline");

  if (effective === "connected") {
    return {
      label: "متصل",
      dotCls: "bg-emerald-400 status-dot-pulse",
      pillCls: "bg-emerald-500/15 border-emerald-400/25 text-emerald-400",
    };
  }
  if (effective === "connecting" || effective === "reconnecting") {
    return {
      label: "جاري الاتصال",
      dotCls: "bg-amber-400 animate-pulse",
      pillCls: "bg-amber-500/15 border-amber-400/25 text-amber-300",
    };
  }
  return {
    label: "غير متصل",
    dotCls: "bg-rose-400",
    pillCls: "bg-rose-500/15 border-rose-400/25 text-rose-300",
  };
}

export function WorkspaceLoadingSkeleton({ cardCls }: { cardCls: string }) {
  return (
    <div aria-label="جاري تحميل مساحة العمل" className="space-y-4 animate-pulse">
      <div className={`p-5 rounded-[24px] border h-36 ${cardCls}`}>
        <div className="h-6 w-52 rounded bg-current/10 mb-3" />
        <div className="h-3.5 w-72 rounded bg-current/10 mb-4" />
        <div className="flex gap-2">
          <div className="h-8 w-28 rounded-full bg-current/10" />
          <div className="h-8 w-14 rounded-full bg-current/10" />
          <div className="h-8 w-14 rounded-full bg-current/10" />
        </div>
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className={`p-4 rounded-2xl border h-24 ${cardCls}`}>
            <div className="h-3.5 w-20 rounded bg-current/10 mb-3" />
            <div className="h-6 w-12 rounded bg-current/10" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {[0, 1].map((i) => (
          <div key={i} className={`p-4 rounded-2xl border h-32 ${cardCls}`}>
            <div className="h-4 w-32 rounded bg-current/10 mb-3" />
            <div className="h-3 w-full rounded bg-current/10 mb-2" />
            <div className="h-3 w-3/4 rounded bg-current/10" />
          </div>
        ))}
      </div>
    </div>
  );
}

export function WorkspaceErrorBanner({
  message,
  onRetry,
  cardCls,
}: {
  message: string;
  onRetry: () => void;
  cardCls: string;
}) {
  return (
    <div className={`p-6 rounded-[24px] border text-center space-y-3 ${cardCls}`}>
      <AlertTriangle className="w-7 h-7 text-rose-400 mx-auto" aria-hidden="true" />
      <div className="text-sm font-bold text-rose-300">{message}</div>
      <button
        type="button"
        onClick={onRetry}
        className="px-4 py-2 rounded-full btn-accent text-xs font-bold inline-flex items-center gap-1.5"
      >
        <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
        إعادة المحاولة
      </button>
    </div>
  );
}

export function WorkspaceDeleteDialog({
  request,
  busy,
  onCancel,
  onConfirm,
}: {
  request: ConfirmDeleteRequest | null;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  if (!request) return null;
  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-label={request.title}
      className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <div className="w-full max-w-sm rounded-[22px] surface-modal border-rose-500/40 p-5 space-y-3 text-xs view-enter">
        <div className="flex items-center gap-2 text-sm font-extrabold text-rose-400">
          <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
          <span>{request.title}</span>
        </div>
        <p className="opacity-85 leading-relaxed">{request.description}</p>
        <div className="flex items-center justify-end gap-2 pt-1 font-bold">
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="px-3.5 py-1.5 rounded-xl chip-neutral"
          >
            إلغاء
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className="px-4 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white disabled:opacity-50"
          >
            {busy ? "جاري الحذف..." : request.confirmLabel || "تأكيد الحذف"}
          </button>
        </div>
      </div>
    </div>
  );
}
