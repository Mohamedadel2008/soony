import { useEffect } from "react";
import { ShieldAlert, Check, X } from "lucide-react";

interface Props {
  pending: { id: string; action_type: string; summary: string; detail: string } | null;
  onResolve: (id: string, approved: boolean) => Promise<void>;
}

export function ConfirmModalOverlay({ pending, onResolve }: Props) {
  useEffect(() => {
    if (!pending) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Enter") {
        e.preventDefault();
        onResolve(pending.id, true);
        window.soonyDesktop?.hideConfirm();
      } else if (e.key === "Escape") {
        e.preventDefault();
        onResolve(pending.id, false);
        window.soonyDesktop?.hideConfirm();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pending, onResolve]);

  if (!pending) {
    return (
      <div className="w-screen h-screen flex items-center justify-center bg-transparent text-xs text-slate-300">
        ...
      </div>
    );
  }

  return (
    <div className="w-screen h-screen p-3 flex items-center justify-center bg-transparent">
      <div
        role="dialog"
        aria-modal="true"
        className="w-full rounded-2xl bg-slate-950/90 border border-amber-400/60 backdrop-blur-2xl text-white shadow-[0_20px_48px_rgba(0,0,0,0.7),inset_0_1px_0_rgba(255,255,255,0.12)] p-5 space-y-3"
      >
        <div className="flex items-center gap-2 text-amber-400 font-extrabold text-sm">
          <ShieldAlert className="w-5 h-5" />
          تأكيد إجراء أمان · Soony
        </div>
        <div className="text-sm font-bold">{pending.summary}</div>
        {pending.detail && (
          <div className="text-xs text-slate-300 bg-white/5 border border-white/10 rounded-xl p-2.5 max-h-20 overflow-y-auto">
            {pending.detail}
          </div>
        )}
        <div className="flex items-center justify-end gap-2 pt-1 text-xs font-bold">
          <button
            type="button"
            onClick={() => {
              onResolve(pending.id, false);
              window.soonyDesktop?.hideConfirm();
            }}
            className="px-4 py-2 rounded-xl bg-white/10 hover:bg-rose-500/30 text-slate-200 inline-flex items-center gap-1"
          >
            <X className="w-4 h-4" />
            رفض (Esc)
          </button>
          <button
            type="button"
            onClick={() => {
              onResolve(pending.id, true);
              window.soonyDesktop?.hideConfirm();
            }}
            className="px-4 py-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 inline-flex items-center gap-1"
          >
            <Check className="w-4 h-4" />
            موافقة (Enter)
          </button>
        </div>
      </div>
    </div>
  );
}
