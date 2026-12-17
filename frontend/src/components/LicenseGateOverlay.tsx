import { useEffect, useState } from "react";
import { AlertTriangle, Check, CheckCircle2, Clock, Copy, KeyRound, Lock, ShieldAlert } from "lucide-react";
import soonyOrbImg from "../../assets/soony-icon.png";
import { apiFetch, copyTextToClipboard } from "../utils/api";
import type { LicenseActivateResult, LicenseStatus } from "../types";

interface Props {
  status: LicenseStatus | null;
  onActivated: (res: LicenseActivateResult) => Promise<void> | void;
  onShowToast?: (msg: string) => void;
}

const ADMIN_SPECIAL_SYMBOL_RE = /[!@#$%^&*()_+=[\]{};:'",.<>/?\\|`~]/;

export function normalizeLicenseCode(raw: string): string {
  return raw.replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 24);
}

export function shouldPreserveLicenseCase(raw: string): boolean {
  const trimmed = String(raw || "").trim();
  if (!trimmed) return false;
  const hasSpecialSymbol = ADMIN_SPECIAL_SYMBOL_RE.test(trimmed);
  const hasLower = /[a-z]/.test(trimmed);
  const hasUpper = /[A-Z]/.test(trimmed);
  return hasSpecialSymbol || (hasLower && hasUpper);
}

export function prepareLicenseCodeInput(raw: string): string {
  const trimmed = String(raw || "").trim();
  if (!trimmed) return "";
  if (shouldPreserveLicenseCase(trimmed)) {
    return trimmed.replace(/[\r\n\t]+/g, "").slice(0, 24);
  }
  return normalizeLicenseCode(trimmed);
}

export function isStandardUppercaseDisplay(code: string): boolean {
  return Boolean(code) && /^[A-Z0-9-]+$/.test(code) && !/[a-z]/.test(code) && !ADMIN_SPECIAL_SYMBOL_RE.test(code);
}

export function LicenseGateOverlay({ status, onActivated, onShowToast }: Props) {
  const [code, setCode] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<LicenseActivateResult | null>(null);
  const [copiedHandle, setCopiedHandle] = useState(false);

  const gateOpen = Boolean(status && (status.app_locked === true || status.needs_activation === true));
  useEffect(() => {
    if (!gateOpen) {
      setCode("");
      setFeedback(null);
    }
  }, [gateOpen]);

  // Fail open smoothly if status is unavailable or neither locked nor requiring activation
  const isLocked = Boolean(status?.app_locked === true || feedback?.app_locked === true || feedback?.locked === true);
  const needsActivation = Boolean(status?.needs_activation === true);
  if (!status || (!isLocked && !needsActivation)) {
    return null;
  }

  const mismatchAttempts = feedback?.attempt ?? status.mismatch_attempts ?? 0;
  const whatsappHandle = feedback?.whatsapp || "@mo7amed3dl";
  const showContactAuthor =
    isLocked ||
    feedback?.error_code === "contact_author" ||
    feedback?.error_code === "app_locked_violation" ||
    mismatchAttempts >= 2;

  const handleCopyWhatsapp = async () => {
    const ok = await copyTextToClipboard(
      whatsappHandle,
      onShowToast,
      `تم نسخ حساب واتساب ${whatsappHandle}`,
      `تعذر النسخ التلقائي — انسخ الحساب يدوياً: ${whatsappHandle}`
    );
    if (ok) {
      setCopiedHandle(true);
      setTimeout(() => setCopiedHandle(false), 2000);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = prepareLicenseCodeInput(code);
    if (submitting) return;
    if (cleaned.replace(/\s+/g, "").length < 8) {
      const msg = "من فضلك أدخل كود التفعيل (8 رموز على الأقل) أو كود الأدمن الخاص.";
      setFeedback({
        ok: false,
        activated: false,
        attempt: mismatchAttempts,
        error_code: "invalid_format",
        message: msg,
      });
      onShowToast?.(msg);
      return;
    }

    setSubmitting(true);
    try {
      const res = await apiFetch("/license/activate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: cleaned }),
      });
      const rawData = (await res.json().catch(() => null)) as
        | (LicenseActivateResult & { detail?: string; error?: string })
        | null;

      if (!res.ok) {
        const errMessage =
          rawData?.message ||
          rawData?.detail ||
          rawData?.error ||
          `تعذر التحقق من كود التفعيل (رمز ${res.status}).`;
        const nextAttempt = rawData?.attempt ?? mismatchAttempts;
        const lockedNow = Boolean(rawData?.app_locked || rawData?.locked || res.status === 403 || nextAttempt >= 3);
        const errFeedback: LicenseActivateResult =
          rawData && ("attempt" in rawData || "app_locked" in rawData || "locked" in rawData)
            ? {
                ...rawData,
                ok: false,
                activated: false,
                locked: lockedNow,
                app_locked: lockedNow,
                attempt: nextAttempt,
                whatsapp: rawData.whatsapp || (lockedNow || nextAttempt >= 2 ? "@mo7amed3dl" : undefined),
                message: errMessage,
              }
            : {
                ok: false,
                activated: false,
                locked: lockedNow,
                app_locked: lockedNow,
                attempt: nextAttempt,
                whatsapp: lockedNow || nextAttempt >= 2 ? "@mo7amed3dl" : undefined,
                error_code: lockedNow ? "app_locked_violation" : "server_error",
                message: errMessage,
              };
        setFeedback(errFeedback);
        onShowToast?.(errMessage);
        if (lockedNow) {
          await onActivated(errFeedback);
        }
        return;
      }

      const data: LicenseActivateResult = rawData || {
        ok: false,
        activated: false,
        attempt: mismatchAttempts,
        error_code: "invalid_response",
        message: "استجابة غير مكتملة من خدمة التفعيل.",
      };
      setFeedback(data);
      if (data.ok && data.activated) {
        setCode("");
        onShowToast?.(data.message || "تم تفعيل النسخة بنجاح على هذا الجهاز!");
      }
      await onActivated(data);
    } catch (err) {
      const msg =
        err instanceof Error && err.message
          ? err.message
          : "تعذر الاتصال بخادم التفعيل المحلي حالياً. تأكد من تشغيل خدمة سوني.";
      setFeedback({
        ok: false,
        activated: false,
        attempt: mismatchAttempts,
        error_code: "network_error",
        message: msg,
      });
      onShowToast?.(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="license-gate-title"
      dir="rtl"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-xl"
    >
      <div className="w-full max-w-lg rounded-[28px] surface-modal border-accent p-6 md:p-7 space-y-5 shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div
              className={`w-12 h-12 rounded-2xl border flex items-center justify-center shrink-0 ${
                isLocked
                  ? "bg-rose-500/20 border-rose-500/40 text-rose-400"
                  : "pill-accent text-accent"
              }`}
            >
              {isLocked ? (
                <Lock className="w-6 h-6" aria-hidden="true" />
              ) : (
                <KeyRound className="w-6 h-6" aria-hidden="true" />
              )}
            </div>
            <div>
              <h2 id="license-gate-title" className="text-lg font-black tracking-tight">
                {isLocked ? "تم قفل تشغيل هذه النسخة من سوني" : "تفعيل نسخة Soony Ai"}
              </h2>
              <p className="text-xs opacity-75 mt-0.5">
                {isLocked
                  ? "قفل أمني لحماية الترخيص — مرتبط بنظام 100 كود / IP واحد"
                  : `الإصدار ${status.version || "1.4.18"} · نظام 100 كود / IP واحد لجهاز واحد فقط`}
              </p>
            </div>
          </div>
          <img src={soonyOrbImg} alt="" draggable={false} className="w-9 h-9 object-contain opacity-90" />
        </div>

        {/* IP & Attempt Telemetry */}
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px]">
          <div className="px-3 py-2 rounded-xl glass-subtle border border-white/10">
            <div className="opacity-65">IP الجهاز الحالي</div>
            <div className="font-mono font-bold mt-0.5" dir="ltr">
              {status.current_ip || "127.0.0.1"}
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl glass-subtle border border-white/10">
            <div className="opacity-65">IP المرتبط</div>
            <div className="font-mono font-bold mt-0.5" dir="ltr">
              {feedback?.bound_ip || status.bound_ip || "غير مربوط بعد"}
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl glass-subtle border border-white/10 col-span-2 sm:col-span-1">
            <div className="opacity-65">محاولات مخالفة IP</div>
            <div
              className={`font-mono font-bold mt-0.5 ${
                mismatchAttempts >= 2 ? "text-rose-400" : mismatchAttempts === 1 ? "text-amber-400" : ""
              }`}
              dir="ltr"
            >
              {mismatchAttempts} / 3
            </div>
          </div>
        </div>

        {/* 3-Strike Warning / App Lock Details */}
        {isLocked && (
          <div className="p-4 rounded-2xl bg-rose-500/15 border border-rose-500/35 text-xs space-y-2 leading-relaxed">
            <div className="flex items-center gap-2 font-extrabold text-rose-300">
              <ShieldAlert className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>تم تفعيل قفل التطبيق (App Lock)</span>
            </div>
            <p className="opacity-90">
              {feedback?.message ||
                "تم قفل تشغيل تطبيق سوني على هذه النسخة نظراً لمخالفة المعلومات والاستخدام وتكرار محاولة فك القيود على IP مختلف. للمراجعة تواصل مع @mo7amed3dl."}
            </p>
          </div>
        )}

        {!isLocked && feedback && !feedback.ok && (
          <div
            className={`p-3.5 rounded-2xl border text-xs space-y-1.5 leading-relaxed ${
              feedback.error_code === "contact_author" || mismatchAttempts >= 2
                ? "bg-orange-500/15 border-orange-400/40 text-orange-100"
                : "bg-amber-500/15 border-amber-400/40 text-amber-100"
            }`}
          >
            <div className="flex items-center gap-2 font-extrabold">
              <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
              <span>
                {feedback.error_code === "ip_mismatch"
                  ? "تنبيه المحاولة الأولى — اختلاف IP"
                  : feedback.error_code === "contact_author"
                  ? "تنبيه المحاولة الثانية — تواصل مع المطوّر"
                  : "تعذر التفعيل"}
              </span>
            </div>
            <p>{feedback.message}</p>
          </div>
        )}

        {showContactAuthor && (
          <div className="p-3.5 rounded-2xl bg-white/5 border border-white/15 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="space-y-0.5">
              <div className="font-bold">للمراجعة أو فك القفل على واتساب</div>
              <div className="opacity-80">
                ابعت اسكرين شوت للشاشة دي على <span className="font-mono font-bold text-accent" dir="ltr">{whatsappHandle}</span>
              </div>
            </div>
            <button
              type="button"
              onClick={handleCopyWhatsapp}
              aria-label={`نسخ ${whatsappHandle}`}
              title={`نسخ حساب واتساب ${whatsappHandle}`}
              className="px-3 py-1.5 rounded-xl chip-neutral font-bold inline-flex items-center gap-1.5"
            >
              {copiedHandle ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-400" aria-hidden="true" />
                  <span>تم النسخ</span>
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>نسخ {whatsappHandle}</span>
                </>
              )}
            </button>
          </div>
        )}

        {!isLocked && !feedback && status.admin_expired_reason === "idle_1h" && (
          <div className="p-3.5 rounded-2xl border bg-amber-500/15 border-amber-400/40 text-amber-100 text-xs flex items-center gap-2 leading-relaxed">
            <Clock className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>انتهت جلسة الأدمن المؤقتة بعد ساعة من عدم النشاط — أدخل كود التفعيل أو كود الأدمن للمتابعة.</span>
          </div>
        )}

        {/* License Activation & Admin Code Form */}
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="license-code-input" className="font-bold">
                كود التفعيل (8 رموز) أو كود الأدمن الخاص
              </label>
              <span className="font-mono text-[11px] opacity-70" dir="ltr">
                {code.length} / 24
              </span>
            </div>
            <input
              id="license-code-input"
              type="text"
              inputMode="text"
              autoComplete="off"
              spellCheck={false}
              dir={code ? "ltr" : "rtl"}
              maxLength={24}
              disabled={submitting}
              value={code}
              onChange={(e) => setCode(prepareLicenseCodeInput(e.target.value))}
              placeholder="أدخل كود التفعيل (8 رموز) أو كود الأدمن الخاص"
              className={`w-full px-4 py-3 rounded-2xl border bg-slate-950/75 border-white/20 text-white text-center outline-none focus:border-[var(--accent)] disabled:opacity-60 ${
                !code
                  ? "text-sm font-semibold tracking-normal normal-case placeholder:text-slate-400 placeholder:font-normal"
                  : isStandardUppercaseDisplay(code)
                  ? "font-mono text-lg font-extrabold tracking-[0.25em] uppercase"
                  : "font-mono text-base font-bold tracking-normal normal-case"
              }`}
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            aria-label={isLocked ? "فتح القفل بكود مصرّح" : "تفعيل النسخة وفتح التطبيق"}
            className="w-full py-3 rounded-2xl btn-accent font-extrabold text-sm inline-flex items-center justify-center gap-2 disabled:opacity-50"
          >
            <CheckCircle2 className="w-4 h-4" aria-hidden="true" />
            {submitting
              ? "جاري التحقق والتفعيل..."
              : isLocked
              ? "فتح القفل بكود مصرّح"
              : "تفعيل النسخة وفتح التطبيق"}
          </button>
        </form>
      </div>
    </div>
  );
}
